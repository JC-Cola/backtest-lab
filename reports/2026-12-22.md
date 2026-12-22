<!-- pl: intraday=-10.26 qlib=-43.31 ta=61.95 -->
# Trading report 2026-12-22 (Tuesday)

All times are New York time. Paper money only. Live paper accounts: Intraday (strategy: Noise band), qlib, TradingAgents; the news shadow test and the FinRL shadow account are simulated (no orders). The long-term account was retired 2026-11-09; day-trader-skill and Pelosi were retired 2026-11-23.

## All accounts

| Account | Value now | Today | Since start |
|---|---|---|---|
| Intraday | $26,471.76 | -$10.26 (-0.04%) | +$1,471.76 (+5.89%) |
| qlib | $25,196.37 | -$43.31 (-0.17%) | +$196.37 (+0.79%) |
| TradingAgents | $23,409.80 | +$61.95 (+0.27%) | -$1,590.20 (-6.36%) |
| **Total** | **$75,077.93** | +$8.38 | +$77.93 |
| News trader (shadow, momentum-1d) | $26,699.22 | +$147.84 (+0.56%) | +$1,699.22 (+6.80%) |
| News trader (shadow, llm-5d) | $25,622.61 | -$132.69 (-0.52%) | +$622.61 (+2.49%) |
| News trader (shadow, llm_mem-5d) | $25,156.34 | $0.00 (+0.00%) | +$156.34 (+0.63%) |
| FinRL (shadow) | $23,201.18 | n/a | -$1,798.82 (-7.20%) |
| Noise band shadow (live_sim, simulated) | $25,485.12 | -$18.62 (-0.07%) | +$485.12 (+1.94%) |
| Noise band shadow (ewm_h10, simulated) | $25,375.15 | -$0.00 (-0.00%) | +$375.15 (+1.50%) |
| Noise band shadow (ewm_h3, simulated) | $25,379.84 | -$0.00 (-0.00%) | +$379.84 (+1.52%) |

## 1. Intraday

- Value now: **$26,471.76**
- Change today: -$10.26 (-0.04%)
- Since the $25,000.00 start: +$1,471.76 (+5.89%)
- Cash: $26,471.76
- Open positions: none
- Report card (34 days to 2026-12-22): CAGR +52.8%, Sharpe 4.23, Sortino 13.20, max drawdown -1.0%, win days 50%, vol 10.1%, beta -0.11

### Strategies

| Strategy | Status | Symbols | Since | Trades | Realized P/L | Win rate | Open |
|---|---|---|---|---|---|---|---|
| Noise band | live | SPY+QQQ | 2026-11-04 | 88 | +$1,482.49 | 58% | flat |
| Crypto momentum | live | BTC/USD+ETH/USD+SOL/USD | 2026-12-18 | 0 | +$0.00 | n/a | flat |
| **All strategies** | | | | 88 | +$1,482.49 | 58% | flat |

Realized P/L of the strategies adds up to the account's +$1,482.50.

### Trades today

| Time (NY) | Symbol | Side | Qty | Avg fill | Why |
|---|---|---|---|---|---|
| 10:02 | SPY | sell | 18 | $726.84 | short: price 726.55 vs upper 733.85, lower 726.59, VWAP 727.44 |
| 11:02 | SPY | buy | 18 | $727.41 | flat: price 727.5 vs upper 735.65, lower 724.79, VWAP 727.42 |

### Intraday checks today

| Time (NY) | Symbol | Decision | Price | Upper | Lower | VWAP |
|---|---|---|---|---|---|---|
| 10:02 | SPY | short | 726.55 | 733.85 | 726.59 | 727.44 |
| 10:02 | QQQ | flat | 666.72 | 681.66 | 666.63 | 667.67 |
| 11:02 | SPY | flat | 727.5 | 735.65 | 724.79 | 727.42 |
| 11:02 | QQQ | flat | 667.34 | 683.29 | 665.03 | 667.62 |
| 12:02 | SPY | flat | 726.5 | 736.02 | 724.43 | 727.23 |
| 12:02 | QQQ | flat | 665.71 | 683.32 | 665.0 | 667.23 |
| 13:02 | SPY | flat | 726.05 | 737.14 | 723.31 | 726.83 |
| 13:02 | QQQ | flat | 665.33 | 684.67 | 663.66 | 666.82 |
| 14:02 | SPY | flat | 728.14 | 737.3 | 723.15 | 726.93 |
| 14:02 | QQQ | flat | 668.45 | 684.64 | 663.69 | 666.86 |
| 15:02 | SPY | flat | 727.37 | 737.51 | 722.94 | 727.01 |
| 15:02 | QQQ | flat | 667.33 | 684.71 | 663.62 | 666.94 |

