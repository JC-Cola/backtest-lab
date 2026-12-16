<!-- pl: intraday=17.43 qlib=289.34 ta=4.78 -->
# Trading report 2026-12-16 (Wednesday)

All times are New York time. Paper money only. Live paper accounts: Intraday (strategy: Noise band), qlib, TradingAgents; the news shadow test and the FinRL shadow account are simulated (no orders). The long-term account was retired 2026-11-09; day-trader-skill and Pelosi were retired 2026-11-23.

## All accounts

| Account | Value now | Today | Since start |
|---|---|---|---|
| Intraday | $26,076.05 | +$17.43 (+0.07%) | +$1,076.05 (+4.30%) |
| qlib | $24,501.66 | +$289.34 (+1.20%) | -$498.34 (-1.99%) |
| TradingAgents | $23,154.47 | +$4.78 (+0.02%) | -$1,845.53 (-7.38%) |
| **Total** | **$73,732.18** | +$311.55 | -$1,267.82 |
| News trader (shadow, momentum-1d) | $25,948.85 | -$109.48 (-0.42%) | +$948.85 (+3.80%) |
| News trader (shadow, llm-5d) | $25,170.42 | +$59.29 (+0.24%) | +$170.42 (+0.68%) |
| News trader (shadow, learned) | $24,981.26 | -$143.63 (-0.57%) | -$18.74 (-0.07%) |
| News trader (shadow, llm_mem-5d) | $25,128.30 | +$80.02 (+0.32%) | +$128.30 (+0.51%) |
| FinRL (shadow) | $23,201.18 | n/a | -$1,798.82 (-7.20%) |
| Noise band shadow (live_sim, simulated) | $25,117.00 | +$15.49 (+0.06%) | +$117.00 (+0.47%) |
| Noise band shadow (ewm_h10, simulated) | $25,058.62 | +$6.47 (+0.03%) | +$58.62 (+0.23%) |
| Noise band shadow (ewm_h3, simulated) | $25,063.31 | -$0.00 (-0.00%) | +$63.31 (+0.25%) |

## 1. Intraday

- Value now: **$26,076.05**
- Change today: +$17.43 (+0.07%)
- Since the $25,000.00 start: +$1,076.05 (+4.30%)
- Cash: $26,076.05
- Open positions: none
- Report card (30 days to 2026-12-16): CAGR +42.5%, Sharpe 3.46, Sortino 10.39, max drawdown -1.0%, win days 47%, vol 10.4%, beta -0.17

### Strategies

| Strategy | Status | Symbols | Since | Trades | Realized P/L | Win rate | Open |
|---|---|---|---|---|---|---|---|
| Noise band | live | SPY+QQQ | 2026-11-04 | 83 | +$1,085.42 | 57% | flat |
| **All strategies** | | | | 83 | +$1,085.42 | 57% | flat |

Realized P/L of the strategies adds up to the account's +$1,085.43.

### Trades today

| Time (NY) | Symbol | Side | Qty | Avg fill | Why |
|---|---|---|---|---|---|
| 14:02 | SPY | buy | 18 | $696.86 | long: price 696.97 vs upper 696.9, lower 683.63, VWAP 691.64 |
| 15:57 | SPY | sell | 18 | $697.83 | close-out at the close |

### Intraday checks today

| Time (NY) | Symbol | Decision | Price | Upper | Lower | VWAP |
|---|---|---|---|---|---|---|
| 10:01 | SPY | flat | 689.21 | 694.0 | 686.51 | 690.55 |
| 10:01 | QQQ | flat | 631.67 | 638.69 | 623.15 | 633.09 |
| 11:02 | SPY | flat | 689.66 | 695.11 | 685.41 | 690.71 |
| 11:02 | QQQ | flat | 630.8 | 639.58 | 622.28 | 633.38 |
| 12:02 | SPY | flat | 692.38 | 694.83 | 685.69 | 690.52 |
| 12:02 | QQQ | flat | 633.16 | 638.91 | 622.94 | 632.61 |
| 13:02 | SPY | flat | 693.0 | 696.79 | 683.74 | 690.89 |
| 13:02 | QQQ | flat | 633.64 | 641.34 | 620.54 | 632.78 |
| 14:02 | SPY | long | 696.97 | 696.9 | 683.63 | 691.64 |
| 14:02 | QQQ | flat | 639.42 | 641.38 | 620.5 | 633.45 |
| 15:02 | SPY | long | 697.45 | 697.0 | 683.53 | 692.36 |
| 15:02 | QQQ | flat | 640.06 | 641.47 | 620.41 | 634.24 |
| 15:57 | SPY | flatten at close |  |  |  |  |

