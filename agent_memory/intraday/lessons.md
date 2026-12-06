# What the intraday agent has learned so far

Updated 2026-12-06. 249278 trials in total: 246106 scored, 3172 rejected, 7 sent to the held-out test, 0 passed it.

## Most robust ideas on the search years (all 3 folds positive, median fold Sharpe, 2x costs; deflated reward is shown for information only)

- robustness 2.52 | folds [2.667, 1.698, 2.7] | 2x costs [2.515, 1.546, 2.557] | 582 trades | deflated reward now 0.000 | BE at 13:00: short when orb5 < p95; hold 240 min; stop 200 bp, target 2R
- robustness 2.47 | folds [2.743, 2.236, 2.608] | 2x costs [2.6, 2.094, 2.47] | 606 trades | deflated reward now 0.000 | BE at 12:30: short when range_pos < p99; hold to the close; stop 200 bp, target 2R
- robustness 2.46 | folds [2.681, 1.626, 2.595] | 2x costs [2.533, 1.476, 2.464] | 519 trades | deflated reward now 0.000 | BE at 13:00: short when orb5 < p95 and rv_5d < p90; hold 240 min; stop 200 bp, target 2R
- robustness 2.45 | folds [2.761, 1.725, 2.582] | 2x costs [2.62, 1.579, 2.449] | 582 trades | deflated reward now 0.000 | BE at 13:00: short when orb5 < p95; hold 240 min; stop 200 bp, target 3R
- robustness 2.44 | folds [2.394, 2.597, 2.596] | 2x costs [2.236, 2.442, 2.442] | 582 trades | deflated reward now 0.000 | BE at 13:00: short when range_pos < p95; hold to the close; stop 200 bp, target 1.5R
- robustness 2.44 | folds [2.394, 2.597, 2.596] | 2x costs [2.236, 2.442, 2.442] | 582 trades | deflated reward now 0.000 | BE at 13:00: short when range_pos < p95; hold 240 min; stop 200 bp, target 1.5R
- robustness 2.44 | folds [2.704, 2.578, 2.327] | 2x costs [2.565, 2.441, 2.192] | 582 trades | deflated reward now 0.000 | BE at 13:00: short when range_pos < p95; hold 240 min; stop 200 bp, target 3R
- robustness 2.44 | folds [2.704, 2.578, 2.327] | 2x costs [2.565, 2.441, 2.192] | 582 trades | deflated reward now 0.000 | BE at 13:00: short when range_pos < p95; hold to the close; stop 200 bp, target 3R
- robustness 2.39 | folds [2.531, 2.57, 2.494] | 2x costs [2.391, 2.432, 2.357] | 582 trades | deflated reward now 0.000 | BE at 12:30: short when range_pos < p95; hold to the close; stop 200 bp, target 2R
- robustness 2.37 | folds [2.589, 2.086, 2.519] | 2x costs [2.437, 1.937, 2.373] | 606 trades | deflated reward now 0.000 | BE at 13:00: short when range_pos < p99; hold to the close; stop 200 bp, target 2R

## Features that tend to help (learned weights, 1 = average)

- gap: 2.06
- range_5d: 1.42
- rvol_30: 1.37
- noise_z: 1.28
- ret_30: 1.26
- prev_day_ibs: 1.20
- range_pos: 1.17
- vol_ratio: 1.16

## Features that tend to hurt

- vwap_dist: 0.93
- orb5: 0.92
- z_20d: 0.85
- run_10d: 0.83
- hi20_dist: 0.80

## Why ideas were rejected

- too few trades: 2738
- risk review: 390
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

1 rounds x 8 ideas with the web proposer in 383s. Best deflated reward went from 0.000 to 0.000. Held-out shots this session: 0 (4 of 5 this month). Strategies passing the held-out test (BH across all 7 shots ever): 0. Claude CLI cost this session: $1.66.

## Held-out budget

4 of 5 held-out shots spent in 2026-12; 7 spent ever. Pacing: at most 1 shot per 6 days (next shot allowed: 2026-12-07 15:49 UTC). Family rule: no shot may share market + side + time + primary (first) entry feature with a failed tested shot, so swapping a second filter does not make a new idea. Each shot goes to the most robust untested, non-duplicate idea; a pass needs BH significance across all shots ever and beating the live noise band at 2x costs. The deflated Sharpe is informational (27k+ trials keep it near 0).

Blocked families:
- blocked until 2027-05-30: SPY long at minute 90, primary feature gap
- blocked until 2027-05-30: PLTR short at minute 240, primary feature consol_30
