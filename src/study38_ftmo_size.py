"""Study 38 (vault: Studies/Study 38 - FTMO sizing with no deadline.md): what size gives the best odds of passing the
FTMO 2-Step with no time limit, and are those odds better than luck? Research only: no orders, no live code changed.

    .venv/bin/python src/study38_ftmo_size.py      # -> results/study38.json, results/study38.md

Book = Study 35's build(): noise band SPY+QQQ plus crypto momentum at 2x costs and 10% a year financing. "btc" arm: ETH
and SOL weights set to 0 (their share stays in cash). "three_coin" arm: comparison only. Calendar-day series.
Odds: circular block bootstrap (20 calendar days) of paired (final, low) days, 4,000 attempts, 1,825 days per attempt
for both phases together, the same sampled days for every size and for the no-edge version. Rules as ftmo.simulate.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import numpy as np
import pandas as pd

import ftmo
import study35_ftmo_book as S35

OUT_JSON, OUT_MD = S35.ROOT / "results" / "study38.json", S35.ROOT / "results" / "study38.md"
SIZES = [1, 1.5, 2, 2.5, 3]
BLOCK, ATTEMPTS, SEED, HORIZON = 20, 4000, 20261223, 1825
TIE, GATE_PASS, GATE_EDGE = 0.01, 0.50, 0.15
ARMS = {"btc": "noise band + BTC only", "three_coin": "noise band + BTC/ETH/SOL (comparison only)"}
PERIODS = {"since_2021": "2021 on", "last_24m": "last 24 months"}
PASSED, DAILY, MAXLOSS, UNFINISHED = 1, 2, 3, 0


def block_indices(n, attempts=ATTEMPTS, horizon=HORIZON, block=BLOCK, seed=SEED):
    """(attempts, horizon) day indices into a series of length n: circular blocks of consecutive days."""
    rng = np.random.default_rng(seed)
    starts = rng.integers(0, n, (attempts, -(-horizon // block)))
    return ((starts[:, :, None] + np.arange(block)) % n).reshape(attempts, -1)[:, :horizon]


def simulate_paths(final, low, traded, lev):
    """ftmo.simulate over many paths at once. final / low / traded: (attempts, days). Returns (status, days used)."""
    n, horizon = final.shape
    eq, days = np.ones(n), np.full(n, horizon)
    count, phase = np.zeros(n, int), np.zeros(n, int)
    status = np.full(n, UNFINISHED)
    live = np.ones(n, bool)
    goal = np.array([1.0 * (1 + 0.10), 1.0 * (1 + 0.05)])
    for d in range(horizon):
        lo = eq * (1 + lev * low[:, d])
        daily = live & (lo <= eq - 0.05)
        maxl = live & ~daily & (lo <= 0.90)
        status[daily], status[maxl] = DAILY, MAXLOSS
        days[daily | maxl] = d + 1
        live &= ~(daily | maxl)
        eq = np.where(live, eq * (1 + lev * final[:, d]), eq)
        count += live & traded[:, d]
        hit = live & (eq >= goal[phase]) & (count >= 4)
        done = hit & (phase == 1)
        status[done], days[done] = PASSED, d + 1
        live &= ~done
        nxt = hit & ~done                      # phase 2 starts the next day on a fresh account
        phase[nxt], eq[nxt], count[nxt] = 1, 1.0, 0
        if not live.any():
            break
    return status, days


def no_edge(final, low):
    """The period's mean daily close-to-close profit removed from the close and the day's low."""
    m = final.mean()
    f = final - m
    return f, np.minimum(low - m, f)


def summarize(status, days):
    ok = np.asarray(days)[np.asarray(status) == PASSED]
    share = lambda code: float(np.mean(np.asarray(status) == code))
    return {"attempts": len(status), "pass": share(PASSED), "fail_daily": share(DAILY), "fail_max": share(MAXLOSS),
            "unfinished": share(UNFINISHED), "median_days": float(np.median(ok)) if len(ok) else None,
            "p80_days": float(np.percentile(ok, 80)) if len(ok) else None}


def odds(final, low, **boot):
    """{size: stats with the edge, plus no_edge_pass and diff}. Same sampled days everywhere."""
    idx = block_indices(len(final), **boot)
    traded = (final != 0)[idx]                 # trading days are counted from the original P&L
    nf, nl = no_edge(final, low)
    out = {}
    for z in SIZES:
        s = summarize(*simulate_paths(final[idx], low[idx], traded, z))
        s["no_edge_pass"] = summarize(*simulate_paths(nf[idx], nl[idx], traded, z))["pass"]
        s["diff"] = s["pass"] - s["no_edge_pass"]
        out[z] = s
    return out


def choose_size(pass_by_size, tie=TIE):
    """Highest pass rate; every size within `tie` of it counts as tied and the smallest wins."""
    best = max(pass_by_size.values())
    return min(z for z, p in pass_by_size.items() if p >= best - tie - 1e-12)


def pay_gate(pass_rate, no_edge_pass):
    a = pass_rate >= GATE_PASS - 1e-12
    b = pass_rate - no_edge_pass >= GATE_EDGE - 1e-12
    return {"pass_at_least_50": bool(a), "beats_no_edge_by_15": bool(b), "met": bool(a and b)}


def actual_replay(final, low, first, size):
    """The real day order from every start day >= first, no time limit (unfinished = the data ran out)."""
    codes = {"passed": PASSED, "failed (daily loss)": DAILY, "failed (max loss)": MAXLOSS, "unfinished": UNFINISHED}
    old, ftmo.MAX_DAYS = ftmo.MAX_DAYS, len(final)
    try:
        res = [ftmo.simulate(final, low, s, size) for s in range(first, len(final))]
    finally:
        ftmo.MAX_DAYS = old
    return summarize([codes[r] for r, _ in res], [d for _, d in res])


def build_arms():
    cal, noise, crypto, meta, _, _ = S35.build()
    closes = pd.DataFrame(S35.load_closes())
    udays = pd.date_range(closes.index[0], cal[-1], freq="D")
    cl = closes.reindex(udays)
    lows = pd.DataFrame({c: S35.load_klines(c)["low"] for c in S35.COINS}).reindex(udays).fillna(cl)
    w = S35.crypto_weights(cl)
    w[[c for c in w.columns if c != "BTC"]] = 0.0
    f, lo = S35.crypto_paths(cl, lows, w, S35.CRYPTO_COST, S35.FIN_HEAD)
    k = udays >= cal[0]
    arms = {"btc": S35.combine(noise, {"final": f[k], "low": lo[k]}), "three_coin": S35.combine(noise, crypto[S35.FIN_HEAD])}
    return cal, arms


def study():
    cal, arms = build_arms()
    starts = {"since_2021": pd.Timestamp(S35.HELD_START), "last_24m": cal[-1] - pd.DateOffset(months=24) + pd.Timedelta(days=1)}
    first = {p: int(cal.searchsorted(t)) for p, t in starts.items()}
    R = {"generated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
         "periods": {p: {"from": str(cal[i].date()), "to": str(cal[-1].date()), "days": len(cal) - i,
                         "mean_daily_bp": {a: float(arms[a]["final"][i:].mean() * 1e4) for a in ARMS}}
                     for p, i in first.items()},
         "settings": {"sizes": SIZES, "block": BLOCK, "attempts": ATTEMPTS, "seed": SEED, "horizon_days": HORIZON},
         "odds": {a: {p: odds(arms[a]["final"][i:], arms[a]["low"][i:]) for p, i in first.items()} for a in ARMS}}
    z = choose_size({s: v["pass"] for s, v in R["odds"]["btc"]["last_24m"].items()})
    c = R["odds"]["btc"]["last_24m"][z]
    R["chosen_size"] = z
    R["pay_gate"] = {"pass": c["pass"], "no_edge_pass": c["no_edge_pass"], "diff": c["diff"], **pay_gate(c["pass"], c["no_edge_pass"])}
    R["actual_replay_btc_chosen_size"] = {p: actual_replay(arms["btc"]["final"], arms["btc"]["low"], i, z) for p, i in first.items()}
    return R


def pct(x):
    return f"{100 * x:.1f}%"


def days(x):
    return "n/a" if x is None else f"{x:.0f}"


def markdown(R):
    z, g = R["chosen_size"], R["pay_gate"]
    L = ["# Study 38: FTMO 2-Step sizing with no deadline", "",
         f"Generated {R['generated']} by `src/study38_ftmo_size.py`. Research only.", "",
         "## Decision (noise band + BTC only)", "",
         f"**Size L = {z}** (highest pass rate on the last 24 months; ties within 1 point go to the smaller size).",
         f"**Pay gate {'MET' if g['met'] else 'NOT met'}:** pass {pct(g['pass'])} (>= 50%: {g['pass_at_least_50']}), no-edge "
         f"{pct(g['no_edge_pass'])}, difference {100 * g['diff']:.1f} points (>= 15: {g['beats_no_edge_by_15']})."]
    for a, name in ARMS.items():
        for p, label in PERIODS.items():
            m = R["periods"][p]
            L += ["", f"## {name}: {label} ({m['from']} to {m['to']}, {m['days']} days, mean {m['mean_daily_bp'][a]:.2f} bp/day at L=1)", "",
                  "| size L | pass | fail daily | fail max | unfinished | median days | 80th pct days | no-edge pass | difference (points) |",
                  "|---|---|---|---|---|---|---|---|---|"]
            L += [f"| {s} | {pct(v['pass'])} | {pct(v['fail_daily'])} | {pct(v['fail_max'])} | {pct(v['unfinished'])} | "
                  f"{days(v['median_days'])} | {days(v['p80_days'])} | {pct(v['no_edge_pass'])} | {100 * v['diff']:.1f} |"
                  for s, v in R["odds"][a][p].items()]
    L += ["", f"## Actual replay at L = {z}, noise band + BTC only (descriptive)", "",
          "Real day order, every start day in the period, no time limit. Unfinished = the data ran out. Start days overlap, "
          "so these are not independent attempts.", "",
          "| start days in | starts | pass | fail daily | fail max | unfinished | median days | 80th pct days |",
          "|---|---|---|---|---|---|---|---|"]
    L += [f"| {PERIODS[p]} | {v['attempts']} | {pct(v['pass'])} | {pct(v['fail_daily'])} | {pct(v['fail_max'])} | "
          f"{pct(v['unfinished'])} | {days(v['median_days'])} | {days(v['p80_days'])} |"
          for p, v in R["actual_replay_btc_chosen_size"].items()]
    L += ["", "## Method and limits", "",
          "- **Not a clean held-out test:** the data was already used by Studies 24, 35 and 36, and sizes 1, 1.5, 2 and 3 "
          "were glanced at before the plan was written. Treat this as a sizing estimate.",
          f"- {ATTEMPTS:,} attempts, circular {BLOCK}-day block bootstrap, seed {SEED}, up to {HORIZON:,} calendar days for both "
          "phases together; unfinished counts as not passed. Days to pass are calendar days, among passes only.",
          "- No-edge: the period's mean daily profit subtracted from each day's close and low; trading days still counted "
          "from the original P&L.",
          "- The noise band's live 3% daily and 12% kill stops and the EA's guards are not modelled.",
          "- The best-day rule does not apply to the 2-Step.",
          "- Crypto uses the UTC day (FTMO's day is CE(S)T); costs and financing are the lab's model, not FTMO's spreads and swaps."]
    return "\n".join(L) + "\n"


def main():
    R = study()
    OUT_JSON.write_text(json.dumps(R, indent=1, default=float))
    OUT_MD.write_text(markdown(R))
    print(OUT_MD.read_text())


if __name__ == "__main__":
    main()
