# Study 21: faster-adapting noise bands (pre-registered)

Written **before** any return, Sharpe or p-value of a variant below was computed. Research only: no orders, no change to
live code (`live_noise.py`, `system_*.py`, `ta_*.py`) or workflows.

## Question

The live Noise band sets each minute's band width to the **plain 14-session mean** of |price / open - 1| at that minute.
A shock day therefore widens the bands at full weight for 14 sessions and then drops out at once (the late-November 2026
QQQ selloff is an example). Does a band that adapts faster or ignores single shock days beat the live 14-day mean?
**Null:** no variant beats the live band on held-out data.

## Fixed setting (the live strategy)

SPY + QQQ, 50/50 book, checks every 60 min (09:59, 10:59, ... bars; `noise_checks(60)`), band multiplier 1.0, VWAP filter on,
flat at the close, 1 bp per side, decisions and fills exactly as `intraday.noise_decisions` / `noise_breakout`. Only the
per-minute sigma estimate changes. Data: the repo's regular-hours minute cache (`data/intraday/`), 2016 to its last session.

## Variants (sigma per minute, from sessions strictly before d)

| key | sigma |
|---|---|
| `live` | plain mean of the last 14 sessions (benchmark) |
| `ewm_h2`, `ewm_h3`, `ewm_h5`, `ewm_h7`, `ewm_h10` | exponentially weighted mean, half-life h sessions, over the last 60 sessions (weights normalised) |
| `mean5`, `mean7`, `mean10` | plain mean of the last 5 / 7 / 10 sessions |
| `median14` | per-minute median of the last 14 sessions (a single shock day barely counts) |
| `trim14` | mean of the last 14 after dropping the single largest session (by that session's mean move) |

Every variant needs 60 sessions of history, so all variants and `live` start on the same session (warm-up = first 61).

## Periods

- **Search: 2016 to 2020-12-31.** One variant is chosen: the highest 50/50-book Sharpe among the 10 non-live variants.
- **Held-out: 2021-01-01 to the last cached session**, used once for the chosen variant vs `live`. No re-tuning.
  Caveat stated up front: 2021+ has been seen before for the *live* rule (studies 1-11); it has not been used to choose a
  sigma estimator.

## Pass rule (all three)

1. Chosen variant's held-out book Sharpe > `live`'s held-out book Sharpe.
2. Paired test on held-out daily returns (variant minus live): stationary block bootstrap, mean block 10 days, 5,000 draws,
   seed 20261204; one-sided p < 0.05 that the mean difference is > 0.
3. Both SPY and QQQ alone have held-out Sharpe >= their `live` held-out Sharpe minus 0.10 (not a one-symbol fluke).

## Reported descriptively (not part of the pass rule)

- All 11 variants in both periods: book Sharpe, CAGR, max drawdown, trades/year, mean sigma at the 13:00 check.
- **Post-shock windows**: a shock session is one whose close-to-open |move| is in the top 5% of the trailing 252 sessions
  (per symbol). Report each variant's book return in the 14 sessions after shock sessions vs all other sessions, both periods.
- The same 11 variants on IWM and DIA (held-out window), if cached; context only.

## Outputs

`src/study21_bands.py`, `tests/test_study21.py`, `results/study21.json`, `results/study21.md`. If a variant passes, the
recommendation goes to Josh; the live code is not changed by this study.
