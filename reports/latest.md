<!-- pl: intraday=-26.74 qlib=-295.49 ta=0.0 -->
# Trading report 2026-12-31 (Thursday)

All times are New York time. Paper money only. Live paper accounts: Intraday (strategy: Noise band), qlib, TradingAgents; the news shadow test and the FinRL shadow account are simulated (no orders). The long-term account was retired 2026-11-09; day-trader-skill and Pelosi were retired 2026-11-23.

## All accounts

| Account | Value now | Today | Since start |
|---|---|---|---|
| Intraday | $26,447.12 | -$26.74 (-0.10%) | +$1,447.12 (+5.79%) |
| qlib | $24,804.50 | -$295.49 (-1.18%) | -$195.50 (-0.78%) |
| TradingAgents | $23,419.05 | $0.00 (+0.00%) | -$1,580.95 (-6.32%) |
| **Total** | **$74,670.67** | -$322.23 | -$329.33 |
| News trader (shadow, momentum-1d) | $26,739.98 | $0.00 (+0.00%) | +$1,739.98 (+6.96%) |
| News trader (shadow, llm-5d) | $25,560.48 | $0.00 (+0.00%) | +$560.48 (+2.24%) |
| News trader (shadow, llm_mem-5d) | $25,156.34 | $0.00 (+0.00%) | +$156.34 (+0.63%) |
| FinRL (shadow) | $23,201.18 | n/a | -$1,798.82 (-7.20%) |
| Noise band shadow (live_sim, simulated) | $25,460.00 | -$17.69 (-0.07%) | +$460.00 (+1.84%) |
| Noise band shadow (ewm_h10, simulated) | $25,350.03 | -$17.69 (-0.07%) | +$350.03 (+1.40%) |
| Noise band shadow (ewm_h3, simulated) | $25,409.96 | -$17.70 (-0.07%) | +$409.96 (+1.64%) |

## 1. Intraday

- Value now: **$26,447.12**
- Change today: -$26.74 (-0.10%)
- Since the $25,000.00 start: +$1,447.12 (+5.79%)
- Cash: $26,447.12
- Open positions: none
- Report card (40 days to 2026-12-31): CAGR +42.5%, Sharpe 3.82, Sortino 11.94, max drawdown -1.0%, win days 50%, vol 9.4%, beta -0.10

### Strategies

| Strategy | Status | Symbols | Since | Trades | Realized P/L | Win rate | Open |
|---|---|---|---|---|---|---|---|
| Noise band | live | SPY+QQQ | 2026-11-04 | 100 | +$1,458.68 | 52% | flat |
| Crypto momentum | live | BTC/USD+ETH/USD+SOL/USD | 2026-12-18 | 0 | +$0.00 | n/a | flat |
| **All strategies** | | | | 100 | +$1,458.68 | 52% | flat |

Realized P/L of the strategies adds up to the account's +$1,458.69.

### Trades today

| Time (NY) | Symbol | Side | Qty | Avg fill | Why |
|---|---|---|---|---|---|
| 11:02 | SPY | sell | 18 | $722.83 | short: price 722.88 vs upper 733.0, lower 724.9, VWAP 725.24 |
| 11:02 | QQQ | sell | 20 | $661.21 | short: price 661.37 vs upper 673.87, lower 663.94, VWAP 664.86 |
| 15:57 | SPY | buy | 18 | $722.87 | close-out at the close |
| 15:57 | QQQ | buy | 20 | $662.51 | close-out at the close |

### Intraday checks today

