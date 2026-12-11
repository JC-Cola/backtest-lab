"""Study 24 (STUDY24_PLAN.md): a second engine for the FTMO book - gold, silver, oil intraday. Research only: no orders, no live code.

    .venv/bin/python src/study24.py        # -> results/study24.json, results/study24.md (needs data/intraday/{GLD,SLV,USO}.pkl: study24_data.py)

Order: (1) 6 member tests (R1 live noise band, R2 intraday momentum x GLD/SLV/USO) on held-out 2021-01-04..2026-11-30 at 2x costs with a one-sided
stationary bootstrap, BH q over 6; gate = Sharpe2x > 0 and q < 0.10 and Sharpe1x > 0 (search window 2016-2020 is descriptive only);
(2) book = noise band SPY+QQQ + passed members, each sleeve scaled to the noise band's daily vol on the SEARCH window, equal weights;
(3) FTMO 2-Step replay, best size per arm chosen on the SEARCH window by P60, then a paired 21-start-day block bootstrap on the held-out starts.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone

import numpy as np
import pandas as pd

import ftmo
import intraday as I
import study21_bands as S21
import study24_data as D24
from stats import bh_qvalues

ROOT = I.ROOT
OUT_JSON, OUT_MD = ROOT / "results" / "study24.json", ROOT / "results" / "study24.md"
MARKETS = ["GLD", "SLV", "USO"]
RULES = {"R1": D24.r1_trades, "R2": D24.r2_trades}
SIZES = [1, 2, 3, 4, 6]
SEED, DRAWS_MEMBER, MEAN_BLOCK = 20261210, 10000, 5
DRAWS_BOOK, START_BLOCK, P_DAYS = 10000, 21, 60
Q_MAX, P_BOOK = 0.10, 0.05


# ---------------------------------------------------------------- member tests
def member_test(D, rule):
    """Held-out and search statistics of one rule on one market's session matrix."""
    t = RULES[rule](D)
    r1, r2 = D24.daily(D, t, 1), D24.daily(D, t, 2)
    sh, hd = D24.window(D.dates, D24.SEARCH), D24.window(D.dates, D24.HELD)
    p, _ = S21.stationary_bootstrap_p(r2[hd], DRAWS_MEMBER, SEED, MEAN_BLOCK)
    inw = (t["day"] >= hd.start) & (t["day"] < hd.stop)
    ins = (t["day"] >= sh.start) & (t["day"] < sh.stop)
    return {"held_sharpe_1x": I.sharpe(r1[hd]), "held_sharpe_2x": I.sharpe(r2[hd]), "held_trades": int(inw.sum()), "p": p,
            "held_mean_daily_2x_bp": float(r2[hd].mean() * 1e4), "search_sharpe_1x": I.sharpe(r1[sh]),
            "search_sharpe_2x": I.sharpe(r2[sh]), "search_trades": int(ins.sum()), "held_days": hd.stop - hd.start}, t, r1


def apply_gate(tests):
    """BH q over the tests' p-values, then the member gate (Sharpe2x > 0 and q < 0.10 and Sharpe1x > 0)."""
    q = bh_qvalues([v["p"] for v in tests.values()])
    for v, qq in zip(tests.values(), q):
        v["q"] = float(qq)
        v["pass"] = bool(v["held_sharpe_2x"] > 0 and qq < Q_MAX and v["held_sharpe_1x"] > 0)
    return tests


# ---------------------------------------------------------------- sleeves on the common (SPY) calendar
def paths2(D, t, cal):
    """(final, low) per calendar day at 1x position size, after 2x costs. day_paths already takes one round trip off the worst moment;
    the extra round trip's entry half (COST per trade) is paid before any worst moment, so it comes off `low` too."""
    fin, low = ftmo.day_paths(D, t)
    extra = np.zeros(D.n)
    np.add.at(extra, t["day"], 2 * I.COST)
    fin2 = fin - extra
    low2 = np.minimum(low - extra / 2, fin2)
    return D24.onto(D, fin2, cal), D24.onto(D, low2, cal)


