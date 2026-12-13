# Study 25: do the day's losers and winners reverse? Cross-sectional rules on S&P 500 stocks (pre-registered 2026-12-12)

Written **before** any price was downloaded or any return computed for this study. Research only: no orders, no live code changed.

## Question and null
Does any published rule that **ranks stocks against each other** on intraday returns make money after costs on 2021-2026 data?
**Null:** none does. The self-learning search cannot test these: its rules trade one symbol at a time.

## Sources, and what was actually read
- **BDS:** Baltussen, Da & Soebhag, "End-of-Day Reversal" (PDF, September 2026 version; data, sorting, main-result and cost sections read; www3.nd.edu/~zda/EOD.pdf).
- **VZ:** Vidovich & Zerjal, "The End-of-Day Reversal After 2019" (PDF, arXiv 2611.09286; abstract, introduction and design read), an out-of-sample test of BDS.
- **XZ:** Xu & Zhu, "A Tale of One Day: Morning Momentum, Afternoon Reversal" (SSRN 4192163). SSRN refused access. The rules below
  come from two summaries (CXO Advisory; Papers With Backtest), so they are a **reconstruction**, not a confirmed replication.
- **Dropped:** Brogaard, Han & Kim, "Intraday Residual Reversal" (SSRN 4731947). It needs a model on 15 stock anomalies that the
  readable summary does not name, and it trades every 30 minutes. Guessing the model would not test the paper.

## What is already known (stated up front)
- BDS gross, 1993-2019, quintile losers minus winners, 15:30-16:00: 3.55 bp/day value-weighted, 5.81 bp equal-weighted. Loser
  decile alone: 4.8 bp/day. BDS themselves say the strategy may not survive costs for many investors.
- VZ on the full S&P 500, dollar-volume weights: 3.40 bp (2016-19) falling to 0.74 bp (2023-26); equal weights 3.17 bp (2023-26);
  about zero in 2020-22 in their primary sample.
- A daily long-short trade pays 4 sides = **4 bp at 1x and 8 bp at 2x**, more than those gross returns. The long-short version
  therefore cannot be expected to pass and is used **only as a data check** (below), not as a test.
- So part of the held-out period has been seen by others for the end-of-day effect. The XZ sample ends in 2018.

## Data
- **Universe:** point-in-time S&P 500 members on each day (public file `fja05680/sp500`, commit hash recorded at download), about 500
  names. Removed, acquired and renamed stocks stay in until they leave. No hindsight list of today's large stocks.
- **Prices:** Alpaca SIP 30-minute and daily bars, split- and dividend-adjusted, plus raw daily closes for the price filter,
  2016-01-04 to 2026-11-30. Regular session, New York clock. Missing symbols are listed by name and year in the result.
- **Filters, all known at decision time:** raw prior close >= $5; overnight move within +-40% (else a likely unadjusted corporate
  action); bars present for the windows a rule uses. Early closes are skipped for R1 and R2. A day needs >= 90% of members with
  usable data, else it is skipped for R1 and R2.
- The official daily close is the exit price. It assumes a market-on-close order filled at the auction, with no market impact.

## Data check, R1 (not a test)
Each day sort members on return from the prior close to 15:00 (last trade before 15:00). Long the bottom quintile, short the top,
15:30 to the last trade before 16:00, weighted by mean daily dollar volume in the prior calendar month.
**2016-02 to 2019-12 gross must be between 1.5 and 4.0 bp/day** (VZ report 2.79 on the full index). If not, stop, find the data
fault and fix it before computing anything on 2021+. R1 equal-weighted, net and by year, is reported as description only.

## The three tests (parameters from the papers; nothing is tuned)
- **R2 Loser decile, last half hour** (BDS section 3.2, Figure 4). Same sort. Buy the bottom decile, equal-weighted, at the first trade
  at or after 15:30; sell at the official close. Long only, 2 sides a day.
  *Adaptations:* S&P 500 instead of all stocks above the NYSE 10th size percentile; no winsorizing of traded returns.
