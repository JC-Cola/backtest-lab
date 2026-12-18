<!-- pl: intraday=116.82 qlib=277.01 ta=229.58 -->
# Trading report 2026-12-18 (Friday)

All times are New York time. Paper money only. Live paper accounts: Intraday (strategy: Noise band), qlib, TradingAgents; the news shadow test and the FinRL shadow account are simulated (no orders). The long-term account was retired 2026-11-09; day-trader-skill and Pelosi were retired 2026-11-23.

## All accounts

| Account | Value now | Today | Since start |
|---|---|---|---|
| Intraday | $26,482.57 | +$116.82 (+0.44%) | +$1,482.57 (+5.93%) |
| qlib | $25,303.38 | +$277.01 (+1.11%) | +$303.38 (+1.21%) |
| TradingAgents | $23,475.34 | +$229.58 (+0.99%) | -$1,524.66 (-6.10%) |
| **Total** | **$75,261.29** | +$623.41 | +$261.29 |
| News trader (shadow, momentum-1d) | $26,503.67 | +$251.03 (+0.96%) | +$1,503.67 (+6.01%) |
| News trader (shadow, llm-5d) | $25,732.44 | +$18.83 (+0.07%) | +$732.44 (+2.93%) |
| News trader (shadow, llm_mem-5d) | $25,156.34 | $0.00 (+0.00%) | +$156.34 (+0.63%) |
| FinRL (shadow) | $23,201.18 | n/a | -$1,798.82 (-7.20%) |
| Noise band shadow (live_sim, simulated) | $25,503.74 | +$112.99 (+0.45%) | +$503.74 (+2.01%) |
| Noise band shadow (ewm_h10, simulated) | $25,375.15 | +$42.78 (+0.17%) | +$375.15 (+1.50%) |
| Noise band shadow (ewm_h3, simulated) | $25,379.84 | +$42.78 (+0.17%) | +$379.84 (+1.52%) |

## 1. Intraday

- Value now: **$26,482.57**
- Change today: +$116.82 (+0.44%)
- Since the $25,000.00 start: +$1,482.57 (+5.93%)
- Cash: $26,482.57
- Open positions: none
- Report card (32 days to 2026-12-18): CAGR +57.4%, Sharpe 4.40, Sortino 13.71, max drawdown -1.0%, win days 53%, vol 10.4%, beta -0.11

### Strategies

| Strategy | Status | Symbols | Since | Trades | Realized P/L | Win rate | Open |
|---|---|---|---|---|---|---|---|
| Noise band | live | SPY+QQQ | 2026-11-04 | 87 | +$1,492.75 | 59% | flat |
| Crypto momentum | live | BTC/USD+ETH/USD+SOL/USD | 2026-12-18 | 0 | +$0.00 | n/a | flat |
| **All strategies** | | | | 87 | +$1,492.75 | 59% | flat |

Realized P/L of the strategies adds up to the account's +$1,492.76.

### Trades today

| Time (NY) | Symbol | Side | Qty | Avg fill | Why |
|---|---|---|---|---|---|
| 11:02 | SPY | buy | 18 | $725.05 | long: price 724.88 vs upper 720.51, lower 713.13, VWAP 719.85 |
| 11:02 | QQQ | buy | 19 | $672.53 | long: price 672.3 vs upper 672.27, lower 660.11, VWAP 667.6 |
| 15:57 | QQQ | sell | 19 | $677.24 | close-out at the close |
| 15:57 | SPY | sell | 18 | $726.57 | close-out at the close |

### Intraday checks today

| Time (NY) | Symbol | Decision | Price | Upper | Lower | VWAP |
|---|---|---|---|---|---|---|
| 10:01 | SPY | flat | 718.38 | 719.15 | 714.49 | 717.59 |
| 10:01 | QQQ | flat | 666.62 | 671.06 | 661.32 | 666.38 |
| 11:02 | SPY | long | 724.88 | 720.51 | 713.13 | 719.85 |
| 11:02 | QQQ | long | 672.3 | 672.27 | 660.11 | 667.6 |
| 12:02 | SPY | long | 727.73 | 720.54 | 713.1 | 721.63 |
| 12:02 | QQQ | long | 676.2 | 672.0 | 660.39 | 669.82 |
| 13:02 | SPY | long | 726.03 | 722.07 | 711.57 | 722.87 |
| 13:02 | QQQ | long | 674.85 | 673.87 | 658.52 | 671.2 |
| 14:02 | SPY | long | 726.83 | 722.09 | 711.55 | 723.38 |
| 14:02 | QQQ | long | 676.69 | 673.66 | 658.73 | 671.51 |
| 15:32 | SPY | long | 726.62 | 722.85 | 710.79 | 724.07 |
| 15:32 | QQQ | long | 676.07 | 674.19 | 658.2 | 672.32 |
| 15:57 | SPY | flatten at close |  |  |  |  |
| 15:57 | QQQ | flatten at close |  |  |  |  |

