# Study 21: faster-adapting noise bands

## Summary

**Verdict: FAIL (null not rejected).** Variant chosen on the search period (2016 to 2020): `ewm_h10` (search Sharpe 0.94 vs live 0.79).
Held-out 2021-01-04 to 2026-11-03: book Sharpe 1.14 for `ewm_h10` vs 1.11 for live (SPY 0.60 vs 0.42; QQQ 1.32 vs 1.41). Mean daily difference 0.13 bp, one-sided bootstrap p = 0.306.
Pass rule: (1) Sharpe higher: True; (2) p < 0.05: False; (3) both symbols within 0.10 of live: True.
Research only: no live code was changed. Caveat from the plan: 2021+ was seen before for the live rule, not for choosing a sigma estimator.

## Search period (book = 50% SPY + 50% QQQ, 1 bp per side)

2016-04-01 to 2020-12-31 (first 61 sessions are warm-up for every variant, so `live` differs slightly from results/vbt_noise_robustness.md, which starts at its 15th session: 0.74 there).

| variant | Sharpe | SPY | QQQ | CAGR | max DD | trades/yr | mean sigma 13:00 (bp) |
|---|---|---|---|---|---|---|---|
| live | 0.79 | 0.37 | 1.02 | 4.9% | -6.5% | 325 | 46.2 |
| ewm_h2 | 0.84 | 0.40 | 1.08 | 5.3% | -10.5% | 331 | 46.2 |
| ewm_h3 | 0.76 | 0.41 | 0.92 | 4.7% | -9.8% | 328 | 46.2 |
| ewm_h5 | 0.83 | 0.46 | 1.00 | 5.1% | -7.5% | 325 | 46.2 |
| ewm_h7 | 0.73 | 0.51 | 0.81 | 4.6% | -8.5% | 319 | 46.2 |
| **ewm_h10** | 0.94 | 0.64 | 1.05 | 6.1% | -7.0% | 311 | 46.2 |
| mean5 | 0.76 | 0.31 | 1.00 | 4.7% | -10.4% | 342 | 46.2 |
| mean7 | 0.72 | 0.38 | 0.89 | 4.6% | -8.8% | 331 | 46.2 |
| mean10 | 0.57 | 0.16 | 0.82 | 3.4% | -8.1% | 334 | 46.2 |
| median14 | 0.67 | 0.15 | 1.00 | 4.6% | -8.4% | 404 | 37.1 |
| trim14 | 0.71 | 0.26 | 1.00 | 4.8% | -7.4% | 364 | 40.3 |

## Held-out (2021-01-04 to 2026-11-03), all variants (descriptive; only `ewm_h10` vs live is tested)

| variant | Sharpe | SPY | QQQ | CAGR | max DD | trades/yr | mean sigma 13:00 (bp) |
|---|---|---|---|---|---|---|---|
| live | 1.11 | 0.42 | 1.41 | 7.1% | -7.7% | 330 | 55.3 |
| ewm_h2 | 1.02 | 0.58 | 1.22 | 6.4% | -8.5% | 343 | 55.4 |
| ewm_h3 | 1.14 | 0.56 | 1.35 | 7.4% | -8.2% | 335 | 55.4 |
| ewm_h5 | 1.05 | 0.54 | 1.24 | 6.9% | -6.7% | 326 | 55.3 |
| ewm_h7 | 1.10 | 0.60 | 1.25 | 7.1% | -6.9% | 322 | 55.3 |
| ewm_h10 | 1.14 | 0.60 | 1.32 | 7.5% | -7.1% | 319 | 55.3 |
| mean5 | 0.84 | 0.44 | 1.02 | 5.2% | -10.9% | 351 | 55.4 |
| mean7 | 1.02 | 0.45 | 1.24 | 6.5% | -10.2% | 343 | 55.4 |
| mean10 | 0.79 | 0.04 | 1.18 | 5.1% | -9.9% | 335 | 55.4 |
| median14 | 1.01 | 0.69 | 1.13 | 7.5% | -8.9% | 384 | 47.1 |
| trim14 | 0.93 | 0.45 | 1.12 | 6.4% | -8.0% | 359 | 48.8 |

## Post-shock windows (descriptive)

Shock session: |close/open - 1| in the top 5% of the previous 252 sessions, per symbol (needs 252 sessions of history). Post-shock = the 14 sessions after a shock in SPY or QQQ. Cells: mean book return per day in bp (post-shock / all other sessions).

| variant | search post | search other | held-out post | held-out other |
|---|---|---|---|---|
| live | 5.16 | 0.21 | 2.35 | 3.16 |
| ewm_h2 | 6.24 | -0.14 | 1.93 | 3.00 |
| ewm_h3 | 5.56 | -0.11 | 2.59 | 3.16 |
| ewm_h5 | 5.35 | 0.22 | 2.63 | 2.79 |
| ewm_h7 | 4.67 | 0.31 | 2.78 | 2.83 |
| ewm_h10 | 6.01 | 0.43 | 3.03 | 2.88 |
| mean5 | 5.63 | -0.14 | 1.38 | 2.65 |
| mean7 | 5.27 | -0.02 | 2.14 | 2.92 |
| mean10 | 4.32 | -0.18 | 1.49 | 2.48 |
| median14 | 6.00 | -0.41 | 2.45 | 3.35 |
| trim14 | 5.19 | 0.16 | 1.81 | 3.10 |

Sessions: search 427 post-shock / 771 other (84 shock sessions); held-out 629 / 837 (103).

## Other notes

- IWM and DIA: not cached (data/intraday has SPY, QQQ, XLI, XLP, XLV, XLY only), so not run.
- Bootstrap: circular stationary block bootstrap (Politis-Romano), geometric block lengths with mean 10, 5000 draws, seed 20261204. The daily difference (chosen minus live) is recentred by its observed mean to impose the null; p = share of bootstrap means >= the observed mean.
- Book daily return = 0.5 x SPY day return + 0.5 x QQQ day return (sum of trade returns per day, net of 1 bp per side).
- QQQ upper band at the 2026-12-03 13:00 check: not computed. 2026-12-03 is not in the cache (last cached session 2026-11-03).