- **R3 Afternoon reversal, monthly** (XZ). At each month end, compound each stock's 14:00-16:00 returns over that month. Long the bottom
  decile, short the top, equal-weighted, held to the next rebalance.
- **R4 Morning momentum, monthly** (XZ). At each month end, compound each stock's 09:30-11:30 returns over the 12 months before the
  latest one (months t-12 to t-1, skipping the latest). Long the top decile, short the bottom, equal-weighted, held to the next
  rebalance.
- *R3 and R4 adaptations:* S&P 500 instead of all US common stocks >= $5; a one-month hold is inferred from "monthly" rebalancing;
  trades fill at the official close of the **first session after** month end, so the signal is known a full day ahead. A stock needs
  >= 90% of the formation sessions. Positions drift between rebalances. A stock that stops trading exits at its last price.

Returns are per $1 of capital with $1 in each leg (R2: $1 long). Daily returns are marked at the official close.

## Costs
- 1 bp per side on every dollar traded (the lab's liquid-stock cost since study 2); 2x = double. R3 and R4 pay on actual turnover.
- Shorts held overnight also pay 0.30% a year to borrow at 1x, 0.60% at 2x (an assumption, not a quote).
- Descriptive only: the break-even cost per side for each rule, and results at 3 bp and 5 bp per side. Smaller S&P 500 names may well
  cost more than 1 bp near the close, so a pass with a break-even under 3 bp is reported as **fragile**.

## Windows
- **Search:** 2016-01-04 to 2020-12-31 (R4 starts in 2017, after its first 12 formation months). Descriptive; no parameter is chosen.
- **Held-out:** 2021-01-04 to 2026-11-30, computed once, after R1 passes and the tests in `tests/test_study25.py` are green.

## Gate per rule (held-out)
All of:
1. Sharpe > 0 at 1x and at 2x costs.
2. BH q < 0.10 across the 3 tests, on one-sided p-values at 2x costs: stationary bootstrap of daily returns, null imposed by
   recentring, 10,000 draws, mean block 5 days for R2 and 21 days for R3 and R4.
3. R2 only: its mean return before costs beats the equal-weighted universe over the same half hour, with one-sided p < 0.05 (same
   bootstrap). Otherwise it is only holding the market near the close.

Also reported, not gated: each year, each leg, turnover, maximum drawdown, correlation with the live noise band, and R3/R4
against the plain versions built from full-day returns (the papers' own benchmark).
No lockbox of unseen symbols exists, because the rules need the whole cross-section. **A pass is therefore a candidate for a
simulated account, not for live paper orders or real money.**

## Book gate (only for rules that pass)
As in study 24: noise band alone against noise band plus the passing rules. Each rule is scaled to the noise band's daily volatility,
measured on the search window. FTMO 2-Step replay (`src/ftmo.py`; sizes 1, 2, 3, 4, 6, best size per arm chosen on the search window),
2x costs, every held-out start day. Better = higher P60 (both phases passed within 60 trading days), one-sided paired block-bootstrap
p < 0.05 (21-start-day blocks, 10,000 draws). R3 and R4 hold overnight, so their daily worst point uses 30-minute marks and includes the
overnight gap.
**This is an as-if test.** FTMO offers only some US stocks, as CFDs with their own spreads and overnight charges, so these books
could not be traded there as built.

## Expectation
Low. R2 earned about 4.8 bp gross before 2020 against a 4 bp cost at 2x, and VZ show the effect weakening in the largest stocks. R3 and
R4 trade about once a month, so costs matter far less, but both effects were measured on many smaller stocks and up to 2018.

## Stop rules
Any change after this commit is written here with its date and reason before the affected number is computed. If the download cannot
reach 90% of members on 90% of held-out sessions, the study reports "not enough data" instead of a verdict.
Nothing changes in live trading without Josh's OK.
