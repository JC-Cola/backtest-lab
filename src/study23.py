"""Study 23 (STUDY23_PLAN.md): FTMO challenge-mode sizing overlays on the live noise band (SPY+QQQ 50/50).
Research only: no orders, no live code touched.

    .venv/bin/python src/study23.py        # -> results/study23.json, results/study23.md

Signals = intraday.noise_breakout(lookback 14, check 60) = the live rule as the lab backtests it (hourly checks 10:00..15:00,
VWAP condition, flat at the close). Per day the combined 50/50 position's MINUTE P&L path at 1x size is built once (cost-inclusive,
at 1x and at 2x costs); every overlay scales it. Rules are those of ftmo.simulate (see its docstring), vectorised over start days.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

import intraday as I

ROOT = I.ROOT
OUT_JSON, OUT_MD = ROOT / "results" / "study23.json", ROOT / "results" / "study23.md"
SYMS, LOOKBACK, CHECK = ["SPY", "QQQ"], 14, 60
SEARCH = ("2018-01-02", "2023-07-27")
HELD = ("2023-07-28", "2026-11-30")
LEVS = [2, 3, 4, 5, 6, 8]
STOPS = [None, 0.02, 0.03, 0.04]
COAST_BAND, GUARD_LEVEL, P2_MULT = 0.02, 0.95, 0.75
MAX_DAYS, MIN_DAYS = 250, 4
BOOT_DRAWS, BOOT_BLOCK, BOOT_SEED = 10000, 21, 20261210
TWO_STEP = {"targets": (0.10, 0.05), "daily": 0.05, "floor": 0.90}
ONE_STEP = {"targets": (0.10,), "daily": 0.03, "floor": 0.90}
PASS, FAIL_D, FAIL_M, UNF = 1, 2, 3, 4


@dataclass
class DayPaths:
    """Per day, the combined position at 1x. final/low: close-to-close return and worst moment; mark[d, t]: P&L at the open of minute t;
    runmin[d, t]: running worst point up to minute t (bar lows included); pabs[d, t]: exposure held during bar t; exit_cost = COST x cost multiple."""
    final: np.ndarray
    low: np.ndarray
    traded: np.ndarray
    mark: np.ndarray | None = None
    runmin: np.ndarray | None = None
    pabs: np.ndarray | None = None
    exit_cost: float = I.COST


# ---------------------------------------------------------------- minute paths
def symbol_paths(D, t, cmult):
    """(mark, lowbar, pabs) for one symbol, each (n_days, 391), at 1x size. cmult = cost multiple (2 = one more round trip per trade)."""
    n = D.n
    mark, low, pabs = np.zeros((n, 391)), np.zeros((n, 391)), np.zeros((n, 391))
    cc = cmult * I.COST
    by_day: dict[int, list[int]] = {}
    for i in range(len(t["ret"])):
        by_day.setdefault(int(t["day"][i]), []).append(i)
    for d, idx in by_day.items():
        cum, last = 0.0, 0
        for i in sorted(idx, key=lambda j: t["entry_m"][j]):
            e, x, s = int(t["entry_m"][i]), int(t["exit_m"][i]), float(t["dir"][i])
            mark[d, last:e] = cum
            p0 = D.P[d, e]
            seg = D.P[d, e:x]
            ext = np.minimum(D.L[d, e:x], seg) if s > 0 else np.maximum(D.H[d, e:x], seg)
            mark[d, e:x] = cum + s * (seg / p0 - 1) - cc
            low[d, e:x] = cum + s * (ext / p0 - 1) - cc
            pabs[d, e:x] = 1.0
            mark[d, last:e] = cum
            low[d, last:e] = cum
            cum += float(t["ret"][i]) - 2 * (cmult - 1) * I.COST
            last = x
        mark[d, last:] = cum
        low[d, last:] = cum
    return mark, low, pabs


def build_paths(books, cmult, weights=None):
    """books: [(D, trades)] weighted equally (live 50/50). The combined worst point sums the symbols' own worst points, never better than
    the true combined low (as ftmo_lab.mix does)."""
    w = 1.0 / len(books) if weights is None else weights
    mark = low = pabs = 0.0
    for D, t in books:
        m, lo, pa = symbol_paths(D, t, cmult)
        mark, low, pabs = mark + w * m, low + w * np.where(pa > 0, lo, m), pabs + w * pa
    return from_arrays(mark, low, pabs, cmult * I.COST)


def from_arrays(mark, low, pabs, exit_cost):
    runmin = np.minimum.accumulate(np.minimum(mark, low), axis=1)
    final = mark[:, -1].copy()
    return DayPaths(final=final, low=np.minimum(runmin[:, -1], 0.0), traded=final != 0,
                    mark=mark, runmin=runmin, pabs=pabs, exit_cost=exit_cost)


# ---------------------------------------------------------------- challenge simulation (vectorised over start days)
def size_for(eq, phase, L, coast, guard, p2, targets):
    """Day-start position size multiple. Coast: within 2% of initial of the phase target -> half. Guard: equity below 95% -> half."""
    tg = np.asarray(targets)[phase]
    sz = L * np.where(phase > 0, p2, 1.0)
    if coast:
        sz = np.where(eq >= 1 + tg - COAST_BAND, sz * 0.5, sz)
    if guard:
        sz = np.where(eq < GUARD_LEVEL, sz * 0.5, sz)
    return sz


def day_outcome(P, day, ds, sz, stop):
    """(close-to-close return, worst point) of the day at size sz from day-start equity ds (initial capital = 1) with the daily stop.
    The stop fires at the first minute the running worst point reaches -stop of initial capital: fill at that level (at the bar's open
    if it opened through), one exit cost on what is held, flat afterwards."""
    xf, xl = P.final[day].copy(), P.low[day].copy()
    if stop is None:
        return xf, xl
    thr = -stop / (ds * sz)
    trig = np.flatnonzero(xl <= thr)
    if trig.size:
        dd = day[trig]
        t = (P.runmin[dd] <= thr[trig, None]).argmax(axis=1)
        mk = P.mark[dd, t]
        fill = np.where(mk <= thr[trig], mk, thr[trig]) - P.exit_cost * P.pabs[dd, t]
        xf[trig], xl[trig] = fill, fill
    return xf, xl


def simulate(P, starts, L, stop=None, coast=False, guard=False, p2=1.0, rules=TWO_STEP):
    """Challenge from each start day index. Returns (result codes, days used); codes: 1 pass, 2 daily-loss fail, 3 max-loss fail, 4 unfinished."""
    starts = np.asarray(starts, int)
    n, N, nph = len(P.final), len(starts), len(rules["targets"])
    res, days = np.zeros(N, int), np.zeros(N, int)
    dpos, eq = starts.copy(), np.ones(N)
    phase, traded, steps = np.zeros(N, int), np.zeros(N, int), np.zeros(N, int)
    act = np.arange(N)
    while act.size:
        end = dpos[act] >= n
        if end.any():
            res[act[end]], days[act[end]] = UNF, dpos[act[end]] - starts[act[end]]
            act = act[~end]
            if not act.size:
                break
        day, ds, ph = dpos[act], eq[act], phase[act]
        sz = size_for(ds, ph, L, coast, guard, p2, rules["targets"])
        xf, xl = day_outcome(P, day, ds, sz, stop)
        lo = ds * (1 + sz * xl)
        fd, fm = lo <= ds - rules["daily"], lo <= rules["floor"]
        bad = fd | fm
        if bad.any():
            b = act[bad]
            res[b] = np.where(fd[bad], FAIL_D, FAIL_M)
            days[b] = day[bad] - starts[b] + 1
        ok = ~bad
        a, day, ph = act[ok], day[ok], ph[ok]
        e = ds[ok] * (1 + sz[ok] * xf[ok])
        traded[a] += P.traded[day]
        dpos[a] += 1
        steps[a] += 1
        tg = np.asarray(rules["targets"])[ph]
        hit = (e >= 1 + tg) & (traded[a] >= MIN_DAYS)
        last = hit & (ph == nph - 1)
        res[a[last]], days[a[last]] = PASS, dpos[a[last]] - starts[a[last]]
        nxt = hit & ~last
        eq[a], phase[a[nxt]] = e, ph[nxt] + 1
        eq[a[nxt]], traded[a[nxt]], steps[a[nxt]] = 1.0, 0, 0
        out = ~hit & (steps[a] >= MAX_DAYS)
        res[a[out]], days[a[out]] = UNF, dpos[a[out]] - starts[a[out]]
        act = a[~last & ~out]
    return res, days


def metrics(res, days):
    n = len(res)
    ps = res == PASS
    return {"n": int(n), "P60": float((ps & (days <= 60)).mean()), "P250": float((ps & (days <= 250)).mean()),
            "pass_any": float(ps.mean()), "median_days": float(np.median(days[ps])) if ps.any() else None,
            "fail_daily": float((res == FAIL_D).mean()), "fail_max": float((res == FAIL_M).mean()),
            "unfinished": float((res == UNF).mean())}


# ---------------------------------------------------------------- grid, choice, bootstrap
def overlays():
    return [dict(L=L, stop=s, coast=c, guard=g, p2=p) for L in LEVS for s in STOPS for c in (False, True)
            for g in (False, True) for p in (1.0, P2_MULT)]


def is_fixed(o):
    return o["stop"] is None and not o["coast"] and not o["guard"] and o["p2"] == 1.0


def rank_key(row):
    """Highest P60, then higher P250, then smaller L (plan)."""
    return (-row["P60"], -row["P250"], row["L"])


def choose(rows):
    return min(rows, key=rank_key)


def block_bootstrap_p(diff, draws=BOOT_DRAWS, block=BOOT_BLOCK, seed=BOOT_SEED):
    """One-sided p of mean(diff) > 0 (paired per start day): circular block bootstrap of the recentred differences, blocks of `block` start
    days. p = (1 + #(boot mean >= observed)) / (1 + draws). Also a 95% interval from the uncentred resample."""
    x = np.asarray(diff, float)
    n = len(x)
    obs = x.mean()
    rng = np.random.default_rng(seed)
    nb = -(-n // block)
    idx = (rng.integers(0, n, (draws, nb))[:, :, None] + np.arange(block)[None, None, :]).reshape(draws, -1)[:, :n] % n
    m_c = (x - obs)[idx].mean(axis=1)
    m_u = x[idx].mean(axis=1)
    return float((1 + np.sum(m_c >= obs - 1e-15)) / (1 + draws)), float(obs), [float(np.percentile(m_u, 2.5)), float(np.percentile(m_u, 97.5))]


def start_idx(dates, lo, hi):
    return np.arange(int(dates.searchsorted(pd.Timestamp(lo))), int(dates.searchsorted(pd.Timestamp(hi), "right")))


def run_overlay(P, starts, o, rules=TWO_STEP):
    return simulate(P, starts, o["L"], o["stop"], o["coast"], o["guard"], o["p2"], rules)


def study():
    Ds = {s: I.Days(s) for s in SYMS}
    assert Ds["QQQ"].dates.equals(Ds["SPY"].dates)
    dates = Ds["SPY"].dates
    books = [(Ds[s], I.noise_breakout(Ds[s], LOOKBACK, CHECK)) for s in SYMS]
    P1, P2x = build_paths(books, 1), build_paths(books, 2)
    s_idx, h_idx = start_idx(dates, *SEARCH), start_idx(dates, *HELD)
    # 1. search window, all 192 overlays at 2x costs (and 1x for reference)
    rows = []
    for o in overlays():
        m2 = metrics(*run_overlay(P2x, s_idx, o))
        m1 = metrics(*run_overlay(P1, s_idx, o))
        rows.append({**o, **{k: v for k, v in m2.items()}, "P60_1x": m1["P60"], "P250_1x": m1["P250"], "median_days_1x": m1["median_days"]})
    chosen = choose(rows)                              # 2. selection in code, before any held-out number
    base = choose([r for r in rows if is_fixed(r)])
    co = {k: chosen[k] for k in ("L", "stop", "coast", "guard", "p2")}
    bo = {k: base[k] for k in ("L", "stop", "coast", "guard", "p2")}
    # 3. held-out, touched once, chosen vs baseline
    held = {}
    for name, o in (("chosen", co), ("baseline", bo)):
        held[name] = {"overlay": o}
        for cn, P in (("2x", P2x), ("1x", P1)):
            res, days = run_overlay(P, h_idx, o)
            held[name][cn] = {**metrics(res, days), "pass60": ((res == PASS) & (days <= 60)).tolist()}
    d60 = np.array(held["chosen"]["2x"]["pass60"], float) - np.array(held["baseline"]["2x"]["pass60"], float)
    p, obs, ci = block_bootstrap_p(d60)
    c, b = held["chosen"]["2x"], held["baseline"]["2x"]
    cond1, cond2 = obs > 0 and p < 0.05, c["P250"] >= b["P250"] - 0.05
    verdict = {"P60_diff": obs, "P60_diff_ci95": ci, "p_value": p, "cond_P60_better_p_lt_0.05": bool(cond1),
               "cond_P250_within_0.05": bool(cond2), "candidate": bool(cond1 and cond2),
               "chosen_is_baseline": co == bo}
    # 4. descriptive 1-Step table for chosen and baseline (held-out start days)
    one = {}
    for name, o in (("chosen", co), ("baseline", bo)):
        one[name] = {cn: metrics(*run_overlay(P, h_idx, o, ONE_STEP)) for cn, P in (("2x", P2x), ("1x", P1))}
    for k in held:
        for cn in ("1x", "2x"):
            held[k][cn].pop("pass60")
    return {"search_window": list(SEARCH), "held_out_window": list(HELD), "n_search_starts": int(len(s_idx)),
            "n_held_starts": int(len(h_idx)), "last_session": str(dates[-1].date()), "search": rows, "chosen": chosen, "baseline": base,
            "held_out": held, "verdict": verdict, "one_step": one,
            "bootstrap": {"method": "circular block bootstrap of recentred paired P60 differences", "block": BOOT_BLOCK,
                          "draws": BOOT_DRAWS, "seed": BOOT_SEED}}


def main():
    import study23_report as R
    res = study()
    OUT_JSON.write_text(json.dumps(res, indent=1, default=float))
    OUT_MD.write_text(R.render(res))
    v = res["verdict"]
    print("chosen", res["chosen"]["L"], res["chosen"]["stop"], res["chosen"]["coast"], res["chosen"]["guard"], res["chosen"]["p2"],
          "| candidate", v["candidate"], "p", v["p_value"])


if __name__ == "__main__":
    main()