| Time (NY) | Symbol | Decision | Price | Upper | Lower | VWAP |
|---|---|---|---|---|---|---|
| 10:02 | SPY | flat | 726.98 | 731.68 | 726.22 | 726.39 |
| 10:02 | QQQ | flat | 666.53 | 673.03 | 664.78 | 666.03 |
| 11:02 | SPY | short | 722.88 | 733.0 | 724.9 | 725.24 |
| 11:02 | QQQ | short | 661.37 | 673.87 | 663.94 | 664.86 |
| 12:02 | SPY | short | 721.21 | 734.03 | 723.87 | 724.01 |
| 12:02 | QQQ | short | 659.99 | 674.43 | 663.38 | 663.47 |
| 13:02 | SPY | short | 720.2 | 734.9 | 723.0 | 722.99 |
| 13:02 | QQQ | short | 658.54 | 675.3 | 662.51 | 662.53 |
| 14:02 | SPY | short | 720.81 | 735.3 | 722.6 | 722.66 |
| 14:02 | QQQ | short | 659.5 | 675.63 | 662.18 | 661.93 |
| 15:02 | SPY | short | 722.27 | 735.42 | 722.48 | 722.43 |
| 15:02 | QQQ | short | 661.56 | 675.85 | 661.96 | 661.67 |
| 15:57 | SPY | flatten at close |  |  |  |  |
| 15:57 | QQQ | flatten at close |  |  |  |  |

## 2. qlib

- Value now: **$24,804.50**
- Change today: -$295.49 (-1.18%)
- Since the $25,000.00 start: -$195.50 (-0.78%)
- Cash: $2,974.56

| Symbol | Qty | Entry | Now | P/L |
|---|---|---|---|---|
| ADI | 1 | $358.34 | $351.01 | -$7.33 |
| ALAB | 2 | $199.58 | $192.73 | -$13.70 |
| ALB | 6 | $81.19 | $80.74 | -$2.70 |
| AMAT | 1 | $333.41 | $286.00 | -$47.41 |
| AON | 1 | $322.55 | $324.77 | +$2.22 |
| AOS | 7 | $65.94 | $59.88 | -$42.45 |
| ARE | 12 | $37.74 | $37.95 | +$2.52 |
| ARM | 2 | $174.30 | $171.33 | -$5.94 |
| AXON | 1 | $436.95 | $423.43 | -$13.52 |
| BE | 2 | $207.21 | $205.00 | -$4.43 |
| CHTR | 2 | $173.43 | $177.66 | +$8.46 |
| CIEN | 1 | $268.83 | $253.06 | -$15.77 |
| CLX | 4 | $110.01 | $101.58 | -$33.72 |
| COHR | 2 | $244.32 | $239.02 | -$10.61 |
| COIN | 5 | $97.38 | $94.64 | -$13.68 |
| CRM | 3 | $163.15 | $152.20 | -$32.83 |
| CRWV | 9 | $53.48 | $51.45 | -$18.25 |
| CSGP | 15 | $31.75 | $30.80 | -$14.25 |
| CVNA | 6 | $80.45 | $77.31 | -$18.84 |
| DDOG | 2 | $196.60 | $200.90 | +$8.60 |
| DLTR | 3 | $143.74 | $147.44 | +$11.09 |
| ERIE | 1 | $251.83 | $251.39 | -$0.44 |
| EVRG | 6 | $81.50 | $82.49 | +$5.94 |
| EXPE | 2 | $235.07 | $225.03 | -$20.08 |
| FCX | 9 | $48.68 | $56.29 | +$68.49 |
| FICO | 1 | $674.67 | $599.32 | -$75.35 |
| FISV | 9 | $50.09 | $47.63 | -$22.14 |
| GEHC | 6 | $76.99 | $78.81 | +$10.92 |
| GEN | 15 | $32.47 | $34.60 | +$32.02 |
| HOOD | 6 | $72.75 | $70.05 | -$16.20 |
| KEYS | 1 | $314.31 | $295.01 | -$19.30 |
| LEN | 7 | $65.94 | $60.20 | -$40.18 |
| LITE | 1 | $620.00 | $607.03 | -$12.97 |
| LYB | 10 | $45.57 | $47.43 | +$18.60 |
| MU | 1 | $718.83 | $679.03 | -$39.80 |
| NBIS | 5 | $90.81 | $85.79 | -$25.08 |
| NCLH | 27 | $17.80 | $17.04 | -$20.52 |
| NOW | 5 | $82.82 | $81.28 | -$7.73 |
| NTAP | 2 | $201.60 | $202.05 | +$0.90 |
| NUE | 1 | $269.96 | $273.66 | +$3.70 |
| PHM | 4 | $112.81 | $108.36 | -$17.81 |
| RCL | 1 | $302.13 | $296.27 | -$5.86 |
| RKLB | 9 | $54.86 | $51.88 | -$26.79 |
| SNDK | 5 | $86.95 | $83.72 | -$16.18 |
| STZ | 3 | $134.21 | $127.12 | -$21.27 |
| TER | 2 | $220.19 | $214.50 | -$11.38 |
| TRI | 4 | $107.49 | $101.15 | -$25.37 |
| TWLO | 2 | $172.78 | $174.38 | +$3.20 |
| VST | 3 | $143.00 | $138.76 | -$12.72 |
| VTRS | 25 | $19.56 | $19.00 | -$14.00 |
- Includes split correction +$628.67 (SNDK, Alpaca paper bug)
- Report card (31 days to 2026-12-30): CAGR +2.8%, Sharpe 0.25, Sortino 0.39, max drawdown -10.1%, win days 42%, vol 35.2%, beta 1.17
- Holding 50 picks; last rebalance on 2026-12-30 data (11 orders queued)

