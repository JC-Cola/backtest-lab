# What the intraday agent has learned so far

Updated 2026-11-28. 129568 trials in total: 126881 scored, 2687 rejected, 3 sent to the held-out test, 0 passed it.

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

- gap: 2.31
- rvol_30: 1.54
- consol_30: 1.44
- ret_30: 1.43
- prev_day_ibs: 1.33
- range_5d: 1.29
- range_pos: 1.26
- vol_ratio: 1.10

## Features that tend to hurt

- orb5: 0.86
- rsi_14d: 0.85
- z_20d: 0.78
- run_10d: 0.77
- hi20_dist: 0.72

## Why ideas were rejected

- too few trades: 2435
- risk review: 233
- invalid spec: 19

## Held-out tests (one shot each; BH-corrected together with the 40 earlier hunt tests on the same years)

- fail (q=0.94) SPY at 11:00: long when gap > p85 and rv_5d > p25 and vol_ratio < p95; hold 240 min
- fail (q=1.00) SPY at 11:00: long when gap > p85 and prev_day_ibs < p99 and range_pos > p20; hold 240 min
- fail (q=0.94) SPY at 11:00: long when gap > p85 and prev_day_ibs < p99 and vol_ratio < p95; hold 240 min

## Last session

1 rounds x 8 ideas with the web proposer in 464s. Best deflated reward went from 0.000 to 0.000. Held-out shots this session: 0 (3 of 3 this month). Strategies passing the held-out test (BH across all 3 shots ever): 0. Claude CLI cost this session: $1.71.

## Held-out budget

3 of 3 held-out shots spent in 2026-11; 3 spent ever. Each shot goes to the most robust untested, non-duplicate idea; a pass needs BH significance across all shots ever and beating the live noise band at 2x costs. The deflated Sharpe is informational (27k+ trials keep it near 0).
