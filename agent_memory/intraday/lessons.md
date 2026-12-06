# What the intraday agent has learned so far

Updated 2026-12-06. 245654 trials in total: 242501 scored, 3153 rejected, 7 sent to the held-out test, 0 passed it.

## Most robust ideas on the search years (all 3 folds positive, median fold Sharpe, 2x costs; deflated reward is shown for information only)

- robustness 2.27 | folds [2.353, 0.654, 2.537] | 2x costs [2.275, 0.495, 2.307] | 153 trades | deflated reward now 0.000 | SPY at 11:00: long when gap > p80 and noise_z < p94 and range_5d > p55; hold 120 min; stop 200 bp, target 3R
- robustness 2.27 | folds [2.353, 0.654, 2.5] | 2x costs [2.275, 0.495, 2.289] | 153 trades | deflated reward now 0.000 | SPY at 11:00: long when gap > p80 and noise_z < p94 and range_5d > p55; hold 120 min; stop 200 bp, target 1.5R
- robustness 2.27 | folds [2.353, 0.654, 2.537] | 2x costs [2.275, 0.495, 2.307] | 153 trades | deflated reward now 0.000 | SPY at 11:00: long when gap > p80 and noise_z < p94 and range_5d > p55; hold 120 min; stop 200 bp
- robustness 2.27 | folds [2.353, 0.654, 2.537] | 2x costs [2.275, 0.495, 2.307] | 153 trades | deflated reward now 0.000 | SPY at 11:00: long when gap > p80 and noise_z < p94 and range_5d > p55; hold 120 min; stop 200 bp, target 4R
- robustness 2.27 | folds [2.353, 0.645, 2.537] | 2x costs [2.275, 0.475, 2.307] | 156 trades | deflated reward now 0.000 | SPY at 11:00: long when gap > p80 and noise_z < p95 and range_5d > p55; hold 120 min; stop 200 bp, target 4R
- robustness 2.27 | folds [2.353, 0.645, 2.537] | 2x costs [2.275, 0.475, 2.307] | 156 trades | deflated reward now 0.000 | SPY at 11:00: long when gap > p80 and noise_z < p95 and range_5d > p55; hold 120 min; stop 200 bp
- robustness 2.27 | folds [2.353, 0.645, 2.537] | 2x costs [2.275, 0.475, 2.307] | 156 trades | deflated reward now 0.000 | SPY at 11:00: long when gap > p80 and noise_z < p95 and range_5d > p55; hold 120 min; stop 200 bp, target 3R
- robustness 2.27 | folds [2.353, 0.645, 2.5] | 2x costs [2.275, 0.475, 2.289] | 156 trades | deflated reward now 0.000 | SPY at 11:00: long when gap > p80 and noise_z < p95 and range_5d > p55; hold 120 min; stop 200 bp, target 1.5R
- robustness 2.23 | folds [2.353, 0.654, 2.421] | 2x costs [2.275, 0.495, 2.225] | 153 trades | deflated reward now 0.000 | SPY at 11:00: long when gap > p80 and noise_z < p94 and range_5d > p55; hold 120 min; stop 200 bp, target 2R
- robustness 2.23 | folds [2.353, 0.645, 2.421] | 2x costs [2.275, 0.475, 2.225] | 156 trades | deflated reward now 0.000 | SPY at 11:00: long when gap > p80 and noise_z < p95 and range_5d > p55; hold 120 min; stop 200 bp, target 2R

## Features that tend to help (learned weights, 1 = average)

- gap: 2.07
- range_5d: 1.43
- rvol_30: 1.38
- noise_z: 1.28
- ret_30: 1.26
- prev_day_ibs: 1.21
- consol_30: 1.16
- vol_ratio: 1.16

## Features that tend to hurt

- vwap_dist: 0.93
- orb5: 0.92
- z_20d: 0.85
- run_10d: 0.83
- hi20_dist: 0.80

## Why ideas were rejected

- too few trades: 2726
- risk review: 384
- invalid spec: 28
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

1 rounds x 8 ideas with the web proposer in 392s. Best deflated reward went from 0.000 to 0.000. Held-out shots this session: 0 (4 of 5 this month). Strategies passing the held-out test (BH across all 7 shots ever): 0. Claude CLI cost this session: $1.66.

## Held-out budget

4 of 5 held-out shots spent in 2026-12; 7 spent ever. Pacing: at most 1 shot per 6 days (next shot allowed: 2026-12-07 15:49 UTC). Family rule: no shot may share market + side + time + primary (first) entry feature with a failed tested shot, so swapping a second filter does not make a new idea. Each shot goes to the most robust untested, non-duplicate idea; a pass needs BH significance across all shots ever and beating the live noise band at 2x costs. The deflated Sharpe is informational (27k+ trials keep it near 0).

Blocked families:
- blocked until 2027-05-30: SPY long at minute 90, primary feature gap
- blocked until 2027-05-30: PLTR short at minute 240, primary feature consol_30
