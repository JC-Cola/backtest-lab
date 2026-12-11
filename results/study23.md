# Study 23: FTMO challenge mode for the noise band

## Verdict

NO CANDIDATE. The overlay chosen on the search window (`L=8, stop 4%, coast on, floor guard off, phase 2 x0.75`) passes both phases within 60 days on 7.1% of held-out start days at 2x costs versus 6.9% for the best fixed size (L=6): the held-out P60 gain is not reliable (difference +0.1 points, one-sided p = 0.521).

Candidate per the plan: **NO** (P60 higher with p < 0.05: no; P250 within 5 points of the baseline: yes).
Past data only; starts overlap heavily, so these are not independent attempts, and this is not the odds of a paid attempt. Research only: no live code or sizing was changed.

Search window start days 2018-01-02 to 2023-07-27 (1401 starts); held-out 2023-07-28 to 2026-11-30 (821 starts, touched once). Data end 2026-11-03; challenges that run out of data count as unfinished. P60/P250 = share of start days passing BOTH phases within 60/250 trading days.

## Top 10 overlays on the search window (2x costs, ranked by P60, then P250, then smaller L)

| # | overlay | P60 | P250 | median days | fail daily | fail max | unfinished | P60 at 1x |
|---|---|---|---|---|---|---|---|---|
| 1 | L=8, stop 4%, coast on, floor guard off, phase 2 x0.75 | 39.3% | 47.0% | 30 | 0.0% | 53.0% | 0.0% | 47.7% |
| 2 | L=8, stop 3%, coast on, floor guard off, phase 2 x0.75 | 38.5% | 44.2% | 31 | 0.0% | 55.8% | 0.0% | 45.6% |
| 3 | L=6, stop 4%, coast on, floor guard off, phase 2 same | 37.9% | 46.8% | 36 | 0.0% | 53.2% | 0.0% | 47.5% |
| 4 | L=6, stop 3%, coast on, floor guard off, phase 2 same | 37.3% | 48.7% | 37 | 0.0% | 51.3% | 0.0% | 46.5% |
| 5 | L=8, stop 3%, coast off, floor guard off, phase 2 x0.75 | 37.0% | 41.5% | 31 | 0.0% | 58.5% | 0.0% | 45.5% |
| 6 | L=8, stop 4%, coast on, floor guard off, phase 2 same | 36.0% | 41.5% | 28 | 0.0% | 58.5% | 0.0% | 45.3% |
| 7 | L=8, stop 4%, coast off, floor guard off, phase 2 x0.75 | 35.4% | 41.5% | 29 | 0.0% | 58.5% | 0.0% | 46.6% |
| 8 | L=6, stop 4%, coast on, floor guard off, phase 2 x0.75 | 34.4% | 45.6% | 42 | 0.0% | 54.4% | 0.0% | 41.1% |
| 9 | L=6, stop 3%, coast on, floor guard off, phase 2 x0.75 | 34.3% | 47.7% | 42 | 0.0% | 52.3% | 0.0% | 43.2% |
| 10 | L=8, stop 4%, coast on, floor guard on, phase 2 x0.75 | 34.3% | 45.0% | 36 | 0.0% | 55.0% | 0.0% | 40.8% |

## Fixed sizes on the search window (2x costs); baseline = best by P60

| | P60 | P250 | median days (passers) | fail: daily loss | fail: max loss | unfinished |
|---|---|---|---|---|---|---|
| L=2 | 2.6% | 35.3% | 144 | 39.0% | 11.1% | 12.3% |
| L=3 | 10.1% | 27.8% | 73 | 50.0% | 22.1% | 0.1% |
| L=4 | 8.8% | 17.2% | 60 | 49.5% | 33.3% | 0.0% |
| L=5 | 11.6% | 15.6% | 44 | 58.2% | 26.3% | 0.0% |
| L=6 (baseline) | 12.1% | 15.3% | 36 | 67.8% | 16.9% | 0.0% |
| L=8 | 8.1% | 8.1% | 25 | 80.5% | 11.3% | 0.0% |

## Held-out: chosen vs baseline

Chosen: L=8, stop 4%, coast on, floor guard off, phase 2 x0.75. Baseline: L=6, no stop, coast off, floor guard off, phase 2 same.

### 2x costs (the test)

| | P60 | P250 | median days (passers) | fail: daily loss | fail: max loss | unfinished |
|---|---|---|---|---|---|---|
| chosen | 7.1% | 9.5% | 48 | 0.0% | 84.8% | 5.7% |
| baseline | 6.9% | 7.6% | 36 | 59.9% | 26.9% | 5.6% |

### 1x costs

| | P60 | P250 | median days (passers) | fail: daily loss | fail: max loss | unfinished |
|---|---|---|---|---|---|---|
| chosen | 10.6% | 19.6% | 57 | 0.0% | 74.3% | 6.1% |
| baseline | 10.1% | 10.6% | 33 | 58.2% | 25.6% | 5.6% |

### Bootstrap (2x costs)

P60 difference (chosen minus baseline) = +0.12 points; paired on start days, circular block bootstrap, blocks of 21 start days, 10,000 draws, recentred null: one-sided p = 0.5209. Uncentred 95% interval for the difference: -2.4 to +2.2 points.

## 1-Step variant (descriptive only, held-out start days)

+10% target, 3% daily loss, 10% static overall floor, same 4-trading-day minimum. FTMO's exact 1-Step drawdown mechanics are unconfirmed; the overlay is applied unchanged (so a 4% stop is looser than the 3% daily-loss rule).

### 2x costs

| | P60 | P250 | median days (passers) | fail: daily loss | fail: max loss | unfinished |
|---|---|---|---|---|---|---|
| chosen | 11.9% | 11.9% | 10 | 87.0% | 0.2% | 0.9% |
| baseline | 7.4% | 7.4% | 16 | 89.0% | 0.4% | 3.2% |

### 1x costs

| | P60 | P250 | median days (passers) | fail: daily loss | fail: max loss | unfinished |
|---|---|---|---|---|---|---|
| chosen | 16.1% | 16.1% | 10 | 83.2% | 0.0% | 0.7% |
| baseline | 13.5% | 13.5% | 20 | 83.4% | 0.4% | 2.7% |

## Method notes

- Signals: `intraday.noise_breakout(lookback 14, check 60)` on SPY and QQQ, 50/50 (hourly checks 10:00-15:00, VWAP condition, flat at the 16:00 close as in studies 20-21; the live job flattens at 15:55).
- Per-day minute P&L path of the combined position (bar lows included, symbols' worst points summed, never better than the true combined low); 2x costs = one more round trip per trade. Size is set at the day's start from day-start equity; the only intraday action is the stop.
- Daily stop: flatten at the first minute the day's P&L at size L reaches -d of initial capital (fill at that level, or at the bar's open if it opened through it), one exit cost, then flat for the day. Daily-loss and max-loss checks use the worst point including the stop fill.
