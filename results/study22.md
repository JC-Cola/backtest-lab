# Study 22 results: the US overnight session

Generated 2026-12-14T02:13:51.510978+00:00 by `src/study22.py` (plan: `STUDY22_PLAN.md`).

- Study 22: does any rule that trades (or uses) the 21:00-04:00 ET overnight window earn a positive held-out return after overnight costs? (index CFD minute data from Dukascopy; ETF legs from the repo cache; costs max(3 bp, search-period median half-spread) per side, 1x and 2x.)
- Tests passing all three pre-registered rules (BH q < 0.05 at 1x, Sharpe > 0 at 2x, families 1-2 beat holding every night): none.
- 10 tests; search 2016-01-01..2020-12-31 (only used to pick the ovn_noise grid), held-out 2021-01-01..last complete session. The NY Fed 2026 note reporting a flat European-open effect in 2021-25 partly anticipates family 1's held-out result.
- A pass is a candidate for a shadow account (simulated, no orders); live trading needs the owner's OK. The live overnight spreads recorded from 2026-12-07 (agent_memory/overnight_spreads.csv) are compared with these costs after the fact.

| Market | Test | Search Sh 1x/2x | Held Sh 1x/2x | B&H night Sh 1x | Trades | Hit | p | BH q | Noise corr | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|
| US500 | euro_2_3 | -3.17 / -7.50 | -6.97 / -13.98 | -2.40 | 1489 | 0.26 | 1.000 | 1.000 | -0.01 | not shown |
| US500 | euro_2330_0330 | -1.46 / -3.80 | -3.70 / -7.44 | -2.40 | 1489 | 0.37 | 1.000 | 1.000 | -0.00 | not shown |
| US500 | ovn_noise | -3.08 / -4.92 | -3.24 / -6.02 | -2.40 | 961 | 0.23 | 1.000 | 1.000 | 0.00 | not shown |
| US500 | tug_day | -0.31 / -0.67 | -0.13 / -0.47 | -2.40 | 1349 | 0.49 | 0.614 | 1.000 | -0.24 | not shown |
| US500 | tug_night | -1.69 / -3.54 | -1.99 / -4.70 | -2.40 | 1385 | 0.41 | 1.000 | 1.000 | 0.01 | not shown |
| USTECH | euro_2_3 | -2.43 / -6.28 | -5.08 / -10.46 | -1.63 | 1489 | 0.33 | 1.000 | 1.000 | 0.01 | not shown |
| USTECH | euro_2330_0330 | -0.79 / -2.82 | -2.53 / -5.38 | -1.63 | 1489 | 0.43 | 1.000 | 1.000 | 0.04 | not shown |
| USTECH | ovn_noise | -2.65 / -4.34 | -2.43 / -4.82 | -1.63 | 963 | 0.26 | 1.000 | 1.000 | 0.02 | not shown |
| USTECH | tug_day | -0.64 / -0.93 | -0.35 / -0.61 | -1.63 | 1390 | 0.48 | 0.804 | 1.000 | -0.08 | not shown |
| USTECH | tug_night | -2.21 / -3.89 | -1.32 / -3.40 | -1.63 | 1421 | 0.43 | 0.999 | 1.000 | 0.07 | not shown |

## US500
Status: ok. Coverage: {"trading_days": 2749, "valid": 2749, "dropped_coverage": 0, "no_data": 0, "first": "2016-01-04", "last": "2026-12-04", "search_sessions": 1246, "held_sessions": 1489, "missing_pc": 1}
ovn_noise grid (chosen on search only): check every 60 min; search Sharpe 1x {'30': -3.955884486562193, '60': -3.0849002217617105}

Cost table (bp per side; half-spread medians; the cost used = max(3, search median)):

| Hour ET | Search | Held-out | Used |
|---|---|---|---|
| 21:00 | 1.10 | 0.53 | 3.00 |
| 22:00 | 1.10 | 0.53 | 3.00 |
| 23:00 | 1.12 | 0.53 | 3.00 |
| 00:00 | 1.13 | 0.53 | 3.00 |
| 01:00 | 1.12 | 0.53 | 3.00 |
| 02:00 | 1.10 | 0.53 | 3.00 |
| 03:00 | 1.08 | 0.53 | 3.00 |

Hour-of-night gross mean return, bp (t-stat), by year:

