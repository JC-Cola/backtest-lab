<!-- pl: intraday=-14.32 qlib=-62.17 ta=-170.01 -->
# Trading report 2026-12-11 (Friday)

All times are New York time. Paper money only. Live paper accounts: Intraday (strategy: Noise band), qlib, TradingAgents; the news shadow test and the FinRL shadow account are simulated (no orders). The long-term account was retired 2026-11-09; day-trader-skill and Pelosi were retired 2026-11-23.

## All accounts

| Account | Value now | Today | Since start |
|---|---|---|---|
| Intraday | $26,212.51 | -$14.32 (-0.05%) | +$1,212.51 (+4.85%) |
| qlib | $24,708.99 | -$62.17 (-0.25%) | -$291.01 (-1.16%) |
| TradingAgents | $23,127.70 | -$170.01 (-0.73%) | -$1,872.30 (-7.49%) |
| **Total** | **$74,049.20** | -$246.50 | -$950.80 |
| News trader (shadow, momentum-1d) | $25,685.15 | +$338.92 (+1.34%) | +$685.15 (+2.74%) |
| News trader (shadow, llm-5d) | $24,856.36 | -$45.12 (-0.18%) | -$143.64 (-0.57%) |
| News trader (shadow, learned) | $25,024.71 | -$54.19 (-0.22%) | +$24.71 (+0.10%) |
| News trader (shadow, llm_mem-5d) | $24,993.66 | -$51.98 (-0.21%) | -$6.34 (-0.03%) |
| FinRL (shadow) | $23,664.35 | n/a | -$1,335.65 (-5.34%) |
| Noise band shadow (live_sim, simulated) | $25,249.56 | -$23.07 (-0.09%) | +$249.56 (+1.00%) |
| Noise band shadow (ewm_h10, simulated) | $25,219.81 | -$23.08 (-0.09%) | +$219.81 (+0.88%) |
| Noise band shadow (ewm_h3, simulated) | $25,178.27 | -$23.55 (-0.09%) | +$178.27 (+0.71%) |

## 1. Intraday

- Value now: **$26,212.51**
- Change today: -$14.32 (-0.05%)
- Since the $25,000.00 start: +$1,212.51 (+4.85%)
- Cash: $26,212.51
- Open positions: none
- Report card (27 days to 2026-12-11): CAGR +55.6%, Sharpe 4.16, Sortino 13.32, max drawdown -1.0%, win days 50%, vol 10.8%, beta -0.18

### Strategies

| Strategy | Status | Symbols | Since | Trades | Realized P/L | Win rate | Open |
|---|---|---|---|---|---|---|---|
| Noise band | live | SPY+QQQ | 2026-11-04 | 69 | +$1,220.28 | 59% | flat |
| **All strategies** | | | | 69 | +$1,220.28 | 59% | flat |

Realized P/L of the strategies adds up to the account's +$1,220.28.

### Trades today

| Time (NY) | Symbol | Side | Qty | Avg fill | Why |
|---|---|---|---|---|---|
| 11:02 | SPY | buy | 18 | $707.91 | long: price 708.11 vs upper 706.44, lower 699.89, VWAP 704.81 |
| 11:02 | QQQ | buy | 20 | $640.00 | long: price 640.52 vs upper 638.56, lower 627.66, VWAP 636.05 |
| 15:02 | SPY | sell | 18 | $706.66 | flat: price 706.92 vs upper 708.76, lower 697.56, VWAP 707.63 |
| 15:02 | QQQ | sell | 20 | $640.40 | flat: price 640.62 vs upper 641.1, lower 625.12, VWAP 639.56 |

### Intraday checks today

| Time (NY) | Symbol | Decision | Price | Upper | Lower | VWAP |
|---|---|---|---|---|---|---|
| 10:02 | SPY | flat | 702.73 | 705.57 | 700.76 | 703.58 |
| 10:02 | QQQ | flat | 633.0 | 636.71 | 629.5 | 633.94 |
| 11:02 | SPY | long | 708.11 | 706.44 | 699.89 | 704.81 |
| 11:02 | QQQ | long | 640.52 | 638.56 | 627.66 | 636.05 |
| 12:02 | SPY | long | 708.77 | 706.12 | 700.2 | 706.59 |
| 12:02 | QQQ | long | 641.94 | 638.3 | 627.92 | 637.98 |
| 13:02 | SPY | long | 709.49 | 708.15 | 698.17 | 707.24 |
| 13:02 | QQQ | long | 643.38 | 639.95 | 626.27 | 638.76 |
| 14:02 | SPY | long | 708.8 | 708.2 | 698.12 | 707.52 |
| 14:02 | QQQ | long | 642.54 | 640.22 | 626.01 | 639.17 |
| 15:02 | SPY | flat | 706.92 | 708.76 | 697.56 | 707.63 |
| 15:02 | QQQ | flat | 640.62 | 641.1 | 625.12 | 639.56 |

