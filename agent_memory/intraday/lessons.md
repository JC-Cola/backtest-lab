# What the intraday agent has learned so far

Updated 2026-12-07. 256861 trials in total: 253653 scored, 3208 rejected, 7 sent to the held-out test, 0 passed it.

## Most robust ideas on the search years (all 3 folds positive, median fold Sharpe, 2x costs; deflated reward is shown for information only)

- robustness 3.43 | folds [3.778, 3.547, 2.402] | 2x costs [3.666, 3.428, 2.288] | 378 trades | deflated reward now 0.004 | BE at 13:00: short when consol_30 < p80 and prev_day_ibs < p80 and range_pos < p95; hold 240 min; stop 200 bp, target 3R
- robustness 3.43 | folds [3.778, 3.547, 2.402] | 2x costs [3.666, 3.428, 2.288] | 378 trades | deflated reward now 0.004 | BE at 13:00: short when consol_30 < p80 and prev_day_ibs < p80 and range_pos < p95; hold to the close; stop 200 bp, target 3R
- robustness 3.39 | folds [4.0, 3.515, 2.417] | 2x costs [3.883, 3.392, 2.299] | 378 trades | deflated reward now 0.006 | BE at 13:00: short when consol_30 < p80 and prev_day_ibs < p80 and range_pos < p95; hold 240 min; stop 200 bp, target 2R
- robustness 3.39 | folds [4.0, 3.515, 2.417] | 2x costs [3.883, 3.392, 2.299] | 378 trades | deflated reward now 0.006 | BE at 13:00: short when consol_30 < p80 and prev_day_ibs < p80 and range_pos < p95; hold to the close; stop 200 bp, target 2R
- robustness 3.37 | folds [3.896, 3.497, 2.563] | 2x costs [3.772, 3.367, 2.441] | 378 trades | deflated reward now 0.008 | BE at 13:00: short when consol_30 < p80 and prev_day_ibs < p80 and range_pos < p95; hold 240 min; stop 200 bp, target 1.5R
- robustness 3.37 | folds [3.896, 3.497, 2.563] | 2x costs [3.772, 3.367, 2.441] | 378 trades | deflated reward now 0.008 | BE at 13:00: short when consol_30 < p80 and prev_day_ibs < p80 and range_pos < p95; hold to the close; stop 200 bp, target 1.5R
- robustness 3.33 | folds [3.776, 3.452, 2.435] | 2x costs [3.668, 3.332, 2.324] | 378 trades | deflated reward now 0.003 | BE at 13:00: short when consol_30 < p80 and prev_day_ibs < p80 and range_pos < p95; hold to the close; stop 200 bp, target 4R
- robustness 3.33 | folds [3.776, 3.452, 2.435] | 2x costs [3.668, 3.332, 2.324] | 378 trades | deflated reward now 0.003 | BE at 13:00: short when consol_30 < p80 and prev_day_ibs < p80 and range_pos < p95; hold 240 min; stop 200 bp, target 4R
- robustness 3.33 | folds [3.776, 3.452, 2.435] | 2x costs [3.666, 3.33, 2.324] | 378 trades | deflated reward now 0.003 | BE at 13:00: short when consol_30 < p80 and prev_day_ibs < p80 and range_pos < p95; hold 240 min; stop 200 bp
- robustness 3.33 | folds [3.776, 3.452, 2.435] | 2x costs [3.666, 3.33, 2.324] | 378 trades | deflated reward now 0.003 | BE at 13:00: short when consol_30 < p80 and prev_day_ibs < p80 and range_pos < p95; hold to the close; stop 200 bp

## Features that tend to help (learned weights, 1 = average)

- gap: 2.02
- range_5d: 1.40
- rvol_30: 1.36
- noise_z: 1.26
- consol_30: 1.26
- ret_30: 1.25
- prev_day_ibs: 1.24
- range_pos: 1.24

## Features that tend to hurt

- orb30: 0.92
- vwap_dist: 0.92
- z_20d: 0.84
- run_10d: 0.82
- hi20_dist: 0.80

## Why ideas were rejected

- too few trades: 2764
- risk review: 400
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

1 rounds x 10 ideas with the evolution proposer in 26s. Best deflated reward went from 0.004 to 0.004. Held-out shots this session: 0 (4 of 5 this month). Strategies passing the held-out test (BH across all 7 shots ever): 0.

## Held-out budget

4 of 5 held-out shots spent in 2026-12; 7 spent ever. Pacing: at most 1 shot per 6 days (next shot allowed: 2026-12-07 15:49 UTC). Family rule: no shot may share market + side + time + primary (first) entry feature with a failed tested shot, so swapping a second filter does not make a new idea. Each shot goes to the most robust untested, non-duplicate idea; a pass needs BH significance across all shots ever and beating the live noise band at 2x costs. The deflated Sharpe is informational (27k+ trials keep it near 0).

Blocked families:
- blocked until 2027-05-30: SPY long at minute 90, primary feature gap
- blocked until 2027-05-30: PLTR short at minute 240, primary feature consol_30
