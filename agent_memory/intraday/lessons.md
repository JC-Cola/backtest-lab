# What the intraday agent has learned so far

Updated 2026-12-07. 251918 trials in total: 248732 scored, 3186 rejected, 7 sent to the held-out test, 0 passed it.

## Most robust ideas on the search years (all 3 folds positive, median fold Sharpe, 2x costs; deflated reward is shown for information only)

- robustness 3.37 | folds [3.896, 3.497, 2.563] | 2x costs [3.772, 3.367, 2.441] | 378 trades | deflated reward now 0.009 | BE at 13:00: short when consol_30 < p80 and prev_day_ibs < p80 and range_pos < p95; hold 240 min; stop 200 bp, target 1.5R
- robustness 2.98 | folds [3.209, 3.117, 2.872] | 2x costs [3.077, 2.985, 2.744] | 467 trades | deflated reward now 0.002 | BE at 13:00: short when prev_day_ibs < p80 and range_pos < p95; hold to the close; stop 200 bp, target 2R
- robustness 2.98 | folds [3.185, 3.137, 0.903] | 2x costs [3.036, 2.98, 0.738] | 467 trades | deflated reward now 0.000 | BE at 13:00: short when consol_30 < p80 and range_pos < p95; hold 240 min; stop 100 bp, target 4R
- robustness 2.98 | folds [3.185, 3.137, 0.903] | 2x costs [3.036, 2.98, 0.738] | 467 trades | deflated reward now 0.000 | BE at 13:00: short when consol_30 < p80 and range_pos < p95; hold to the close; stop 100 bp, target 4R
- robustness 2.95 | folds [3.729, 3.082, 1.753] | 2x costs [3.604, 2.951, 1.621] | 467 trades | deflated reward now 0.001 | BE at 13:00: short when consol_30 < p80 and range_pos < p95; hold 240 min; stop 200 bp, target 3R
- robustness 2.95 | folds [3.729, 3.082, 1.753] | 2x costs [3.604, 2.951, 1.621] | 467 trades | deflated reward now 0.001 | BE at 13:00: short when consol_30 < p80 and range_pos < p95; hold to the close; stop 200 bp, target 3R
- robustness 2.94 | folds [3.538, 3.084, 2.221] | 2x costs [3.394, 2.937, 2.08] | 378 trades | deflated reward now 0.002 | BE at 13:00: short when consol_30 < p80 and prev_day_ibs < p80 and range_pos < p95; hold 120 min; stop 200 bp, target 1.5R
- robustness 2.88 | folds [3.706, 3.014, 1.8] | 2x costs [3.584, 2.884, 1.671] | 467 trades | deflated reward now 0.001 | BE at 13:00: short when consol_30 < p80 and range_pos < p95; hold 240 min; stop 200 bp, target 4R
- robustness 2.88 | folds [3.706, 3.014, 1.8] | 2x costs [3.584, 2.884, 1.671] | 467 trades | deflated reward now 0.001 | BE at 13:00: short when consol_30 < p80 and range_pos < p95; hold to the close; stop 200 bp, target 4R
- robustness 2.88 | folds [3.012, 3.071, 0.979] | 2x costs [2.882, 2.917, 0.826] | 467 trades | deflated reward now 0.000 | BE at 13:00: short when consol_30 < p80 and range_pos < p95; hold to the close; stop 100 bp

## Features that tend to help (learned weights, 1 = average)

- gap: 2.04
- range_5d: 1.41
- rvol_30: 1.37
- noise_z: 1.27
- ret_30: 1.25
- consol_30: 1.21
- prev_day_ibs: 1.20
- range_pos: 1.20

## Features that tend to hurt

- orb30: 0.93
- vwap_dist: 0.92
- z_20d: 0.84
- run_10d: 0.82
- hi20_dist: 0.80

## Why ideas were rejected

- too few trades: 2747
- risk review: 395
- invalid spec: 29
- coverage 0% < 70%; pre-check, not evaluated: 12
- coverage 50% < 70%; pre-check, not evaluated: 3

## Held-out tests (one shot each; BH-corrected together with the 40 earlier hunt tests on the same years)

- fail (q=1.00) SPY at 11:00: long when gap > p85 and rv_5d > p25 and vol_ratio < p95; hold 240 min
- fail (q=1.00) SPY at 11:00: long when gap > p85 and prev_day_ibs < p99 and range_pos > p20; hold 240 min
- fail (q=1.00) SPY at 11:00: long when gap > p85 and prev_day_ibs < p99 and vol_ratio < p95; hold 240 min
- fail (q=1.00) SPY at 11:00: long when gap > p80 and range_5d > p55 and rvol_30 < p99; hold 120 min; stop 200 bp
- fail (q=1.00) SPY at 11:00: long when gap > p80 and noise_z < p94 and range_5d > p55; hold 120 min; stop 200 bp, target 3R
- fail (q=1.00) SPY at 11:00: long when gap > p80 and range_5d > p55 and vol_ratio < p94; hold 120 min; stop 200 bp, target 4R
- fail (q=1.00) PLTR at 13:30: short when consol_30 > p5; hold to the close; stop 100 bp

## Last session

1 rounds x 10 ideas with the evolution proposer in 23s. Best deflated reward went from 0.009 to 0.009. Held-out shots this session: 0 (4 of 5 this month). Strategies passing the held-out test (BH across all 7 shots ever): 0.

## Held-out budget

4 of 5 held-out shots spent in 2026-12; 7 spent ever. Pacing: at most 1 shot per 6 days (next shot allowed: 2026-12-07 15:49 UTC). Family rule: no shot may share market + side + time + primary (first) entry feature with a failed tested shot, so swapping a second filter does not make a new idea. Each shot goes to the most robust untested, non-duplicate idea; a pass needs BH significance across all shots ever and beating the live noise band at 2x costs. The deflated Sharpe is informational (27k+ trials keep it near 0).

Blocked families:
- blocked until 2027-05-30: SPY long at minute 90, primary feature gap
- blocked until 2027-05-30: PLTR short at minute 240, primary feature consol_30
