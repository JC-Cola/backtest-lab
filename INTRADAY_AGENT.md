# Intraday self-learning agent: methods change of 2026-11-23

Code: `src/iagent/` (`loop.py`, `memory.py`, `shots.py`, `platform.py`, `universe.py`, `bars5.py`, `features.py`, `spec.py`,
`proposer.py`), run by `src/research.py` every 30 minutes. Journal `agent_memory/intraday/journal.jsonl`, lessons
`agent_memory/intraday/lessons.md`, universe `agent_memory/intraday/universe.json`.

## Why the old gate was dead
Held-out test required a deflated Sharpe >= 0.95, and the deflation counts every trial ever run. After ~27.6k trials
(26,100 evolution, 1,181 Claude, 315 web; none ever reached the held-out years) every idea showed "reward now 0.000" even with
fold Sharpes of 1.2 to 2.8 on all three search folds. The deflated Sharpe stays near 0 from here on, so it is **reported for
information only** (`dsr_now`, lessons) and no longer gates anything. Multiple-testing control is kept, but moved to where it
can still work: the held-out shots (below).

The learned feature weights were also stuck at 1.00: `feature_weights()` averaged the stored deflated reward, which is 0 for
99% of trials, so every feature had the same mean and `exp(4 * 0) = 1`. It now learns from the median search-fold excess Sharpe
(`IMemory.signal`), which still varies, and is clipped to [0.2, 5].

## Budgeted held-out protocol (`shots.py`)
* Held-out years (2021+) are untouched until a shot is spent.
* At most **K = 3 shots per calendar month** (UTC), counted from the `ts` stored in each spent shot.
* **2026-12-01 (owner decision): one of the 3 monthly shots is reserved for the best paper-sourced idea** (proposer `web`: published research with a source link). Evolved ideas fit the search years harder and always outrank paper ideas on robustness; the reserved shot goes first each month while a robust paper idea exists, otherwise the slot falls back to robustness order. Every shot still counts in BH. Web-research rounds run every 2 h (was 6 h).
* **2026-12-01 methods change (stricter only):** on 2026-12-01 all 3 December shots were spent in one run on near-identical
  gap-filter variants of a family that had already failed 3 times in November. Now (a) at most 1 shot per **9 days** since the
  latest shot record (K = 3 per month stays the hard cap), and (b) a **family rule**: a candidate is excluded if a failed tested
  shot shares market + side + time + the same primary (first) entry feature (`family_of`); only a clear failure blocks (BH q >= 0.5; near-misses with q < 0.5 do not) and the block expires 180 days after the failed shot (new held-out data by then). Blocked families and expiry dates are listed in `lessons.md`. `similar()` and BH across all shots
  ever are unchanged.
* Each shot goes to the best not-yet-tested idea by **robustness** on the search years: 0 unless all 3 folds have positive
  excess Sharpe at 1x costs and at 2x costs and there are at least 150 trades; else min(median fold Sharpe at 1x, median fold
  Sharpe at 2x). Old journal records have no 2x folds, so the best ones are re-scored on the search years first (`robust_eval`,
  written back to the journal).
* **Similarity rule** (no near-duplicate shots): same hash, or same market/side/time and the same (feature, op)
  conditions with every percentile within +-5 of a tested idea. Exit hold, stop and target are ignored (the same idea with and
  without a stop is one idea).
* A pass needs all of: Benjamini-Hochberg q < 0.10 across **all shots ever spent plus the earlier hunt tests on the same
  years**, Sharpe > 0 at 1x and 2x costs, beating the live noise band at 2x costs (SPY/QQQ ideas) or SPY buy-and-hold on the
  same window (single-stock ideas), and the **lockbox confirmation** below. The deflated Sharpe is shown, not used.
* Candidates still never trade by themselves: `agent_memory/candidates.json` lists passes as "awaiting approval" (or "not better
  than what is traded now"); only Josh's hand-set `approved` status counts, and the briefing flow is unchanged.

## Universe (`universe.py`, `bars5.py`)
SPY, QQQ plus the 40 most-traded liquid US stocks/ETFs (median close x volume over 250 sessions, price >= $5), picked with the
vendored day-trader-skill scanner's Yahoo readers (spark stage, then v8 daily charts; `third_party/` untouched) from the S&P 500 +
Nasdaq-100 list of `src/universe.py` plus 17 liquid ETFs. Refreshed every 30 days. About 20% (8 names) are drawn at random as the
**lockbox**: never searched, sticky (a lockbox name stays one; a searched name can never become one). A shot's rule is replayed
on every lockbox name's held-out years (percentiles from that name's own search years) at 2x costs: it must have >= 3 names with
>= 20 trades, a positive median Sharpe and a majority positive; an unreadable lockbox never confirms. Cross-sectional "top-k names"
specs were not added: specs stay single-name (one trade a day per name).
Multiple testing counts every scored trial on every name (`IMemory.trial_sharpes`).

