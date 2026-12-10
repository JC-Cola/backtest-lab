<!-- pl: intraday=276.75 qlib=-706.68 ta=-155.23 -->
# Trading report 2026-12-10 (Thursday)

All times are New York time. Paper money only. Live paper accounts: Intraday (strategy: Noise band), qlib, TradingAgents; the news shadow test and the FinRL shadow account are simulated (no orders). The long-term account was retired 2026-11-09; day-trader-skill and Pelosi were retired 2026-11-23.

## All accounts

| Account | Value now | Today | Since start |
|---|---|---|---|
| Intraday | $26,227.37 | +$276.75 (+1.07%) | +$1,227.37 (+4.91%) |
| qlib | $24,737.82 | -$706.68 (-2.78%) | -$262.18 (-1.05%) |
| TradingAgents | $23,296.96 | -$155.23 (-0.66%) | -$1,703.04 (-6.81%) |
| **Total** | **$74,262.15** | -$585.16 | -$737.85 |
| News trader (shadow, momentum-1d) | $25,346.23 | -$98.86 (-0.39%) | +$346.23 (+1.38%) |
| News trader (shadow, llm-5d) | $24,901.48 | -$296.48 (-1.18%) | -$98.52 (-0.39%) |
| News trader (shadow, learned) | $25,078.90 | +$78.90 (+0.32%) | +$78.90 (+0.32%) |
| News trader (shadow, llm_mem-5d) | $25,045.64 | +$45.64 (+0.18%) | +$45.64 (+0.18%) |
| FinRL (shadow) | $24,616.55 | n/a | -$383.45 (-1.53%) |
| Noise band shadow (live_sim, simulated) | $25,272.63 | +$291.29 (+1.17%) | +$272.63 (+1.09%) |
| Noise band shadow (ewm_h10, simulated) | $25,242.89 | +$291.29 (+1.17%) | +$242.89 (+0.97%) |
| Noise band shadow (ewm_h3, simulated) | $25,201.82 | +$291.29 (+1.17%) | +$201.82 (+0.81%) |

## 1. Intraday

- Value now: **$26,227.37**
- Change today: +$276.75 (+1.07%)
- Since the $25,000.00 start: +$1,227.37 (+4.91%)
- Cash: $26,227.37
- Open positions: none
- Report card (26 days to 2026-12-10): CAGR +59.0%, Sharpe 4.30, Sortino 13.73, max drawdown -1.0%, win days 54%, vol 10.9%, beta -0.18

### Strategies

| Strategy | Status | Symbols | Since | Trades | Realized P/L | Win rate | Open |
|---|---|---|---|---|---|---|---|
| Noise band | live | SPY+QQQ | 2026-11-04 | 61 | +$957.85 | 56% | flat |
| **All strategies** | | | | 61 | +$957.85 | 56% | flat |

Realized P/L of the strategies adds up to the account's +$957.85.

### Trades today

| Time (NY) | Symbol | Side | Qty | Avg fill | Why |
|---|---|---|---|---|---|
| 11:02 | SPY | sell | 18 | $711.24 | short: price 712.09 vs upper 727.92, lower 714.81, VWAP 718.81 |
| 11:02 | QQQ | sell | 20 | $640.52 | short: price 641.59 vs upper 659.1, lower 641.68, VWAP 648.76 |
| 15:57 | SPY | buy | 18 | $704.22 | close-out at the close |
| 15:57 | QQQ | buy | 20 | $633.00 | close-out at the close |

### Intraday checks today

| Time (NY) | Symbol | Decision | Price | Upper | Lower | VWAP |
|---|---|---|---|---|---|---|
| 10:01 | SPY | flat | 721.53 | 727.05 | 715.67 | 722.78 |
| 10:01 | QQQ | flat | 654.53 | 656.8 | 643.95 | 654.17 |
| 11:02 | SPY | short | 712.09 | 727.92 | 714.81 | 718.81 |
| 11:02 | QQQ | short | 641.59 | 659.1 | 641.68 | 648.76 |
| 12:02 | SPY | short | 711.23 | 727.97 | 714.76 | 716.77 |
| 12:02 | QQQ | short | 641.04 | 659.33 | 641.45 | 647.05 |
| 13:02 | SPY | short | 707.13 | 729.82 | 712.93 | 715.76 |
| 13:02 | QQQ | short | 636.95 | 660.81 | 639.98 | 645.69 |
| 14:02 | SPY | short | 705.97 | 729.96 | 712.79 | 714.15 |
| 14:02 | QQQ | short | 634.83 | 661.15 | 639.65 | 643.6 |
| 15:02 | SPY | short | 705.69 | 730.75 | 712.0 | 713.17 |
| 15:02 | QQQ | short | 634.81 | 662.34 | 638.47 | 642.46 |
| 15:57 | SPY | flatten at close |  |  |  |  |
| 15:57 | QQQ | flatten at close |  |  |  |  |

