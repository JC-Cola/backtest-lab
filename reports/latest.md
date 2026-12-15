<!-- pl: intraday=-38.54 qlib=-332.97 ta=10.2 -->
# Trading report 2026-12-15 (Tuesday)

All times are New York time. Paper money only. Live paper accounts: Intraday (strategy: Noise band), qlib, TradingAgents; the news shadow test and the FinRL shadow account are simulated (no orders). The long-term account was retired 2026-11-09; day-trader-skill and Pelosi were retired 2026-11-23.

## All accounts

| Account | Value now | Today | Since start |
|---|---|---|---|
| Intraday | $26,059.15 | -$38.54 (-0.15%) | +$1,059.15 (+4.24%) |
| qlib | $24,232.83 | -$332.97 (-1.36%) | -$767.17 (-3.07%) |
| TradingAgents | $23,128.53 | +$10.20 (+0.04%) | -$1,871.47 (-7.49%) |
| **Total** | **$73,420.51** | -$361.31 | -$1,579.49 |
| News trader (shadow, momentum-1d) | $26,058.33 | +$316.72 (+1.23%) | +$1,058.33 (+4.23%) |
| News trader (shadow, llm-5d) | $25,111.13 | +$18.85 (+0.08%) | +$111.13 (+0.44%) |
| News trader (shadow, learned) | $25,124.89 | +$58.46 (+0.23%) | +$124.89 (+0.50%) |
| News trader (shadow, llm_mem-5d) | $25,048.28 | -$17.32 (-0.07%) | +$48.28 (+0.19%) |
| FinRL (shadow) | $23,201.18 | n/a | -$1,798.82 (-7.20%) |
| Noise band shadow (live_sim, simulated) | $25,101.51 | -$42.35 (-0.17%) | +$101.51 (+0.41%) |
| Noise band shadow (ewm_h10, simulated) | $25,052.15 | -$61.96 (-0.25%) | +$52.15 (+0.21%) |
| Noise band shadow (ewm_h3, simulated) | $25,063.31 | -$61.96 (-0.25%) | +$63.31 (+0.25%) |

## 1. Intraday

- Value now: **$26,059.15**
- Change today: -$38.54 (-0.15%)
- Since the $25,000.00 start: +$1,059.15 (+4.24%)
- Cash: $26,059.15
- Open positions: none
- Report card (29 days to 2026-12-15): CAGR +43.4%, Sharpe 3.47, Sortino 10.41, max drawdown -1.0%, win days 44%, vol 10.6%, beta -0.17

### Strategies

| Strategy | Status | Symbols | Since | Trades | Realized P/L | Win rate | Open |
|---|---|---|---|---|---|---|---|
| Noise band | live | SPY+QQQ | 2026-11-04 | 82 | +$1,067.99 | 56% | flat |
| **All strategies** | | | | 82 | +$1,067.99 | 56% | flat |

Realized P/L of the strategies adds up to the account's +$1,068.00.

### Trades today

| Time (NY) | Symbol | Side | Qty | Avg fill | Why |
|---|---|---|---|---|---|
| 11:01 | SPY | sell | 18 | $693.96 | short: price 693.66 vs upper 703.92, lower 694.81, VWAP 697.32 |
| 13:02 | SPY | buy | 18 | $693.91 | flat: price 693.67 vs upper 705.92, lower 692.81, VWAP 696.25 |
| 14:02 | SPY | sell | 18 | $691.52 | short: price 691.9 vs upper 705.76, lower 692.97, VWAP 695.77 |
| 15:02 | SPY | buy | 18 | $693.71 | flat: price 693.97 vs upper 705.88, lower 692.86, VWAP 695.35 |

### Intraday checks today

| Time (NY) | Symbol | Decision | Price | Upper | Lower | VWAP |
|---|---|---|---|---|---|---|
| 10:01 | SPY | flat | 698.25 | 703.45 | 695.27 | 699.65 |
| 10:01 | QQQ | flat | 634.7 | 641.19 | 628.64 | 636.07 |
| 11:01 | SPY | short | 693.66 | 703.92 | 694.81 | 697.32 |
| 11:01 | QQQ | flat | 631.54 | 642.15 | 627.69 | 634.11 |
| 12:02 | SPY | short | 694.76 | 703.72 | 695.0 | 696.81 |
| 12:02 | QQQ | flat | 634.24 | 641.7 | 628.14 | 634.13 |
| 13:02 | SPY | flat | 693.67 | 705.92 | 692.81 | 696.25 |
| 13:02 | QQQ | flat | 633.5 | 643.68 | 626.17 | 633.95 |
| 14:02 | SPY | short | 691.9 | 705.76 | 692.97 | 695.77 |
| 14:02 | QQQ | flat | 630.8 | 643.69 | 626.16 | 633.71 |
| 15:02 | SPY | flat | 693.97 | 705.88 | 692.86 | 695.35 |
| 15:02 | QQQ | flat | 632.43 | 644.11 | 625.75 | 633.55 |

