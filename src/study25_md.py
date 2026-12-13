"""Markdown report of Study 25 (see study25.py). Plain verdict first."""
from __future__ import annotations

NAMES = {"R2": "R2 loser decile, last half hour (long only)", "R3": "R3 afternoon reversal, monthly", "R4": "R4 morning momentum, monthly"}


def f2(x):
    return "n/a" if x is None else f"{x:.2f}"


def verdict(R):
    h = R.get("held_out")
    if h is None:
        dc = R.get("data_check")
        return ("**Held-out not run yet.** " + (f"Data check (R1, 2016-02..2019-12): {dc['bp_per_day']:.2f} bp/day, "
                f"{'PASS' if dc['pass'] else 'FAIL'} against 1.5..4.0." if dc else "No data check recorded."))
    passed = h["passed"]
    if not passed:
        return ("**No rule passes the gate on the held-out window (2021-01-04 to 2026-11-30): none of the three shows a profit after costs "
                "that can be told apart from luck.** Nothing changes in live trading.")
    frag = [k for k in passed if h["rules"][k]["fragile"]]
    return (f"**{len(passed)} of 3 rules pass the gate: {', '.join(passed)}.** "
            + (f"Fragile (break-even under 3 bp per side): {', '.join(frag)}. " if frag else "")
            + "A pass is a candidate for a simulated account, not for live paper orders or real money. The book gate is still to be run.")


def rule_table(h):
    L = ["| rule | gross bp/day | Sharpe 1x | Sharpe 2x | Sharpe 3 bp | Sharpe 5 bp | p (2x) | q | break-even bp/side | pass | fragile |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]
    for k in ("R2", "R3", "R4"):
        v = h["rules"][k]
        s = v["stats"]
        L.append(f"| {NAMES[k]} | {f2(s['gross']['mean_bp'])} | {f2(s['1x']['sharpe'])} | {f2(s['2x']['sharpe'])} | {f2(s['3bp']['sharpe'])} | "
                 f"{f2(s['5bp']['sharpe'])} | {v['p_2x']:.3f} | {v['q']:.3f} | {f2(v['break_even_bp_per_side'])} | {v['pass']} | {v['fragile']} |")
    return L


def section(title, h):
    L = [f"## {title} ({h['window'][0]} to {h['window'][1]}, {h['n_sessions']} sessions)", ""] + rule_table(h) + [""]
    r2 = h["rules"]["R2"]
    L += [f"R2 against the equal-weighted usable universe over the same half hour: mean difference {f2(r2['vs_universe']['mean_diff_bp'])} bp/day, "
          f"one-sided p = {r2['vs_universe']['p']:.3f} (needs < 0.05). Traded days {r2['traded_days']}; days skipped for coverage {r2['skipped_cov']}.", ""]
    for k in ("R3", "R4"):
        v = h["rules"][k]
        pl = v["plain"]
        L.append(f"- {k}: turnover {f2(v['turnover_per_rebalance_x_nav'])} x NAV per rebalance ({f2(v['turnover_per_year_x_nav'])} per year); legs gross "
                 f"long {f2(v['legs']['long_gross_bp'])} bp/day, short {f2(v['legs']['short_gross_bp'])} bp/day; plain full-day version gross "
                 f"{f2(pl['gross']['mean_bp'])} bp/day, net 1x Sharpe {f2(pl['1x']['sharpe'])}; corr with noise band {f2(v.get('corr_with_noise_band'))}.")
    L += ["", "Per year, net 1x, mean bp/day (Sharpe):", ""]
    for k in ("R2", "R3", "R4"):
        L.append(f"- {k}: " + "; ".join(f"{y} {f2(v['mean_bp'])} ({f2(v['sharpe'])})" for y, v in h["rules"][k]["by_year_1x"].items()))
    L += ["", "R1 (description only, long-short quintile, 15:30 to 16:00, 4 sides per day at 1x):", ""]
    for k, nm in (("r1_vw", "dollar-volume weights"), ("r1_ew", "equal weights")):
        v = h["r1"][k]
        L.append(f"- {nm}: gross {f2(v['gross']['mean_bp'])} bp/day, net 1x {f2(v['net_1x']['mean_bp'])} bp/day.")
    ex = {k: len(h["rules"][k]["exits"]) for k in ("R3", "R4")}
    L += ["", f"Held names whose prices ended before the next rebalance, over all dates computed (closed at the last price, which understates losses on failed firms): {ex}."]
    big = {k: len(h["rules"][k]["big_moves_over_50pct"]) for k in ("R2", "R3", "R4")}
    L += ["", f"Moves beyond +-50% in held names (listed in the JSON, not clipped): {big}.", ""]
    return L


def markdown(R):
    L = ["# Study 25: do the day's losers and winners reverse?", "", f"Generated {R.get('generated', '')} by `src/study25.py` (plan: `STUDY25_PLAN.md`). "
         "Research only: no orders, no live code changed.", "", "## Verdict", "", verdict(R), ""]
    dc = R.get("data_check")
    if dc:
        L += ["## Data check (R1, not a test)", "", f"Gross, dollar-volume weights, {dc['window'][0]} to {dc['window'][1]}: {dc['bp_per_day']:.2f} bp/day (t {dc['t']:.2f}); "
              f"required 1.5 to 4.0: {'PASS' if dc['pass'] else 'FAIL'}. By year: " + ", ".join(f"{y} {v:.2f}" for y, v in dc["by_year_bp"].items()) + ".", ""]
    import study25_data as DT
    L += ["## Data notes", "", "- Ticker periods blanked because they belonged to another company (decided before any result): "
          + ", ".join(f"{s} {a}..{b}" for s, a, b in DT.TICKER_FIXES) + ".",
          "- About 3% of 2016 and 2% of 2017 member stock-days have no prices (13 and 7 renamed tickers). 2021 onward is at least 99.9% covered.",
          "- The membership file ends 2026-08-18 and is carried forward to 2026-11-30.", ""]
    if "held_out" in R:
        L += section("Held-out", R["held_out"])
    if "search" in R:
        L += section("Search window (descriptive)", R["search"])
    return "\n".join(L) + "\n"
