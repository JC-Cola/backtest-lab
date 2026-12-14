<!-- pl: intraday=-113.74 qlib=-83.64 ta=-48.4 -->
# Trading report 2026-12-14 (Monday)

All times are New York time. Paper money only. Live paper accounts: Intraday (strategy: Noise band), qlib, TradingAgents; the news shadow test and the FinRL shadow account are simulated (no orders). The long-term account was retired 2026-11-09; day-trader-skill and Pelosi were retired 2026-11-23.

## All accounts

| Account | Value now | Today | Since start |
|---|---|---|---|
| Intraday | $26,098.23 | -$113.74 (-0.43%) | +$1,098.23 (+4.39%) |
| qlib | $24,613.25 | -$83.64 (-0.34%) | -$386.75 (-1.55%) |
| TradingAgents | $23,097.43 | -$48.40 (-0.21%) | -$1,902.57 (-7.61%) |
| **Total** | **$73,808.91** | -$245.78 | -$1,191.09 |
| News trader (shadow, momentum-1d) | $25,741.61 | +$56.46 (+0.22%) | +$741.61 (+2.97%) |
| News trader (shadow, llm-5d) | $25,092.28 | +$235.92 (+0.95%) | +$92.28 (+0.37%) |
| News trader (shadow, learned) | $25,066.43 | +$41.72 (+0.17%) | +$66.43 (+0.27%) |
| News trader (shadow, llm_mem-5d) | $25,065.60 | +$71.94 (+0.29%) | +$65.60 (+0.26%) |
| FinRL (shadow) | $23,501.58 | n/a | -$1,498.42 (-5.99%) |
| Noise band shadow (live_sim, simulated) | $25,143.86 | -$105.70 (-0.42%) | +$143.86 (+0.58%) |
| Noise band shadow (ewm_h10, simulated) | $25,114.11 | -$105.70 (-0.42%) | +$114.11 (+0.46%) |
| Noise band shadow (ewm_h3, simulated) | $25,125.27 | -$53.00 (-0.21%) | +$125.27 (+0.50%) |

## 1. Intraday

- Value now: **$26,098.23**
- Change today: -$113.74 (-0.43%)
- Since the $25,000.00 start: +$1,098.23 (+4.39%)
- Cash: $26,098.23
- Open positions: none
- Report card (28 days to 2026-12-14): CAGR +47.2%, Sharpe 3.66, Sortino 11.06, max drawdown -1.0%, win days 47%, vol 10.7%, beta -0.17

### Strategies

| Strategy | Status | Symbols | Since | Trades | Realized P/L | Win rate | Open |
|---|---|---|---|---|---|---|---|
| Noise band | live | SPY+QQQ | 2026-11-04 | 76 | +$1,106.53 | 54% | flat |
| **All strategies** | | | | 76 | +$1,106.53 | 54% | flat |

Realized P/L of the strategies adds up to the account's +$1,106.54.

### Trades today

| Time (NY) | Symbol | Side | Qty | Avg fill | Why |
|---|---|---|---|---|---|
| 10:02 | QQQ | buy | 20 | $648.01 | long: price 647.8 vs upper 644.77, lower 637.52, VWAP 647.62 |
| 11:02 | QQQ | sell | 20 | $644.88 | flat: price 645.14 vs upper 646.31, lower 635.99, VWAP 647.59 |
| 13:02 | SPY | sell | 18 | $700.28 | short: price 700.18 vs upper 711.89, lower 701.12, VWAP 706.55 |
| 14:02 | SPY | buy | 18 | $703.13 | flat: price 703.14 vs upper 711.99, lower 701.03, VWAP 705.8 |

### Intraday checks today

| Time (NY) | Symbol | Decision | Price | Upper | Lower | VWAP |
|---|---|---|---|---|---|---|
| 10:02 | SPY | flat | 709.55 | 709.63 | 703.37 | 709.79 |
| 10:02 | QQQ | long | 647.8 | 644.77 | 637.52 | 647.62 |
| 11:02 | SPY | flat | 707.77 | 710.46 | 702.54 | 709.7 |
| 11:02 | QQQ | flat | 645.14 | 646.31 | 635.99 | 647.59 |
| 12:02 | SPY | flat | 704.18 | 709.95 | 703.06 | 708.09 |
| 12:02 | QQQ | flat | 640.34 | 645.84 | 636.46 | 646.31 |
| 13:02 | SPY | short | 700.18 | 711.89 | 701.12 | 706.55 |
| 13:02 | QQQ | flat | 635.79 | 647.49 | 634.82 | 642.81 |
| 14:02 | SPY | flat | 703.14 | 711.99 | 701.03 | 705.8 |
| 14:02 | QQQ | flat | 638.86 | 647.83 | 634.47 | 642.06 |
| 15:01 | SPY | flat | 702.28 | 712.0 | 701.01 | 705.34 |
| 15:01 | QQQ | flat | 637.89 | 647.95 | 634.36 | 641.69 |

