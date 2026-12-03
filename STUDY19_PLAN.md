# Study 19: trading other markets' sessions - London, Frankfurt, Tokyo (pre-registered)

Written **before** any strategy result of this study was computed. Only data downloads and data-quality counts (rows, volume
coverage, spreads) were looked at while writing it; no rule has been run on any instrument.

## Question

Josh: "not extended hours but different time zones like London and others". **Null:** neither the live Noise-band breakout
(`noise_decisions` in `src/intraday.py`), run session-local in the major non-US sessions, nor two classic session rules earn
money net of realistic costs on years they were not chosen on, beyond what simply holding the instrument through the session
earns.

## Markets and sessions (local exchange time, DST-aware via `zoneinfo`)

| Id | Instrument (Dukascopy) | Session (local) | Minutes | Rules |
|---|---|---|---|---|
| FTSE | GBR.IDX/GBP (`GBRIDXGBP`), FTSE 100 CFD | 08:00-16:30 Europe/London | 510 | Noise, ORB |
| DAX | DEU.IDX/EUR (`DEUIDXEUR`), DAX 40 CFD | 09:00-17:30 Europe/Berlin | 510 | Noise, ORB |
| N225 | JPN.IDX/JPY (`JPNIDXJPY`), Nikkei 225 CFD | 09:00-15:30 Asia/Tokyo (lunch break 11:30-12:30 stays inside the window) | 390 | Noise, ORB |
| EURUSD-L | `EURUSD` | 08:00-16:30 Europe/London | 510 | Noise, ORB, Asian-range |
| GBPUSD-L | `GBPUSD` | 08:00-16:30 Europe/London | 510 | Noise, ORB, Asian-range |
| USDJPY-T | `USDJPY` | 09:00-15:30 Asia/Tokyo | 390 | Noise, ORB |

The window of each trading date is computed in local time and converted to UTC for that date (BST/CEST/GMT/CET switches handled
by `zoneinfo`; Tokyo has no DST), so UTC offsets differ between summer and winter and the sessions stay anchored to local time.
**14 candidate tests** (3 index x 2 rules + 2 FX x 3 rules + 1 FX x 2 rules). Everything is fixed here; there is **no
parameter search**: every rule has exactly one setting, so the "search" years are a descriptive consistency check, not a tuning set.

## Data

Dukascopy's free historical feed (documented bi5 files, `https://datafeed.dukascopy.com/datafeed/<INSTR>/<Y>/<M-1>/<D>/<BID|ASK>_candles_min_1.bi5`;
one LZMA file per UTC day, 24-byte big-endian records time/open/close/low/high/volume). Fetched with the standard library
(`src/global_data.py`; no third-party client), cached raw in `data/global/raw/` and merged into `data/global/<INSTR>_bid.pkl` /
`_ask.pkl` (gitignored). Time stamps are UTC bar starts. **BID** minute bars for every weekday; **ASK** minute bars for every
20th weekday (a spread sample: the server delivers about 0.7 files/s, which makes the full ASK history unaffordable).

Window: the server's throughput limits the download, so it is fetched **newest first** back to **2021-01-01** (the repo's
held-out convention). Held-out = **2023-01-01 to 2026-11-30**, search (descriptive) = **2021-01-01 to 2022-12-31**; if the older
half is not complete for all six instruments when the freeze note below is written, the search window is whatever
contiguous span from 2021-01-01 is complete and the held-out window is unchanged. Rule warm-up (14 prior sessions) is taken from
the data before each window, so held-out sessions at the start of 2023 use 2022 sessions as look-back.

Day validity (fixed, applied identically to all rules, counted and reported): the date is a Monday-Friday; the 1-minute bar at
session minute 0 has volume > 0 within the first 5 minutes and at least one bar with volume > 0 in the last 5 minutes; and at
least `COVER_MIN` of the session's minutes carry volume > 0 (indices 0.60, FX 0.90). Dukascopy writes a flat zero-volume
candle for every minute with no tick, so volume > 0, not row presence, defines "traded". Invalid days are dropped (no trade,
no return, and they do not enter the look-back).

**Caveats stated up front.** (1) These are broker **CFDs**, not the cash indices: they follow the index future, trade well
outside the exchange hours, and the 09:00/08:00 "open" here is the CFD's price at that minute, **not** the exchange auction print,
so overnight/auction gaps differ from the cash index. (2) Exchange holidays and half days (e.g. 24/31 Dec, UK bank
holidays) are not removed explicitly; the CFD usually trades them thinly and the volume rule drops days with too few traded minutes.
(3) Dukascopy volume is its own tick-volume, so VWAP is a tick-volume VWAP (FX included); minutes with zero volume contribute
nothing. (4) Tokyo's lunch break is a gap in the cash market, not in the CFD; the window is continuous.
(5) The BID series is used for all signals and fills; see Costs.