def scale_to(noise_1x, sleeve_1x, sl):
    """Multiplier that gives the sleeve the noise band's daily vol on the window `sl` (the SEARCH window only)."""
    a, b = float(np.std(noise_1x[sl], ddof=1)), float(np.std(sleeve_1x[sl], ddof=1))
    return a / b if b > 1e-12 else 0.0


def build_book(noise, members, search_sl):
    """noise / members[k]: dict(final, low, r1) on the calendar. Equal weights over noise + passed members, each member scaled to the noise vol
    measured on the search window. Lows add (the lab's ftmo_lab.mix convention: never better than the true combined low)."""
    parts = [(1.0, noise)] + [(scale_to(noise["r1"], m["r1"], search_sl), m) for m in members.values()]
    w = 1.0 / len(parts)
    return {"final": sum(w * k * p["final"] for k, p in parts), "low": sum(w * k * p["low"] for k, p in parts),
            "scales": {n: k for n, (k, _) in zip(["noise"] + list(members), parts)}}


# ---------------------------------------------------------------- FTMO replay
def replay(final, low, starts, size):
    res = [ftmo.simulate(final, low, s, size) for s in starts]
    return res


def summarize(res, p_days=P_DAYS):
    n = len(res)
    ok = [d for r, d in res if r == "passed"]
    return {"attempts": n, "P60": sum(d <= p_days for d in ok) / n, "P250": len(ok) / n,
            "median_days": float(np.median(ok)) if ok else None,
            "fail_daily": sum(r == "failed (daily loss)" for r, _ in res) / n, "fail_max": sum(r == "failed (max loss)" for r, _ in res) / n,
            "unfinished": sum(r == "unfinished" for r, _ in res) / n}


def pass_flags(res, p_days=P_DAYS):
    return np.array([r == "passed" and d <= p_days for r, d in res], float)


def best_size(arm, sl_end, first):
    """Size with the highest P60 on the SEARCH window (series cut at its end, starts so that 60 days are observable); ties -> smaller."""
    f, lo = arm["final"][:sl_end], arm["low"][:sl_end]
    starts = range(first, sl_end - P_DAYS)
    sc = {z: summarize(replay(f, lo, starts, z))["P60"] for z in SIZES}
    return max(SIZES, key=lambda z: (sc[z], -z)), sc


def block_boot_p(diff, block=START_BLOCK, draws=DRAWS_BOOK, seed=SEED):
    """One-sided p that mean(diff) > 0: circular moving-block bootstrap (fixed block length), null imposed by recentring."""
    x = np.asarray(diff, float)
    n, obs = len(x), float(x.mean())
    if np.all(x == x[0]):
        return 1.0, obs
    rng = np.random.default_rng(seed)
    nb = math.ceil(n / block)
    idx = ((rng.integers(0, n, (draws, nb))[:, :, None] + np.arange(block)) % n).reshape(draws, -1)[:, :n]
    means = (x - obs)[idx].mean(axis=1)
    return float((means >= obs).mean()), obs


def book_test(noise, book, cal):
    """Best size per arm on the search window, then the held-out replay and the paired bootstrap on P60."""
    s_end = int(cal.searchsorted(pd.Timestamp(D24.SEARCH[1]), "right"))
    h = D24.window(cal, D24.HELD)
    first = 20
    arms = {}
    for name, arm in (("noise", noise), ("book", book)):
        size, sc = best_size(arm, s_end, first)
        f, lo = arm["final"][:h.stop], arm["low"][:h.stop]
        starts = range(h.start, h.stop - P_DAYS)
        table = {z: replay(f, lo, starts, z) for z in SIZES}
        arms[name] = {"best_size": size, "search_P60_by_size": sc, "held_by_size": {z: summarize(r) for z, r in table.items()},
                      "flags": pass_flags(table[size]), "held": summarize(table[size])}
    diff = arms["book"]["flags"] - arms["noise"]["flags"]
    p, obs = block_boot_p(diff)
    better = arms["book"]["held"]["P60"] > arms["noise"]["held"]["P60"]
    out = {k: {kk: vv for kk, vv in v.items() if kk != "flags"} for k, v in arms.items()}
    out["paired"] = {"mean_diff_P60": obs, "p": p, "n_starts": len(diff), "book_P60_higher": bool(better), "pass": bool(better and p < P_BOOK)}
    return out