Data: SPY/QQQ keep 1-minute bars. Other names use 5-minute SIP bars (Alpaca, `data/intraday/5m/<SYM>.pkl.gz`, about 2.7 MB per
name, ~110 MB for 40) expanded onto the 390-minute grid (fills, close-of-bar features and cumulative highs/lows are exact at 5-minute
boundaries; stops see each 5-minute bar's full range). Each 30-minute run searches SPY, QQQ and a rotating 6 other names to bound
memory (~0.3 GB each) and download time (the nightly job runs `python -m iagent.bars5`: refreshes universe.json if due and adds the new days for every universe name,
and its `data` cache, saved under a per-run key, is what research.yml restores; research runs only read and skip a name whose file
is missing; loads in ~4 s).

## New setup features (scanner families, appended after the old 11 so old spec hashes hold)
`orb5/orb15/orb30` (opening-range breakout distance), `run_10d`, `range_5d`, `consol_30`, `hi20_dist` (bull flag / 20-day
breakout), `rsi_14d`, `z_20d` (oversold bounce), `gap_fill` (gap-and-go / fade), `rvol_30` (relative-volume spike). All use bars before
the decision close and daily closes before today; tests perturb the future and check nothing changes.

## Methods change 2026-12-03: six global session markets, K 3 -> 5
* **Markets** (`src/iagent/global_sessions.py`, search names only, `universe.GLOBAL`): FTSE, DAX, N225 (index CFDs), EURUSD-L, GBPUSD-L
  (London session), USDJPY-T (Tokyo session): study 19's six markets. Minute 0 of every session is that market's own open, 390 minutes
  kept, mapped onto the 09:30 NY grid. Frozen files `data/global_sessions/<ID>.pkl.gz` (about 43 MB in all, committed; Dukascopy BID minute
  bars of every valid study-19 session, 2021-01-04..2026-11-30, **never refreshed**), built from the local study-19 cache. A missing
  file is skipped like a missing 5-minute name; `research.yml` needs no change (the files are in the checkout).
* **Windows** (the study-19 split, pre-agreed): search 2021-01-01..2023-07-27 (3 folds, thresholds, score), held-out 2023-07-28..2026-11-30.
* **Costs**: per side max(1 bp, half the search-window median spread of study 19): FTSE/DAX/EURUSD-L/GBPUSD-L/USDJPY-T 1 bp, N225 1.245 bp.
  Threaded through trades, the 2x-cost Sharpes, the coin flip, `holdout_test` and `lockbox_check`; US names unchanged (1 bp).
* **Run rotation**: every run searches SPY, QQQ, 6 rotating US names and 2 rotating global markets.
* **Held-out gate**: the benchmark of a global idea is that market's OWN buy-and-hold Sharpe over its held-out window (not SPY's, not the
  noise band); BH across all shots ever and Sharpe > 0 at 1x and 2x costs are unchanged. **No lockbox exists for these markets**, so the
  record carries `lockbox {"ok": true, "n_names": 0, "note": "global market: no lockbox"}` (documented limitation: a global pass has no
  unseen-names confirmation).
* **Reuse caveat**: study 19 already ran 14 fixed rules on these same held-out years (mild reuse of that window); the search itself never
  sees held-out results, and the shots count in the BH family like every other.
