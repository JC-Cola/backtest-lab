<!-- pl: intraday=290.51 qlib=521.64 ta=88.53 -->
# Trading report 2026-12-17 (Thursday)

All times are New York time. Paper money only. Live paper accounts: Intraday (strategy: Noise band), qlib, TradingAgents; the news shadow test and the FinRL shadow account are simulated (no orders). The long-term account was retired 2026-11-09; day-trader-skill and Pelosi were retired 2026-11-23.

## All accounts

| Account | Value now | Today | Since start |
|---|---|---|---|
| Intraday | $26,366.29 | +$290.51 (+1.11%) | +$1,366.29 (+5.47%) |
| qlib | $25,021.07 | +$521.64 (+2.13%) | +$21.07 (+0.08%) |
| TradingAgents | $23,245.82 | +$88.53 (+0.38%) | -$1,754.18 (-7.02%) |
| **Total** | **$74,633.18** | +$900.68 | -$366.82 |
| News trader (shadow, momentum-1d) | $26,252.64 | +$303.79 (+1.17%) | +$1,252.64 (+5.01%) |
| News trader (shadow, llm-5d) | $25,713.61 | +$543.19 (+2.16%) | +$713.61 (+2.85%) |
| News trader (shadow, llm_mem-5d) | $25,156.34 | +$28.04 (+0.11%) | +$156.34 (+0.63%) |
| FinRL (shadow) | $23,201.18 | n/a | -$1,798.82 (-7.20%) |
| Noise band shadow (live_sim, simulated) | $25,390.75 | +$273.75 (+1.09%) | +$390.75 (+1.56%) |
| Noise band shadow (ewm_h10, simulated) | $25,332.37 | +$273.75 (+1.09%) | +$332.37 (+1.33%) |
| Noise band shadow (ewm_h3, simulated) | $25,337.06 | +$273.75 (+1.09%) | +$337.06 (+1.35%) |

## 1. Intraday

- Value now: **$26,366.29**
- Change today: +$290.51 (+1.11%)
- Since the $25,000.00 start: +$1,366.29 (+5.47%)
- Cash: $26,366.29
- Open positions: none
- Report card (31 days to 2026-12-17): CAGR +54.1%, Sharpe 4.14, Sortino 12.88, max drawdown -1.0%, win days 50%, vol 10.6%, beta -0.11

### Strategies

| Strategy | Status | Symbols | Since | Trades | Realized P/L | Win rate | Open |
|---|---|---|---|---|---|---|---|
| Noise band | live | SPY+QQQ | 2026-11-04 | 84 | +$1,254.00 | 57% | flat |
| **All strategies** | | | | 84 | +$1,254.00 | 57% | flat |

Realized P/L of the strategies adds up to the account's +$1,254.01.

### Trades today

| Time (NY) | Symbol | Side | Qty | Avg fill | Why |
|---|---|---|---|---|---|
| 10:02 | SPY | buy | 18 | $711.27 | long: price 711.15 vs upper 706.95, lower 694.07, VWAP 708.75 |
| 10:02 | QQQ | buy | 19 | $657.92 | long: price 657.74 vs upper 654.1, lower 635.57, VWAP 655.11 |
| 15:57 | QQQ | sell | 19 | $666.79 | close-out at the close |
| 15:57 | SPY | sell | 18 | $718.04 | close-out at the close |

### Intraday checks today

| Time (NY) | Symbol | Decision | Price | Upper | Lower | VWAP |
|---|---|---|---|---|---|---|
| 10:02 | SPY | long | 711.15 | 706.95 | 694.07 | 708.75 |
| 10:02 | QQQ | long | 657.74 | 654.1 | 635.57 | 655.11 |
| 11:02 | SPY | long | 712.6 | 707.95 | 693.08 | 710.47 |
| 11:02 | QQQ | long | 659.36 | 654.84 | 634.84 | 657.58 |
| 12:02 | SPY | long | 715.84 | 707.77 | 693.27 | 711.58 |
| 12:02 | QQQ | long | 663.45 | 654.31 | 635.37 | 658.67 |
| 13:02 | SPY | long | 716.96 | 709.26 | 691.79 | 712.53 |
| 13:02 | QQQ | long | 664.58 | 656.34 | 633.37 | 659.75 |
| 14:02 | SPY | long | 716.39 | 709.35 | 691.71 | 713.1 |
| 14:02 | QQQ | long | 664.28 | 656.06 | 633.65 | 660.44 |
| 15:02 | SPY | long | 718.5 | 709.47 | 691.58 | 713.57 |
| 15:02 | QQQ | long | 666.15 | 656.11 | 633.6 | 661.16 |
| 15:57 | SPY | flatten at close |  |  |  |  |
| 15:57 | QQQ | flatten at close |  |  |  |  |

