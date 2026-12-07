# Study 22: the US overnight session (23/5 trading, from 2026-12-06), pre-registered

Written **before** any return, Sharpe or p-value of a candidate below was computed. Research only: no orders, no change to live
code (`live_noise.py`, `system_*.py`, `ta_*.py`) or the live workflows.

## Why now

Since Sunday 2026-12-06 21:00 ET, Nasdaq, NYSE Arca, Cboe EDGX, MEMX and 24X trade US stocks and ETFs 21:00 to 20:00 ET
(Sunday to Friday, one-hour break each evening); the 09:30-16:00 session is unchanged. Alpaca's SIP feed shows SPY trading every
hour from 21:00 on 2026-12-06 (thin: ~15k shares/hour overnight vs 3.4M in the 09:00 hour). Study 20 tested pre-market and
after-hours (nothing passed); the 21:00-04:00 window had no history and was not tested.

## Question and null

Does any rule that trades the **21:00-04:00 ET overnight window** (or uses it as a signal), taken from published work, earn a
positive held-out return after overnight-sized costs? **Null:** none does.

## Data

- **Dukascopy 1-minute BID and ASK candles** for `USA500IDXUSD` (S&P 500 index CFD; proxy for SPY) and `USATECHIDXUSD`
  (Nasdaq-100 index CFD; proxy for QQQ), 2016-01-01 to the last complete day, downloaded in GitHub Actions with the study-19
  downloader (one runner, resumable, throttle-respecting). Mid = (bid + ask) / 2. These are **CFD quotes on the index, not the
  ETFs**; they quote nearly 23 h a day, which is the point. If either instrument is unavailable or its price scale cannot be
  checked against a known SPX/NDX level, the study reports "no data" for it and does not substitute anything.
- Regular-session SPY/QQQ minute bars from the repo cache (`data/intraday/`) for the day legs of family 4.
- "Volume" in Dukascopy candles is tick volume; where a VWAP is needed it is tick-volume weighted (stated, not a real VWAP).
- Overnight session for day d = **21:00 ET on the evening before d to 04:00 ET on d** (420 minutes). Sunday evening belongs to
  Monday. A session needs >= 80% of its minutes quoted, else it is skipped for every candidate.

## Periods

- **Search: 2016 to 2020-12-31.** Used only to choose the one grid value in family 3.
- **Held-out: 2021-01-01 to the last complete session**, used once.
- Stated up front: a 2026 New York Fed post ("The disappearing overnight drift") reports the European-open effect was flat in
  2021-25. Family 1's held-out result is therefore partly anticipated by published work; it is tested anyway because it is the
  best-documented overnight effect, and the result is read with that in mind.

## Costs

Per side, per leg, overnight legs: **max(3 bp, median Dukascopy half-spread of that clock hour over the search period)**. The
3 bp floor is 3x the repo's regular-session 1 bp, matching published estimates that overnight effective spreads are about 3x
regular-hours spreads. Regular-session legs: 1 bp. Every result is shown at **1x and 2x** these costs. Overnight orders on
Alpaca are limit-only; a fill at the mid plus the half-spread cost is assumed (stated optimism; the live overnight spreads
recorded from 2026-12-07 are compared against these costs after the fact).

## Candidates (fixed before any result; 5 per market, 10 tests)

1. **`euro_2_3`**: long 02:00 -> 03:00 ET every overnight session (Boyarchenko, Larsen & Whelan, RFS 2023, "The Overnight
   Drift": the equity premium concentrated around the European open).
2. **`euro_2330_0330`**: long 23:30 -> 03:30 ET (Bondarenko & Muravyev, JFQA 2023, "Market Return Around the Clock").
3. **`ovn_noise`**: the live Noise band moved to the overnight window. Anchor O = mid at 21:00, PC = previous regular close
   (mid at 16:00 from the same CFD series). sigma(m) = mean over the previous 14 overnight sessions of |mid at minute m /
   O - 1|; upper = max(O, PC)(1 + sigma), lower = min(O, PC)(1 - sigma); VWAP from 21:00 (tick-volume weighted). At each check:
   long above max(upper, VWAP), short below min(lower, VWAP), else flat; flat at 03:55. Grid: check every {30, 60} minutes from
   22:00; the value with the higher search-period Sharpe at 1x is used held-out (ties: 60).
4. **`tug_day`**: the overnight move predicts a regular-session reversal (Lou, Polk & Skouras, JFE 2019, time-series version):
   sign of SPY/QQQ (09:30 open / previous 15:59 close - 1); trade the opposite sign 09:30 -> 15:59 (regular legs, 1 bp).
   No trade if |move| < 0.05%.
5. **`tug_night`**: the regular-session move predicts an overnight reversal: sign of the regular session's return (09:30 ->
   15:59, ETF); trade the opposite sign in the index CFD 21:00 -> 04:00 (overnight costs). No trade if |move| < 0.05%.

