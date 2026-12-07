"""Study 22 (STUDY22_PLAN.md): the US overnight session (21:00-04:00 ET) on index CFDs (Dukascopy) with SPY/QQQ regular-session legs.
Research only: no orders.

    .venv/bin/python src/study22.py        # needs data/global/<inst>_{bid,ask}.pkl (study22_cloud.py builds them) -> results/study22.{json,md}

10 tests = 5 candidates x {US500 (proxy SPY), USTECH (proxy QQQ)}. Search 2016..2020 is used only to choose the ovn_noise grid value
(select_check, which only ever sees the search sessions); held-out 2021..last complete session is used once.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

import study22_data as D22
from stats import bh_qvalues
from study22_data import MIN_COST, REG_COST, W, clock_hour

ROOT = Path(__file__).resolve().parent.parent
OUT, OUT_MD = ROOT / "results" / "study22.json", ROOT / "results" / "study22.md"
SEARCH, HELD_START = ("2016-01-01", "2020-12-31"), "2021-01-01"
N_BOOT, BLOCK, SEED = 5000, 10, 20261207
LOOKBACK, THRESH, GRID = 14, 5e-4, (30, 60)
FLAT_M = 415                      # 03:55
FIRST_CHECK_M = 59                # decision on the close of the 21:59 bar = the 22:00 check
MARKETS = {"US500": dict(inst="USA500IDXUSD", etf="SPY", freeze="US500-N"),
           "USTECH": dict(inst="USATECHIDXUSD", etf="QQQ", freeze="USTECH-N")}
CANDIDATES = ["euro_2_3", "euro_2330_0330", "ovn_noise", "tug_day", "tug_night"]


# ------------------------------------------------------------------ statistics
def sharpe(r) -> float:
    r = np.asarray(r, float)
    sd = r.std(ddof=1) if len(r) > 1 else 0.0
    return float(r.mean() / sd * math.sqrt(252)) if sd > 1e-12 else 0.0


def boot_p(x, n_boot: int = N_BOOT, block: int = BLOCK, seed: int = SEED) -> float:
    """One-sided p of mean(x) > 0 from a stationary block bootstrap (Politis-Romano, geometric blocks of mean `block`) of the demeaned
    series (H0: mean = 0): (1 + #(bootstrap mean >= observed mean)) / (1 + n_boot). Deterministic for a given seed."""
    x = np.asarray(x, float)
    n = len(x)
    if n < 2:
        return 1.0
    obs, xc = x.mean(), x - x.mean()
    rng = np.random.default_rng(seed)
    t = np.arange(n)[None, :]
    hits = 0
    for a in range(0, n_boot, 500):
        b = min(n_boot, a + 500) - a
        starts = rng.integers(0, n, (b, n))
        new = rng.random((b, n)) < 1.0 / block
        new[:, 0] = True
        first = np.maximum.accumulate(np.where(new, t, 0), axis=1)         # position where each draw's current block began
        idx = (np.take_along_axis(starts, first, axis=1) + t - first) % n
        hits += int((xc[idx].mean(axis=1) >= obs - 1e-15).sum())
    return (1 + hits) / (1 + n_boot)


# ------------------------------------------------------------------ trades: dict day, gross, cost (round trip at 1x), dir
def _trades(day, gross, cost, dr):
    day = np.asarray(day, int)
    return {"day": day, "gross": np.asarray(gross, float), "cost": np.broadcast_to(np.asarray(cost, float), day.shape).copy(), "dir": np.asarray(dr, float)}


def hold_trades(S, cost, entry_m: int, exit_m: int, mask=None, direction=1.0):
    """Every session (or the masked ones): position `direction` from the open of minute entry_m to the open of minute exit_m."""
    d = np.arange(S.n) if mask is None else np.flatnonzero(mask)
    dr = np.broadcast_to(direction, (len(d),)).astype(float) if np.ndim(direction) == 0 else np.asarray(direction)[d]
    return _trades(d, dr * (S.P[d, exit_m] / S.P[d, entry_m] - 1), cost[clock_hour(entry_m)] + cost[clock_hour(exit_m)], dr)


def noise_checks(check: int):
    """Decision bars (decided on the bar's close, acted on from the next open): 21:59, then every `check` minutes while the fill is before 03:55."""
    return [m for m in range(FIRST_CHECK_M, W) if (m - FIRST_CHECK_M) % check == 0 and m + 1 < FLAT_M]


def noise_trades(S, cost, check: int, lookback: int = LOOKBACK):
    """ovn_noise. O = mid at 21:00, PC = previous regular close; sigma(m) = mean over the previous `lookback` overnight sessions of
    |C[m] / O - 1|; upper = max(O, PC)(1 + sigma), lower = min(O, PC)(1 - sigma); VWAP from 21:00. Long above max(upper, VWAP), short below
    min(lower, VWAP), else flat; flat at 03:55. Sessions without a PC or without `lookback` sessions of history do not trade."""
    day, gross, cst, dr = [], [], [], []
    checks = noise_checks(check)
    for d in range(lookback, S.n):
        if not np.isfinite(S.PC[d]):
            continue
        sig = S.move[d - lookback:d].mean(axis=0)
        O0 = S.O[d, 0]
        up, dn = max(O0, S.PC[d]) * (1 + sig), min(O0, S.PC[d]) * (1 - sig)
        side = np.zeros(W)                               # position held DURING bar m
        for i, m in enumerate(checks):
            p, vw = S.C[d, m], S.vwap[d, m]
            cur = 1.0 if p > max(up[m], vw) else (-1.0 if p < min(dn[m], vw) else 0.0)
            nxt = checks[i + 1] + 1 if i + 1 < len(checks) else FLAT_M
            side[m + 1:nxt] = cur
        m = 0
        while m < FLAT_M:
            if side[m] == 0:
                m += 1
                continue
            j = m
            while j < FLAT_M and side[j] == side[m]:
                j += 1
            day.append(d)
            dr.append(side[m])
            gross.append(side[m] * (S.P[d, j] / S.P[d, m] - 1))
            cst.append(cost[clock_hour(m)] + cost[clock_hour(j)])
            m = j
    return _trades(day, gross, cst, dr)


def etf_features(S, E):
    """Per-session SPY/QQQ regular-session facts (E = intraday.Days): overnight move (09:30 open / previous 15:59 close - 1), the
    session's own return (open -> 15:59 close) and the PREVIOUS trading day's return; ok = the previous Days row is the previous trading day."""
    i = E.dates.get_indexer(S.dates)
    ok = i >= 1
    j = np.where(ok, i, 1)
    ok &= (E.dates[j] - E.dates[j - 1]).days <= 4
    open_, close = E.O[:, 0], E.close
    return {"ok": ok, "gap": open_[j] / close[j - 1] - 1, "day": close[j] / open_[j] - 1, "prev_day": close[j - 1] / open_[j - 1] - 1}


def make_trades(name, S, cost, check=None, F=None):
    if name == "euro_2_3":                                   # long 02:00 -> 03:00
        return hold_trades(S, cost, 300, 360)
    if name == "euro_2330_0330":                             # long 23:30 -> 03:30
        return hold_trades(S, cost, 150, 390)
    if name == "ovn_noise":
        return noise_trades(S, cost, check)
    if F is None:
        return None
    if name == "tug_day":                                    # fade the overnight move over the regular session (1 bp legs)
        m = F["ok"] & (np.abs(F["gap"]) >= THRESH)
        d = np.flatnonzero(m)
        dr = -np.sign(F["gap"][d])
        return _trades(d, dr * F["day"][d], 2 * REG_COST, dr)
    if name == "tug_night":                                  # fade the previous regular session overnight (overnight costs)
        m = F["ok"] & (np.abs(F["prev_day"]) >= THRESH)
        return hold_trades(S, cost, 0, W, m, -np.sign(F["prev_day"]))
    raise KeyError(name)


def daily(n, t, k: float, sl: slice):
    r = np.zeros(n)
    if len(t["day"]):
        np.add.at(r, t["day"], t["gross"] - k * t["cost"])
    return r[sl]


def select_check(S, cost, sS: slice) -> tuple[int, dict]:
    """The ovn_noise grid value, chosen on the SEARCH sessions only: the higher search Sharpe at 1x costs, ties -> 60. The sessions
    after the search window are cut off before any trade is built, so no held-out number can influence the choice."""
    Ss = S.take(np.arange(sS.stop))
    sh = {c: sharpe(daily(Ss.n, noise_trades(Ss, cost, c), 1.0, sS)) for c in GRID}
    return (30 if sh[30] > sh[60] else 60), sh


# ------------------------------------------------------------------ one market
def evaluate(S, cost, F, sS, sH, check):
    rows = {}
    bh = hold_trades(S, cost, 0, W)
    bh_h = sharpe(daily(S.n, bh, 1.0, sH))
    for name in CANDIDATES:
        t = make_trades(name, S, cost, check, F)
        if t is None:
            rows[name] = None
            continue
        row = {}
        for tag, sl in (("search", sS), ("held", sH)):
            r1, r2 = daily(S.n, t, 1.0, sl), daily(S.n, t, 2.0, sl)
            m = (t["day"] >= sl.start) & (t["day"] < sl.stop)
            net1 = (t["gross"] - t["cost"])[m]
            row[tag] = {"sessions": int(sl.stop - sl.start), "sharpe_1x": sharpe(r1), "sharpe_2x": sharpe(r2), "trades": int(m.sum()),
                        "hit_rate": float((net1 > 0).mean()) if m.any() else None,
                        "mean_trade_bp_1x": float(net1.mean() * 1e4) if m.any() else None, "_r1": r1}
        row["held"]["p"] = boot_p(row["held"]["_r1"])
        row["bh_night_sharpe_1x"] = {"search": sharpe(daily(S.n, bh, 1.0, sS)), "held": bh_h}
        rows[name] = row
    return rows


def noise_corr(E, r_by_date: pd.Series) -> float | None:
    """Correlation of daily returns with the live Noise band (intraday.noise_breakout 14 / 60 on the regular cache) over shared dates."""
    import intraday
    t = intraday.noise_breakout(E, 14, 60)
    live = pd.Series(intraday.daily_returns(E, t, slice(0, E.n)), index=E.dates)
    j = pd.concat([r_by_date.rename("a"), live.rename("b")], axis=1, join="inner")
    return float(j["a"].corr(j["b"])) if len(j) > 30 and j["a"].std() > 0 and j["b"].std() > 0 else None


def hour_table(S) -> dict:
    """Gross mean return (bp) and t-stat of each clock hour of the night (21:00 .. 03:00), by year."""
    out, yrs = {}, S.dates.year
    for y in sorted(set(yrs)):
        m = yrs == y
        out[int(y)] = {}
        for k, h in enumerate(D22.HOURS):
            r = S.P[m, 60 * (k + 1)] / S.P[m, 60 * k] - 1
            sd = r.std(ddof=1) if len(r) > 1 else 0.0
            out[int(y)][f"{h:02d}"] = {"mean_bp": float(r.mean() * 1e4), "t": float(r.mean() / sd * math.sqrt(len(r))) if sd > 0 else None, "n": int(len(r))}
    return out


def cost_report(S, cost, sS, sH) -> dict:
    srch, held = D22.hour_half_spreads(S, sS), D22.hour_half_spreads(S, sH)
    by_year = {int(y): D22.hour_half_spreads(S, slice(int(np.searchsorted(S.dates.year, y)), int(np.searchsorted(S.dates.year, y, "right"))))
               for y in sorted(set(S.dates.year))}
    f = lambda v: None if v is None else v * 1e4
    return {f"{h:02d}": {"search_median_half_spread_bp": f(srch[h]), "held_median_half_spread_bp": f(held[h]), "cost_per_side_bp": cost[h] * 1e4,
                         "by_year_bp": {y: f(by_year[y][h]) for y in by_year}} for h in D22.HOURS}


def run_market(mid, cfg, bid, ask, E, end=None, holidays=None):
    """All five candidates on one market. Returns (result dict, per-candidate daily held-out series by date)."""
    from datetime import date
    last = end or (bid.index[-1].date() if bid is not None and len(bid) else None)
    S, stats = (None, {"trading_days": 0, "valid": 0, "dropped_coverage": 0, "no_data": 0}) if bid is None or ask is None or last is None else \
        D22.build_sessions(bid, ask, date(2016, 1, 1), last, holidays)
    if S is None or S.n < LOOKBACK + 30:
        return {"market": mid, "status": "no data", "coverage": stats, "rows": {}}, {}
    sS = D22.window_slice(S, SEARCH, LOOKBACK)
    sH = D22.window_slice(S, (HELD_START, str(S.dates[-1].date())))
    cost = D22.cost_table(S, D22.window_slice(S, SEARCH))
    check, grid_sh = select_check(S, cost, sS)                              # BEFORE any held-out number is computed
    F = etf_features(S, E) if E is not None else None
    rows = evaluate(S, cost, F, sS, sH, check)
    series = {}
    for name, row in rows.items():
        if row is None:
            continue
        r = pd.Series(row["held"]["_r1"], index=S.dates[sH])
        series[name] = r
        row["noise_corr_held"] = noise_corr(E, r) if E is not None else None
        for tag in ("search", "held"):
            row[tag].pop("_r1", None)
    cov = stats | {"first": str(S.dates[0].date()), "last": str(S.dates[-1].date()), "search_sessions": max(0, int(sS.stop - sS.start)),
                   "held_sessions": max(0, int(sH.stop - sH.start)), "missing_pc": int(np.isnan(S.PC).sum())}
    return {"market": mid, "status": "ok", "check_minutes": check, "grid_search_sharpe_1x": {str(k): v for k, v in grid_sh.items()},
            "etf": cfg["etf"] if E is not None else None, "coverage": cov, "rows": rows, "hour_table": hour_table(S),
            "cost_table": cost_report(S, cost, sS, sH)}, series


def verdicts(markets: list[dict]) -> list[dict]:
    """Flat table of the 10 tests with BH q across ALL ten (a no-data test counts with p = 1) and the three pass rules."""
    flat = []
    for m in markets:
        for name in CANDIDATES:
            row = m["rows"].get(name) if m["status"] == "ok" else None
            flat.append({"market": m["market"], "test": name, "row": row})
    qs = bh_qvalues([1.0 if f["row"] is None else f["row"]["held"]["p"] for f in flat])
    out = []
    for f, q in zip(flat, qs):
        row = f["row"]
        if row is None:
            out.append({"market": f["market"], "test": f["test"], "verdict": "no data", "pass": False})
            continue
        h, bh = row["held"], row["bh_night_sharpe_1x"]["held"]
        r1, r2 = h["p"] is not None and q < 0.05, h["sharpe_2x"] > 0
        r3 = h["sharpe_1x"] > bh if f["test"] in ("euro_2_3", "euro_2330_0330") else True
        out.append({"market": f["market"], "test": f["test"], "q": float(q), "p": h["p"], "rule1_q_lt_0.05": bool(r1), "rule2_sharpe_2x_gt_0": bool(r2),
                    "rule3_beats_bh_night": bool(r3), "pass": bool(r1 and r2 and r3), "verdict": "PASS" if (r1 and r2 and r3) else "not shown",
                    "search": row["search"], "held": h, "bh_night_sharpe_1x": row["bh_night_sharpe_1x"], "noise_corr_held": row["noise_corr_held"]})
    return out


def markdown(res: dict) -> str:
    L = [f"# Study 22 results: the US overnight session", "", f"Generated {res['generated']} by `src/study22.py` (plan: `STUDY22_PLAN.md`).", ""]
    L += [f"- {x}" for x in res["summary"]]
    L += ["", "| Market | Test | Search Sh 1x/2x | Held Sh 1x/2x | B&H night Sh 1x | Trades | Hit | p | BH q | Noise corr | Verdict |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for v in res["verdict_table"]:
        if v["verdict"] == "no data":
            L.append(f"| {v['market']} | {v['test']} | - | - | - | - | - | - | - | - | no data |")
            continue
        s, h = v["search"], v["held"]
        hit = "-" if h["hit_rate"] is None else f"{h['hit_rate']:.2f}"
        nc = "-" if v["noise_corr_held"] is None else f"{v['noise_corr_held']:.2f}"
        L.append(f"| {v['market']} | {v['test']} | {s['sharpe_1x']:.2f} / {s['sharpe_2x']:.2f} | {h['sharpe_1x']:.2f} / {h['sharpe_2x']:.2f} | "
                 f"{v['bh_night_sharpe_1x']['held']:.2f} | {h['trades']} | {hit} | {v['p']:.3f} | {v['q']:.3f} | {nc} | {v['verdict']} |")
    for m in res["markets"]:
        L += ["", f"## {m['market']}", f"Status: {m['status']}. Coverage: {json.dumps(m['coverage'])}"]
        if m["status"] != "ok":
            continue
        L += [f"ovn_noise grid (chosen on search only): check every {m['check_minutes']} min; search Sharpe 1x {m['grid_search_sharpe_1x']}", "",
              "Cost table (bp per side; half-spread medians; the cost used = max(3, search median)):", "", "| Hour ET | Search | Held-out | Used |", "|---|---|---|---|"]
        for h, c in m["cost_table"].items():
            f = lambda x: "-" if x is None else f"{x:.2f}"
            L.append(f"| {h}:00 | {f(c['search_median_half_spread_bp'])} | {f(c['held_median_half_spread_bp'])} | {c['cost_per_side_bp']:.2f} |")
        L += ["", "Hour-of-night gross mean return, bp (t-stat), by year:", "", "| Year | " + " | ".join(f"{h:02d}" for h in D22.HOURS) + " |", "|---|" + "---|" * len(D22.HOURS)]
        for y, hs in m["hour_table"].items():
            L.append(f"| {y} | " + " | ".join(f"{hs[f'{h:02d}']['mean_bp']:.1f} ({'-' if hs[f'{h:02d}']['t'] is None else format(hs[f'{h:02d}']['t'], '.1f')})" for h in D22.HOURS) + " |")
    return "\n".join(L) + "\n"


def run(data: dict, etf: dict | None = None, end=None, holidays=None, write: bool = True, final: bool | None = None) -> dict:
    """data: {market id: (bid, ask) frames or None}; etf: {SPY/QQQ: intraday.Days}."""
    etf = etf or {}
    markets, series = [], {}
    for mid, cfg in MARKETS.items():
        bid, ask = data.get(mid) or (None, None)
        m, s = run_market(mid, cfg, bid, ask, etf.get(cfg["etf"]), end, holidays)
        print(mid, m["status"], m["coverage"], flush=True)
        markets.append(m)
        series[mid] = s
    table = verdicts(markets)
    passing = [f"{v['market']} {v['test']}" for v in table if v["pass"]]
    summary = [
        "Study 22: does any rule that trades (or uses) the 21:00-04:00 ET overnight window earn a positive held-out return after overnight costs? "
        "(index CFD minute data from Dukascopy; ETF legs from the repo cache; costs max(3 bp, search-period median half-spread) per side, 1x and 2x.)",
        "Tests passing all three pre-registered rules (BH q < 0.05 at 1x, Sharpe > 0 at 2x, families 1-2 beat holding every night): "
        + (", ".join(passing) if passing else "none") + ".",
        f"{len(table)} tests; search 2016-01-01..2020-12-31 (only used to pick the ovn_noise grid), held-out {HELD_START}..last complete session. "
        "The NY Fed 2026 note reporting a flat European-open effect in 2021-25 partly anticipates family 1's held-out result.",
        "A pass is a candidate for a shadow account (simulated, no orders); live trading needs the owner's OK. The live overnight spreads recorded from 2026-12-07 "
        "(agent_memory/overnight_spreads.csv) are compared with these costs after the fact.",
    ]
    res = {"summary": summary, "study": 22, "plan": "STUDY22_PLAN.md", "generated": datetime.now(timezone.utc).isoformat(), "n_boot": N_BOOT,
           "block": BLOCK, "seed": SEED, "windows": {"search": SEARCH, "held_out_start": HELD_START}, "markets": markets, "verdict_table": table,
           "final": all(m["status"] == "ok" for m in markets) if final is None else final}
    if write:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(res, default=float, indent=1))
        OUT_MD.write_text(markdown(res))
    return res


def main(final: bool | None = None):
    import global_data
    data = {}
    for mid, cfg in MARKETS.items():
        try:
            data[mid] = (global_data.load(cfg["inst"], "bid"), global_data.load(cfg["inst"], "ask"))
        except (OSError, ValueError):
            data[mid] = None
    etf = {}
    try:
        import intraday
        etf = {sym: intraday.Days(sym) for sym in ("SPY", "QQQ")}
    except Exception as ex:
        print(f"no SPY/QQQ regular-session cache ({type(ex).__name__}): tug tests have no data", flush=True)
    return run(data, etf, final=final)


if __name__ == "__main__":
    main()