## 2. qlib

- Value now: **$24,613.25**
- Change today: -$83.64 (-0.34%)
- Since the $25,000.00 start: -$386.75 (-1.55%)
- Cash: $3,268.99

| Symbol | Qty | Entry | Now | P/L |
|---|---|---|---|---|
| ADM | 6 | $65.67 | $61.47 | -$25.17 |
| ADSK | 2 | $240.75 | $225.40 | -$30.70 |
| ALB | 6 | $79.00 | $78.18 | -$4.92 |
| ALLE | 2 | $186.37 | $182.51 | -$7.72 |
| AMAT | 1 | $333.41 | $299.49 | -$33.92 |
| AON | 1 | $322.55 | $317.92 | -$4.63 |
| AOS | 7 | $65.94 | $63.35 | -$18.16 |
| APA | 11 | $44.45 | $39.81 | -$51.07 |
| ARE | 12 | $37.74 | $38.88 | +$13.68 |
| BA | 3 | $164.62 | $152.05 | -$37.71 |
| BE | 2 | $178.78 | $178.10 | -$1.36 |
| BG | 5 | $94.83 | $87.30 | -$37.63 |
| BIIB | 1 | $261.44 | $300.32 | +$38.88 |
| BKR | 10 | $48.40 | $45.02 | -$33.78 |
| CBOE | 1 | $354.50 | $367.36 | +$12.86 |
| CDNS | 1 | $287.96 | $307.75 | +$19.79 |
| COIN | 4 | $114.23 | $95.04 | -$76.76 |
| CRM | 2 | $166.35 | $165.01 | -$2.68 |
| CRWV | 10 | $46.47 | $39.85 | -$66.15 |
| DASH | 2 | $155.80 | $172.23 | +$32.86 |
| DLTR | 3 | $143.74 | $146.65 | +$8.72 |
| EIX | 7 | $61.83 | $62.88 | +$7.38 |
| FDS | 1 | $312.00 | $299.97 | -$12.03 |
| FICO | 1 | $674.67 | $623.30 | -$51.37 |
| FISV | 9 | $61.57 | $48.50 | -$117.63 |
| GDDY | 4 | $101.00 | $103.86 | +$11.44 |
| GIS | 15 | $31.90 | $31.59 | -$4.73 |
| GOOG | 1 | $276.58 | $264.05 | -$12.53 |
| HAS | 4 | $108.90 | $117.73 | +$35.32 |
| IBKR | 6 | $77.70 | $78.30 | +$3.57 |
| JKHY | 3 | $164.32 | $153.24 | -$33.24 |
| KDP | 13 | $34.34 | $33.12 | -$15.86 |
| LYB | 9 | $53.88 | $46.69 | -$64.73 |
| MGM | 15 | $33.07 | $32.88 | -$2.89 |
| MOS | 23 | $21.20 | $20.75 | -$10.35 |
| MPC | 1 | $362.50 | $344.20 | -$18.30 |
| MRNA | 2 | $243.81 | $228.00 | -$31.61 |
| NCLH | 26 | $18.73 | $18.35 | -$9.77 |
| NOW | 5 | $82.82 | $78.00 | -$24.11 |
| OMC | 5 | $90.25 | $89.74 | -$2.55 |
| QCOM | 3 | $159.41 | $148.90 | -$31.54 |
| RCL | 1 | $316.93 | $316.99 | +$0.06 |
| RVTY | 3 | $151.76 | $146.60 | -$15.47 |
| SKYD | 77 | $6.35 | $7.80 | +$111.80 |
| SNPS | 1 | $444.00 | $452.28 | +$8.28 |
| TMO | 1 | $692.24 | $672.39 | -$19.85 |
| TPL | 1 | $261.21 | $263.96 | +$2.75 |
| TRI | 4 | $107.49 | $104.20 | -$13.17 |
| TXN | 1 | $245.35 | $263.35 | +$18.00 |
| WST | 1 | $378.19 | $365.44 | -$12.75 |
- Includes split correction +$628.67 (SNDK, Alpaca paper bug)
- Report card (19 days to 2026-12-11): CAGR -39.1%, Sharpe -0.76, Sortino -1.07, max drawdown -12.6%, win days 37%, vol 49.8%, beta 1.53
- Holding 50 picks; last rebalance on 2026-12-11 data (11 orders queued)

