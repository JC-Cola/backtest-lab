# Study 20: US extended-hours and overnight sessions on SPY and QQQ (pre-registered)

Written **before** any candidate's return, Sharpe or p-value of this study was computed, and in particular before any held-out
(2021 on) result was looked at. Only facts about the data (what Alpaca returns, how many bars, quote spreads) were inspected.
Research only: no orders, no change to live code (`live_noise.py`, `system_*.py`, `ta_*.py`) or workflows.

## Question

Does anything in the sessions the live Noise band never trades (pre-market 04:00-09:30, after-hours 16:00-20:00, the overnight
close-to-open hold) beat a coin flip after realistic extended-hours costs **and** beat the live regular-session Noise band?
**Null:** none does.

## Data (facts found before the study)

- **Alpaca SIP minute bars, split- and dividend-adjusted, 04:00-19:59 New York**, SPY and QQQ, 2016-01 to the last complete
  day, cached in `data/intraday/ext/`. SIP gives pre-market and after-hours bars back to 2016. **IEX does not**: the IEX feed
  returns nothing for 2016 and 2019 and only 09:30-16:00 bars in 2025. The live Noise runner reads today's prices from IEX, so
  any extended-hours strategy would need a paid real-time SIP feed to even see its signal (a cost not modelled here).
- **Bars exist only where a trade printed.** Extended hours are sparse (SPY ~ 130-240 bars/hour pre-market, 110-190 after-hours
  in the samples; early 04:00-06:00 and 17:00-19:59 thinnest). A missing bar is a missing bar: "last price" is the previous
  close carried forward, and **a fill needs a real bar**.
- **Alpaca's overnight session (20:00-04:00, venue BOATS)**: minute bars exist only through the `boats` feed and only from about
  **2024-09** (nothing before). That is ~2 years, too short to test anything, and no overnight quote history was sampled. So the
  overnight hold is tested **close to the next 09:30 open** (and close to 09:25); the 20:00-04:00 BOATS session is reported
  **descriptively only** (bars per night, drift) and is not a candidate. SIP has **no** bars between 20:00 and 04:00.
