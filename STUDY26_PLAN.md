# Study 26: do S&P 500 stocks rise after their insiders buy? (pre-registered 2026-12-16)

Written **before** any insider filing was downloaded or any return computed for this study. Research only: no orders, no live code changed.

## Question and null
Does buying S&P 500 stocks after their own officers and directors buy shares on the open market make money after costs on 2021-2026 data?
**Null:** no. Insider trades come from SEC filings; the self-learning search cannot use them.

## Sources, and what was actually read
- **CMP:** Cohen, Malloy & Pomorski, "Decoding Inside Information", Journal of Finance 2012. The NBER and Harvard copies refused access, so
  CMP's own tables were **not** read. Its routine/opportunistic rule is taken as restated, in full, in BCW's appendix (below).
- **BCW:** Biggerstaff, Cicero & Wintoki, "Insider Trading Patterns" (working paper, University of Toronto seminar copy; data, method,
  Tables 2-4 and appendix read). Thomson Reuters insider data 1986-2012, open-market trades only (codes P and S).
- Idea source: a TikTok video (@buildwithbrock, 2026-12) showing a live Form 4 feed. It gives no rule; the rules below are the papers'.

## What is already known (stated up front)
- BCW Table 4, four-factor alphas per month, equal-weighted, held 1 month after the trade month (sequence ends: 3 months):
  - **Large firms:** isolated buys +0.74%, sequenced buys +1.17%, isolated sales -0.52%.
  - All firms: buys +1.60% / +1.89%. The effect is larger in small firms and smaller in 2003-2012 than in 1986-2002.
  - CMP opportunistic buys +1.97% / +2.54%; routine buys +1.44% / +1.57%.
- These are alphas against size, value and momentum factors, not raw returns. The samples end in 2012. No test after 2012 was found.
- BCW's "isolated" and "sequenced" labels use the insider's trades in the **next** two months, so they are not known when a trade is filed.
  They are not used here.

## Data
- **Insider trades:** SEC Insider Transactions Data Sets (Forms 3/4/5 as filed, quarterly, 2006 Q1 to 2026 Q3; sec.gov/dera/data/form-345).
  Non-derivative transactions only.
  - Kept: open-market purchases (code P, acquired) and sales (code S, disposed) with price and shares present.
  - Kept: filers marked officer or director. Filers who are only 10% owners are dropped.
  - Amended filings (4/A) replace the original. The quarterly zips are stored raw in `data/study26/`, which is not committed.
- **Timing:** a trade counts only from its **filing date**, never its trade date. A filing dated in month M is known at month M's end.
- **Universe and prices:** point-in-time S&P 500 members and daily adjusted closes from Study 25 (`data/study25/`, same ticker fixes).
  Issuer matched by trading symbol as filed, checked against CIK. Unmatched members are listed by name and year.
- **Insider month:** each insider's P and S trades in a calendar month are netted by dollar value into a buy month or a sell month.
  Mixed months with zero net are dropped.

## Routine vs opportunistic (CMP, as restated by BCW)
- An insider is **classifiable** from the first calendar year in which they have traded in each of the 3 prior calendar years.
- An insider is **routine** from the year they have traded in the same calendar month in 3 consecutive years. Otherwise they are
  **opportunistic**.
- History counts from 2006, so every insider is classifiable by 2009. Only past trades are used, so the label is known when a filing is made.

## The three tests (nothing is tuned)
Each month-end M, using filings dated in M:
- **T1 Insider buys, hedged.** Long, equal-weighted: S&P 500 members (as of M's end) with at least one officer or director buy month.
  Short an equal amount of the equal-weighted S&P 500 members.
- **T2 Opportunistic buys, hedged.** As T1, counting only buy months by insiders classed opportunistic. Unclassifiable insiders are left out.
- **T3 Opportunistic buys minus opportunistic sells.** Long the T2 names, short members with an opportunistic sell month.
  A name in both lists is dropped. Each leg is equal-weighted.
- **Fills:** at the official close of the **first session after** M's end, held to the close of the first session after M+1's end.
  Positions drift in between.
- **Thin months:** a leg with fewer than 5 names stays flat for that month (0 return, no cost).
- A name that stops trading exits at its last price, and the exit is listed.
- *Adaptations:* S&P 500 only, not all stocks; raw returns hedged with the member average instead of factor alphas; filing date instead
  of trade month; no isolated/sequenced split, because it needs future trades.

## Costs
- 1 bp per side on every dollar traded, including the hedge; 2x = double. Shorts pay 0.30% a year to borrow at 1x, 0.60% at 2x.
- Descriptive only: break-even cost per side, and results at 3 and 5 bp per side.

## Windows
- **Data check and search:** signals formed 2015-12 to 2020-11 (returns 2016-01 to 2020-12). Descriptive; nothing is chosen.
- **Held-out:** signals formed 2020-12 to 2026-09, returns to 2026-10-30. Computed once, after the data check passes and
  `tests/test_study26.py` is green. December's held-out tests are used up, so this runs in January 2027 at the earliest.

## Data check (not a test)
Before anything is computed on 2021 or later, all on filings up to 2020:
1. Filing lag: at least 90% of kept trades filed within 2 business days of the trade (required since 2002).
2. Coverage: at least 95% of member-years match an issuer in the SEC data.
3. Three purchases reported in the news, chosen before the download, must appear with the right insider, month and roughly the right
   size (within 10% in shares):
   - JPM, Jamie Dimon (CEO): 500,000 shares on 2016-02-11, about $26.6 million (Reuters, Fortune).
   - KMI, Richard Kinder (executive chairman): 500,000 shares in late May 2017 at about $18.58 (MoneyShow).
   - TDG, Robert Small (director): about 518,100 shares on 2020-03-10 to 03-13, about $233 million (Motley Fool, 2020-03-24).
4. Counts: buy months per year and names per month are reported. If more than half of the months in 2016-2020 are flat for T1, the
   study reports "too few signals" and stops.

## Gate per test (held-out)
All of:
1. Sharpe > 0 at 1x and at 2x costs.
2. BH q < 0.10 across the 3 tests, on one-sided p-values at 2x costs: stationary bootstrap of daily returns, null imposed by recentring,
   10,000 draws, mean block 21 days.

Also reported, not gated:
- each year, each leg, turnover, maximum drawdown, number of names per month;
- correlation with the live noise band;
- the unhedged long leg against the member average.

**A pass is a candidate for a simulated account only.** It is a monthly stock-picking book and cannot help the FTMO challenge as built.

## Expectation
Low to moderate. The large-firm effect was about 0.7% a month before 2013 and smaller after 2002. Monthly trading makes costs small.
The risks:
- the effect may have faded since publication;
- S&P 500 insiders buy rarely, so the months may be thin;
- the hedge uses the member average, not the factor model.

## Stop rules
Any change after this commit is written here with its date and reason before the affected number is computed.
Nothing changes in live trading without Josh's OK.
