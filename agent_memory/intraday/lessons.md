# What the intraday agent has learned so far

Updated 2027-01-01. 331128 trials in total: 325534 scored, 5594 rejected, 9 sent to the held-out test, 0 passed it.

## Most robust ideas on the search years (all 3 folds positive, median fold Sharpe, 2x costs; deflated reward is shown for information only)

- robustness 3.81 | folds [3.927, 3.935, 2.476] | 2x costs [3.817, 3.814, 2.368] | 318 trades | deflated reward now 0.001 | BE at 13:00: short when consol_30 < p80 and gap > p20 and prev_day_ibs < p80; hold 240 min; stop 200 bp, target 1.5R
- robustness 3.59 | folds [4.051, 3.71, 2.581] | 2x costs [3.947, 3.594, 2.48] | 318 trades | deflated reward now 0.001 | BE at 13:00: short when consol_30 < p80 and gap > p20 and prev_day_ibs < p80; hold 240 min; stop 200 bp, target 2R
- robustness 3.55 | folds [3.734, 3.662, 2.444] | 2x costs [3.631, 3.547, 2.344] | 318 trades | deflated reward now 0.000 | BE at 13:00: short when consol_30 < p80 and gap > p20 and prev_day_ibs < p80; hold 240 min; stop 200 bp, target 3R
- robustness 3.55 | folds [3.734, 3.662, 2.444] | 2x costs [3.631, 3.547, 2.344] | 318 trades | deflated reward now 0.000 | BE at 13:00: short when consol_30 < p80 and gap > p20 and prev_day_ibs < p80; hold to the close; stop 200 bp, target 3R
- robustness 3.43 | folds [3.549, 3.553, 2.376] | 2x costs [3.437, 3.428, 2.254] | 335 trades | deflated reward now 0.000 | BE at 13:00: short when consol_30 < p80 and prev_day_ibs < p80 and rvol_30 < p80; hold to the close; stop 200 bp, target 1.5R
- robustness 3.43 | folds [3.549, 3.553, 2.376] | 2x costs [3.437, 3.428, 2.254] | 335 trades | deflated reward now 0.000 | BE at 13:00: short when consol_30 < p80 and prev_day_ibs < p80 and rvol_30 < p80; hold 240 min; stop 200 bp, target 1.5R
- robustness 3.43 | folds [3.778, 3.547, 2.402] | 2x costs [3.666, 3.428, 2.288] | 378 trades | deflated reward now 0.000 | BE at 13:00: short when consol_30 < p80 and prev_day_ibs < p80 and range_pos < p95; hold 240 min; stop 200 bp, target 3R
- robustness 3.43 | folds [3.778, 3.547, 2.402] | 2x costs [3.666, 3.428, 2.288] | 378 trades | deflated reward now 0.000 | BE at 13:00: short when consol_30 < p80 and prev_day_ibs < p80 and range_pos < p95; hold to the close; stop 200 bp, target 3R
- robustness 3.41 | folds [3.873, 3.537, 1.398] | 2x costs [3.753, 3.412, 1.293] | 327 trades | deflated reward now 0.000 | BE at 13:00: short when consol_30 < p80 and prev_day_ibs < p80 and rv_5d < p80; hold to the close; stop 200 bp, target 1.5R
- robustness 3.41 | folds [3.873, 3.537, 1.398] | 2x costs [3.753, 3.412, 1.293] | 327 trades | deflated reward now 0.000 | BE at 13:00: short when consol_30 < p80 and prev_day_ibs < p80 and rv_5d < p80; hold 240 min; stop 200 bp, target 1.5R

## Features that tend to help (learned weights, 1 = average)

- gap: 1.81
- prev_day_ibs: 1.48
- consol_30: 1.46
- rvol_30: 1.35
- range_pos: 1.34
- range_5d: 1.26
- ret_30: 1.21
- noise_z: 1.17

## Features that tend to hurt

- orb5: 0.93
- rsi_14d: 0.92
- z_20d: 0.86
- run_10d: 0.83
- hi20_dist: 0.81

## Why ideas were rejected

- too few trades: 5029
- risk review: 489
- invalid spec: 40
- coverage 0% < 70%; pre-check, not evaluated: 22
- coverage 50% < 70%; pre-check, not evaluated: 7
- coverage 69% < 70%; pre-check, not evaluated: 7

## Held-out tests (one shot each; BH-corrected together with the 40 earlier hunt tests on the same years)

- fail (q=1.00) SPY at 11:00: long when gap > p85 and rv_5d > p25 and vol_ratio < p95; hold 240 min
- fail (q=1.00) SPY at 11:00: long when gap > p85 and prev_day_ibs < p99 and range_pos > p20; hold 240 min
- fail (q=1.00) SPY at 11:00: long when gap > p85 and prev_day_ibs < p99 and vol_ratio < p95; hold 240 min
- fail (q=0.61) QQQ at 10:00: long when prev_day_ibs < p20; hold to the close; stop 100 bp
- fail (q=1.00) SPY at 11:00: long when gap > p80 and range_5d > p55 and rvol_30 < p99; hold 120 min; stop 200 bp
- fail (q=1.00) SPY at 11:00: long when gap > p80 and noise_z < p94 and range_5d > p55; hold 120 min; stop 200 bp, target 3R
- fail (q=1.00) SPY at 11:00: long when gap > p80 and range_5d > p55 and vol_ratio < p94; hold 120 min; stop 200 bp, target 4R
- fail (q=1.00) PLTR at 13:30: short when consol_30 > p5; hold to the close; stop 100 bp
- fail (q=0.51) BE at 13:00: short when consol_30 < p80 and gap > p60 and rvol_30 < p80; hold to the close; stop 200 bp, target 2R

## Last session

1 rounds x 8 ideas with the claude proposer in 21s. Best deflated reward went from 0.001 to 0.001. Held-out shots this session: 0 (1 of 5 this month). Strategies passing the held-out test (BH across all 9 shots ever): 0. Claude CLI cost this session: $0.11.

## Held-out budget

1 of 5 held-out shots spent in 2027-01; 9 spent ever. Pacing: at most 1 shot per 6 days (next shot allowed: 2027-01-07 00:05 UTC). Family rule: no shot may share market + side + time + primary (first) entry feature with a failed tested shot, so swapping a second filter does not make a new idea. Each shot goes to the most robust untested, non-duplicate idea; a pass needs BH significance across all shots ever and beating the live noise band at 2x costs. The deflated Sharpe is informational (27k+ trials keep it near 0).

Blocked families:
- blocked until 2027-05-30: SPY long at minute 90, primary feature gap
- blocked until 2027-05-30: PLTR short at minute 240, primary feature consol_30
- blocked until 2027-06-05: QQQ long at minute 30, primary feature prev_day_ibs
- blocked until 2027-06-30: BE short at minute 210, primary feature consol_30