Short selling is assumed possible (index proxy). Position = 100% of capital per trade; daily return = that day's trade return;
Sharpe = mean / sd x sqrt(252), days without a trade count as 0.

## Pass rule (per test; all must hold)

1. Held-out one-sided q < 0.05: p from a stationary block bootstrap of the held-out daily returns at 1x costs (mean block 10
   days, 5,000 draws, seed 20261207, H0: mean = 0), then Benjamini-Hochberg across all 10 tests.
2. Held-out Sharpe > 0 at **2x** costs.
3. For families 1 and 2, held-out Sharpe at 1x above the same window's **buy-and-hold every overnight session (21:00 -> 04:00)**
   Sharpe at 1x (it must beat simply holding the whole night).

A test that passes is a candidate for a **shadow account** first (simulated, no orders); live trading needs Josh's OK.

## Reported descriptively

Hour-of-night mean return and t-stat (21:00 ... 03:00) by year for both markets; the cost table by hour and era; each
candidate's search and held-out Sharpe at 1x/2x, trades, hit rate; correlation of each candidate's daily returns with the live
Noise band; number of sessions skipped for coverage.

## Outputs

`src/study22.py`, `src/study22_cloud.py`, `.github/workflows/study22.yml`, `tests/test_study22.py`, `results/study22.json`,
`results/study22.md`. The download also freezes overnight session files for the self-learning search
(`data/global_sessions/US500-N.pkl.gz`, `USTECH-N.pkl.gz`).

## Implementation notes (2026-12-07, written before any data was downloaded; they fix details the plan left open and change no rule)

- **Sessions**: one per NYSE trading day d (Monday-Friday, not a scheduled holiday); 21:00 ET on the evening before d to 04:00 ET on d
  = 420 one-minute bars, all New York <-> UTC conversions via `zoneinfo`. A session is valid with >= 80% of its 420 minutes quoted (bid
  and ask both present); invalid sessions are dropped for every candidate and counted in the coverage table.
- **Mid, volume**: mid = (bid + ask) / 2 field by field; tick volume is the BID candle's. Missing bars are forward-filled (open =
  previous close, high = low = open, volume 0); a missing first minute takes the first quoted open.
- **Prices at a clock time**: the price at 21:00 + m minutes is the open of bar m; the price at 04:00 is the close of the 03:59 bar.
  A leg's cost hour is the clock hour of that price (the 04:00 exit and the 03:55 flatten both belong to hour 03).
- **PC** (previous regular close) = close of the 15:59 ET bar of the previous trading day (the price at 16:00), else the last quoted
  close of the preceding 10 minutes. The 15:59 close is also the ETF convention in `tug_day`. A session without a PC does not trade
  `ovn_noise`; the first 14 sessions have no sigma and do not trade it either.
- **ovn_noise timing**: decisions are taken on the close of the 21:59 bar (the "22:00" check) and then every 30 or 60 minutes, acted on
  from the next bar's open; the last decision whose fill is before 03:55 is used; flat at the open of the 03:55 bar. A change of side
  closes and re-opens (both legs costed). sigma(m) is the mean of |close of bar m / session open - 1| over the previous 14 valid sessions.
- **Costs**: half-spread of a minute = (ask open - bid open) / 2 / mid open; the cost of an overnight leg = max(3 bp, median of that
  clock hour's half-spreads over the SEARCH sessions, 2016-2020), fixed before the held-out window is evaluated; both legs of a trade are
  charged; 2x doubles all legs. Regular legs (`tug_day`) are 1 bp per side.
- **Day legs**: `tug_day` enters at the 09:30 open and exits at the close of the last regular bar (15:59; 12:59 on early-close days);
  the move is open / previous trading day's last close - 1 from the repo cache. `tug_night` uses the previous trading day's regular
  return (close / 09:30 open - 1) from the cache. Both need the previous cache row to be the previous trading day (gap <= 4 calendar days).
- **Statistics**: a day without a trade counts as 0; skipped (coverage) sessions are not in the sample. Search Sharpes start after the
  first 14 sessions. The bootstrap resamples the held-out daily returns at 1x costs (demeaned for H0), one-sided, `p = (1 + #{mean* >=
  mean}) / (1 + 5000)`, the same seed for every test. BH runs over all ten tests; a test with no data counts with p = 1.
- **`ovn_noise` grid** is chosen per market in code from the search sessions only (`select_check` never receives later sessions).
- **Download**: both BID and ASK for every weekday 2016-01-01 to the last complete UTC day at the first cloud run (fixed in the state file);
  the integer price scale of each instrument is found on the newest day with data (the one of {1, 10, 100, 1000} that puts the mid in
  1500-10000 for SPX, 3000-40000 for NDX); if none fits, or the instrument has no data, it is reported "no data" and nothing is substituted.
- **Freeze for the self-learning search**: BID minute bars of every valid session 2021-01-01..2026-11-30 (first minute quoted), first 390
  minutes mapped onto the 09:30 grid, like the study-19 files.