# ---------------------------------------------------------------- driver
def study():
    Ds = {s: D24.load_days(s) for s in ["SPY", "QQQ"] + MARKETS}
    cal = Ds["SPY"].dates
    assert Ds["QQQ"].dates.equals(cal), "SPY and QQQ calendars differ"
    tests, trades, daily1 = {}, {}, {}
    for rule in RULES:
        for m in MARKETS:
            v, t, r1 = member_test(Ds[m], rule)
            tests[f"{rule}_{m}"], trades[f"{rule}_{m}"], daily1[f"{rule}_{m}"] = v, t, r1
    apply_gate(tests)
    # noise band sleeve (SPY + QQQ 50/50)
    nt = {s: D24.r1_trades(Ds[s]) for s in ("SPY", "QQQ")}
    sp = {s: paths2(Ds[s], nt[s], cal) for s in nt}
    noise = {"final": 0.5 * (sp["SPY"][0] + sp["QQQ"][0]), "low": 0.5 * (sp["SPY"][1] + sp["QQQ"][1]),
             "r1": 0.5 * sum(D24.onto(Ds[s], D24.daily(Ds[s], nt[s], 1), cal) for s in nt)}
    hd, sh = D24.window(cal, D24.HELD), D24.window(cal, D24.SEARCH)
    sleeves = {}
    for k, v in tests.items():
        m = k.split("_")[1]
        f, lo = paths2(Ds[m], trades[k], cal)
        sleeves[k] = {"final": f, "low": lo, "r1": D24.onto(Ds[m], daily1[k], cal)}
        c = np.corrcoef(noise["r1"][hd], sleeves[k]["r1"][hd])[0, 1]
        v["corr_with_noise_held"] = float(c) if np.isfinite(c) else None
    passed = {k: sleeves[k] for k, v in tests.items() if v["pass"]}
    book = build_book(noise, passed, sh)
    res = {"generated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "plan": "STUDY24_PLAN.md",
           "windows": {"search": D24.SEARCH, "held_out": D24.HELD}, "sessions": {s: int(D.n) for s, D in Ds.items()},
           "first_last": {s: [str(D.dates[0].date()), str(D.dates[-1].date())] for s, D in Ds.items()},
           "tests": tests, "passed_members": list(passed), "noise_held_sharpe_1x": I.sharpe(noise["r1"][hd]),
           "noise_search_daily_vol": float(np.std(noise["r1"][sh], ddof=1)), "book_scales": book["scales"]}
    if passed:
        res["ftmo"] = book_test(noise, book, cal)
        p = res["ftmo"]["paired"]
        res["verdict"] = {"members_passed": len(passed), "book_gate_pass": p["pass"]}
    else:
        res["ftmo"] = {"noise_only": book_test(noise, noise, cal)["noise"]}
        res["verdict"] = {"members_passed": 0, "book_gate_pass": False}
    return res


def main():
    import study24_md
    R = study()
    OUT_JSON.write_text(json.dumps(R, indent=1, default=float))
    OUT_MD.write_text(study24_md.markdown(R))
    for k, v in R["tests"].items():
        print(f"{k:8s} held 1x {v['held_sharpe_1x']:6.2f} 2x {v['held_sharpe_2x']:6.2f} q {v['q']:.3f} pass {v['pass']}  search 2x {v['search_sharpe_2x']:6.2f}")
    print(R["verdict"])


if __name__ == "__main__":
    main()