## 2. qlib

- Value now: **$25,021.07**
- Change today: +$521.64 (+2.13%)
- Since the $25,000.00 start: +$21.07 (+0.08%)
- Cash: $3,442.32

| Symbol | Qty | Entry | Now | P/L |
|---|---|---|---|---|
| ACN | 2 | $230.78 | $214.47 | -$32.61 |
| ADM | 6 | $65.67 | $61.96 | -$22.23 |
| ADSK | 2 | $240.75 | $219.00 | -$43.50 |
| ALB | 6 | $79.00 | $81.47 | +$14.85 |
| ALLE | 2 | $186.37 | $180.08 | -$12.58 |
| ALNY | 2 | $169.15 | $171.79 | +$5.28 |
| AMAT | 1 | $333.41 | $320.12 | -$13.29 |
| AON | 1 | $322.55 | $316.49 | -$6.06 |
| AOS | 7 | $65.94 | $60.52 | -$37.97 |
| APA | 11 | $44.45 | $39.15 | -$58.30 |
| APP | 1 | $432.00 | $449.93 | +$17.93 |
| APTV | 13 | $34.14 | $36.13 | +$25.87 |
| ARE | 12 | $37.74 | $38.72 | +$11.73 |
| BE | 2 | $178.78 | $208.00 | +$58.44 |
| BKR | 10 | $48.40 | $46.05 | -$23.48 |
| CBOE | 1 | $363.87 | $364.22 | +$0.35 |
| CHTR | 2 | $173.43 | $173.14 | -$0.58 |
| CMG | 13 | $34.39 | $34.70 | +$4.02 |
| COIN | 4 | $114.23 | $92.40 | -$87.32 |
| CRM | 3 | $163.15 | $159.72 | -$10.28 |
| CRWV | 10 | $46.47 | $50.66 | +$41.95 |
| DIS | 3 | $125.53 | $126.78 | +$3.74 |
| DLTR | 3 | $143.74 | $147.50 | +$11.27 |
| EFX | 2 | $164.72 | $166.37 | +$3.30 |
| EIX | 7 | $61.83 | $63.43 | +$11.23 |
| ERIE | 1 | $251.83 | $252.87 | +$1.04 |
| ETN | 1 | $314.88 | $329.00 | +$14.12 |
| FCX | 9 | $48.68 | $50.40 | +$15.48 |
| FICO | 1 | $674.67 | $633.13 | -$41.54 |
| GDDY | 4 | $101.00 | $98.83 | -$8.68 |
| GEHC | 6 | $76.99 | $76.98 | -$0.06 |
| GOOG | 1 | $276.58 | $274.27 | -$2.31 |
| HAS | 4 | $108.90 | $115.15 | +$25.00 |
| IBKR | 6 | $77.70 | $80.27 | +$15.39 |
| KDP | 13 | $34.34 | $33.10 | -$16.12 |
| LYB | 10 | $45.57 | $47.01 | +$14.40 |
| MGM | 15 | $33.07 | $34.05 | +$14.66 |
| MPC | 1 | $362.50 | $354.68 | -$7.82 |
| MRNA | 2 | $243.81 | $244.58 | +$1.55 |
| NCLH | 26 | $18.73 | $18.19 | -$13.91 |
| NOW | 5 | $82.82 | $79.27 | -$17.78 |
| OMC | 5 | $90.25 | $85.70 | -$22.75 |
| QCOM | 3 | $159.41 | $165.10 | +$17.06 |
| RCL | 1 | $316.93 | $307.51 | -$9.42 |
| RVTY | 3 | $151.76 | $155.88 | +$12.37 |
| SBUX | 4 | $100.99 | $103.09 | +$8.42 |
| SKYD | 61 | $6.35 | $8.50 | +$131.34 |
| SNPS | 1 | $444.00 | $471.97 | +$27.97 |
| TPL | 1 | $261.21 | $276.78 | +$15.57 |
| TRI | 4 | $107.49 | $101.37 | -$24.49 |
- Includes split correction +$628.67 (SNDK, Alpaca paper bug)
- Report card (22 days to 2026-12-16): CAGR -41.0%, Sharpe -0.91, Sortino -1.27, max drawdown -12.6%, win days 36%, vol 46.6%, beta 1.50
- Holding 50 picks; last rebalance on 2026-12-16 data (11 orders queued)