## 2. qlib

- Value now: **$24,232.83**
- Change today: -$332.97 (-1.36%)
- Since the $25,000.00 start: -$767.17 (-3.07%)
- Cash: $3,138.84

| Symbol | Qty | Entry | Now | P/L |
|---|---|---|---|---|
| ACN | 2 | $230.78 | $227.78 | -$5.99 |
| ADM | 6 | $65.67 | $60.69 | -$29.85 |
| ADSK | 2 | $240.75 | $216.66 | -$48.18 |
| ALB | 6 | $79.00 | $76.77 | -$13.38 |
| ALLE | 2 | $186.37 | $178.79 | -$15.16 |
| ALNY | 2 | $169.15 | $166.30 | -$5.70 |
| AMAT | 1 | $333.41 | $291.00 | -$42.41 |
| AON | 1 | $322.55 | $314.13 | -$8.42 |
| AOS | 7 | $65.94 | $60.91 | -$35.24 |
| APA | 11 | $44.45 | $38.00 | -$70.95 |
| APP | 1 | $432.00 | $432.70 | +$0.70 |
| ARE | 12 | $37.74 | $39.35 | +$19.32 |
| BA | 3 | $164.62 | $150.17 | -$43.35 |
| BE | 2 | $178.78 | $178.25 | -$1.06 |
| BG | 5 | $94.83 | $86.28 | -$42.73 |
| BKR | 10 | $48.40 | $43.78 | -$46.15 |
| CBOE | 1 | $354.50 | $373.74 | +$19.24 |
| CDNS | 1 | $287.96 | $307.00 | +$19.04 |
| COIN | 4 | $114.23 | $90.20 | -$96.12 |
| CRM | 2 | $166.35 | $160.00 | -$12.70 |
| CRWV | 10 | $46.47 | $41.08 | -$53.85 |
| DASH | 2 | $155.80 | $167.88 | +$24.16 |
| DLTR | 3 | $143.74 | $142.50 | -$3.73 |
| EIX | 7 | $61.83 | $63.33 | +$10.53 |
| FCX | 9 | $48.68 | $47.90 | -$7.04 |
| FDS | 1 | $312.00 | $291.32 | -$20.68 |
| FICO | 1 | $674.67 | $620.56 | -$54.11 |
| FISV | 9 | $61.57 | $46.87 | -$132.30 |
| GDDY | 4 | $101.00 | $100.36 | -$2.56 |
| GEHC | 6 | $76.99 | $75.92 | -$6.42 |
| GOOG | 1 | $276.58 | $259.20 | -$17.38 |
| HAS | 4 | $108.90 | $116.12 | +$28.88 |
| IBKR | 6 | $77.70 | $75.40 | -$13.83 |
| JKHY | 3 | $164.32 | $145.19 | -$57.39 |
| KDP | 13 | $34.34 | $32.36 | -$25.74 |
| LYB | 9 | $53.88 | $46.64 | -$65.18 |
| MGM | 15 | $33.07 | $32.64 | -$6.49 |
| MPC | 1 | $362.50 | $335.30 | -$27.20 |
| MRNA | 2 | $243.81 | $218.20 | -$51.21 |
| NCLH | 26 | $18.73 | $17.79 | -$24.33 |
| NOW | 5 | $82.82 | $77.05 | -$28.86 |
| OMC | 5 | $90.25 | $87.65 | -$13.00 |
| QCOM | 3 | $159.41 | $146.25 | -$39.49 |
| RCL | 1 | $316.93 | $311.50 | -$5.43 |
| RVTY | 3 | $151.76 | $146.94 | -$14.45 |
| SKYD | 61 | $6.35 | $7.77 | +$86.90 |
| SNPS | 1 | $444.00 | $448.47 | +$4.47 |
| TMO | 1 | $692.24 | $662.67 | -$29.57 |
| TPL | 1 | $261.21 | $256.61 | -$4.60 |
| TRI | 4 | $107.49 | $99.50 | -$31.97 |
- Includes split correction +$628.67 (SNDK, Alpaca paper bug)
- Report card (20 days to 2026-12-14): CAGR -40.8%, Sharpe -0.85, Sortino -1.20, max drawdown -12.6%, win days 35%, vol 48.5%, beta 1.52
- Holding 50 picks; last rebalance on 2026-12-14 data (11 orders queued)