## 2. qlib

- Value now: **$24,501.66**
- Change today: +$289.34 (+1.20%)
- Since the $25,000.00 start: -$498.34 (-1.99%)
- Cash: $3,327.45

| Symbol | Qty | Entry | Now | P/L |
|---|---|---|---|---|
| ACN | 2 | $230.78 | $220.80 | -$19.95 |
| ADM | 6 | $65.67 | $60.86 | -$28.83 |
| ADSK | 2 | $240.75 | $216.68 | -$48.14 |
| ALB | 6 | $79.00 | $78.25 | -$4.50 |
| ALLE | 2 | $186.37 | $179.61 | -$13.52 |
| ALNY | 2 | $169.15 | $170.12 | +$1.94 |
| AMAT | 1 | $333.41 | $305.80 | -$27.61 |
| AON | 1 | $322.55 | $313.34 | -$9.21 |
| AOS | 7 | $65.94 | $59.71 | -$43.64 |
| APA | 11 | $44.45 | $38.45 | -$65.98 |
| APP | 1 | $432.00 | $447.00 | +$15.00 |
| APTV | 13 | $34.14 | $34.85 | +$9.23 |
| ARE | 12 | $37.74 | $38.45 | +$8.52 |
| BE | 2 | $178.78 | $192.98 | +$28.39 |
| BG | 5 | $94.83 | $86.18 | -$43.23 |
| BKR | 10 | $48.40 | $44.39 | -$40.08 |
| CHTR | 2 | $173.43 | $172.35 | -$2.16 |
| COIN | 4 | $114.23 | $87.35 | -$107.52 |
| CRM | 2 | $166.35 | $156.84 | -$19.02 |
| CRWV | 10 | $46.47 | $47.01 | +$5.46 |
| DLTR | 3 | $143.74 | $146.01 | +$6.80 |
| EFX | 2 | $164.72 | $167.43 | +$5.42 |
| EIX | 7 | $61.83 | $62.54 | +$5.00 |
| ERIE | 1 | $251.83 | $249.93 | -$1.90 |
| ETN | 1 | $314.88 | $315.24 | +$0.36 |
| FCX | 9 | $48.68 | $48.29 | -$3.51 |
| FDS | 1 | $312.00 | $302.08 | -$9.92 |
| FICO | 1 | $674.67 | $656.40 | -$18.27 |
| FISV | 9 | $61.57 | $47.05 | -$130.68 |
| GDDY | 4 | $101.00 | $101.61 | +$2.44 |
| GEHC | 6 | $76.99 | $77.45 | +$2.76 |
| GOOG | 1 | $276.58 | $262.48 | -$14.10 |
| HAS | 4 | $108.90 | $118.20 | +$37.20 |
| IBKR | 6 | $77.70 | $75.66 | -$12.27 |
| JKHY | 3 | $164.32 | $148.45 | -$47.61 |
| KDP | 13 | $34.34 | $32.40 | -$25.22 |
| MGM | 15 | $33.07 | $32.26 | -$12.19 |
| MPC | 1 | $362.50 | $340.01 | -$22.49 |
| MRNA | 2 | $243.81 | $221.08 | -$45.45 |
| NCLH | 26 | $18.73 | $17.92 | -$20.93 |
| NOW | 5 | $82.82 | $75.98 | -$34.21 |
| OMC | 5 | $90.25 | $85.09 | -$25.80 |
| QCOM | 3 | $159.41 | $157.55 | -$5.59 |
| RCL | 1 | $316.93 | $306.17 | -$10.76 |
| RVTY | 3 | $151.76 | $156.16 | +$13.21 |
| SKYD | 61 | $6.35 | $7.65 | +$79.49 |
| SNPS | 1 | $444.00 | $451.12 | +$7.12 |
| TMO | 1 | $692.24 | $698.45 | +$6.21 |
| TPL | 1 | $261.21 | $260.48 | -$0.73 |
| TRI | 4 | $107.49 | $98.91 | -$34.33 |
- Includes split correction +$628.67 (SNDK, Alpaca paper bug)
- Report card (21 days to 2026-12-15): CAGR -49.7%, Sharpe -1.22, Sortino -1.70, max drawdown -12.6%, win days 33%, vol 47.5%, beta 1.52
- Holding 50 picks; last rebalance on 2026-12-15 data (10 orders queued)