## 2. qlib

- Value now: **$25,196.37**
- Change today: -$43.31 (-0.17%)
- Since the $25,000.00 start: +$196.37 (+0.79%)
- Cash: $4,008.04

| Symbol | Qty | Entry | Now | P/L |
|---|---|---|---|---|
| ADI | 1 | $358.34 | $355.50 | -$2.84 |
| ADM | 8 | $64.58 | $61.63 | -$23.63 |
| ADSK | 2 | $240.75 | $220.12 | -$41.26 |
| AEP | 3 | $123.55 | $124.81 | +$3.77 |
| ALB | 6 | $79.00 | $82.91 | +$23.46 |
| ALLE | 2 | $186.37 | $180.62 | -$11.50 |
| AMAT | 1 | $333.41 | $301.89 | -$31.52 |
| AON | 1 | $322.55 | $323.09 | +$0.54 |
| AOS | 7 | $65.94 | $61.06 | -$34.19 |
| APA | 11 | $44.45 | $41.26 | -$35.15 |
| APP | 1 | $432.00 | $498.20 | +$66.20 |
| ARE | 12 | $37.74 | $39.99 | +$27.00 |
| BKR | 10 | $48.40 | $47.00 | -$13.98 |
| CBOE | 1 | $363.87 | $372.15 | +$8.28 |
| CDW | 2 | $186.26 | $183.18 | -$6.17 |
| CHTR | 2 | $173.43 | $175.69 | +$4.52 |
| CLX | 4 | $110.01 | $104.67 | -$21.36 |
| CRM | 3 | $163.15 | $154.57 | -$25.72 |
| DIS | 3 | $125.53 | $132.16 | +$19.87 |
| DLTR | 3 | $143.74 | $147.02 | +$9.83 |
| EFX | 2 | $164.72 | $170.31 | +$11.18 |
| ERIE | 1 | $251.83 | $249.61 | -$2.22 |
| ETN | 1 | $314.88 | $329.36 | +$14.48 |
| EVRG | 6 | $81.50 | $83.18 | +$10.08 |
| FCX | 9 | $48.68 | $50.80 | +$19.08 |
| FICO | 1 | $674.67 | $626.79 | -$47.88 |
| FTNT | 2 | $185.50 | $197.60 | +$24.20 |
| GDDY | 4 | $101.00 | $104.96 | +$15.84 |
| GEHC | 6 | $76.99 | $78.57 | +$9.48 |
| GEN | 15 | $32.47 | $32.49 | +$0.37 |
| GOOG | 1 | $276.58 | $287.25 | +$10.67 |
| HAS | 4 | $108.90 | $107.55 | -$5.40 |
| IBKR | 6 | $77.70 | $81.91 | +$25.23 |
| JBHT | 2 | $221.00 | $222.05 | +$2.10 |
| KDP | 13 | $34.34 | $32.81 | -$19.89 |
| LEN | 7 | $65.94 | $62.99 | -$20.65 |
| LYB | 10 | $45.57 | $47.30 | +$17.30 |
| MGM | 15 | $33.07 | $32.38 | -$10.39 |
| MPC | 1 | $362.50 | $367.24 | +$4.74 |
| NOW | 5 | $82.82 | $78.96 | -$19.31 |
| NUE | 1 | $269.96 | $269.43 | -$0.53 |
| PHM | 4 | $112.81 | $112.77 | -$0.17 |
| QCOM | 2 | $159.12 | $162.12 | +$6.00 |
| RCL | 1 | $316.93 | $309.00 | -$7.93 |
| SBUX | 4 | $100.99 | $104.72 | +$14.92 |
| SNPS | 1 | $444.00 | $422.51 | -$21.49 |
| STZ | 3 | $134.21 | $133.19 | -$3.06 |
| TRI | 4 | $107.49 | $100.67 | -$27.29 |
| TWLO | 2 | $172.78 | $175.13 | +$4.70 |
| TYL | 1 | $414.95 | $408.32 | -$6.63 |
- Includes split correction +$628.67 (SNDK, Alpaca paper bug)
- Report card (25 days to 2026-12-21): CAGR +9.5%, Sharpe 0.42, Sortino 0.67, max drawdown -10.1%, win days 40%, vol 39.1%, beta 1.18
- Holding 50 picks; last rebalance on 2026-12-21 data (10 orders queued)

