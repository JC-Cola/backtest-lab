# Study 35: FTMO 2-Step odds of the live Intraday book

Generated 2026-12-18 15:00 UTC by `src/study35_ftmo_book.py` (pre-registration: `BacktestVault/Studies/Study 35 - FTMO odds of the live Intraday book.md`). Research only.

## Verdict

**Pass bar NOT met.** Book held-out P60 14.2% (bar >= 25%: False), noise alone 6.2% (book higher: True), book fail-daily 51.9% (bar <= 20%: False).

## Held-out (start days 2021-01-04 to 2026-09-04), each arm at its search-chosen size, crypto financing 10%/yr, 2x costs

| arm | size L | P30 | P60 | P120 | P250 | median days | fail daily | fail max | unfinished |
|---|---|---|---|---|---|---|---|---|---|
| book | 3 | 3.9% | 14.2% | 26.0% | 31.1% | 65 | 51.9% | 16.7% | 0.3% |
| noise | 6 | 2.5% | 6.2% | 11.9% | 12.3% | 60 | 68.0% | 19.4% | 0.3% |
| crypto | 6 | 9.4% | 14.4% | 14.5% | 14.5% | 25 | 77.5% | 7.9% | 0.0% |

Days are calendar days (all arms on one daily calendar). Start days overlap: these are not the odds of one paid attempt.

## Size choice (search starts 2019-09-01 to 2020-11-01, P60 by size)

| arm | L=1 | L=2 | L=3 | L=4 | L=6 | chosen |
|---|---|---|---|---|---|---|
| book | 0.0% | 0.0% | 29.0% | 28.5% | 17.1% | 3 |
| noise | 0.0% | 0.0% | 0.9% | 3.0% | 10.5% | 6 |
| crypto | 0.0% | 0.2% | 10.7% | 24.1% | 34.1% | 6 |

## Crypto financing sensitivity (held-out, at the headline's chosen size)

| arm | size L | P30 | P60 | P120 | P250 | median days | fail daily | fail max | unfinished |
|---|---|---|---|---|---|---|---|---|---|
| book_fin0 | 3 | 4.3% | 14.8% | 27.0% | 31.5% | 63 | 51.3% | 16.9% | 0.3% |
| crypto_fin0 | 6 | 10.6% | 15.6% | 15.7% | 15.7% | 23 | 77.5% | 6.7% | 0.0% |
| book_fin10 | 3 | 3.9% | 14.2% | 26.0% | 31.1% | 65 | 51.9% | 16.7% | 0.3% |
| crypto_fin10 | 6 | 9.4% | 14.4% | 14.5% | 14.5% | 25 | 77.5% | 7.9% | 0.0% |
| book_fin25 | 3 | 3.3% | 12.7% | 24.2% | 30.3% | 68 | 52.2% | 17.1% | 0.3% |
| crypto_fin25 | 6 | 8.4% | 13.2% | 13.3% | 13.3% | 24 | 77.7% | 9.0% | 0.0% |

## All sizes on held-out (transparency only: NOT used for the choice)

| arm | size L | P30 | P60 | P120 | P250 | median days | fail daily | fail max | unfinished |
|---|---|---|---|---|---|---|---|---|---|
| book | 1 | 0.0% | 0.0% | 0.4% | 15.9% | 258 | 0.0% | 1.3% | 62.5% |
| book | 2 | 0.6% | 5.1% | 21.8% | 39.7% | 115 | 26.4% | 23.6% | 9.1% |
| book | 3 | 3.9% | 14.2% | 26.0% | 31.1% | 65 | 51.9% | 16.7% | 0.3% |
| book | 4 | 4.6% | 9.6% | 11.6% | 11.6% | 34 | 80.9% | 7.4% | 0.0% |
| book | 6 | 6.8% | 7.9% | 7.9% | 7.9% | 20 | 89.4% | 2.7% | 0.0% |
| noise | 1 | 0.0% | 0.0% | 0.0% | 0.0% | 363 | 0.0% | 0.0% | 91.0% |
| noise | 2 | 0.2% | 0.5% | 2.3% | 22.2% | 199 | 13.5% | 18.1% | 42.5% |
| noise | 3 | 0.0% | 0.5% | 8.0% | 19.9% | 140 | 28.2% | 32.5% | 17.0% |
| noise | 4 | 0.4% | 3.0% | 14.1% | 19.0% | 101 | 43.1% | 32.1% | 5.8% |
| noise | 6 | 2.5% | 6.2% | 11.9% | 12.3% | 60 | 68.0% | 19.4% | 0.3% |
| crypto | 1 | 0.0% | 0.0% | 0.0% | 8.5% | 224 | 0.0% | 0.0% | 86.7% |
| crypto | 2 | 0.6% | 4.3% | 13.1% | 21.1% | 127 | 12.2% | 15.6% | 44.8% |
| crypto | 3 | 3.0% | 12.4% | 21.9% | 27.6% | 66 | 33.9% | 18.1% | 19.9% |
| crypto | 4 | 8.1% | 17.5% | 27.5% | 34.4% | 59 | 46.3% | 16.3% | 2.9% |
| crypto | 6 | 9.4% | 14.4% | 14.5% | 14.5% | 25 | 77.5% | 7.9% | 0.0% |

