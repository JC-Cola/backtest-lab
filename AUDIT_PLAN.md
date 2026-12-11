# Known-answer audit of the backtest lab's statistical tests (pre-registration)

Written BEFORE any audit result was computed. Read-only use of existing modules; new files only
(`src/audit_known.py`, `src/audit_synth.py`, `tests/test_audit_known.py`, `results/audit_known.{json,md}`).
No network, no keys, no trading/accounts/workflows/agent_memory writes, no git. The held-out one-shot budget is not touched:
the audit never evaluates any journal idea on real held-out data (synthetic paths, real QQQ resampled, or unfiltered baselines only).

Question: 0 passes in ~20 studies / 8 held-out shots. Broken, biased, or underpowered?

## Pipelines under test
* Intraday held-out path: `iagent.platform.holdout_test` (-> `intraday.coin_flip`, 20,000 random-timing sims in production,
  5,000 here) + `IMemory.holdout_verdicts` rules: BH q<0.10 over all shots + 40 earlier p-values, Sharpe>0 at 1x and 2x,
  2x Sharpe > benchmark (noise band 0.441 for SPY/QQQ, SPY buy-and-hold 0.846 for single stocks), lockbox.
* Study path (study20/22): one-sided stationary-block-bootstrap p of mean>0 + BH q<0.05 + Sharpe>0 at 2x + beat benchmark.

## Pre-registered hypotheses
H0 (clue). `intraday.coin_flip` keeps the SAME trade days, count, realised holding times and side mix and moves only the entry
minute. So it tests intraday timing, not the day-selection/feature. Prediction: (a) a day-level edge is largely shared by the
random traders, so power is low even for large planted Sharpe; (b) long-only strategies in a rising market get inflated p
(p near 1) when the entry minute is constrained (hold-to-close has a tiny entry range); (c) the random traders pay the same
costs, one-sided p = fraction of random >= strategy. A random-DAYS null (same time/hold/stop, random days) is the comparison null.
Quantify: Sharpe a long-only rule needs for p<0.05 and for BH-significance on real held-out QQQ/SPY.

1. NULL CALIBRATION. Synthetic 1-minute paths 2016-2026 (U-shaped intraday vol, t(4) tails, AR(1) log-vol clustering, zero edge),
   zero drift and QQQ-2023-26 matching drift. Random grammar specs (`spec.random_spec`, `platform.precheck`) through the real
   `holdout_test`; also search-selected specs (top by `shots.robustness`) to check no search-to-held-out leakage. Report p
   histogram (expect uniform; KS), fraction p<0.05, split by side / stop / exit, and the final pass rate under the full verdict
   rules for batches of 8 shots. Study bootstrap on the same strategies' daily series. Expect size ~5% at p<0.05 and ~0 passes; flag
   if size is far from 5% (broken) or if positive drift inflates long-side rejections or deflates them (biased).
2. POWER. Plant a deterministic drift after 13:00 on days the feature `ret_open` is in its top 40% so the true annualised Sharpe net
   of 1x costs of "long at 13:00 when ret_open>p60, hold to close" is 0.25, 0.5, 0.75, 1, 1.5, 2 (calibrated on a large pooled
   sample). Synthetic paths and block-bootstrapped real QQQ minute data. Detection rate for each gate separately (coin-flip
   p<0.05, BH q<0.10, Sharpe>0 at 1x/2x, beats band, beats SPY B&H, lockbox) and overall, for the intraday path; and the study path.
   Report the minimum detectable Sharpe (first level with 80% overall power). Comparison null: random-days permutation.
3. COST / FILL. Toy path with closed-form prices: entry = open of the bar after the decision bar, hold/close/stop exits,
   1x = 2 x 1bp round trip charged once, 2x = 4 bp (not 3-4x), no look-ahead (perturbing bars >= m does not change features at m).
4. KNOWN EFFECTS. SPY/QQQ daily: overnight vs intraday long, to 2020 vs 2021+; 12-1 month time-series momentum on SPY. Study-style
   test. Expect: pre-2021 overnight premium flagged; 2021+ not necessarily.
5. SINGLE-STOCK TREND ARTIFACT. Journal-only (no BE minute data is cached locally): raw vs drift-adjusted search Sharpe of BE
   13:00 shorts, near-unfiltered BE short baselines vs the top filtered ideas. Synthetic demonstration of a search-only
   afternoon drift: search Sharpe vs held-out result, and with excess measured vs the same-time unconditional return.

## Verdict rule
broken = size materially off 5% under null or arithmetic error; biased = size ok but null/benchmark systematically disfavours a
class of true edges (side, drift, day-level signals); underpowered = detects only Sharpe far above plausible edges; fine otherwise.