## 2. qlib

- Value now: **$24,737.82**
- Change today: -$706.68 (-2.78%)
- Since the $25,000.00 start: -$262.18 (-1.05%)
- Cash: $2,790.97

| Symbol | Qty | Entry | Now | P/L |
|---|---|---|---|---|
| ADM | 6 | $65.67 | $63.58 | -$12.51 |
| ADSK | 2 | $240.75 | $230.95 | -$19.60 |
| ALAB | 2 | $187.56 | $179.30 | -$16.53 |
| AMAT | 1 | $333.41 | $297.79 | -$35.62 |
| AMD | 1 | $421.79 | $407.10 | -$14.69 |
| AOS | 7 | $65.94 | $63.58 | -$16.55 |
| APA | 11 | $44.45 | $43.58 | -$9.57 |
| BA | 3 | $164.62 | $157.76 | -$20.57 |
| BG | 5 | $94.83 | $90.21 | -$23.08 |
| BIIB | 1 | $261.44 | $301.41 | +$39.97 |
| BKR | 10 | $48.40 | $46.72 | -$16.78 |
| BX | 4 | $118.06 | $112.44 | -$22.48 |
| CBOE | 1 | $354.50 | $373.58 | +$19.08 |
| CCL | 17 | $28.40 | $29.05 | +$11.05 |
| CDNS | 1 | $287.96 | $295.75 | +$7.79 |
| COIN | 4 | $114.23 | $100.02 | -$56.84 |
| CRWV | 10 | $46.47 | $43.45 | -$30.15 |
| DASH | 2 | $155.80 | $162.01 | +$12.42 |
| DLTR | 3 | $143.74 | $144.59 | +$2.54 |
| EFX | 2 | $178.56 | $174.22 | -$8.68 |
| FICO | 1 | $674.67 | $624.11 | -$50.56 |
| FISV | 9 | $61.57 | $48.86 | -$114.39 |
| GDDY | 4 | $101.00 | $99.50 | -$6.00 |
| GEHC | 5 | $81.99 | $77.96 | -$20.13 |
| GIS | 15 | $31.90 | $31.85 | -$0.81 |
| GOOG | 1 | $276.58 | $267.58 | -$9.00 |
| HAS | 4 | $108.90 | $117.57 | +$34.68 |
| HUBB | 1 | $437.98 | $418.91 | -$19.07 |
| IBKR | 6 | $77.70 | $77.33 | -$2.25 |
| JKHY | 3 | $171.93 | $162.75 | -$27.55 |
| KDP | 13 | $34.34 | $33.09 | -$16.25 |
| LYB | 9 | $53.88 | $50.40 | -$31.34 |
| MGM | 15 | $33.07 | $32.86 | -$3.23 |
| MOS | 23 | $21.20 | $20.68 | -$11.96 |
| MPC | 1 | $362.50 | $358.23 | -$4.27 |
| MRNA | 1 | $248.50 | $236.56 | -$11.94 |
| MU | 1 | $672.20 | $708.95 | +$36.75 |
| NCLH | 26 | $18.73 | $18.67 | -$1.43 |
| NFLX | 8 | $60.78 | $59.72 | -$8.50 |
| NOW | 5 | $82.82 | $79.79 | -$15.16 |
| QCOM | 3 | $159.41 | $152.28 | -$21.40 |
| RCL | 1 | $316.93 | $325.98 | +$9.05 |
| RVTY | 3 | $151.76 | $144.64 | -$21.35 |
| SKYD | 77 | $6.35 | $6.90 | +$42.69 |
| SNPS | 1 | $444.00 | $442.37 | -$1.63 |
| TMO | 1 | $692.24 | $674.00 | -$18.24 |
| TPR | 3 | $126.19 | $119.97 | -$18.66 |
| TRI | 4 | $107.49 | $106.39 | -$4.41 |
| TXN | 1 | $245.35 | $268.75 | +$23.40 |
| WST | 1 | $378.19 | $365.01 | -$13.18 |
- Includes split correction +$628.67 (SNDK, Alpaca paper bug)
- Report card (17 days to 2026-12-09): CAGR -9.8%, Sharpe 0.05, Sortino 0.07, max drawdown -12.6%, win days 41%, vol 51.8%, beta 1.62
- Holding 50 picks; last rebalance on 2026-12-09 data (11 orders queued)

