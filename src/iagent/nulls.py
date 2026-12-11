"""Held-out significance nulls of the intraday agent.

random_days_v1 (the gating null since 2026-12-10): the SAME timing and structure as the tested rule (decision minute, side,
exit, stop, target) applied to RANDOMLY drawn held-out days instead of the days its entry filter picked, same trade count. The
p-value is the share of draws whose summed trade return reaches the strategy's. It asks "is the day selection better than
chance?" and was calibrated by the known-answer audit (results/audit_known.md): about 5% of p < 0.05 under no edge, 90-100%
detection of edges with realised 2x Sharpe >= 0.5.

The old coin-flip null (intraday.coin_flip: same days, same hold, only the entry minute moves) is kept as p_coin_flip for
information only: it is miscalibrated (U-shaped p-values under no edge; hold-to-close shorts get p ~ 0 while losing)."""
from __future__ import annotations

import zlib

import numpy as np

import intraday as I
from iagent import spec as S

NULL_NAME = "random_days_v1"


def seed_for(sid: str) -> int:
    """Same convention as the coin flip: SEED + crc32 of the shot id."""
    return I.SEED + zlib.crc32(f"iagent{sid}".encode()) % 100000


def random_days_p(m, s: dict, t: dict, n_sims: int, seed: int) -> float:
    """Same time / hold / stop / side applied to RANDOM held-out days (unfiltered trades), same trade count as t.
    m: platform.Market. t: the strategy's held-out trades. 1.0 when there are no trades or fewer unfiltered days than trades."""
    k = len(t["ret"])
    if k == 0:
        return 1.0
    feat = s["entry"][0]["feature"]
    th2 = dict(m.th)
    th2[(s["time"], feat)] = np.full(101, -1e18)         # every day with a defined feature passes
    tu = S.trades(s | {"entry": [{"feature": feat, "op": ">", "q": 50}]}, m.D, m.cube, th2, m.holdout)["ret"]
    if len(tu) < k:
        return 1.0
    strat, rng, hits = float(t["ret"].sum()), np.random.default_rng(seed), 0
    for a in range(0, n_sims, 500):
        b = min(n_sims, a + 500) - a
        idx = rng.random((b, len(tu))).argpartition(k - 1, axis=1)[:, :k]
        hits += int((tu[idx].sum(axis=1) >= strat - 1e-15).sum())
    return (1 + hits) / (1 + n_sims)