* **Data caveat**: the ASK side exists only on a 1-in-20 sample of days, so the bars are BID quotes (study 19's own convention) and the
  spread is charged as cost.
* **K_PER_MONTH 3 -> 5** (owner decision 2026-12-01, raised now that the global markets joined). Pacing lowered from 9 to 6 days (PACE_DAYS) so 5 shots fit in a calendar month.

## Methods note 2026-12-07: two US overnight markets (US500-N, USTECH-N), K_PER_MONTH unchanged
* **Markets**: `US500-N` (S&P 500 index CFD) and `USTECH-N` (Nasdaq-100 index CFD) in the US **overnight** session (US exchanges trade
  23/5 since 2026-12-06). Registered in `universe.GLOBAL` / `global_sessions.IDS` like the six study-19 markets: search names only, no
  lockbox, same windows (search 2021-01-01..2023-07-27, held-out 2023-07-28..2026-11-30), same gate with the market's **own**
  buy-and-hold Sharpe as the held-out benchmark. Minute 0 of every session is 21:00 New York on the evening before the date (Sunday
  evening for Monday); the first 390 minutes (21:00-03:30 ET) are mapped onto the 09:30 grid, Dukascopy **BID** minute bars (the study-19
  convention), sessions with at least 80% of their minutes quoted. "Previous close" on these markets is the previous night's last bar.
* **Costs**: per side `max(3 bp, half the search-window median spread)` (3x the regular-session 1 bp, as published overnight spreads
  suggest; the floor is the study-22 floor). Until the freeze measures the spread, `SEARCH_SPREAD_BP` holds a conservative 6 bp
  placeholder (3 bp per side); the freeze writes `data/global_sessions/<ID>.json` with the measured value and `cost_for` then uses it.
* **Activation**: the two files do not exist yet. They are produced by study 22's cloud download (`.github/workflows/study22.yml`,
  `src/study22_cloud.py`: the Dukascopy USA500IDXUSD / USATECHIDXUSD BID+ASK history, resumable over several hourly runs), which freezes them
  when it finishes. Until then both markets are **skipped with a log line** ("no frozen session file yet"), are never drawn into a run
  (`universe.active_global`), and are not counted anywhere; after the freeze they join the rotation with no further change. If the
  instrument or its price scale cannot be verified, study 22 reports "no data" and no file is frozen.
* **Proposer**: the idea generator is told these sessions exist and gets literature-grounded overnight hints (European-open window
  02:00-03:00 / 23:30-03:30 ET, overnight-vs-intraday reversal, noise bands anchored at the 21:00 open); no new data sources.
* **Held-out budget unchanged and shared**: `K_PER_MONTH = 5` for ALL markets together; the overnight markets get no shots of their own, and
  their shots count in the same BH family.

## Methods change 2026-12-10: held-out null = random days (known-answer audit, results/audit_known.md)
The coin-flip null (same days, same hold, only the entry minute moves) was miscalibrated: U-shaped p-values under no edge (~20% < 0.05,
~33% > 0.95), short hold-to-close rules got p ~ 0 while losing, long ones needed Sharpe ~3-4, and planted day-selection edges up to Sharpe 2
were never detected. `holdout_test` now gates on the **random-days null** (`src/iagent/nulls.py`, `"null": "random_days_v1"`: same timing,
side, exit and stop on randomly drawn held-out days, same trade count, 20,000 sims, same seeding): ~5% at p < 0.05 under no edge, 90-100%
detection of edges with realised 2x Sharpe >= 0.5. The coin-flip p stays in the record as `p_coin_flip` (information only). The 8 shots
spent earlier were re-scored by `python -m iagent.rescore_heldout` (run from `src/`) into `agent_memory/intraday/heldout_rescore.json`
(sidecar, journal untouched; `IMemory.holdout_p` reads it). The local minute bars end 2026-11-03 and PLTR has no local 5-minute file, so
those p-values are flagged `exact: false` (approximate) / missing (verdict fails closed); re-run with the full cache to make them exact.

## 2026-12-10: paper ideas first (owner request)
Published-research ideas (the `web` proposer, each with a source_url) now get first call on up to 3 of the 5 monthly held-out
shots (`shots.PAPER_SHOTS`; was 1), falling back to the best idea of any source when no paper idea qualifies. Web research runs
every hour (was 2 h) and the evolution proposer is capped at 5 minutes of each research run (`research.EVO_MAX_S`; it used to fill
the whole run and produced ~98% of all trials).
Later the same day: web research runs in every 30-minute research run (`WEB_EVERY` 25 min), and `research.yml` takes
`force_web=true` so a paper round runs at once when the owner opens a Claude chat (a SessionStart hook on the owner's Mac
dispatches it; the scheduled cloud runs do not need the Mac).
Also 2026-12-10: the web proposer's risk review is advisory (`WebResearchProposer.RISK_GATE = False`): a "skip" verdict is stored
with the idea but no longer rejects it untested (it had blocked 487 of 1,278 paper ideas). Web rounds ask for 20 ideas (was 8) and
the prompt lists the 40 most-used source titles so the agent finds new papers instead of re-wording old ones.