## 2. qlib

- Value now: **$24,708.99**
- Change today: -$62.17 (-0.25%)
- Since the $25,000.00 start: -$291.01 (-1.16%)
- Cash: $3,184.37

| Symbol | Qty | Entry | Now | P/L |
|---|---|---|---|---|
| ADM | 6 | $65.67 | $61.86 | -$22.83 |
| ADSK | 2 | $240.75 | $229.44 | -$22.61 |
| ALAB | 2 | $187.56 | $187.25 | -$0.63 |
| ALB | 6 | $79.00 | $78.61 | -$2.34 |
| ALLE | 2 | $186.37 | $186.15 | -$0.44 |
| AMAT | 1 | $333.41 | $309.74 | -$23.67 |
| AMD | 1 | $421.79 | $419.90 | -$1.89 |
| AON | 1 | $322.55 | $321.61 | -$0.94 |
| AOS | 7 | $65.94 | $64.28 | -$11.65 |
| APA | 11 | $44.45 | $40.02 | -$48.77 |
| ARE | 12 | $37.74 | $37.60 | -$1.68 |
| BA | 3 | $164.62 | $160.20 | -$13.26 |
| BE | 2 | $178.78 | $176.59 | -$4.38 |
| BG | 5 | $94.83 | $88.52 | -$31.53 |
| BIIB | 1 | $261.44 | $300.00 | +$38.56 |
| BKR | 10 | $48.40 | $46.39 | -$20.08 |
| CBOE | 1 | $354.50 | $374.47 | +$19.97 |
| CDNS | 1 | $287.96 | $300.29 | +$12.33 |
| COIN | 4 | $114.23 | $98.24 | -$63.96 |
| CRWV | 10 | $46.47 | $41.02 | -$54.45 |
| DASH | 2 | $155.80 | $172.37 | +$33.14 |
| DLTR | 3 | $143.74 | $147.88 | +$12.41 |
| EFX | 2 | $178.56 | $175.83 | -$5.46 |
| FICO | 1 | $674.67 | $611.59 | -$63.08 |
| FISV | 9 | $61.57 | $48.80 | -$114.93 |
| GDDY | 4 | $101.00 | $102.85 | +$7.40 |
| GEHC | 5 | $81.99 | $78.41 | -$17.88 |
| GIS | 15 | $31.90 | $31.54 | -$5.46 |
| GOOG | 1 | $276.58 | $265.75 | -$10.83 |
| HAS | 4 | $108.90 | $118.85 | +$39.81 |
| IBKR | 6 | $77.70 | $77.12 | -$3.51 |
| JKHY | 2 | $171.93 | $153.20 | -$37.47 |
| KDP | 13 | $34.34 | $32.94 | -$18.20 |
| LYB | 9 | $53.88 | $47.49 | -$57.53 |
| MGM | 15 | $33.07 | $33.26 | +$2.81 |
| MOS | 23 | $21.20 | $20.67 | -$12.19 |
| MPC | 1 | $362.50 | $347.80 | -$14.70 |
| MRNA | 2 | $243.81 | $234.70 | -$18.21 |
| NCLH | 26 | $18.73 | $19.10 | +$9.66 |
| NOW | 5 | $82.82 | $75.76 | -$35.29 |
| QCOM | 3 | $159.41 | $155.65 | -$11.29 |
| RCL | 1 | $316.93 | $332.00 | +$15.07 |
| RVTY | 3 | $151.76 | $147.87 | -$11.67 |
| SKYD | 77 | $6.35 | $7.06 | +$55.02 |
| SNPS | 1 | $444.00 | $431.49 | -$12.51 |
| TMO | 1 | $692.24 | $671.34 | -$20.90 |
| TPR | 4 | $124.92 | $120.92 | -$16.01 |
| TRI | 4 | $107.49 | $105.48 | -$8.05 |
| TXN | 1 | $245.35 | $275.40 | +$30.05 |
| WST | 1 | $378.19 | $366.52 | -$11.67 |
- Includes split correction +$628.67 (SNDK, Alpaca paper bug)
- Report card (18 days to 2026-12-10): CAGR -39.6%, Sharpe -0.74, Sortino -1.04, max drawdown -12.6%, win days 39%, vol 51.4%, beta 1.55
- Holding 50 picks; last rebalance on 2026-12-10 data (13 orders queued)