## 2. qlib

- Value now: **$25,303.38**
- Change today: +$277.01 (+1.11%)
- Since the $25,000.00 start: +$303.38 (+1.21%)
- Cash: $3,996.98

| Symbol | Qty | Entry | Now | P/L |
|---|---|---|---|---|
| ACN | 2 | $230.78 | $221.00 | -$19.55 |
| ADI | 1 | $358.34 | $367.15 | +$8.81 |
| ADM | 6 | $65.67 | $61.51 | -$24.95 |
| ADSK | 2 | $240.75 | $223.44 | -$34.62 |
| ALB | 6 | $79.00 | $81.28 | +$13.70 |
| ALLE | 2 | $186.37 | $181.35 | -$10.05 |
| ALNY | 2 | $169.15 | $173.25 | +$8.20 |
| AMAT | 1 | $333.41 | $326.75 | -$6.66 |
| AON | 1 | $322.55 | $320.01 | -$2.54 |
| AOS | 7 | $65.94 | $60.86 | -$35.56 |
| APA | 11 | $44.45 | $40.35 | -$45.06 |
| APP | 1 | $432.00 | $489.68 | +$57.68 |
| ARE | 12 | $37.74 | $38.59 | +$10.20 |
| BKR | 10 | $48.40 | $47.20 | -$11.98 |
| CBOE | 1 | $363.87 | $370.69 | +$6.82 |
| CHTR | 2 | $173.43 | $183.91 | +$20.97 |
| CMG | 13 | $34.39 | $35.68 | +$16.77 |
| COIN | 4 | $114.23 | $93.76 | -$81.88 |
| CRM | 3 | $163.15 | $157.80 | -$16.04 |
| DIS | 3 | $125.53 | $129.00 | +$10.40 |
| DLTR | 3 | $143.74 | $151.14 | +$22.18 |
| EFX | 2 | $164.72 | $167.61 | +$5.79 |
| EIX | 7 | $61.83 | $63.70 | +$13.15 |
| ERIE | 1 | $251.83 | $255.04 | +$3.21 |
| ETN | 1 | $314.88 | $335.34 | +$20.46 |
| FCX | 9 | $48.68 | $50.90 | +$19.98 |
| FICO | 1 | $674.67 | $633.16 | -$41.51 |
| FTNT | 2 | $185.50 | $190.05 | +$9.10 |
| GDDY | 4 | $101.00 | $101.95 | +$3.78 |
| GEHC | 6 | $76.99 | $77.92 | +$5.60 |
| GOOG | 1 | $276.58 | $278.79 | +$2.21 |
| HAS | 4 | $108.90 | $112.37 | +$13.86 |
| IBKR | 6 | $77.70 | $81.00 | +$19.77 |
| JBHT | 2 | $221.00 | $220.74 | -$0.51 |
| KDP | 13 | $34.34 | $33.32 | -$13.31 |
| LEN | 7 | $65.94 | $64.00 | -$13.58 |
| LYB | 10 | $45.57 | $46.99 | +$14.16 |
| LYV | 2 | $189.90 | $190.57 | +$1.33 |
| MGM | 15 | $33.07 | $33.56 | +$7.37 |
| MPC | 1 | $362.50 | $359.87 | -$2.63 |
| MRNA | 2 | $243.81 | $240.16 | -$7.29 |
| NCLH | 26 | $18.73 | $19.48 | +$19.63 |
| NOW | 5 | $82.82 | $79.62 | -$16.01 |
| OMC | 5 | $90.25 | $86.29 | -$19.82 |
| QCOM | 2 | $159.41 | $168.47 | +$18.11 |
| RCL | 1 | $316.93 | $326.00 | +$9.07 |
| SBUX | 4 | $100.99 | $104.92 | +$15.72 |
| SNPS | 1 | $444.00 | $480.86 | +$36.86 |
| TPL | 1 | $261.21 | $272.98 | +$11.77 |
| TRI | 4 | $107.49 | $100.23 | -$29.05 |
- Includes split correction +$628.67 (SNDK, Alpaca paper bug)
- Report card (23 days to 2026-12-17): CAGR +0.3%, Sharpe 0.20, Sortino 0.32, max drawdown -10.1%, win days 39%, vol 40.7%, beta 1.20
- Holding 50 picks; last rebalance on 2026-12-17 data (11 orders queued)

### Trades today

| Time (NY) | Symbol | Side | Qty | Avg fill | Why |
|---|---|---|---|---|---|
| 09:30 | CRWV | sell | 10 | $51.28 | rebalance: out |
| 09:30 | FTNT | buy | 2 | $185.50 | rebalance: in |
| 09:30 | QCOM | sell | 1 | $164.92 | rebalance: out |
| 09:30 | SKYD | sell | 61 | $8.54 | rebalance: out |
| 09:30 | JBHT | buy | 2 | $221.00 | rebalance: in |
| 09:31 | LEN | buy | 7 | $65.94 | rebalance: in |
| 09:31 | ADI | buy | 1 | $358.34 | rebalance: in |
| 09:31 | APTV | sell | 13 | $36.15 | rebalance: out |
| 09:33 | LYV | buy | 2 | $189.90 | rebalance: in |
| 09:33 | BE | sell | 2 | $213.22 | rebalance: out |
| 09:33 | RVTY | sell | 3 | $157.46 | rebalance: out |