## Rules (one setting each, fills at the next minute's open, flat at the session close)

Minute index m = 0.. is minutes since the session open; the bar m opens at open + m minutes. Price at "minute m" is the open
of bar m; the session close price is the close of the last bar. Decisions are made on the CLOSE of bar m and filled at the
OPEN of bar m+1 (same convention as `src/intraday.py`).

1. **Noise** (the core question; `noise_decisions` logic, session-local). lookback 14 prior valid sessions, hourly checks at
   m = 29, 89, 149, ... (30 minutes after the open, then hourly; the US live rule's 10:00, 11:00, ... 15:00 translated to the
   session clock), checks only while m < session end - 1. sigma[m] = mean over the 14 prior sessions of
   |close[m] / open[0] - 1|. upper[m] = max(open[0], previous valid session's close) x (1 + sigma[m]); lower[m] =
   min(open[0], previous close) x (1 - sigma[m]). At each check: long if close[m] > max(upper, VWAP); short if close[m] <
   min(lower, VWAP); else flat; the position is held to the next check; flat at the session close. Several round trips a day
   are possible; each pays its own cost. `check = 60, band = 1.0, VWAP on` as the live rule. Equivalence with
   `intraday.noise_decisions` is a unit test.
2. **ORB30** (opening-range breakout): range = high/low of minutes 0..29. From the bar m = 30 on until 30 minutes before the
   close, the first bar whose close is above the range high (below the low) triggers a long (short) at the next open. One
   trade a day; held to the session close; no stop.
3. **Asian-range breakout** (FX London only): range = high/low of the minutes from 00:00 to 06:59 London time of the same
   date. From 08:00 to 11:59 London, the first bar whose close is above the range high (below the low) triggers a long
   (short) at the next open. One trade a day; held to 16:00 London (exit at the open of the 16:00 bar); no stop. Days
   where that window is incomplete (< 0.90 traded minutes in 00:00-07:00 or the validity rule above) are dropped.

## Costs (from the data, 1x and 2x)

The signals and fills use the BID series, so a round trip pays exactly **one full quoted spread** (long: buy at ask = bid +
spread, sell at bid; short: sell at bid, buy back at ask). Spread per instrument = the **median of (ask open - bid open) /
bid open over the ASK-sample days at the decision minutes** (session minute 0, every check minute 29, 89, ..., and the last
minute of the session; plus 08:00 and 16:00 London for the Asian-range rule), pooled per instrument and per period (search /
held-out); reported in basis points. Cost per side = spread / 2; **1x** = that, **2x** = double (a round trip costs 2 spreads).
If an instrument has no ASK-sample minute in a period, the other period's median is used and the study says so. A trade
return = direction x (exit/entry - 1) - 2 x cost_per_side x k, k = 1 or 2. No commission, financing or slippage is added beyond
this (CFD financing is irrelevant intraday; commission would be extra, so these costs are, if anything, optimistic for retail).

## Tests and gates (held-out window only)

Daily return of a rule = the sum of that day's trade returns (net of cost); days with no trade = 0; every valid session
counts. Sharpe = mean/std (ddof 1) x sqrt(252), no risk-free deduction (repo convention).

- **Coin-flip (repo method, `coin_flip`):** 2,000 random re-timings with the same days, the same number of trades, the same
  holding times, a shuffled long/short mix; only the entry minute moves, uniform within the session. p = (1 + #sims with
  value >= the strategy's) / 2,001, with value = the sum of trade returns **net of 2x costs** (both strategy and sims pay the
  same number of round trips). One test per candidate at 2x costs.
- **Benjamini-Hochberg q** across the 14 candidate tests (held-out).
- **Session buy-and-hold** of the same instrument over the same held-out sessions: long from the session open to the session
  close every valid day, **gross, with no cost** (the strictest version of the benchmark; a version net of one round trip
  per day at 1x is reported alongside). Sharpe of daily returns.
- **US comparison:** the repo's live Noise rule (lookback 14, check 60) on SPY and QQQ with this study's held-out dates,
  1 bp per side (1x) and 2 bp (2x), computed by `intraday.noise_breakout` and quoted for context only.

**Pass (a candidate):** held-out BH q < 0.05 at 2x costs **and** the rule's held-out Sharpe at 2x costs is above the session
buy-and-hold's gross Sharpe **and** above 0. A pass whose search-window Sharpe at 2x is not positive is flagged "inconsistent
across windows" (still a pass, but not promising). No lockbox exists in this design (no free parameters); a passing rule would
go to a forward paper-test, not a lockbox.

## Descriptive readout (no gates)

Per market x rule: search Sharpe at 1x and 2x, held-out Sharpe at 1x and 2x, total return and max drawdown at 2x, trades,
average trade in bp, share of days traded, spread in bp, coin-flip p and q, yearly Sharpe at 2x, valid-day counts and drops.

## Plain-answer rule (stated now)

"Trading another session works for us" only if at least one candidate passes **and** is not flagged inconsistent; a rule that
beats buy-and-hold only at 1x, or passes the p/q gate without beating buy-and-hold, is "not shown". Any outcome is reported.
**No orders are placed by this study.**

## Practical note

Alpaca cannot trade these instruments (no FTSE/DAX/Nikkei index, no spot FX or CFDs). Anything that passed would need a
different paper broker, for example Interactive Brokers paper trading for index futures (Z, FDAX, NK) or FX. Nothing is set up.

## Execution (GitHub Actions)

The download runs in the cloud (`.github/workflows/study19.yml`, ONE job, hourly + manual, concurrency group `study19`, cache of
`data/global` restored and saved on every run) so that it does not depend on the laptop; the Dukascopy server throttles per IP,
so the job is never split across runners. `src/study19_cloud.py` downloads newest-first (16 workers, 5 attempts with exponential
backoff and jitter, drop to 4 workers if more than 10% of a batch exhausts its retries) for up to 5 hours a run. When the
held-out window is complete it writes the freeze section below, runs `src/study19.py`, fills Results and the workflow commits
`results/study19.json` and this file. **Fallback (stated now):** if the held-out window is still incomplete 24 hours after the
first cloud run, the held-out window becomes the contiguous span present for all six instruments (at least 2024-12-01..2026-11-30)
and a dated amendment, with the lower statistical power stated plainly, is written into the freeze section **before** any rule
runs. The held-out verdict does not wait for the search years; those columns are filled in when the 2021-2022 files arrive.

## Deliverables

`src/global_data.py` (downloader, bi5 parser, cache), `src/study19_cloud.py` + `.github/workflows/study19.yml` (resumable cloud run), `src/study19.py` (re-runnable analysis, writes `results/study19.json`),
`tests/test_study19.py` (session windows incl. DST, opening range, cost model, Noise equivalence, bi5 parsing), `data/global/`
in `.gitignore`.

## Addendum A: data freeze (written after the download, before any rule was run)

<!-- FREEZE -->
Frozen 2026-12-03 07:54 UTC, by `src/study19_cloud.py` (run locally on the Mac after the cloud run was paused), **before any rule was run**. 10322 raw files cached.

**Amendment (option 2 of the plan, dated 2026-12-03 07:54 UTC).** The full held-out window 2023-01-01..2026-11-30 was still incomplete 24 h after the first cloud run (the Dukascopy server throttles to well under 1 file/s). The held-out window is therefore **2023-07-28 .. 2026-11-30**, the contiguous span present for all six instruments (at least 2024-12-01..2026-11-30, as pre-agreed); the search window is 2021-01-01 to the day before it, where files exist. Rules, costs, gates and the pass rule are unchanged. **Statistical power is lower:** about 3 years of sessions instead of 3.9, so Sharpe estimates carry a standard error near 0.7 and only large effects can pass.

**Run order.** Parameters are fixed, so the held-out verdict is run as soon as its window is complete; the search-year columns are filled in afterwards, when the older files (2021-2022) have arrived (`final: true` in `results/study19.json`). The search columns are descriptive and never feed a gate.

**Download.** Newest first, `STUDY19_WORKERS=16`, 40 s timeout, at most 5 attempts per file with exponential backoff + jitter; drops to 4 workers if more than 10% of a batch exhausts its retries. Sunday files are fetched for EURUSD/GBPUSD (Monday's 00:00 London is Sunday 23:00 UTC in summer).

| Market | first..last valid session | weekdays | valid | dropped | held-out sessions | search sessions | spread bp (search / held-out) | ASK-sample minutes (search / held-out) |
|---|---|---|---|---|---|---|---|---|
| FTSE | 2021-01-04..2026-11-30 | 1542 | 1504 | 38 | 857 | 633 | 1.57 / 1.22 | 290 / 430 |
| DAX | 2014-01-02..2026-11-30 | 3369 | 1554 | 1815 | 861 | 657 | 0.90 / 0.63 | 330 / 430 |
| N225 | 2021-01-04..2026-11-30 | 1542 | 1506 | 36 | 856 | 636 | 2.49 / 1.72 | 256 / 336 |
| EURUSD-L | 2021-01-04..2026-11-30 | 1542 | 1526 | 16 | 866 | 646 | 0.27 / 0.19 | 374 / 473 |
| GBPUSD-L | 2021-01-04..2026-11-30 | 1542 | 1528 | 14 | 866 | 648 | 0.67 / 0.52 | 374 / 473 |
| USDJPY-T | 2021-01-04..2026-11-30 | 1542 | 1523 | 19 | 865 | 644 | 0.44 / 0.38 | 272 / 344 |
<!-- /FREEZE -->

## Results

<!-- RESULTS -->
Generated 2026-12-03T07:55:58.777604+00:00 by `src/study19.py`. Windows: search 2021-01-01..2023-07-27 (**incomplete**: older files still downloading, search columns will be refreshed), held-out 2023-07-28..2026-11-30.

- Study 19: does trading the London, Frankfurt or Tokyo session earn money? (CFD/FX minute data from Dukascopy; costs = the real quoted spread, 1x and 2x.)
- Candidates passing the pre-registered gate (held-out BH q < 0.05 at 2x costs AND 2x Sharpe above buy-and-hold AND above 0): none.
- 14 candidates tested on 2023-07-28 .. 2026-11-30; search window 2021-01-01 .. 2023-07-27 is descriptive (no parameters were tuned).
- Alpaca cannot trade these instruments; anything that passed would need another paper broker (e.g. Interactive Brokers paper).

| Market | Rule | Search Sh 1x / 2x | Held-out Sh 1x / 2x | B&H gross Sh | Trades | Spread bp | Coin-flip p | BH q | Verdict |
|---|---|---|---|---|---|---|---|---|---|
| FTSE | noise | -0.39 / -0.85 | -0.65 / -1.12 | 0.54 | 663 | 1.22 | 0.624 | 0.873 | not shown |
| FTSE | orb | -0.02 / -0.41 | -0.88 / -1.27 | 0.54 | 853 | 1.22 | 0.816 | 0.879 | not shown |
| DAX | noise | 0.38 / 0.15 | 0.53 / 0.31 | 0.23 | 710 | 0.63 | 0.138 | 0.563 | not shown |
| DAX | orb | 1.02 / 0.85 | -0.15 / -0.30 | 0.23 | 854 | 0.63 | 0.504 | 0.873 | not shown |
| N225 | noise | -0.84 / -1.57 | -0.59 / -1.00 | -0.09 | 515 | 1.72 | 0.607 | 0.873 | not shown |
| N225 | orb | -0.60 / -1.22 | -0.79 / -1.14 | -0.09 | 837 | 1.72 | 0.770 | 0.879 | not shown |
| EURUSD-L | noise | -0.33 / -0.51 | -0.26 / -0.41 | 0.07 | 758 | 0.19 | 0.555 | 0.873 | not shown |
| EURUSD-L | orb | -0.23 / -0.34 | 0.45 / 0.35 | 0.07 | 866 | 0.19 | 0.161 | 0.563 | not shown |
| EURUSD-L | asian | -0.13 / -0.24 | 0.09 / -0.01 | 0.07 | 789 | 0.19 | 0.381 | 0.873 | not shown |
| GBPUSD-L | noise | 0.03 / -0.34 | -0.89 / -1.30 | 0.40 | 760 | 0.52 | 0.788 | 0.879 | not shown |
| GBPUSD-L | orb | 0.21 / -0.02 | -0.08 / -0.34 | 0.40 | 866 | 0.52 | 0.360 | 0.873 | not shown |
| GBPUSD-L | asian | -0.33 / -0.54 | -1.04 / -1.30 | 0.40 | 821 | 0.52 | 0.928 | 0.928 | not shown |
| USDJPY-T | noise | -0.97 / -1.29 | 0.64 / 0.43 | -0.25 | 471 | 0.38 | 0.106 | 0.563 | not shown |
| USDJPY-T | orb | -0.39 / -0.64 | 0.32 / 0.09 | -0.25 | 861 | 0.38 | 0.151 | 0.563 | not shown |

US reference (live Noise rule, context only): {"SPY": {"search": {"sharpe_1x": 1.2028205606608433, "sharpe_2x": 0.7223466386597048, "trades": 425, "intraday_bh_gross_sharpe": 0.6210672917165798}, "held": {"sharpe_1x": -0.42436779139517045, "sharpe_2x": -1.1015148332972389, "trades": 555, "intraday_bh_gross_sharpe": 0.2572220121074096}}, "QQQ": {"search": {"sharpe_1x": 1.9729599022511926, "sharpe_2x": 1.5967291584585193, "trades": 421, "intraday_bh_gross_sharpe": 0.5466084771939854}, "held": {"sharpe_1x": 0.9291426105245142, "sharpe_2x": 0.5301256613774252, "trades": 516, "intraday_bh_gross_sharpe": 0.16258706590740823}}}

Alpaca cannot trade these instruments; anything that passed would need another paper broker (e.g. Interactive Brokers paper).
<!-- /RESULTS -->
