<!-- pl: intraday=2.93 qlib=-250.74 ta=0.0 -->
# Trading report 2026-12-30 (Wednesday)

All times are New York time. Paper money only. Live paper accounts: Intraday (strategy: Noise band), qlib, TradingAgents; the news shadow test and the FinRL shadow account are simulated (no orders). The long-term account was retired 2026-11-09; day-trader-skill and Pelosi were retired 2026-11-23.

## All accounts

| Account | Value now | Today | Since start |
|---|---|---|---|
| Intraday | $26,474.41 | +$2.93 (+0.01%) | +$1,474.41 (+5.90%) |
| qlib | $25,097.77 | -$250.74 (-0.99%) | +$97.77 (+0.39%) |
| TradingAgents | $23,419.05 | $0.00 (+0.00%) | -$1,580.95 (-6.32%) |
| **Total** | **$74,991.23** | -$247.81 | -$8.77 |
| News trader (shadow, momentum-1d) | $26,739.98 | $0.00 (+0.00%) | +$1,739.98 (+6.96%) |
| News trader (shadow, llm-5d) | $25,560.48 | $0.00 (+0.00%) | +$560.48 (+2.24%) |
| News trader (shadow, llm_mem-5d) | $25,156.34 | $0.00 (+0.00%) | +$156.34 (+0.63%) |
| FinRL (shadow) | $23,201.18 | n/a | -$1,798.82 (-7.20%) |
| Noise band shadow (live_sim, simulated) | $25,477.69 | -$7.43 (-0.03%) | +$477.69 (+1.91%) |
| Noise band shadow (ewm_h10, simulated) | $25,367.72 | -$7.43 (-0.03%) | +$367.72 (+1.47%) |
| Noise band shadow (ewm_h3, simulated) | $25,427.66 | +$47.82 (+0.19%) | +$427.66 (+1.71%) |

## 1. Intraday

- Value now: **$26,474.41**
- Change today: +$2.93 (+0.01%)
- Since the $25,000.00 start: +$1,474.41 (+5.90%)
- Cash: $26,474.41
- Open positions: none
- Report card (39 days to 2026-12-30): CAGR +44.8%, Sharpe 3.95, Sortino 12.35, max drawdown -1.0%, win days 52%, vol 9.5%, beta -0.11

### Strategies

| Strategy | Status | Symbols | Since | Trades | Realized P/L | Win rate | Open |
|---|---|---|---|---|---|---|---|
| Noise band | live | SPY+QQQ | 2026-11-04 | 93 | +$1,485.42 | 56% | flat |
| Crypto momentum | live | BTC/USD+ETH/USD+SOL/USD | 2026-12-18 | 0 | +$0.00 | n/a | flat |
| **All strategies** | | | | 93 | +$1,485.42 | 56% | flat |

Realized P/L of the strategies adds up to the account's +$1,485.43.

### Trades today

| Time (NY) | Symbol | Side | Qty | Avg fill | Why |
|---|---|---|---|---|---|
| 12:02 | SPY | sell | 18 | $731.58 | short: price 731.68 vs upper 740.58, lower 732.06, VWAP 734.03 |
| 14:02 | QQQ | sell | 19 | $667.80 | short: price 668.27 vs upper 682.23, lower 668.83, VWAP 672.37 |
| 15:57 | SPY | buy | 18 | $729.57 | close-out at the close |
| 15:57 | QQQ | buy | 19 | $669.55 | close-out at the close |

### Intraday checks today

| Time (NY) | Symbol | Decision | Price | Upper | Lower | VWAP |
|---|---|---|---|---|---|---|
| 10:02 | SPY | flat | 735.95 | 738.78 | 733.86 | 736.46 |
| 10:02 | QQQ | flat | 676.66 | 680.4 | 670.66 | 676.42 |
| 11:02 | SPY | flat | 733.49 | 739.85 | 732.79 | 735.27 |
| 11:02 | QQQ | flat | 672.82 | 681.06 | 670.0 | 675.1 |
| 12:02 | SPY | short | 731.68 | 740.58 | 732.06 | 734.03 |
| 12:02 | QQQ | flat | 671.32 | 681.28 | 669.78 | 673.87 |
| 13:02 | SPY | short | 730.44 | 741.36 | 731.28 | 733.33 |
| 13:02 | QQQ | flat | 669.63 | 682.04 | 669.03 | 673.12 |
| 14:02 | SPY | short | 728.93 | 741.67 | 730.97 | 732.67 |
| 14:02 | QQQ | short | 668.27 | 682.23 | 668.83 | 672.37 |
| 15:02 | SPY | short | 728.12 | 741.8 | 730.84 | 731.51 |
| 15:02 | QQQ | short | 667.2 | 682.28 | 668.78 | 671.24 |
| 15:57 | SPY | flatten at close |  |  |  |  |
| 15:57 | QQQ | flatten at close |  |  |  |  |

## 2. qlib

- Value now: **$25,097.77**
- Change today: -$250.74 (-0.99%)
- Since the $25,000.00 start: +$97.77 (+0.39%)
- Cash: $3,355.85

