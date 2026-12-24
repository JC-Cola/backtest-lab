# Study 38: FTMO 2-Step sizing with no deadline

Generated 2026-12-24 03:30 UTC by `src/study38_ftmo_size.py`. Research only.

## Decision (noise band + BTC only)

**Size L = 1.5** (highest pass rate on the last 24 months; ties within 1 point go to the smaller size).
**Pay gate NOT met:** pass 28.1% (>= 50%: False), no-edge 25.8%, difference 2.3 points (>= 15: False).

## noise band + BTC only: 2021 on (2021-01-04 to 2026-11-03, 2130 days, mean 1.51 bp/day at L=1)

| size L | pass | fail daily | fail max | unfinished | median days | 80th pct days | no-edge pass | difference (points) |
|---|---|---|---|---|---|---|---|---|
| 1 | 85.6% | 0.0% | 7.7% | 6.7% | 778 | 1200 | 21.2% | 64.4 |
| 1.5 | 76.5% | 0.1% | 22.7% | 0.7% | 457 | 740 | 26.7% | 49.8 |
| 2 | 56.0% | 16.5% | 27.5% | 0.0% | 273 | 462 | 22.2% | 33.8 |
| 2.5 | 35.4% | 36.3% | 28.2% | 0.0% | 186 | 311 | 13.2% | 22.2 |
| 3 | 25.4% | 51.6% | 22.9% | 0.0% | 127 | 207 | 10.0% | 15.4 |

## noise band + BTC only: last 24 months (2024-11-04 to 2026-11-03, 730 days, mean 0.07 bp/day at L=1)

| size L | pass | fail daily | fail max | unfinished | median days | 80th pct days | no-edge pass | difference (points) |
|---|---|---|---|---|---|---|---|---|
| 1 | 24.9% | 0.0% | 55.0% | 20.1% | 930 | 1359 | 22.7% | 2.3 |
| 1.5 | 28.1% | 0.0% | 70.5% | 1.4% | 529 | 892 | 25.8% | 2.3 |
| 2 | 25.2% | 0.0% | 74.8% | 0.0% | 291 | 525 | 24.1% | 1.1 |
| 2.5 | 9.1% | 24.5% | 66.4% | 0.0% | 253 | 403 | 8.2% | 0.8 |
| 3 | 7.5% | 26.9% | 65.5% | 0.0% | 166 | 270 | 6.8% | 0.7 |

## noise band + BTC/ETH/SOL (comparison only): 2021 on (2021-01-04 to 2026-11-03, 2130 days, mean 2.88 bp/day at L=1)

| size L | pass | fail daily | fail max | unfinished | median days | 80th pct days | no-edge pass | difference (points) |
|---|---|---|---|---|---|---|---|---|
| 1 | 90.1% | 0.0% | 9.8% | 0.1% | 428 | 688 | 28.5% | 61.6 |
| 1.5 | 69.4% | 9.9% | 20.7% | 0.0% | 231 | 383 | 25.7% | 43.7 |
| 2 | 44.0% | 34.9% | 21.0% | 0.0% | 138 | 218 | 16.7% | 27.3 |
| 2.5 | 32.3% | 47.3% | 20.3% | 0.0% | 89 | 149 | 12.4% | 19.9 |
| 3 | 24.9% | 61.9% | 13.2% | 0.0% | 61 | 102 | 11.3% | 13.6 |

## noise band + BTC/ETH/SOL (comparison only): last 24 months (2024-11-04 to 2026-11-03, 730 days, mean 0.52 bp/day at L=1)

| size L | pass | fail daily | fail max | unfinished | median days | 80th pct days | no-edge pass | difference (points) |
|---|---|---|---|---|---|---|---|---|
| 1 | 42.7% | 0.0% | 53.6% | 3.7% | 634 | 1043 | 28.6% | 14.1 |
| 1.5 | 37.2% | 0.0% | 62.7% | 0.1% | 306 | 508 | 28.3% | 8.8 |
| 2 | 34.1% | 0.0% | 65.9% | 0.0% | 175 | 308 | 26.4% | 7.7 |
| 2.5 | 15.7% | 31.4% | 52.9% | 0.0% | 105 | 177 | 12.6% | 3.1 |
| 3 | 12.2% | 58.3% | 29.5% | 0.0% | 61 | 106 | 10.3% | 1.9 |

## Actual replay at L = 1.5, noise band + BTC only (descriptive)

Real day order, every start day in the period, no time limit. Unfinished = the data ran out. Start days overlap, so these are not independent attempts.

| start days in | starts | pass | fail daily | fail max | unfinished | median days | 80th pct days |
|---|---|---|---|---|---|---|---|
| 2021 on | 2130 | 61.8% | 0.0% | 20.4% | 17.8% | 372 | 551 |
| last 24 months | 730 | 0.4% | 0.0% | 47.5% | 52.1% | 157 | 158 |

## Method and limits

- **Not a clean held-out test:** the data was already used by Studies 24, 35 and 36, and sizes 1, 1.5, 2 and 3 were glanced at before the plan was written. Treat this as a sizing estimate.
- 4,000 attempts, circular 20-day block bootstrap, seed 20261223, up to 1,825 calendar days for both phases together; unfinished counts as not passed. Days to pass are calendar days, among passes only.
- No-edge: the period's mean daily profit subtracted from each day's close and low; trading days still counted from the original P&L.
- The noise band's live 3% daily and 12% kill stops and the EA's guards are not modelled.
- The best-day rule does not apply to the 2-Step.
- Crypto uses the UTC day (FTMO's day is CE(S)T); costs and financing are the lab's model, not FTMO's spreads and swaps.