- Costs: NBBO quotes (SIP) are available; the half-spread is **sampled** (below), not assumed.
- Regular-session benchmark data: the **09:30-15:59 slice of the same download**, so the benchmark and every candidate share
  one calendar (the repo's regular-hours cache stops at 2026-11-03).
- **Early closes** (13:00; 23 dates 2016-2026 from Alpaca's trading calendar) end the regular session at 13:00 (the 13:00-17:00
  prints are extended-hours trades); their "close" is the 12:59 bar, and they are excluded from the after-hours candidates.
  A last session still in progress at download time is dropped.

## Periods (as in studies 1-11)

- **Search (tuning): 2016-01 to 2020-12-31.** Each family's small parameter grid is tuned here only: highest Sharpe at 1x costs
  with at least 50 filled trades (else the whole grid).
- **Held-out: 2021-01-01 to the last complete session**, used once, no re-tuning.
- The first 15 sessions are warm-up. Position size is 100% of capital per trade (daily return = sum of that day's trade
  returns), as in the repo's intraday studies; Sharpe = mean/sd of daily returns x sqrt(252), no risk-free deduction, days with
  no trade count as 0. A trade that finishes on the next session (overnight) is booked on that session's date.

## Conventions

- Minute columns: column j is the bar starting at 04:00 + j minutes. A decision on the **close of bar m** is acted on from **bar
  m+1**. "Last price at time t" = close of the last bar that started before t, carried forward within the day.
- Regular-session legs (09:30 open, 10:30 open, the 15:59 close as the closing price, next day's 09:30 open) fill at that bar's
  open (close for the closing price) and pay the regular cost, **1 bp per side** (repo convention).
- **Extended-hours legs: LIMIT DAY with extended_hours (the only order type Alpaca accepts there).** Modelled as a marketable
  limit: reference = last price at the decision, **buy limit = ref x (1 + 5 bp), sell limit = ref x (1 - 5 bp)**. A bar fills it
  if it opens through the limit (open <= limit for a buy, >= for a sell: fill at the open) or **trades through** it (low <
  limit for a buy, high > limit for a sell: fill at the limit). The order is tried on the next 5 bars:
  - **entry:** not filled in 5 bars -> cancelled, the trade is skipped (counts against the fill rate);
  - **exit:** not filled in 5 bars -> re-priced from the new last price and tried for 5 more bars, and so on to the end of the
    session; still open at the end of the session -> a market order at the next regular open (09:30), paying the regular cost.
  Each filled leg also pays the **half-spread** of the clock hour it filled in (below). Fill rate (entries filled / attempted),
  exits filled by the first order, exits that fell through to the regular open are reported for every candidate.
- Short selling in extended hours is assumed possible for these ETFs (easy to borrow, no borrow fee modelled), as in the
  repo's other studies.

## Costs: half-spread by clock hour, 1x and 2x

Per side, per leg. **Measured:** 40 session days evenly spread over 2016-06 to the last session; for each symbol, the first 5
minutes of each half hour of each extended-hours hour (04-09 and 16-19) plus 09:25-09:30, up to 3,000 NBBO quotes per window;
per-hour value = median over windows of the median (ask - bid) / (ask + bid) of valid, uncrossed quotes (half-spreads above 2%
dropped). **Cost per side (1x) = that median, never below 1 bp (the regular-session cost); 3 bp where fewer than 200 quotes
were sampled in the bucket.** 2x doubles every half-spread, including the 1 bp regular cost (2 bp). The spread table is a
property of the market, pooled over the sampling days (including held-out years); by-era values are reported. It is not a
signal and is not tuned.

## Benchmark

The **live regular-session Noise band** exactly as in `src/live_noise.py` / study 1 and 11: `intraday.noise_breakout`,
lookback 14, check 60 (hourly checks 10:00-15:00, long above max(upper, VWAP), short below min(lower, VWAP), flat at the
close), 1 bp per side (2 bp at 2x), on the same symbol and the same held-out days. A candidate must have a **higher held-out
Sharpe at 2x costs than this**. Buy-and-hold is shown alongside.

## Candidates (8 families, 16 tests; fixed before any result)

Anchors: PC = previous session's closing price, C0 = today's closing price (15:59 bar close, as in `intraday.Days.close`).

1. **`noise_pre`** - the Noise band adapted to pre-market, bands from the pre-market's own history. For minute m of today's
   pre-market, sigma(m) = mean over the previous 14 sessions of |last price at m / PC - 1|; upper = PC(1 + sigma), lower =
   PC(1 - sigma); VWAP is the pre-market VWAP from 04:00 (typical price x volume). Checks every `check` minutes from 05:00 to
   09:00 (decision at the boundary): long above max(upper, VWAP), short below min(lower, VWAP), else flat; flat at 09:25.
   Grid: check in {30, 60}. Needs at least 7 of the 14 history days with a print at m.
2. **`noise_post`** - the same for after-hours: anchor C0, sigma(m) from the previous 14 full-length sessions' 16:00-20:00,
   checks every `check` minutes 16:30-19:00, VWAP from 16:00, flat at 19:55. Grid: check in {30, 60}. Half-days are skipped.
3. **`ovn_long`** - buy the close, sell the next 09:30 open. Regular legs. (Study 1's overnight hold, here with the study-20
   split, costs and tests.)
4. **`ovn_short`** - the mirror (short the close, cover at the open).
5. **`ovn_long_0925`** - buy the close, sell with an extended-hours limit order at 09:25 (falls through to the 09:30 open).
6. **`pregap`** - pre-market gap, ret = (last price 09:25) / (open of the first bar in 04:00-04:14) - 1 (day skipped if no such
   bar); trade 09:30 open -> 10:30 open or -> the close, long if ret > 0 (continuation) or short (fade) and the reverse for
   the other mode, only if |ret| > threshold. Grid: mode {continue, fade} x exit {10:30, close} x threshold {0, 10 bp} = 8.
7. **`postmom_20`** - after-hours momentum: direction of C0 -> last price at 16:30 (|ret| > threshold), enter at 16:30 with
   an extended-hours limit, exit at 19:55 (extended-hours limit). Grid: threshold {0, 5 bp}. Half-days skipped.
8. **`postmom_ovn`** - the same entry at 16:30, held to the **next 09:30 open** (regular market exit). Grid: threshold {0, 5 bp}.

Direction is never inferred from future bars; every signal uses only bars before the fill (a unit test shifts the future and
checks that nothing before it changes).

## Tests and gates

1. **Coin-flip baseline at 2x costs** on the tuned variant's held-out trades (same days, same number of trades, same
   per-trade cost): 2,000 simulations (seed 20261201). `noise_pre` / `noise_post`: random entry minute within the session's
   trading window with the same hold, shuffled long/short mix (as in the repo's coin flip). `pregap`, `postmom_*`: the same
   trades' directions randomly permuted (same long/short mix). `ovn_long`, `ovn_short`, `ovn_long_0925` (fixed direction):
   each trade's direction is a fair coin. p = (1 + #sims with value >= the strategy's) / 2,001, value = sum of trade returns
   net of costs.
2. **Benjamini-Hochberg q-values** across the 16 held-out tests.
3. **Deflated Sharpe** of the tuned variant against the family grid's tuning-year Sharpes (context, not a gate).
4. **Paired circular block bootstrap** (block 10 days, 10,000 resamples) of daily return minus the live Noise band's, held-out,
   at 1x and 2x: one-sided p (context, used in the plain answer: p > 0.10 at 2x = not distinguishable from the live rule).

**Candidate (pass), per family x market:** held-out **BH q < 0.05 at 2x costs**, **and** held-out Sharpe > 0 at 2x costs,
**and** held-out Sharpe at 2x **above the live regular-session Noise band's** on the same market.
**Confirmed:** only run if a candidate exists: fresh tuning on IWM and DIA (their extended-hours bars downloaded then), Fisher's
combined coin-flip p < 0.05 and median held-out Sharpe at 2x > 0.
Plain answer rule: anything short of Candidate is **"not shown"**; a candidate that is not Confirmed is **"promising, not
proven"**; nothing changes in the live book, and Josh decides about anything beyond research.

## Readouts (reported whatever the outcome)

For every family x market (tuned variant): search Sharpe, held-out Sharpe / total return / max drawdown / worst day / trades /
win rate / average trade (bp) at 1x and 2x, entry fill rate, exits first-order-filled and fallen through, average cost per
trade, coin-flip p and q, paired p vs Noise. The whole grid's held-out Sharpe at 2x (descriptive, not selection). Session drift
table (gross, no costs): where the close-to-open return sits (after-hours, the dark 20:00-04:00 gap, pre-market, the open
auction), by era. BOATS night coverage and drift (2024-09 on, descriptive).

## Deliverables

`src/study20.py` (+ `src/study20_data.py` for downloads, quote sampling and matrices), `tests/test_study20.py` (pure pieces:
fill rule, cost buckets, signal causality, bands, coin flips, spread maths), `results/study20.json` (plain-language summary at
the top), the "Results" section appended below.

## Results

Run once, `python src/study20.py` (2026-12-01); numbers in `results/study20.json`. Held-out 2021-01-04 to 2026-11-30, 2x costs.
Full suite: 920 passed, 4 skipped.

**Verdict: no candidate. Extended-hours and overnight trading is "not shown".**

| Family | SPY 2x Sharpe (q) | QQQ 2x Sharpe (q) | Note |
|---|---|---|---|
| noise_pre | -1.36 (0.18) | -0.89 (0.16) | loses at 1x too (-0.42 / -0.14) |
| noise_post | -2.48 (0.49) | -1.64 (0.08) | QQQ p 0.018: loses less than random re-timings (which lose more), still negative |
| ovn_long | -0.04 (0.08) | 0.07 (0.08) | 1x: 0.45 / 0.44; costs eat it at 2x |
| ovn_short | -1.95 (0.99) | -1.53 (0.99) | mirror of the above |
| ovn_long_0925 | -0.03 (0.08) | 0.13 (0.08) | 1x: 0.47 / 0.50 |
| pregap | -0.85 (0.82) | -0.74 (0.82) | tuned: fade+close (SPY), continue+close (QQQ) |
| postmom_20 | -1.43 (0.58) | -0.78 (0.17) | 1x also negative |
| postmom_ovn | -0.44 (0.52) | -0.37 (0.52) | |
| **live Noise band (benchmark)** | **0.02** | **1.09** | 2x costs, same days |

- Nothing passed the gate (q < 0.05 at 2x, Sharpe > 0 at 2x, beats the live Noise band). Only the three overnight-long rows had
  q near it (0.077, all tied) and none has a 2x Sharpe above 0.13; on QQQ the live Noise band (1.09) is far ahead of every
  candidate, on SPY it is 0.02 so the overnight rows "beat" it only trivially while failing q. Paired p vs the Noise band at 2x:
  0.54-0.91 for the overnight rows (not distinguishable), > 0.8 for everything else. No lockbox was run (no candidate).
- **What is promising (weakly):** the close-to-open drift is real but small: gross +3.8 bp (SPY) / +4.4 bp (QQQ) per night in 2021+
  (t about 2), 2x the whole regular-hours drift of SPY. Where it sits (gross, 2021+, t-stat): dark 20:00 to first pre-market print
  +1.5 bp SPY / +3.8 bp QQQ (t 1.5 / 3.1), after-hours 16:00-19:55 +0.9 / +1.1, pre-market +1.5 / -0.1, the 09:25-09:30 auction
  slightly negative (QQQ -0.55 bp, t -2.4). Cost is 2 bp per round trip at 1x (1 bp/side), so the overnight hold nets ~+1.8 to
  +2.7 bp a trade at 1x and ~0 at 2x: Sharpe 0.45-0.50 at 1x (also in the 2016-2020 search years: 0.42-0.81), about 0 at 2x.
  The Noise band's QQQ 2x Sharpe of 1.09 is the stronger result in this repo.
- Directional extended-hours signals (pre-market gap, after-hours momentum, bands on those sessions) lose money before costs
  in the held-out years (1x negative for all); the 04:00-09:25 move does not predict the day in a usable way.
- **Fill model:** entries filled 98-100% of attempts (5 bp collar, 5-bar window); after-hours exits at 19:55 fell through to the
  next open in 6-9% of trades (50 of 1,144 SPY noise_post; 73 of 812 SPY postmom_20), the 09:25 exit fell through 0-2 times.
  SPY and QQQ are liquid, so this is an optimistic regime; thin tickers would fill far less.

### Data caveats

- **Spreads were small, so the floor decided the cost:** sampled median half-spreads were 0.2-0.8 bp (SPY) and 0.4-1.2 bp (QQQ,
  1.22 bp at 17:00), everything below 1 bp was floored to 1 bp, so every extended-hours leg cost 1 bp/side (QQQ 17:00: 1.22) and
  2x = 2 bp. The medians are quote-count-weighted, the first 5 minutes of half hours only, 40 days, and ignore market impact and
  queue position; real extended-hours slippage (especially 04:00-07:00 and 18:00-20:00, and in stress days) is likely larger.
  Fills happen at bar opens within a 5 bp collar: no adverse selection beyond that is modelled.
- SIP real-time data is a paid feed; the live runner's free IEX feed has no extended-hours bars. Any live version needs it.
- Alpaca's 20:00-04:00 BOATS session: bars from 2024-09-15 only (554 nights; median 260 SPY / 358 QQQ bars per night, 95-100% of
  nights with 30+ bars); first-to-last drift +2.4 bp SPY / +3.5 bp QQQ per night (t 1.6). Descriptive only, not tested.
- Short selling and borrow are idealised; no overnight margin/financing; one data vendor; two highly correlated markets (16 tests are not independent).
- The spread table was sampled across all years including held-out; it is a cost, not a signal.
- Alpaca calendar flags 23 early closes; two sessions with missing 09:30 bars are excluded by construction.

### Files

`src/study20.py`, `src/study20_data.py`, `tests/test_study20.py` (33 tests), `results/study20.json`, `STUDY20_PLAN.md`;
cache in `data/intraday/ext/` (git-ignored). No live code, workflow, `.gitignore` or study-19 file was touched.