| Symbol | Qty | Entry | Now | P/L |
|---|---|---|---|---|
| ADI | 1 | $358.34 | $354.56 | -$3.78 |
| ADM | 8 | $64.58 | $62.04 | -$20.35 |
| ALAB | 2 | $199.58 | $195.14 | -$8.88 |
| AMAT | 1 | $333.41 | $290.70 | -$42.71 |
| AON | 1 | $322.55 | $325.80 | +$3.25 |
| AOS | 7 | $65.94 | $60.77 | -$36.22 |
| ARE | 12 | $37.74 | $39.90 | +$25.92 |
| AXON | 1 | $436.95 | $432.50 | -$4.45 |
| BE | 2 | $207.21 | $209.83 | +$5.24 |
| BKR | 10 | $48.40 | $48.58 | +$1.82 |
| CHTR | 2 | $173.43 | $178.84 | +$10.82 |
| CIEN | 1 | $268.83 | $261.04 | -$7.79 |
| CLX | 4 | $110.01 | $102.74 | -$29.08 |
| COHR | 1 | $241.82 | $244.25 | +$2.43 |
| CRM | 3 | $163.15 | $153.09 | -$30.17 |
| CSGP | 15 | $31.75 | $30.96 | -$11.85 |
| CVNA | 6 | $80.45 | $78.09 | -$14.16 |
| DDOG | 2 | $196.60 | $203.18 | +$13.16 |
| DLTR | 3 | $143.74 | $149.38 | +$16.91 |
| ERIE | 1 | $251.83 | $252.87 | +$1.04 |
| EVRG | 6 | $81.50 | $83.31 | +$10.86 |
| EXPE | 2 | $235.07 | $229.19 | -$11.76 |
| FCX | 9 | $48.68 | $50.11 | +$12.90 |
| FICO | 1 | $674.67 | $604.73 | -$69.94 |
| FISV | 9 | $50.09 | $48.41 | -$15.12 |
| GEHC | 6 | $76.99 | $79.27 | +$13.68 |
| GEN | 15 | $32.47 | $35.39 | +$43.94 |
| GOOG | 1 | $276.58 | $278.30 | +$1.72 |
| HOOD | 6 | $72.75 | $70.32 | -$14.58 |
| KEYS | 1 | $314.31 | $299.63 | -$14.68 |
| LEN | 7 | $65.94 | $60.95 | -$34.92 |
| LITE | 1 | $620.00 | $619.40 | -$0.60 |
| LYB | 10 | $45.57 | $46.90 | +$13.30 |
| MU | 1 | $718.83 | $696.60 | -$22.23 |
| NBIS | 5 | $90.81 | $88.10 | -$13.54 |
| NCLH | 27 | $17.80 | $17.93 | +$3.51 |
| NOW | 5 | $82.82 | $80.94 | -$9.43 |
| NTAP | 2 | $201.60 | $206.61 | +$10.02 |
| NUE | 1 | $269.96 | $278.95 | +$8.99 |
| PHM | 4 | $112.81 | $110.52 | -$9.17 |
| RCL | 1 | $302.13 | $306.89 | +$4.76 |
| RDDT | 4 | $111.08 | $107.30 | -$15.14 |
| RKLB | 9 | $54.86 | $53.25 | -$14.50 |
| SNDK | 5 | $86.95 | $85.53 | -$7.10 |
| SNPS | 1 | $444.00 | $411.46 | -$32.54 |
| STZ | 3 | $134.21 | $127.64 | -$19.71 |
| TER | 2 | $220.19 | $217.00 | -$6.38 |
| TRI | 4 | $107.49 | $102.16 | -$21.33 |
| TWLO | 2 | $172.78 | $177.00 | +$8.44 |
| VTRS | 25 | $19.56 | $18.99 | -$14.34 |
- Includes split correction +$628.67 (SNDK, Alpaca paper bug)
- Report card (30 days to 2026-12-29): CAGR +12.0%, Sharpe 0.49, Sortino 0.78, max drawdown -10.1%, win days 43%, vol 35.7%, beta 1.16
- Holding 50 picks; last rebalance on 2026-12-29 data (10 orders queued)

### Trades today

| Time (NY) | Symbol | Side | Qty | Avg fill | Why |
|---|---|---|---|---|---|
| 09:30 | HOOD | buy | 6 | $72.75 | rebalance: in |
| 09:30 | FISV | buy | 9 | $50.09 | rebalance: in |
| 09:30 | FTNT | sell | 2 | $211.17 | rebalance: out |
| 09:30 | CASY | sell | 1 | $772.43 | rebalance: out |
| 09:31 | ALLE | sell | 2 | $182.32 | rebalance: out |
| 09:31 | MU | buy | 1 | $718.83 | rebalance: in |
| 09:31 | ALAB | buy | 2 | $199.58 | rebalance: in |
| 09:32 | DIS | sell | 3 | $135.55 | rebalance: out |
| 09:33 | KDP | sell | 13 | $33.43 | rebalance: out |
| 09:34 | NBIS | buy | 5 | $90.81 | rebalance: in |

## 3. TradingAgents

- Value now: **$23,419.05**
- Change today: $0.00 (+0.00%)
- Since the $25,000.00 start: -$1,580.95 (-6.32%)
- Cash: $23,419.05
- Open positions: none
- Report card (34 days to 2026-12-29): CAGR +24.4%, Sharpe 0.82, Sortino 1.35, max drawdown -9.0%, win days 47%, vol 32.8%, beta 1.05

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

- Shocks today: 0

| Rule | Closed trades | Avg % per trade |
|---|---|---|
| learned | 22 | -0.29% |
| llm | 64 | -0.37% |
| llm_mem | 5 | +3.13% |
| momentum | 540 | -0.05% |
| reversal | 540 | -0.15% |

## Problems

None.

## Research

- **Intraday agent, last session:** 1 rounds x 20 ideas with the web proposer in 246s. Best deflated reward went from 0.001 to 0.001. Held-out shots this session: 0 (5 of 5 this month). Strategies passing the held-out test (BH across all 8 shots ever): 0. Claude CLI cost this session: $1.21.
- **Claude CLI cost:** Claude CLI cost this session: $1.21.
- **Candidates awaiting approval:** None yet.
