# Study 23: FTMO challenge mode for the noise band (pre-registered 2026-12-10)

## Question
The live noise band (SPY + QQQ, hourly checks, flat at the close) passes FTMO's 2-Step challenge too slowly: its best fixed sizes in
`src/ftmo.py` need a median of ~130-240 trading days, and bigger sizes fail mostly on the 5% daily-loss rule. Can a sizing overlay
built for the challenge rules raise the chance of passing BOTH phases quickly, without changing the entry/exit signals?

## Rules simulated (from `src/ftmo.py`, unchanged)
2-Step: Phase 1 +10%, Phase 2 +5%; daily loss floor = day-start equity - 5% of initial (intraday lows count); overall floor 90% of
initial (static); >= 4 trading days per phase; challenge replayed from every start day. Secondary (descriptive only): 1-Step,
+10% target, 3% daily loss, 10% overall floor (static; FTMO's exact 1-Step drawdown mechanics are unconfirmed).

## Signals
The live noise band rule (`intraday.noise_decisions`, current live parameters) on SPY and QQQ, 50/50, at the lab's cost (1x) and 2x.
No signal changes. A CFD position of L x equity; a 1% index move is L%.

## Overlays (the search grid; every combination)
- L (base size): 2, 3, 4, 5, 6, 8
- Daily equity stop d: none, 2%, 3%, 4% of initial capital - when the day's equity (minute path) falls d below the day's start,
  flatten and stand aside until the next day (filled at that minute's price + one cost).
- Coast near target c: off / on - when equity is within 2% of the phase target, size = L/2.
- Floor guard g: off / on - when equity is below 95% of initial, size = L/2.
- Phase-2 size p2: same as phase 1 / x0.75 (phase 2 needs only +5%).

## Windows
Search: start days 2018-01-02 .. 2023-07-27 (challenges may run past the end of the window on the same data).
Held-out: start days 2023-07-28 .. 2026-11-30, touched once, for the single chosen overlay and the baseline.

## Metric and choice
Primary: P60 = share of start days that pass both phases within 60 trading days in total, at 2x costs.
Secondary: P250 (within 250 days), median days to pass, fail split (daily / max / unfinished).
Baseline: the best FIXED size (no d/c/g/p2) chosen on the search window by the same P60 rule.
Chosen overlay = highest search-window P60 at 2x costs; ties -> higher P250, then smaller L.

## Pass rule (held-out)
The overlay is a candidate if on the held-out start days at 2x costs: P60(overlay) - P60(baseline) > 0 with a one-sided
block-bootstrap p < 0.05 (blocks of 21 start days, 10,000 draws; starts overlap so blocks are required), AND P250(overlay) >=
P250(baseline) - 0.05. Otherwise: no candidate; report the table only.

## Not in scope / cautions
- Starts overlap heavily, so these are not independent attempts; the bootstrap blocks account for part of that.
- Results describe the strategy's past, not the odds of a paid attempt. Nothing changes in live sizing without Josh's OK.
- FTMO trades CFDs (US500/US100) with its own spreads, swaps and hours; the lab's ETF cost model is an approximation.