### Trades today

| Time (NY) | Symbol | Side | Qty | Avg fill | Why |
|---|---|---|---|---|---|
| 09:31 | TPR | sell | 4 | $121.08 | rebalance: out |
| 09:32 | FDS | buy | 1 | $312.00 | rebalance: in |
| 09:32 | OMC | buy | 5 | $90.25 | rebalance: in |
| 09:32 | ALAB | sell | 2 | $189.86 | rebalance: out |
| 09:33 | AMD | sell | 1 | $422.06 | rebalance: out |
| 09:33 | GEHC | sell | 5 | $78.17 | rebalance: out |
| 09:33 | JKHY | buy | 1 | $152.90 | rebalance: in |
| 09:33 | TPL | buy | 1 | $261.21 | rebalance: in |
| 09:33 | EFX | sell | 2 | $175.29 | rebalance: out |
| 09:34 | CRM | buy | 2 | $166.35 | rebalance: in |
| 09:35 | EIX | buy | 7 | $61.83 | rebalance: in |

## 3. TradingAgents

- Value now: **$23,097.43**
- Change today: -$48.40 (-0.21%)
- Since the $25,000.00 start: -$1,902.57 (-7.61%)
- Cash: $21,770.65

| Symbol | Qty | Entry | Now | P/L |
|---|---|---|---|---|
| HBAN | -183 | $12.84 | $12.95 | -$19.53 |
| MET | 25 | $91.48 | $88.03 | -$86.15 |
| NVDA | 17 | $128.53 | $124.40 | -$70.21 |
| PRU | 21 | $108.65 | $106.26 | -$50.15 |
| QQQ | -3 | $634.52 | $634.84 | -$0.96 |
| SHOP | 7 | $163.07 | $164.89 | +$12.75 |
| SPY | -3 | $714.16 | $700.04 | +$42.38 |
- Report card (23 days to 2026-12-11): CAGR -57.1%, Sharpe -7.85, Sortino -8.08, max drawdown -8.4%, win days 26%, vol 10.7%, beta 0.22

### Decisions today

None.

### Trades today

| Time (NY) | Symbol | Side | Qty | Avg fill | Why |
|---|---|---|---|---|---|
| 09:32 | SPY | buy | 3 | $708.18 | Underweight: Reduce current SPY exposure by 25-30% to preserve capital in response to the confirmed technical breakdown below major moving averages. |
| 09:35 | NTRS | buy | 14 | $155.62 | Exit: dropped off tonight's watchlist: position closed at the next open |
| 09:36 | SHOP | buy | 7 | $163.07 | Overweight: Initiate an Overweight position by scaling in with 0.5x to 1x of standard allocation, avoiding a full commitment at current breakout levels... |
| 09:36 | SNPS | sell | 4 | $438.80 | Exit: dropped off tonight's watchlist: position closed at the next open |
| 09:36 | HBAN | sell | 183 | $12.84 | Underweight: We are maintaining an Underweight stance on HBAN given the unquantified risk associated with the ongoing cybersecurity incident. |

### Plans, stops and scale-ins

- NTRS: position closed
- SNPS: position closed

| Symbol | Side | Stop | Target | Pending scale-ins |
|---|---|---|---|---|
| HBAN | short | none | none | none |
| MET | long | $87.00 | none | none |
| NVDA | long | none | none | none |
| PRU | long | none | none | none |
| QQQ | short | none | none | none |
| SHOP | long | $141.80 | none | none |
| SPY | short | none | none | none |

## 4. News shadow test

- Shocks today: 9: BMY -8.4%, PFG +5.1%, CMG -5.8%, BA -5.4%, INCY +5.9%, AFL -4.2%, PEP +3.6%, GILD -4.0%, JPM -2.9%

| Rule | Closed trades | Avg % per trade |
|---|---|---|
| llm | 58 | -0.72% |
| momentum | 350 | -0.21% |
| reversal | 350 | +0.01% |

## Problems

- ta: sell 7 SHOP order was canceled (sent 09:36 NY)

## Research

- **Intraday agent, last session:** 1 rounds x 10 ideas with the evolution proposer in 21s. Best deflated reward went from 0.001 to 0.001. Held-out shots this session: 0 (5 of 5 this month). Strategies passing the held-out test (BH across all 8 shots ever): 0.
- **Claude CLI cost:** not reported in these notes
- **Candidates awaiting approval:** None yet.
