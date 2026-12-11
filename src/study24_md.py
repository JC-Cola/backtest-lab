"""Markdown report of Study 24 (see study24.py)."""
from __future__ import annotations

NAMES = {"R1": "Noise band (live rule)", "R2": "Intraday momentum 15:30-15:59"}


def f2(x):
    return "n/a" if x is None else f"{x:.2f}"


def pct(x):
    return "n/a" if x is None else f"{100 * x:.1f}%"


def verdict_text(R):
    n = R["verdict"]["members_passed"]
    names = ", ".join(R["passed_members"]) or "none"
    if n == 0:
        return (f"**No member passed the gate, so the gold/silver/oil sleeves earn nothing usable after costs and there is no book to test.** "
                f"The FTMO book stays the noise band alone; nothing changes in live trading. (Members passed: {names}.)")
    p = R["ftmo"]["paired"]
    nz, bk = R["ftmo"]["noise"], R["ftmo"]["book"]
    head = (f"{n} of 6 tests passed the member gate ({names}). Book P60 {pct(bk['held']['P60'])} at size {bk['best_size']} vs noise band alone "
            f"{pct(nz['held']['P60'])} at size {nz['best_size']}; paired bootstrap p = {p['p']:.3f}. ")
    if p["pass"]:
        return "**The book passes the gate: it clears FTMO faster than the noise band alone.** " + head + "A recommendation for Josh, not a live change."
    return "**The book does NOT beat the noise band alone under the pre-registered rule.** " + head + "Nothing changes in live trading."


def markdown(R):
    L = ["# Study 24: gold, silver and oil as a second engine for the FTMO book", "",
         f"Generated {R['generated']} by `src/study24.py` (plan: `{R['plan']}`). Research only: no orders, no live code changed.", "",
         "## Verdict", "", verdict_text(R), "",
         "ETFs (GLD, SLV, USO) stand in for the FTMO CFDs; they trade 6.5 h, the CFDs ~23 h with their own spreads and swaps. "
         f"Data: {', '.join(f'{s} {a} to {b} ({R['sessions'][s]:,} sessions)' for s, (a, b) in R['first_last'].items())}.", "",
         f"## Member tests (held-out {R['windows']['held_out'][0]} to {R['windows']['held_out'][1]}, 2x costs, 6 tests)", "",
         "Gate: Sharpe(2x) > 0 AND BH q < 0.10 AND Sharpe(1x) > 0. p: one-sided stationary bootstrap of daily 2x returns "
         "(mean block 5 days, 10,000 draws, null imposed by recentring). Search-window Sharpe is descriptive only (no parameters were chosen).", "",
         "| test | held-out Sharpe 1x | held-out Sharpe 2x | trades | p | q | pass | search Sharpe 1x | search Sharpe 2x | corr with noise band (held-out) |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for k, v in R["tests"].items():
        r, m = k.split("_")
        L.append(f"| {r} {NAMES[r]} / {m} | {f2(v['held_sharpe_1x'])} | {f2(v['held_sharpe_2x'])} | {v['held_trades']} | {v['p']:.3f} | {v['q']:.3f} | "
                 f"{'yes' if v['pass'] else 'no'} | {f2(v['search_sharpe_1x'])} | {f2(v['search_sharpe_2x'])} | {f2(v['corr_with_noise_held'])} |")
    L += ["", f"Noise band SPY+QQQ (the live book) held-out Sharpe at 1x: {f2(R['noise_held_sharpe_1x'])}. Correlation = daily 1x returns of the sleeve vs that book, "
          "on the SPY calendar (days a market has no session count as 0).", "", "## FTMO book vs noise band alone", ""]
    F = R["ftmo"]
    if "noise_only" in F:
        L.append("No member passed, so there is no book to compare (the book would equal the noise band). Noise band alone, for reference:")
        arms = {"noise band alone": F["noise_only"]}
    else:
        sc = ", ".join(f"{k}: {v:.2f}" for k, v in R["book_scales"].items())
        L += [f"Book = equal weights over the noise band and the passed members; scale factors (sleeve vol matched to the noise band on the search window): {sc}.",
              "Replay: src/ftmo.py rules, 2x costs, from every held-out start day with 60 trading days of data left. Best size per arm was chosen on the "
              "SEARCH window by P60 (sizes 1, 2, 3, 4, 6).", ""]
        arms = {"noise band alone": F["noise"], "book": F["book"]}
    L += ["", "| arm | size (chosen on search) | search P60 | held-out P60 | P250 | median days to pass | fail: daily loss | fail: max loss | unfinished |", "|---|---|---|---|---|---|---|---|---|"]
    for n, a in arms.items():
        h = a["held"]
        L.append(f"| {n} | {a['best_size']} | {pct(a['search_P60_by_size'][str(a['best_size'])] if str(a['best_size']) in a['search_P60_by_size'] else a['search_P60_by_size'][a['best_size']])} | "
                 f"{pct(h['P60'])} | {pct(h['P250'])} | {h['median_days'] if h['median_days'] is None else int(h['median_days'])} | "
                 f"{pct(h['fail_daily'])} | {pct(h['fail_max'])} | {pct(h['unfinished'])} |")
    if "paired" in F:
        p = F["paired"]
        L += ["", f"Paired bootstrap on P60 (book minus noise, {p['n_starts']} start days, 21-start-day blocks, 10,000 draws, recentred null): mean difference "
              f"{100 * p['mean_diff_P60']:.1f} points, one-sided p = {p['p']:.4f}. Book P60 higher: {p['book_P60_higher']}. Book gate: **{'PASS' if p['pass'] else 'FAIL'}**."]
    L += ["", "### All sizes, held-out (descriptive)", "", "| arm | size | P60 | P250 | median days | fail daily | fail max | unfinished |", "|---|---|---|---|---|---|---|---|"]
    for n, a in arms.items():
        for z, h in a["held_by_size"].items():
            L.append(f"| {n} | {z} | {pct(h['P60'])} | {pct(h['P250'])} | {h['median_days'] if h['median_days'] is None else int(h['median_days'])} | "
                     f"{pct(h['fail_daily'])} | {pct(h['fail_max'])} | {pct(h['unfinished'])} |")
    L += ["", "## Notes", "",
          "- R1 is the lab's backtest of the live rule (`intraday.noise_breakout`, 14-session sigma, VWAP filter, hourly checks 10:00-15:00, position closed at the 15:59 open; the live code exits at ~15:55-15:56).",
          "- R2: signal = close of the 15:29 bar / previous close - 1 (only bars that closed by 15:30); entry at the 15:30 open, exit at the 15:59 open; skipped if |ret| < 0.1 bp, on half days, and when the previous close is > 5 calendar days old.",
          "- Costs: 1 bp per side (1x); 2x adds one more round trip (2 bp) per trade. FTMO paths use 2x costs; the extra entry cost is also taken off each day's worst moment.",
          "- Books add the sleeves' worst moments (never better than the true combined low), as in `ftmo_lab.mix`. Starts run to 60 days before the data ends; P250 counts runs finished within 250 days, runs cut off by the end of data are 'unfinished'.",
          "- Held-out window is 2021-01-04 to 2026-11-30; the noise band's first 15 sessions of 2016 are warm-up."]
    return "\n".join(L) + "\n"