## 3. TradingAgents

- Value now: **$23,475.34**
- Change today: +$229.58 (+0.99%)
- Since the $25,000.00 start: -$1,524.66 (-6.10%)
- Cash: $4,555.97

| Symbol | Qty | Entry | Now | P/L |
|---|---|---|---|---|
| APO | 13 | $114.52 | $114.12 | -$5.26 |
| AVGO | 3 | $382.68 | $390.13 | +$22.36 |
| AXP | 5 | $300.80 | $302.30 | +$7.50 |
| BAC | 33 | $46.35 | $46.58 | +$7.50 |
| COF | 9 | $170.25 | $170.61 | +$3.24 |
| CTAS | 6 | $227.30 | $224.49 | -$16.86 |
| GOOG | 5 | $274.42 | $278.79 | +$21.85 |
| HOOD | 21 | $71.43 | $73.64 | +$46.38 |
| MPWR | 1 | $1,514.00 | $1,537.67 | +$23.67 |
| MSFT | 3 | $443.49 | $451.58 | +$24.26 |
| NVDA | 11 | $135.98 | $140.91 | +$54.28 |
| NXPI | 5 | $270.03 | $273.59 | +$17.80 |
| ON | 21 | $69.69 | $71.66 | +$41.31 |
| TKO | -7 | $208.87 | $212.75 | -$27.17 |
| WFC | 20 | $77.96 | $78.40 | +$8.72 |
- Report card (27 days to 2026-12-17): CAGR +21.8%, Sharpe 0.71, Sortino 1.16, max drawdown -9.0%, win days 48%, vol 36.8%, beta 1.09

### Decisions today

None.

### Trades today

| Time (NY) | Symbol | Side | Qty | Avg fill | Why |
|---|---|---|---|---|---|
| 09:30 | GOOG | buy | 5 | $274.42 | no matching decision |
| 09:30 | TKO | sell | 7 | $208.87 | Hold: Maintain current position with a neutral stance due to conflicting signals between strong momentum and extended valuations. |
| 09:31 | COF | buy | 9 | $170.25 | no matching decision |
| 09:31 | MPWR | buy | 1 | $1,514.00 | no matching decision |
| 09:31 | AXP | buy | 5 | $300.80 | no matching decision |
| 09:32 | HOOD | buy | 21 | $71.43 | Overweight: Initiate a long position at 2.5% of the portfolio to balance fundamental value against elevated technical volatility. |
| 09:33 | NXPI | buy | 5 | $270.03 | no matching decision |
| 09:33 | AVGO | buy | 3 | $382.68 | no matching decision |
| 09:33 | BAC | buy | 33 | $46.35 | no matching decision |
| 09:33 | WFC | buy | 20 | $77.96 | no matching decision |
| 09:33 | NVDA | buy | 11 | $135.98 | Overweight: Initiate a 2.5% core position in NVDA, utilizing a tiered entry strategy to mitigate high ATR volatility rather than an aggressive full-siz... |
| 09:33 | CTAS | buy | 6 | $227.30 | no matching decision |
| 09:33 | MSFT | buy | 3 | $443.49 | no matching decision |
| 09:34 | ON | buy | 21 | $69.69 | no matching decision |
| 09:34 | APO | buy | 13 | $114.52 | no matching decision |

### Plans, stops and scale-ins

- No stop, target or scale-in events today.

| Symbol | Side | Stop | Target | Pending scale-ins |
|---|---|---|---|---|
| BMY | short | none | none | none |
| NVDA | long | $105.78 | none | none |
| QQQ | short | none | none | none |
| SPY | short | $733.36 | none | none |

## 4. News shadow test

- Shocks today: 7: DRI +5.8%, NKE -6.7%, CCL +6.5%, TMUS +5.5%, CMCSA +4.3%, NUE +5.1%, AAPL +2.8%

| Rule | Closed trades | Avg % per trade |
|---|---|---|
| learned | 7 | +1.62% |
| llm | 63 | -0.44% |
| llm_mem | 5 | +3.13% |
| momentum | 440 | -0.05% |
| reversal | 440 | -0.15% |

## Problems

None.

## Research

- **Intraday agent, last session:** 1 rounds x 20 ideas with the web proposer in 103s. Best deflated reward went from 0.000 to 0.000. Held-out shots this session: 0 (5 of 5 this month). Strategies passing the held-out test (BH across all 8 shots ever): 0. Claude CLI cost this session: $0.26.
- **Claude CLI cost:** Claude CLI cost this session: $0.26.
- **Candidates awaiting approval:** None yet.