### Trades today

| Time (NY) | Symbol | Side | Qty | Avg fill | Why |
|---|---|---|---|---|---|
| 09:30 | TMO | sell | 1 | $706.01 | rebalance: out |
| 09:31 | CMG | buy | 13 | $34.39 | rebalance: in |
| 09:31 | BG | sell | 5 | $86.63 | rebalance: out |
| 09:31 | CBOE | buy | 1 | $363.87 | rebalance: in |
| 09:32 | FDS | sell | 1 | $315.94 | rebalance: out |
| 09:32 | JKHY | sell | 3 | $147.31 | rebalance: out |
| 09:32 | CRM | buy | 1 | $156.74 | rebalance: in |
| 09:32 | LYB | buy | 10 | $45.57 | rebalance: in |
| 09:33 | SBUX | buy | 4 | $100.99 | rebalance: in |
| 09:33 | FISV | sell | 9 | $46.87 | rebalance: out |
| 09:34 | DIS | buy | 3 | $125.53 | rebalance: in |

## 3. TradingAgents

- Value now: **$23,245.82**
- Change today: +$88.53 (+0.38%)
- Since the $25,000.00 start: -$1,754.18 (-7.02%)
- Cash: $23,245.82
- Open positions: none
- Report card (26 days to 2026-12-16): CAGR -2.4%, Sharpe 0.11, Sortino 0.17, max drawdown -9.0%, win days 46%, vol 36.8%, beta 1.17

### Decisions today

None.

### Trades today

| Time (NY) | Symbol | Side | Qty | Avg fill | Why |
|---|---|---|---|---|---|
| 09:31 | QQQ | buy | 3 | $652.15 | Underweight: Reduce current QQQ exposure by 25-30% to mitigate downside risk from the prevailing structural downtrend and elevated volatility. |
| 09:33 | SPY | buy | 3 | $706.34 | Hold: Maintain current exposure to SPY while observing key support and resistance levels. |
| 09:34 | BMY | buy | 21 | $53.29 | Exit: dropped off tonight's watchlist: position closed at the next open |
| 09:34 | NVDA | sell | 17 | $132.41 | Overweight: Initiate a partial position in NVDA to exploit the valuation dislocation while mitigating high-ATR volatility. |

### Plans, stops and scale-ins

- No stop, target or scale-in events today.

| Symbol | Side | Stop | Target | Pending scale-ins |
|---|---|---|---|---|
| BMY | short | none | none | none |
| NVDA | long | $105.78 | none | none |
| QQQ | short | none | none | none |
| SPY | short | $733.36 | none | none |

## 4. News shadow test

- Shocks today: 15: TKO -4.8%, HOOD +12.2%, WFC +3.7%, CTAS +3.6%, AVGO +8.2%, APO +6.5%, COF +3.5%, ON +9.5%, NVDA +12.0%, MPWR +11.5%

| Rule | Closed trades | Avg % per trade |
|---|---|---|
| learned | 6 | +2.23% |
| llm | 63 | -0.44% |
| llm_mem | 5 | +3.13% |
| momentum | 412 | -0.10% |
| reversal | 412 | -0.10% |

## Problems

None.

## Research

- **Intraday agent, last session:** 1 rounds x 10 ideas with the evolution proposer in 17s. Best deflated reward went from 0.001 to 0.001. Held-out shots this session: 0 (5 of 5 this month). Strategies passing the held-out test (BH across all 8 shots ever): 0.
- **Claude CLI cost:** not reported in these notes
- **Candidates awaiting approval:** None yet.