### Trades today

| Time (NY) | Symbol | Side | Qty | Avg fill | Why |
|---|---|---|---|---|---|
| 09:30 | ETN | buy | 1 | $314.88 | rebalance: in |
| 09:30 | CDNS | sell | 1 | $310.26 | rebalance: out |
| 09:30 | LYB | sell | 9 | $46.36 | rebalance: out |
| 09:30 | DASH | sell | 2 | $166.55 | rebalance: out |
| 09:31 | EFX | buy | 2 | $164.72 | rebalance: in |
| 09:31 | ERIE | buy | 1 | $251.83 | rebalance: in |
| 09:31 | APTV | buy | 13 | $34.14 | rebalance: in |
| 09:32 | CBOE | sell | 1 | $367.49 | rebalance: out |
| 09:32 | BA | sell | 3 | $149.14 | rebalance: out |
| 09:33 | CHTR | buy | 2 | $173.43 | rebalance: in |

## 3. TradingAgents

- Value now: **$23,154.47**
- Change today: +$4.78 (+0.02%)
- Since the $25,000.00 start: -$1,845.53 (-7.38%)
- Cash: $26,189.50

| Symbol | Qty | Entry | Now | P/L |
|---|---|---|---|---|
| BMY | -21 | $54.26 | $53.49 | +$16.16 |
| NVDA | 17 | $128.53 | $123.50 | -$85.51 |
| QQQ | -3 | $634.52 | $640.07 | -$16.65 |
| SPY | -3 | $705.38 | $697.01 | +$25.11 |
- Report card (25 days to 2026-12-15): CAGR -54.3%, Sharpe -7.52, Sortino -7.80, max drawdown -8.5%, win days 28%, vol 10.3%, beta 0.20

### Decisions today

None.

### Trades today

| Time (NY) | Symbol | Side | Qty | Avg fill | Why |
|---|---|---|---|---|---|
| 09:31 | SHOP | sell | 7 | $168.46 | Exit: dropped off tonight's watchlist: position closed at the next open |
| 09:31 | HBAN | buy | 183 | $12.64 | Exit: dropped off tonight's watchlist: position closed at the next open |

### Plans, stops and scale-ins

- HBAN: position closed
- SHOP: position closed

| Symbol | Side | Stop | Target | Pending scale-ins |
|---|---|---|---|---|
| BMY | short | none | none | none |
| NVDA | long | $105.78 | none | none |
| QQQ | short | none | none | none |
| SPY | short | $733.36 | none | none |

## 4. News shadow test

- Shocks today: 13: JBL +20.8%, TRMB +7.5%, CIEN +13.7%, CPAY +3.7%, PFE -4.2%, QCOM +7.6%, LVS -6.1%, RVTY +6.3%, P +11.8%, GEV +8.6%

| Rule | Closed trades | Avg % per trade |
|---|---|---|
| llm | 61 | -0.58% |
| momentum | 391 | -0.09% |
| reversal | 391 | -0.11% |

## Problems

None.

## Research

- **Intraday agent, last session:** 1 rounds x 10 ideas with the evolution proposer in 17s. Best deflated reward went from 0.001 to 0.001. Held-out shots this session: 0 (5 of 5 this month). Strategies passing the held-out test (BH across all 8 shots ever): 0.
- **Claude CLI cost:** not reported in these notes
- **Candidates awaiting approval:** None yet.