### Trades today

| Time (NY) | Symbol | Side | Qty | Avg fill | Why |
|---|---|---|---|---|---|
| 09:30 | EIX | sell | 7 | $64.33 | rebalance: out |
| 09:31 | NCLH | sell | 26 | $18.97 | rebalance: out |
| 09:31 | COIN | sell | 4 | $97.08 | rebalance: out |
| 09:32 | TPL | sell | 1 | $277.01 | rebalance: out |
| 09:32 | TYL | buy | 1 | $414.95 | rebalance: in |
| 09:32 | ALNY | sell | 2 | $172.40 | rebalance: out |
| 09:32 | PHM | buy | 4 | $112.81 | rebalance: in |
| 09:33 | STZ | buy | 3 | $134.21 | rebalance: in |
| 09:33 | CDW | buy | 2 | $186.26 | rebalance: in |
| 09:34 | GEN | buy | 15 | $32.47 | rebalance: in |

## 3. TradingAgents

- Value now: **$23,409.80**
- Change today: +$61.95 (+0.27%)
- Since the $25,000.00 start: -$1,590.20 (-6.36%)
- Cash: $14,019.96

| Symbol | Qty | Entry | Now | P/L |
|---|---|---|---|---|
| F | 374 | $12.42 | $12.52 | +$38.28 |
| FOX | 72 | $65.42 | $65.38 | -$3.18 |
- Report card (29 days to 2026-12-21): CAGR +30.2%, Sharpe 0.91, Sortino 1.50, max drawdown -9.0%, win days 48%, vol 35.6%, beta 1.06

### Decisions today

None.

### Trades today

| Time (NY) | Symbol | Side | Qty | Avg fill | Why |
|---|---|---|---|---|---|
| 09:31 | CCL | sell | 107 | $31.02 | no matching decision |
| 09:32 | NKE | buy | 105 | $32.39 | Underweight: Reduce existing exposure by 25% immediately to manage capital risk during the current structural downturn. |
| 09:32 | CMCSA | sell | 125 | $26.60 | no matching decision |
| 09:32 | TMUS | sell | 20 | $168.27 | no matching decision |
| 09:33 | AAPL | sell | 9 | $344.05 | no matching decision |
| 09:33 | F | buy | 374 | $12.42 | Underweight: Reduce current holdings by 25-30% as the stock tests technical resistance near $12.50-$12.79. |
| 09:34 | DRI | sell | 13 | $241.31 | Overweight: Initiate a long position in DRI at a 0.5x standard allocation to participate in emerging digital revenue growth while mitigating volatility... |
| 09:35 | NUE | sell | 12 | $264.18 | no matching decision |
| 09:35 | FOX | buy | 72 | $65.42 | Overweight: Initiate a 0.75x position in FOX at current levels to capture structural trend strength while maintaining dry powder. |

### Plans, stops and scale-ins

- No stop, target or scale-in events today.

| Symbol | Side | Stop | Target | Pending scale-ins |
|---|---|---|---|---|
| BMY | short | none | none | none |
| NVDA | long | $105.78 | none | none |
| QQQ | short | none | none | none |
| SPY | short | $733.36 | none | none |

## 4. News shadow test

- Shocks today: 2: SNPS -10.7%, GILD +3.8%

| Rule | Closed trades | Avg % per trade |
|---|---|---|
| learned | 16 | -0.19% |
| llm | 63 | -0.44% |
| llm_mem | 5 | +3.13% |
| momentum | 486 | -0.04% |
| reversal | 486 | -0.16% |

## Problems

None.

## Research

- **Intraday agent, last session:** 1 rounds x 10 ideas with the evolution proposer in 17s. Best deflated reward went from 0.000 to 0.000. Held-out shots this session: 0 (5 of 5 this month). Strategies passing the held-out test (BH across all 8 shots ever): 0.
- **Claude CLI cost:** not reported in these notes
- **Candidates awaiting approval:** None yet.
