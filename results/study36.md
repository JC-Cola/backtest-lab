# Study 36: one FTMO guard on the Intraday book

Generated 2026-12-18 15:08 UTC by `src/study36_guard.py` (pre-registration: `BacktestVault/Studies/Study 36 - FTMO guard on the Intraday book.md`). Research only.

**Pass bar NOT met.** Guarded held-out P60 14.2% (>= 20%: False; >= 14.2% + 3 points: False). Study 35 corrected book recomputed here: 14.2%.

## Held-out (starts 2021-01-04 on; each arm at its own search-chosen size; 2x costs, crypto financing 10%/yr)

| arm | L | P30 | P60 | P120 | P250 | median days | fail daily | fail max | unfinished | stopped at 91% |
|---|---|---|---|---|---|---|---|---|---|---|
| book + guard | 3 | 3.4% | 14.2% | 26.0% | 32.3% | 66 | 23.8% | 8.8% | 3.2% | 31.9% |
| Study 35 corrected book | 3 | 3.9% | 14.2% | 26.0% | 31.1% | 65 | 38.2% | 25.7% | 4.9% | 0.0% |

Guard events over all held-out replays: {'daily': 1956, 'overall': 661}. Start days overlap: not the odds of one paid attempt.

## Search-window P60 by size (the choice)

| arm | L=1 | L=2 | L=3 | L=4 | L=6 | chosen |
|---|---|---|---|---|---|---|
| book + guard | 0.0% | 0.0% | 27.6% | 19.9% | 11.7% | 3 |
| Study 35 corrected book | 0.0% | 0.0% | 29.0% | 28.5% | 17.1% | 3 |

## Approximations

- Prague day approximated by the UTC day (as Study 35). The guard is continuous on a conservative path: each symbol at its worst so far, crypto's daily low added at the noise band's worst minute.
- A guard fill = guard level - 0.25% of initial capital; a first breach already beyond FTMO's limit is a failure (gap).
- Crypto closed by the guard is re-bought at the next 00:00 UTC rebalance at 20 bp on its full target weight.
- 'Stopped at 91%' attempts never pass (no FTMO failure, but no more trading).