## Data and approximations

- Calendar 2019-09-01 to 2026-11-03 (2621 days, 1803 NYSE sessions); held-out starts end 60 days before the data end so P60 is always observable (Study 24 convention); later outcomes are censored as unfinished.
- FTMO's day runs midnight to midnight CE(S)T; here crypto uses the UTC day and the noise band its NY session inside that UTC day.
- Lows add across sleeves and coins (conservative). Crypto costs and financing come off the day's low as well as its close.
- SOL closes start 2020-08-11; the /3 per-coin weights apply always (SOL weight 0 until it has 61 closes, first long 2020-11-17).
- Crypto rebalances every day to target (the live 2% no-trade band is not modelled: slightly more cost than live).
- The live noise band's 3% daily stop and 12% kill switch are not modelled (as in Study 24).
- Kline gaps filled with the close: {'BTC': 0, 'ETH': 0, 'SOL': 0}; kline close vs study-28 close max rel. diff: {'BTC': 0.0, 'ETH': 0.0, 'SOL': 0.0}.
- Mean crypto weight held on the held-out window at L=1: 8.2% of equity.

## Correction: live daily stop included (missed in the first run)

Added after the first run at the coordinator's request; the tables above remain the pre-registered result. The noise band's live risk stops (src/live_noise.py: 3% daily stop vs the day's starting equity, 12% kill switch vs peak, both on ACCOUNT equity = noise + crypto at size L) are checked at each live run (10:00..15:00 hourly and 15:55 NY); a stop flattens the noise band at the next minute's open and ends its trading for the day (kill: for the rest of the phase). Crypto is never stopped; its value at a check is approximated pro rata from its daily close-to-close P&L. Between checks the day's low counts fully. Same procedure: size on the search starts by P60 (ties smaller), held-out report, crypto financing 10%/yr.

**Pass bar NOT met** with the stop: book P60 14.2% (>= 25%: False), noise alone 6.3% (book higher: True), book fail-daily 38.2% (<= 20%: False).

| arm | size L | P30 | P60 | P120 | P250 | median days | fail daily | fail max | unfinished |
|---|---|---|---|---|---|---|---|---|---|
| book (live stop) | 3 | 3.9% | 14.2% | 26.0% | 31.1% | 65 | 38.2% | 25.7% | 4.9% |
| noise (live stop) | 6 | 2.6% | 6.3% | 10.4% | 10.8% | 53 | 47.1% | 25.7% | 16.3% |

| arm | search P60 L=1 | search P60 L=2 | search P60 L=3 | search P60 L=4 | search P60 L=6 | chosen | held-out stop events at chosen size |
|---|---|---|---|---|---|---|---|
| book | 0.0% | 0.0% | 29.0% | 28.5% | 17.1% | 3 | {'daily_stop': 1757, 'kill': 392} |
| noise | 0.0% | 0.0% | 0.9% | 3.0% | 10.5% | 6 | {'daily_stop': 2342, 'kill': 501} |

All sizes on held-out with the stop (NOT used for the choice):

| arm | size L | P30 | P60 | P120 | P250 | median days | fail daily | fail max | unfinished |
|---|---|---|---|---|---|---|---|---|---|
| book (live stop) | 1 | 0.0% | 0.0% | 0.4% | 15.9% | 258 | 0.0% | 1.3% | 62.5% |
| book (live stop) | 2 | 0.6% | 5.1% | 21.8% | 39.5% | 120 | 19.7% | 26.3% | 10.9% |
| book (live stop) | 3 | 3.9% | 14.2% | 26.0% | 31.1% | 65 | 38.2% | 25.7% | 4.9% |
| book (live stop) | 4 | 4.6% | 9.6% | 11.5% | 11.5% | 34 | 75.8% | 12.7% | 0.0% |
| book (live stop) | 6 | 6.8% | 8.0% | 8.0% | 8.0% | 20 | 87.4% | 4.6% | 0.0% |
| noise (live stop) | 1 | 0.0% | 0.0% | 0.0% | 0.0% | 363 | 0.0% | 0.0% | 91.0% |
| noise (live stop) | 2 | 0.2% | 0.5% | 2.5% | 21.9% | 214 | 0.0% | 15.4% | 52.9% |
| noise (live stop) | 3 | 0.0% | 0.5% | 8.0% | 18.1% | 126 | 10.8% | 31.9% | 39.3% |
| noise (live stop) | 4 | 0.8% | 3.5% | 11.9% | 16.3% | 99 | 37.3% | 24.9% | 21.4% |
| noise (live stop) | 6 | 2.6% | 6.3% | 10.4% | 10.8% | 53 | 47.1% | 25.7% | 16.3% |

Stop events (count over all held-out replays, by size): book L=1: {}; book L=2: {'daily_stop': 682, 'kill': 308}; book L=3: {'daily_stop': 1757, 'kill': 392}; book L=4: {'daily_stop': 1698, 'kill': 170}; book L=6: {'daily_stop': 1670, 'kill': 121}; noise L=1: {}; noise L=2: {'daily_stop': 778, 'kill': 144}; noise L=3: {'daily_stop': 1662, 'kill': 827}; noise L=4: {'daily_stop': 1767, 'kill': 471}; noise L=6: {'daily_stop': 2342, 'kill': 501}
