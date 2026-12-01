# What the intraday agent has learned so far

Updated 2026-12-01. 163013 trials in total: 160234 scored, 2779 rejected, 6 sent to the held-out test, 0 passed it.

## Most robust ideas on the search years (all 3 folds positive, median fold Sharpe, 2x costs; deflated reward is shown for information only)

- robustness 2.27 | folds [2.353, 0.654, 2.537] | 2x costs [2.275, 0.495, 2.307] | 153 trades | deflated reward now 0.000 | SPY at 11:00: long when gap > p80 and noise_z < p94 and range_5d > p55; hold 120 min; stop 200 bp, target 3R
- robustness 2.27 | folds [2.353, 0.654, 2.5] | 2x costs [2.275, 0.495, 2.289] | 153 trades | deflated reward now 0.000 | SPY at 11:00: long when gap > p80 and noise_z < p94 and range_5d > p55; hold 120 min; stop 200 bp, target 1.5R
- robustness 2.27 | folds [2.353, 0.654, 2.537] | 2x costs [2.275, 0.495, 2.307] | 153 trades | deflated reward now 0.000 | SPY at 11:00: long when gap > p80 and noise_z < p94 and range_5d > p55; hold 120 min; stop 200 bp
- robustness 2.27 | folds [2.353, 0.654, 2.537] | 2x costs [2.275, 0.495, 2.307] | 153 trades | deflated reward now 0.000 | SPY at 11:00: long when gap > p80 and noise_z < p94 and range_5d > p55; hold 120 min; stop 200 bp, target 4R
- robustness 2.23 | folds [2.353, 0.654, 2.421] | 2x costs [2.275, 0.495, 2.225] | 153 trades | deflated reward now 0.000 | SPY at 11:00: long when gap > p80 and noise_z < p94 and range_5d > p55; hold 120 min; stop 200 bp, target 2R
- robustness 2.21 | folds [2.317, 0.738, 2.456] | 2x costs [2.227, 0.566, 2.212] | 163 trades | deflated reward now 0.000 | SPY at 11:00: long when gap > p80 and range_5d > p55 and rvol_30 < p99; hold 120 min; stop 200 bp
- robustness 2.21 | folds [2.317, 0.738, 2.456] | 2x costs [2.227, 0.566, 2.212] | 163 trades | deflated reward now 0.000 | SPY at 11:00: long when gap > p80 and range_5d > p55 and rvol_30 < p99; hold 120 min; stop 200 bp, target 4R
- robustness 2.21 | folds [2.317, 0.738, 2.456] | 2x costs [2.227, 0.566, 2.212] | 163 trades | deflated reward now 0.000 | SPY at 11:00: long when gap > p80 and range_5d > p55 and rvol_30 < p99; hold 120 min; stop 200 bp, target 3R
- robustness 2.20 | folds [2.317, 0.738, 2.427] | 2x costs [2.227, 0.566, 2.203] | 163 trades | deflated reward now 0.000 | SPY at 11:00: long when gap > p80 and range_5d > p55 and rvol_30 < p99; hold 120 min; stop 200 bp, target 1.5R
- robustness 2.15 | folds [2.317, 0.738, 2.355] | 2x costs [2.227, 0.566, 2.148] | 163 trades | deflated reward now 0.000 | SPY at 11:00: long when gap > p80 and range_5d > p55 and rvol_30 < p99; hold 120 min; stop 200 bp, target 2R

## Features that tend to help (learned weights, 1 = average)

- gap: 2.26
- rvol_30: 1.48
- range_5d: 1.47
- ret_30: 1.36
- consol_30: 1.27
- prev_day_ibs: 1.26
- range_pos: 1.20
- vol_ratio: 1.19

## Features that tend to hurt

- vwap_dist: 0.89
- orb5: 0.87
- z_20d: 0.80
- run_10d: 0.78
- hi20_dist: 0.74

## Why ideas were rejected

- too few trades: 2507
- risk review: 252
- invalid spec: 20

## Held-out tests (one shot each; BH-corrected together with the 40 earlier hunt tests on the same years)

- fail (q=1.00) SPY at 11:00: long when gap > p85 and rv_5d > p25 and vol_ratio < p95; hold 240 min
- fail (q=1.00) SPY at 11:00: long when gap > p85 and prev_day_ibs < p99 and range_pos > p20; hold 240 min
- fail (q=1.00) SPY at 11:00: long when gap > p85 and prev_day_ibs < p99 and vol_ratio < p95; hold 240 min
- fail (q=1.00) SPY at 11:00: long when gap > p80 and range_5d > p55 and rvol_30 < p99; hold 120 min; stop 200 bp
- fail (q=1.00) SPY at 11:00: long when gap > p80 and noise_z < p94 and range_5d > p55; hold 120 min; stop 200 bp, target 3R
- fail (q=1.00) SPY at 11:00: long when gap > p80 and range_5d > p55 and vol_ratio < p94; hold 120 min; stop 200 bp, target 4R

## Last session

1 rounds x 10 ideas with the evolution proposer in 12s. Best deflated reward went from 0.000 to 0.000. Held-out shots this session: 0 (3 of 3 this month). Strategies passing the held-out test (BH across all 6 shots ever): 0.

## Held-out budget

3 of 3 held-out shots spent in 2026-12; 6 spent ever. Each shot goes to the most robust untested, non-duplicate idea; a pass needs BH significance across all shots ever and beating the live noise band at 2x costs. The deflated Sharpe is informational (27k+ trials keep it near 0).