| Year | 21 | 22 | 23 | 00 | 01 | 02 | 03 |
|---|---|---|---|---|---|---|---|
| 2016 | -0.0 (-0.4) | 0.0 (1.2) | 0.1 (1.6) | 0.0 (1.2) | -4.2 (-1.3) | 2.1 (2.1) | -0.2 (-0.2) |
| 2017 | 0.0 (1.1) | 0.0 (1.0) | -0.0 (-0.6) | 0.0 (1.4) | -0.2 (-0.2) | 1.3 (1.6) | -0.1 (-0.2) |
| 2018 | -0.2 (-0.3) | 0.7 (1.2) | 0.3 (0.6) | 0.4 (0.9) | -0.4 (-0.8) | 1.4 (0.8) | -0.6 (-0.5) |
| 2019 | 2.1 (2.3) | 1.2 (2.0) | -0.4 (-0.7) | -0.4 (-0.8) | 0.8 (1.7) | -0.6 (-0.9) | 1.0 (1.0) |
| 2020 | -0.5 (-0.2) | -0.3 (-0.2) | -1.1 (-0.8) | 4.4 (2.0) | 0.5 (0.3) | 4.2 (2.1) | 0.8 (0.4) |
| 2021 | -1.1 (-1.4) | -0.8 (-1.2) | 0.0 (0.1) | 0.3 (0.4) | 0.8 (1.5) | 0.1 (0.1) | -0.5 (-0.5) |
| 2022 | 0.1 (0.0) | -0.1 (-0.1) | 1.4 (1.7) | 1.4 (1.7) | -0.4 (-0.5) | -0.1 (-0.1) | -0.1 (-0.0) |
| 2023 | -0.2 (-0.4) | 0.8 (1.8) | 0.1 (0.4) | -0.0 (-0.1) | 0.3 (0.6) | -1.0 (-1.5) | 0.4 (0.4) |
| 2024 | 1.0 (1.8) | 0.1 (0.2) | 0.9 (2.3) | -0.3 (-0.8) | 0.2 (0.3) | -0.0 (-0.0) | 0.7 (0.9) |
| 2025 | 2.1 (2.1) | -0.4 (-0.7) | -0.4 (-0.6) | -0.7 (-1.2) | 0.4 (0.5) | 0.2 (0.2) | 1.3 (1.0) |
| 2026 | -0.8 (-0.8) | -1.2 (-1.9) | 0.8 (1.4) | -0.8 (-1.3) | 0.2 (0.3) | 1.2 (1.5) | 0.3 (0.4) |

## USTECH
Status: ok. Coverage: {"trading_days": 2749, "valid": 2749, "dropped_coverage": 0, "no_data": 0, "first": "2016-01-04", "last": "2026-12-04", "search_sessions": 1246, "held_sessions": 1489, "missing_pc": 1}
ovn_noise grid (chosen on search only): check every 60 min; search Sharpe 1x {'30': -2.958633460511554, '60': -2.646035240628706}

Cost table (bp per side; half-spread medians; the cost used = max(3, search median)):

| Hour ET | Search | Held-out | Used |
|---|---|---|---|
| 21:00 | 1.53 | 0.99 | 3.00 |
| 22:00 | 1.52 | 0.99 | 3.00 |
| 23:00 | 1.53 | 1.00 | 3.00 |
| 00:00 | 1.52 | 0.99 | 3.00 |
| 01:00 | 1.52 | 0.99 | 3.00 |
| 02:00 | 1.67 | 0.99 | 3.00 |
| 03:00 | 1.67 | 0.98 | 3.00 |

Hour-of-night gross mean return, bp (t-stat), by year:

| Year | 21 | 22 | 23 | 00 | 01 | 02 | 03 |
|---|---|---|---|---|---|---|---|
| 2016 | 0.0 (-) | 0.0 (-) | 0.0 (-) | 0.0 (-) | -2.7 (-0.8) | 2.1 (1.9) | -0.7 (-0.4) |
| 2017 | 0.0 (-) | 0.0 (-) | 0.0 (-) | 0.0 (-) | 2.3 (2.0) | 2.8 (2.7) | -1.3 (-2.0) |
| 2018 | -0.6 (-0.6) | 0.9 (1.3) | 0.5 (0.8) | 0.5 (0.8) | -0.5 (-0.7) | 2.9 (1.4) | -1.1 (-0.8) |
| 2019 | 2.8 (2.5) | 1.3 (1.6) | -0.5 (-0.7) | -0.4 (-0.8) | 0.8 (1.2) | -0.8 (-0.9) | 1.0 (0.8) |
| 2020 | -0.3 (-0.1) | -0.4 (-0.2) | -1.6 (-1.1) | 4.2 (1.8) | 1.0 (0.5) | 4.5 (2.2) | 1.7 (0.7) |
| 2021 | -1.1 (-1.1) | -1.2 (-1.5) | 0.3 (0.4) | 0.9 (1.3) | 0.9 (1.2) | 0.6 (0.5) | -1.0 (-0.7) |
| 2022 | -0.6 (-0.4) | -0.4 (-0.3) | 1.6 (1.6) | 1.6 (1.6) | -0.1 (-0.1) | 0.1 (0.1) | 0.2 (0.1) |
| 2023 | -0.5 (-0.8) | 0.9 (1.6) | 0.2 (0.4) | -0.5 (-1.2) | 0.3 (0.5) | -1.3 (-1.5) | 1.3 (1.1) |
| 2024 | 1.5 (1.8) | 0.1 (0.2) | 0.9 (1.7) | -0.8 (-1.3) | 0.2 (0.2) | 0.4 (0.5) | 1.2 (1.1) |
| 2025 | 2.8 (2.3) | -0.5 (-0.6) | -0.8 (-1.0) | -0.6 (-0.8) | 0.7 (0.7) | 0.5 (0.4) | 2.4 (1.5) |
| 2026 | -1.9 (-1.1) | -2.5 (-2.2) | 1.3 (1.3) | -0.7 (-0.6) | 0.0 (0.0) | 1.6 (1.4) | 0.3 (0.3) |