### Trades today

| Time (NY) | Symbol | Side | Qty | Avg fill | Why |
|---|---|---|---|---|---|
| 09:30 | SKYD | sell | 16 | $7.77 | rebalance: out |
| 09:30 | MOS | sell | 23 | $20.87 | rebalance: out |
| 09:30 | APP | buy | 1 | $432.00 | rebalance: in |
| 09:31 | TXN | sell | 1 | $266.48 | rebalance: out |
| 09:31 | GEHC | buy | 6 | $76.99 | rebalance: in |
| 09:31 | ALNY | buy | 2 | $169.15 | rebalance: in |
| 09:31 | BIIB | sell | 1 | $296.91 | rebalance: out |
| 09:32 | WST | sell | 1 | $363.90 | rebalance: out |
| 09:33 | FCX | buy | 9 | $48.68 | rebalance: in |
| 09:33 | GIS | sell | 15 | $31.35 | rebalance: out |
| 09:33 | ACN | buy | 2 | $230.78 | rebalance: in |

## 3. TradingAgents

- Value now: **$23,128.53**
- Change today: +$10.20 (+0.04%)
- Since the $25,000.00 start: -$1,871.47 (-7.49%)
- Cash: $27,323.53

| Symbol | Qty | Entry | Now | P/L |
|---|---|---|---|---|
| BMY | -21 | $54.26 | $53.52 | +$15.47 |
| HBAN | -183 | $12.84 | $12.69 | +$28.93 |
| NVDA | 17 | $128.53 | $119.02 | -$161.60 |
| QQQ | -3 | $634.52 | $627.89 | +$19.89 |
| SHOP | 7 | $163.07 | $168.41 | +$37.38 |
| SPY | -3 | $705.38 | $689.42 | +$47.88 |
- Report card (24 days to 2026-12-14): CAGR -56.6%, Sharpe -7.94, Sortino -8.14, max drawdown -8.6%, win days 25%, vol 10.4%, beta 0.21

### Decisions today

None.

### Trades today

| Time (NY) | Symbol | Side | Qty | Avg fill | Why |
|---|---|---|---|---|---|
| 09:32 | PRU | sell | 21 | $105.85 | Exit: dropped off tonight's watchlist: position closed at the next open |
| 09:33 | BMY | sell | 21 | $54.26 | Underweight: Maintain a defensive, reduced exposure position of 0.5x standard allocation. |
| 09:35 | MET | sell | 25 | $87.63 | Exit: dropped off tonight's watchlist: position closed at the next open |

### Plans, stops and scale-ins

- MET: position closed
- PRU: position closed

| Symbol | Side | Stop | Target | Pending scale-ins |
|---|---|---|---|---|
| BMY | short | none | none | none |
| HBAN | short | none | none | none |
| NVDA | long | $112.55 | none | none |
| QQQ | short | none | none | none |
| SHOP | long | $141.80 | none | none |
| SPY | short | none | none | none |

## 4. News shadow test

- Shocks today: 13: ORCL +10.0%, PFE -4.8%, EQT -4.6%, JKHY -5.4%, ULTA -5.1%, EQIX +4.3%, INCY -4.8%, UBER -4.3%, NVR -5.1%, MAR -2.8%

| Rule | Closed trades | Avg % per trade |
|---|---|---|
| llm | 58 | -0.72% |
| momentum | 370 | -0.10% |
| reversal | 370 | -0.10% |

## Problems

None.

## Research

- **Intraday agent, last session:** 1 rounds x 10 ideas with the evolution proposer in 21s. Best deflated reward went from 0.001 to 0.001. Held-out shots this session: 0 (5 of 5 this month). Strategies passing the held-out test (BH across all 8 shots ever): 0.
- **Claude CLI cost:** not reported in these notes
- **Candidates awaiting approval:** None yet.