### Trades today

| Time (NY) | Symbol | Side | Qty | Avg fill | Why |
|---|---|---|---|---|---|
| 09:30 | COIN | buy | 5 | $97.38 | rebalance: in |
| 09:30 | COHR | buy | 1 | $246.83 | rebalance: in |
| 09:31 | VST | buy | 3 | $143.00 | rebalance: in |
| 09:31 | ALB | buy | 6 | $81.19 | rebalance: in |
| 09:31 | ADM | sell | 8 | $62.14 | rebalance: out |
| 09:31 | SNPS | sell | 1 | $409.03 | rebalance: out |
| 09:31 | GOOG | sell | 1 | $277.89 | rebalance: out |
| 09:32 | ARM | buy | 2 | $174.30 | rebalance: in |
| 09:32 | BKR | sell | 10 | $48.83 | rebalance: out |
| 09:32 | RDDT | sell | 4 | $106.55 | rebalance: out |
| 09:32 | CRWV | buy | 9 | $53.48 | rebalance: in |

## 3. TradingAgents

- Value now: **$23,419.05**
- Change today: $0.00 (+0.00%)
- Since the $25,000.00 start: -$1,580.95 (-6.32%)
- Cash: $23,419.05
- Open positions: none
- Report card (35 days to 2026-12-30): CAGR +21.2%, Sharpe 0.75, Sortino 1.22, max drawdown -9.0%, win days 46%, vol 32.4%, beta 1.04

### Decisions today

None.

### Trades today

None.

### Plans, stops and scale-ins

- No stop, target or scale-in events today.

| Symbol | Side | Stop | Target | Pending scale-ins |
|---|---|---|---|---|
| BMY | short | none | none | none |
| NVDA | long | $105.78 | none | none |
| QQQ | short | none | none | none |
| SPY | short | $733.36 | none | none |

## 4. News shadow test

- Shocks today: 1: FCX +12.5%

| Rule | Closed trades | Avg % per trade |
|---|---|---|
| learned | 22 | -0.29% |
| llm | 64 | -0.37% |
| llm_mem | 5 | +3.13% |
| momentum | 542 | -0.04% |
| reversal | 542 | -0.16% |

## Problems

None.

## Research

- **Intraday agent, last session:** 1 rounds x 20 ideas with the web proposer in 201s. Best deflated reward went from 0.001 to 0.001. Held-out shots this session: 0 (5 of 5 this month). Strategies passing the held-out test (BH across all 8 shots ever): 0. Claude CLI cost this session: $0.99.
- **Claude CLI cost:** Claude CLI cost this session: $0.99.
- **Candidates awaiting approval:** None yet.
