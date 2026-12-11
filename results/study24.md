# Study 24: gold, silver and oil as a second engine for the FTMO book

Generated 2026-12-11 00:47 UTC by `src/study24.py` (plan: `STUDY24_PLAN.md`). Research only: no orders, no live code changed.

## Verdict

**No member passed the gate, so the gold/silver/oil sleeves earn nothing usable after costs and there is no book to test.** The FTMO book stays the noise band alone; nothing changes in live trading. (Members passed: none.)

ETFs (GLD, SLV, USO) stand in for the FTMO CFDs; they trade 6.5 h, the CFDs ~23 h with their own spreads and swaps. Data: SPY 2016-01-04 to 2026-12-01 (2,744 sessions), QQQ 2016-01-04 to 2026-12-01 (2,744 sessions), GLD 2016-01-04 to 2026-12-10 (2,751 sessions), SLV 2016-01-04 to 2026-12-10 (2,751 sessions), USO 2016-01-04 to 2026-12-10 (2,751 sessions).

## Member tests (held-out 2021-01-04 to 2026-11-30, 2x costs, 6 tests)

Gate: Sharpe(2x) > 0 AND BH q < 0.10 AND Sharpe(1x) > 0. p: one-sided stationary bootstrap of daily 2x returns (mean block 5 days, 10,000 draws, null imposed by recentring). Search-window Sharpe is descriptive only (no parameters were chosen).

| test | held-out Sharpe 1x | held-out Sharpe 2x | trades | p | q | pass | search Sharpe 1x | search Sharpe 2x | corr with noise band (held-out) |
|---|---|---|---|---|---|---|---|---|---|
| R1 Noise band (live rule) / GLD | -0.07 | -0.66 | 929 | 0.956 | 1.000 | no | -0.62 | -1.36 | 0.02 |
| R1 Noise band (live rule) / SLV | -0.50 | -0.79 | 913 | 0.981 | 1.000 | no | -0.03 | -0.39 | 0.10 |
| R1 Noise band (live rule) / USO | -0.78 | -1.09 | 1007 | 0.996 | 1.000 | no | 0.44 | 0.23 | 0.04 |
| R2 Intraday momentum 15:30-15:59 / GLD | -0.57 | -2.98 | 1476 | 1.000 | 1.000 | no | -2.25 | -4.83 | 0.01 |
| R2 Intraday momentum 15:30-15:59 / SLV | -1.59 | -2.82 | 1472 | 1.000 | 1.000 | no | -1.46 | -3.16 | 0.05 |
| R2 Intraday momentum 15:30-15:59 / USO | -1.54 | -2.93 | 1471 | 1.000 | 1.000 | no | -0.89 | -2.00 | 0.00 |

Noise band SPY+QQQ (the live book) held-out Sharpe at 1x: 1.21. Correlation = daily 1x returns of the sleeve vs that book, on the SPY calendar (days a market has no session count as 0).

## FTMO book vs noise band alone

No member passed, so there is no book to compare (the book would equal the noise band). Noise band alone, for reference:

| arm | size (chosen on search) | search P60 | held-out P60 | P250 | median days to pass | fail: daily loss | fail: max loss | unfinished |
|---|---|---|---|---|---|---|---|---|
| noise band alone | 6 | 7.1% | 9.9% | 12.1% | 40 | 68.5% | 19.3% | 0.0% |

### All sizes, held-out (descriptive)

| arm | size | P60 | P250 | median days | fail daily | fail max | unfinished |
|---|---|---|---|---|---|---|---|
| noise band alone | 1 | 0.0% | 15.4% | 274 | 0.0% | 0.0% | 84.6% |
| noise band alone | 2 | 1.2% | 30.8% | 143 | 19.0% | 25.3% | 24.9% |
| noise band alone | 3 | 3.6% | 22.7% | 95 | 33.6% | 35.7% | 8.0% |
| noise band alone | 4 | 6.7% | 19.2% | 69 | 45.6% | 32.4% | 2.7% |
| noise band alone | 6 | 9.9% | 12.1% | 40 | 68.5% | 19.3% | 0.0% |

## Notes

- R1 is the lab's backtest of the live rule (`intraday.noise_breakout`, 14-session sigma, VWAP filter, hourly checks 10:00-15:00, position closed at the 15:59 open; the live code exits at ~15:55-15:56).
- R2: signal = close of the 15:29 bar / previous close - 1 (only bars that closed by 15:30); entry at the 15:30 open, exit at the 15:59 open; skipped if |ret| < 0.1 bp, on half days, and when the previous close is > 5 calendar days old.
- Costs: 1 bp per side (1x); 2x adds one more round trip (2 bp) per trade. FTMO paths use 2x costs; the extra entry cost is also taken off each day's worst moment.
- Books add the sleeves' worst moments (never better than the true combined low), as in `ftmo_lab.mix`. Starts run to 60 days before the data ends; P250 counts runs finished within 250 days, runs cut off by the end of data are 'unfinished'.
- Held-out window is 2021-01-04 to 2026-11-30; the noise band's first 15 sessions of 2016 are warm-up.
