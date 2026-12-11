# Study 24: a second engine for the FTMO book - gold, silver and oil intraday (pre-registered 2026-12-10)

## Question
The noise band alone trades SPY/QQQ only and passes FTMO slowly. FTMO also offers gold (XAUUSD), silver (XAGUSD) and US oil (USOIL).
Do two published intraday rules, never tested in this lab on these markets, earn money there after costs - and does adding the ones
that do make the FTMO book pass faster than the noise band alone?

## Markets and data
GLD (gold), SLV (silver), USO (oil) as stand-ins for the FTMO CFDs, regular session 09:30-16:00 ET, 1-minute SIP bars from Alpaca
(free plan, data older than 15 min), 2016-01-04 .. 2026-11-30. Costs: the lab's ETF cost per side (1x) and 2x.

## Rules (literature parameters, no tuning)
- R1 Noise band: the LIVE rule exactly (14-session sigma, VWAP condition, hourly checks 10:00-15:00, flat 15:55).
- R2 Market intraday momentum (Gao, Han, Li & Zhou 2018; Baltussen, Da, Lammers & Martens 2021): at 15:30 take the sign of the
  return from the previous close to 15:30; hold that side from 15:30 to 15:59. No trade if |return| < 0.1 bp.
6 tests = 2 rules x 3 markets.

## Windows
Search window 2016-01-04 .. 2020-12-31: descriptive only (no parameters are chosen). Held-out 2021-01-04 .. 2026-11-30.

## Member gate (held-out, 2x costs)
Sharpe > 0 AND BH q < 0.10 across the 6 tests (one-sided stationary bootstrap of daily returns, mean block 5 days, 10,000 draws)
AND Sharpe at 1x costs > 0.

## Book gate
Book = live noise band SPY+QQQ (50/50) plus every member that passed, equal risk (each sleeve scaled to the noise band's held-out
daily volatility estimated on the SEARCH window). FTMO 2-Step replay (src/ftmo.py rules; sizes 1,2,3,4,6) from every held-out start
day. The book counts as better if its best-size P60 (passes both phases within 60 trading days, 2x costs) beats the noise band's
best-size P60 with a one-sided paired block-bootstrap p < 0.05 (21-start-day blocks, 10,000 draws). Best size per arm is chosen on
the search window, not the held-out.

## Cautions
ETFs trade 6.5 h; the CFDs trade ~23 h, with their own spreads and swaps. Nothing changes in live trading without Josh's OK.
