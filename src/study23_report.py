"""Markdown report for study 23 (rendered from the results dict of study23.study())."""
from __future__ import annotations


def pct(x):
    return "-" if x is None else f"{x:.1%}"


def days(x):
    return "never" if x is None else f"{x:.0f}"


def name(o):
    st = "no stop" if o["stop"] is None else f"stop {o['stop']:.0%}"
    return (f"L={o['L']}, {st}, coast {'on' if o['coast'] else 'off'}, floor guard {'on' if o['guard'] else 'off'}, "
            f"phase 2 {'x0.75' if o['p2'] != 1.0 else 'same'}")


def table_row(label, m):
    return (f"| {label} | {pct(m['P60'])} | {pct(m['P250'])} | {days(m['median_days'])} | {pct(m['fail_daily'])} | "
            f"{pct(m['fail_max'])} | {pct(m['unfinished'])} |")


HEAD = ["| | P60 | P250 | median days (passers) | fail: daily loss | fail: max loss | unfinished |", "|---|---|---|---|---|---|---|"]


def render(R):
    v, ch, ba, ho = R["verdict"], R["chosen"], R["baseline"], R["held_out"]
    c2, b2, c1, b1 = ho["chosen"]["2x"], ho["baseline"]["2x"], ho["chosen"]["1x"], ho["baseline"]["1x"]
    if v["candidate"]:
        plain = (f"The overlay `{name(ch)}` is a CANDIDATE: on the held-out start days at 2x costs it passes both phases within 60 trading days "
                 f"{pct(c2['P60'])} of the time versus {pct(b2['P60'])} for the best fixed size (L={ba['L']}), and the gap is statistically reliable "
                 f"(one-sided block-bootstrap p = {v['p_value']:.4f}). Nothing changes in live sizing without Josh's OK.")
    elif v["chosen_is_baseline"]:
        plain = (f"NO CANDIDATE. The search window's best overlay (`{name(ch)}`) is just the plain fixed size, so no overlay beat sizing alone; "
                 f"there is nothing to test against the baseline (held-out P60 {pct(c2['P60'])} at 2x costs).")
    else:
        why = []
        if not v["cond_P60_better_p_lt_0.05"]:
            why.append(f"the held-out P60 gain is not reliable (difference {v['P60_diff'] * 100:+.1f} points, one-sided p = {v['p_value']:.3f})")
        if not v["cond_P250_within_0.05"]:
            why.append(f"P250 fell by more than 5 points ({pct(c2['P250'])} vs {pct(b2['P250'])})")
        plain = (f"NO CANDIDATE. The overlay chosen on the search window (`{name(ch)}`) passes both phases within 60 days on "
                 f"{pct(c2['P60'])} of held-out start days at 2x costs versus {pct(b2['P60'])} for the best fixed size (L={ba['L']}): "
                 + " and ".join(why) + ".")
    L = ["# Study 23: FTMO challenge mode for the noise band", "", "## Verdict", "", plain, "",
         f"Candidate per the plan: **{'YES' if v['candidate'] else 'NO'}** (P60 higher with p < 0.05: {'yes' if v['cond_P60_better_p_lt_0.05'] else 'no'}; "
         f"P250 within 5 points of the baseline: {'yes' if v['cond_P250_within_0.05'] else 'no'}).",
         "Past data only; starts overlap heavily, so these are not independent attempts, and this is not the odds of a paid attempt. "
         "Research only: no live code or sizing was changed.", "",
         f"Search window start days {R['search_window'][0]} to {R['search_window'][1]} ({R['n_search_starts']} starts); held-out "
         f"{R['held_out_window'][0]} to {R['held_out_window'][1]} ({R['n_held_starts']} starts, touched once). Data end {R['last_session']}; "
         "challenges that run out of data count as unfinished. P60/P250 = share of start days passing BOTH phases within 60/250 trading days.", "",
         "## Top 10 overlays on the search window (2x costs, ranked by P60, then P250, then smaller L)", "",
         "| # | overlay | P60 | P250 | median days | fail daily | fail max | unfinished | P60 at 1x |", "|---|---|---|---|---|---|---|---|---|"]
    for i, r in enumerate(sorted(R["search"], key=lambda r: (-r["P60"], -r["P250"], r["L"]))[:10], 1):
        L.append(f"| {i} | {name(r)} | {pct(r['P60'])} | {pct(r['P250'])} | {days(r['median_days'])} | {pct(r['fail_daily'])} | "
                 f"{pct(r['fail_max'])} | {pct(r['unfinished'])} | {pct(r['P60_1x'])} |")
    fixed = [r for r in R["search"] if r["stop"] is None and not r["coast"] and not r["guard"] and r["p2"] == 1.0]
    L += ["", "## Fixed sizes on the search window (2x costs); baseline = best by P60", "", *HEAD]
    for r in fixed:
        L.append(table_row(f"L={r['L']}" + (" (baseline)" if r["L"] == ba["L"] else ""), r))
    L += ["", f"## Held-out: chosen vs baseline", "", f"Chosen: {name(ch)}. Baseline: {name(ba)}.", "", "### 2x costs (the test)", "", *HEAD,
          table_row("chosen", c2), table_row("baseline", b2), "", "### 1x costs", "", *HEAD, table_row("chosen", c1), table_row("baseline", b1), "",
          "### Bootstrap (2x costs)", "",
          f"P60 difference (chosen minus baseline) = {v['P60_diff'] * 100:+.2f} points; paired on start days, circular block bootstrap, "
          f"blocks of {R['bootstrap']['block']} start days, {R['bootstrap']['draws']:,} draws, recentred null: one-sided p = {v['p_value']:.4f}. "
          f"Uncentred 95% interval for the difference: {v['P60_diff_ci95'][0] * 100:+.1f} to {v['P60_diff_ci95'][1] * 100:+.1f} points.", "",
          "## 1-Step variant (descriptive only, held-out start days)", "",
          "+10% target, 3% daily loss, 10% static overall floor, same 4-trading-day minimum. FTMO's exact 1-Step drawdown mechanics are unconfirmed; "
          "the overlay is applied unchanged (so a 4% stop is looser than the 3% daily-loss rule).", ""]
    for cn in ("2x", "1x"):
        L += [f"### {cn} costs", "", *HEAD, table_row("chosen", R["one_step"]["chosen"][cn]), table_row("baseline", R["one_step"]["baseline"][cn]), ""]
    L += ["## Method notes", "",
          "- Signals: `intraday.noise_breakout(lookback 14, check 60)` on SPY and QQQ, 50/50 (hourly checks 10:00-15:00, VWAP condition, flat at the "
          "16:00 close as in studies 20-21; the live job flattens at 15:55).",
          "- Per-day minute P&L path of the combined position (bar lows included, symbols' worst points summed, never better than the true combined low); "
          "2x costs = one more round trip per trade. Size is set at the day's start from day-start equity; the only intraday action is the stop.",
          "- Daily stop: flatten at the first minute the day's P&L at size L reaches -d of initial capital (fill at that level, or at the bar's open if it "
          "opened through it), one exit cost, then flat for the day. Daily-loss and max-loss checks use the worst point including the stop fill."]
    return "\n".join(L) + "\n"