### Trades today

| Time (NY) | Symbol | Side | Qty | Avg fill | Why |
|---|---|---|---|---|---|
| 09:30 | HUBB | sell | 1 | $416.20 | rebalance: out |
| 09:30 | MU | sell | 1 | $724.69 | rebalance: out |
| 09:30 | TPR | buy | 1 | $121.12 | rebalance: in |
| 09:30 | ARE | buy | 12 | $37.74 | rebalance: in |
| 09:31 | CCL | sell | 17 | $29.96 | rebalance: out |
| 09:31 | BE | buy | 2 | $178.78 | rebalance: in |
| 09:31 | JKHY | sell | 1 | $159.98 | rebalance: out |
| 09:32 | BX | sell | 4 | $112.24 | rebalance: out |
| 09:32 | ALB | buy | 6 | $79.00 | rebalance: in |
| 09:33 | MRNA | buy | 1 | $239.11 | rebalance: in |
| 09:33 | ALLE | buy | 2 | $186.37 | rebalance: in |
| 09:33 | AON | buy | 1 | $322.55 | rebalance: in |
| 09:35 | NFLX | sell | 8 | $59.28 | rebalance: out |

## 3. TradingAgents

- Value now: **$23,127.70**
- Change today: -$170.01 (-0.73%)
- Since the $25,000.00 start: -$1,872.30 (-7.49%)
- Cash: $23,109.99

| Symbol | Qty | Entry | Now | P/L |
|---|---|---|---|---|
| MET | 25 | $91.48 | $88.72 | -$68.90 |
| NTRS | -14 | $155.93 | $154.38 | +$21.76 |
| NVDA | 17 | $128.53 | $127.98 | -$9.35 |
| PRU | 21 | $108.65 | $105.94 | -$56.87 |
| QQQ | -3 | $634.52 | $641.05 | -$19.59 |
| SNPS | 4 | $452.96 | $431.49 | -$85.88 |
| SPY | -6 | $714.16 | $707.03 | +$42.81 |
- Report card (22 days to 2026-12-10): CAGR -55.8%, Sharpe -7.43, Sortino -7.77, max drawdown -7.9%, win days 27%, vol 10.9%, beta 0.22

### Decisions today

None.

### Trades today

| Time (NY) | Symbol | Side | Qty | Avg fill | Why |
|---|---|---|---|---|---|
| 09:31 | QQQ | sell | 3 | $634.52 | Underweight: Adopt a defensive posture by reducing QQQ exposure by 20-25% to mitigate downside risk from the ongoing structural breakdown. |
| 09:32 | FTNT | sell | 12 | $169.07 | Exit: dropped off tonight's watchlist: position closed at the next open |
| 09:34 | MET | buy | 25 | $91.48 | Overweight: Initiate a long position in MET at current levels ($91.56) using a 50% standard allocation to capture value amidst oversold conditions. |
| 09:34 | SPY | sell | 3 | $705.38 | Sell: Execute a 20% reduction in SPY allocation immediately to protect against structural downside. |
| 09:35 | PRU | buy | 21 | $108.65 | Overweight: Initiate an exploratory position at 25% of standard allocation to capitalize on the 200 SMA support level. |

### Plans, stops and scale-ins

- FTNT: position closed

| Symbol | Side | Stop | Target | Pending scale-ins |
|---|---|---|---|---|
| MET | long | $87.00 | none | none |
| NTRS | short | none | none | none |
| NVDA | long | none | none | none |
| PRU | long | none | none | none |
| QQQ | short | none | none | none |
| SNPS | long | none | none | none |
| SPY | short | none | none | none |

## 4. News shadow test

- Shocks today: 15: HBAN -6.8%, SHOP +10.2%, APA -8.2%, CF -7.4%, HAL -8.0%, UAL +10.8%, AVGO +8.6%, JKHY -5.2%, DVN -5.1%, FANG -5.8%

| Rule | Closed trades | Avg % per trade |
|---|---|---|
| llm | 57 | -0.64% |
| momentum | 330 | -0.15% |
| reversal | 330 | -0.05% |

## Problems

- ta: sell 25 MET order was canceled (sent 09:34 NY)

## Research

- **Intraday agent, last session:** 1 rounds x 10 ideas with the evolution proposer in 21s. Best deflated reward went from 0.001 to 0.001. Held-out shots this session: 0 (5 of 5 this month). Strategies passing the held-out test (BH across all 8 shots ever): 0.
- **Claude CLI cost:** not reported in these notes
- **Candidates awaiting approval:** None yet.
