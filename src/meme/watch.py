"""Watch-only entry checks: what would each extra check have skipped, and how did those real paper trades end?

Nothing here can block, size or close a trade: the bot never imports this module. The strategy lab scores closed trades against
the recorded tracks after the fact, using only what was known when the buy order went out. Thresholds were picked on 2026-12-12
from launches recorded before SINCE and are fixed, so every trade counted here is new to them. Do not tune them on these results.
"""
from __future__ import annotations

import calendar
import time
from bisect import bisect_left, bisect_right

SINCE = "2026-12-12T21:10:00Z"       # trades opened from here on were not part of the data the thresholds came from
MIN_SOL, MAX_TOP10, MAX_RUN_PCT, RUN_S, SAME_NAME_S = 22.0, 24.0, 14.0, 10.0, 3600.0
CHECKS = {"sol": f"At least {MIN_SOL:g} SOL already in the coin", "top10": f"Top 10 holders own {MAX_TOP10:g}% or less",
          "run": f"Up {MAX_RUN_PCT:g}% or less in the last {RUN_S:g}s", "creator": "No earlier launch by this creator",
          "name": "No same-ticker launch in the past hour", "all": "All five checks pass"}


def epoch(iso: str) -> int:
    return calendar.timegm(time.strptime(iso, "%Y-%m-%dT%H:%M:%SZ"))


class History:
    """Every recorded launch, indexed by creator and by ticker."""

    def __init__(self, tracks):
        self.by_creator, self.by_name = {}, {}
        for t in sorted(tracks, key=lambda t: t.created):
            self.by_creator.setdefault(t.creator, []).append(t.created)
            self.by_name.setdefault(t.symbol.strip().lower(), []).append(t.created)

    def earlier(self, idx: dict, key: str, created: float, within: float = 1e12) -> int | None:
        """Launches strictly before `created` (same key), or None when the key is unknown."""
        if not key:
            return None
        v = idx.get(key, [])
        return bisect_left(v, created) - bisect_left(v, created - within)


def evaluate(p, t_dec: float, hist: History) -> dict:
    """{check: True (pass) / False (would skip) / None (data missing)} at track time t_dec; never reads a later sample."""
    i = bisect_right(p.ts, t_dec) - 1
    sol = run = None
    if i >= 0 and not p.cmp[i]:
        sol = p.rs[i] >= MIN_SOL
        j = bisect_left(p.ts, p.ts[i] - RUN_S)
        run = (p.px[i] / p.px[j] - 1) * 100 <= MAX_RUN_PCT if p.px[j] > 0 else None
    top = (p.cand or {}).get("top10_pct")
    prev = hist.earlier(hist.by_creator, p.creator, p.created)
    same = hist.earlier(hist.by_name, p.symbol.strip().lower(), p.created, SAME_NAME_S)
    out = {"sol": sol, "top10": None if top is None else top <= MAX_TOP10, "run": run,
           "creator": None if prev is None else prev == 0, "name": None if same is None else same == 0}
    v = list(out.values())
    out["all"] = False if False in v else None if None in v else True
    return out


def _side(pnls: list[float]) -> dict:
    n = len(pnls)
    return {"n": n, "win": round(sum(x > 0 for x in pnls) / n * 100) if n else None, "avg": round(sum(pnls) / n, 2) if n else None}


def score(trades: list[dict], tracks: list, latency_s: float, since: str = SINCE) -> dict:
    """Split the closed trades (meme_trades.csv rows) opened since `since` by what each check would have done."""
    by_mint, hist = {t.mint: t for t in tracks}, History(tracks)
    res, missing = [], 0
    for r in trades:
        if r["opened_at"] < since:
            continue
        p = by_mint.get(r["mint"])
        if p is None:                    # its price track is not on disk (yet): not scored
            missing += 1
            continue
        res.append((float(r["pnl_pct"]), evaluate(p, epoch(r["opened_at"]) - latency_s - p.created, hist)))
    rows = [{"key": k, "label": lab, "keep": _side([x for x, e in res if e[k] is True]),
             "skip": _side([x for x, e in res if e[k] is False])} for k, lab in CHECKS.items()]
    return {"since": since, "trades": len(res), "no_track": missing, "rows": rows}