### Trades today

| Time (NY) | Symbol | Side | Qty | Avg fill | Why |
|---|---|---|---|---|---|
| 09:30 | BA | buy | 1 | $161.00 | rebalance: in |
| 09:30 | GOOGL | sell | 1 | $278.77 | rebalance: out |
| 09:31 | HUBB | buy | 1 | $437.98 | rebalance: in |
| 09:31 | ON | sell | 7 | $63.46 | rebalance: out |
| 09:32 | EFX | buy | 2 | $178.56 | rebalance: in |
| 09:32 | NOW | buy | 5 | $82.82 | rebalance: in |
| 09:32 | LRCX | sell | 2 | $188.32 | rebalance: out |
| 09:33 | MCHP | sell | 8 | $59.49 | rebalance: out |
| 09:33 | FLEX | sell | 6 | $69.91 | rebalance: out |
| 09:33 | NCLH | buy | 26 | $18.73 | rebalance: in |
| 09:33 | GIS | buy | 15 | $31.90 | rebalance: in |

## 3. TradingAgents

- Value now: **$23,296.96**
- Change today: -$155.23 (-0.66%)
- Since the $25,000.00 start: -$1,703.04 (-6.81%)
- Cash: $21,630.02

| Symbol | Qty | Entry | Now | P/L |
|---|---|---|---|---|
| FTNT | 12 | $180.14 | $171.20 | -$107.32 |
| NTRS | -14 | $155.93 | $155.90 | +$0.48 |
| NVDA | 17 | $128.53 | $125.45 | -$52.36 |
| SNPS | 4 | $452.96 | $442.37 | -$42.36 |
| SPY | -3 | $722.95 | $702.33 | +$61.86 |
- Report card (21 days to 2026-12-09): CAGR -51.9%, Sharpe -6.48, Sortino -7.00, max drawdown -7.2%, win days 33%, vol 11.2%, beta 0.23

### Decisions today

None.

### Trades today

| Time (NY) | Symbol | Side | Qty | Avg fill | Why |
|---|---|---|---|---|---|
| 09:33 | NTRS | sell | 14 | $155.93 | Underweight: Maintain the position but reduce exposure by 25-30% to mitigate downside risk in a volatile technical environment. |
| 09:33 | SNPS | buy | 3 | $451.43 | Overweight: Initiate an Overweight position in SNPS with a 0.75% portfolio allocation. |
| 09:51 | SNPS | buy | 1 | $457.54 | Overweight: Initiate an Overweight position in SNPS with a 0.75% portfolio allocation. |

### Plans, stops and scale-ins

- No stop, target or scale-in events today.

| Symbol | Side | Stop | Target | Pending scale-ins |
|---|---|---|---|---|
| FTNT | long | $150.00 | none | none |
| NTRS | short | none | none | none |
| NVDA | long | $114.16 | none | none |
| SNPS | long | none | none | none |
| SPY | short | none | none | none |

## 4. News shadow test

- Shocks today: 15: MET -7.5%, PRU -7.3%, SWK -6.4%, SW -7.6%, TTWO -6.1%, SRE -4.0%, CAT -7.8%, BX -5.4%, KKR -5.3%, MCO -4.4%

| Rule | Closed trades | Avg % per trade |
|---|---|---|
| llm | 52 | -0.61% |
| momentum | 307 | -0.06% |
| reversal | 307 | -0.14% |

## Problems

None.

## Research

- **Intraday agent, last session:** 1 rounds x 10 ideas with the evolution proposer in 27s. Best deflated reward went from 0.001 to 0.001. Held-out shots this session: 0 (5 of 5 this month). Strategies passing the held-out test (BH across all 8 shots ever): 0.
- **Claude CLI cost:** not reported in these notes
- **Candidates awaiting approval:** None yet.
