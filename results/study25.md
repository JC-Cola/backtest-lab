# Study 25: do the day's losers and winners reverse?

Generated 2026-12-13 06:38 UTC by `src/study25.py` (plan: `STUDY25_PLAN.md`). Research only: no orders, no live code changed.

## Verdict

**No rule passes the gate on the held-out window (2021-01-04 to 2026-11-30): none of the three shows a profit after costs that can be told apart from luck.** Nothing changes in live trading.

## Data check (R1, not a test)

Gross, dollar-volume weights, 2016-02-01 to 2019-12-31: 2.78 bp/day (t 7.42); required 1.5 to 4.0: PASS. By year: 2016 2.45, 2017 2.58, 2018 2.22, 2019 3.83.

## Data notes

- Ticker periods blanked because they belonged to another company (decided before any result): META 2016-01-04..2021-12-31, WTW 2016-01-04..2021-12-31, FI 2016-01-04..2022-12-30, BNY 2016-01-04..2025-12-31, DOC 2016-01-04..2023-12-29, CTRA 2016-01-04..2020-12-31, GEN 2016-01-04..2022-11-07, IR 2020-03-02..2020-12-31, DD 2017-09-01..2018-12-31, DOW 2017-09-01..2019-03-19.
- About 3% of 2016 and 2% of 2017 member stock-days have no prices (13 and 7 renamed tickers). 2021 onward is at least 99.9% covered.
- The membership file ends 2026-08-18 and is carried forward to 2026-11-30.

## Held-out (2021-01-04 to 2026-11-30, 1484 sessions)

| rule | gross bp/day | Sharpe 1x | Sharpe 2x | Sharpe 3 bp | Sharpe 5 bp | p (2x) | q | break-even bp/side | pass | fragile |
|---|---|---|---|---|---|---|---|---|---|---|
| R2 loser decile, last half hour (long only) | -0.21 | -1.19 | -2.27 | -3.35 | -5.51 | 1.000 | 1.000 | n/a | False | False |
| R3 afternoon reversal, monthly | 0.60 | 0.05 | 0.00 | -0.00 | -0.06 | 0.490 | 0.736 | 2.89 | False | False |
| R4 morning momentum, monthly | 1.97 | 0.24 | 0.21 | 0.22 | 0.21 | 0.296 | 0.736 | 32.85 | False | False |

R2 against the equal-weighted usable universe over the same half hour: mean difference 1.42 bp/day, one-sided p = 0.001 (needs < 0.05). Traded days 1471; days skipped for coverage 4.

- R3: turnover 3.51 x NAV per rebalance (42.33 per year); legs gross long 5.48 bp/day, short -4.88 bp/day; plain full-day version gross -0.12 bp/day, net 1x Sharpe -0.05; corr with noise band -0.02.
- R4: turnover 1.18 x NAV per rebalance (14.25 per year); legs gross long 6.26 bp/day, short -4.29 bp/day; plain full-day version gross 0.60 bp/day, net 1x Sharpe 0.04; corr with noise band -0.02.

Per year, net 1x, mean bp/day (Sharpe):

- R2: 2021 -6.32 (-4.17); 2022 -2.63 (-1.03); 2023 -0.41 (-0.26); 2024 -2.91 (-1.96); 2025 -1.66 (-0.90); 2026 1.06 (0.59)
- R3: 2021 2.98 (0.55); 2022 4.82 (0.65); 2023 -0.15 (-0.04); 2024 -4.00 (-0.82); 2025 -4.40 (-0.63); 2026 2.86 (0.35)
- R4: 2021 -9.79 (-1.37); 2022 13.50 (1.55); 2023 -2.28 (-0.37); 2024 8.92 (1.55); 2025 -9.51 (-1.47); 2026 10.65 (1.05)

R1 (description only, long-short quintile, 15:30 to 16:00, 4 sides per day at 1x):

- dollar-volume weights: gross 1.30 bp/day, net 1x -2.66 bp/day.
- equal weights: gross 2.13 bp/day, net 1x -1.83 bp/day.

Held names whose prices ended before the next rebalance, over all dates computed (closed at the last price, which understates losses on failed firms): {'R3': 21, 'R4': 16}.

Moves beyond +-50% in held names (listed in the JSON, not clipped): {'R2': 0, 'R3': 3, 'R4': 5}.

## Search window (descriptive) (2016-01-04 to 2020-12-31, 1259 sessions)

| rule | gross bp/day | Sharpe 1x | Sharpe 2x | Sharpe 3 bp | Sharpe 5 bp | p (2x) | q | break-even bp/side | pass | fragile |
|---|---|---|---|---|---|---|---|---|---|---|
| R2 loser decile, last half hour (long only) | 1.37 | -0.26 | -1.11 | -1.97 | -3.67 | 0.986 | 0.986 | 0.69 | False | False |
| R3 afternoon reversal, monthly | -0.28 | -0.11 | -0.17 | -0.18 | -0.25 | 0.664 | 0.986 | n/a | False | False |
| R4 morning momentum, monthly | 0.52 | 0.04 | 0.02 | 0.03 | 0.01 | 0.488 | 0.986 | 7.36 | False | False |

R2 against the equal-weighted usable universe over the same half hour: mean difference 1.46 bp/day, one-sided p = 0.002 (needs < 0.05). Traded days 1246; days skipped for coverage 2.

- R3: turnover 3.44 x NAV per rebalance (41.21 per year); legs gross long 6.31 bp/day, short -6.59 bp/day; plain full-day version gross 2.73 bp/day, net 1x Sharpe 0.30; corr with noise band -0.03.
- R4: turnover 1.15 x NAV per rebalance (13.79 per year); legs gross long 5.22 bp/day, short -4.70 bp/day; plain full-day version gross 1.48 bp/day, net 1x Sharpe 0.10; corr with noise band -0.00.

Per year, net 1x, mean bp/day (Sharpe):

- R2: 2016 0.00 (0.00); 2017 -1.42 (-1.68); 2018 -2.42 (-1.18); 2019 -0.30 (-0.24); 2020 1.06 (0.24)
- R3: 2016 4.68 (0.88); 2017 -2.48 (-0.69); 2018 -1.48 (-0.39); 2019 3.34 (0.83); 2020 -6.46 (-0.92)
- R4: 2017 0.04 (0.01); 2018 1.14 (0.27); 2019 0.42 (0.09); 2020 -0.23 (-0.01)

R1 (description only, long-short quintile, 15:30 to 16:00, 4 sides per day at 1x):

- dollar-volume weights: gross 1.98 bp/day, net 1x -1.92 bp/day.
- equal weights: gross 1.74 bp/day, net 1x -2.17 bp/day.

Held names whose prices ended before the next rebalance, over all dates computed (closed at the last price, which understates losses on failed firms): {'R3': 12, 'R4': 8}.

Moves beyond +-50% in held names (listed in the JSON, not clipped): {'R2': 0, 'R3': 2, 'R4': 4}.

