#!/usr/bin/env python3
"""Learn from coins Ember skipped and from trades that crashed. Read-only study of the recorded tracks; changes nothing.

1. For every skip reason: how would buying those coins anyway have gone (bought when Ember said no, same sell rules)?
2. For coins the 2-4x rule buys: what was known before the buy, split at the median, in both halves of the data.
A pattern found here is an idea: fix its cutoff, then check it on new trades (meme/watch.py) before making it a rule."""
from __future__ import annotations

import collections
import os
import statistics as S
import sys
from bisect import bisect_left, bisect_right

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import meme_strategy_lab as lab  # noqa: E402

CRASH, BIG = -50.0, 50.0
RULE = {"mult": 2.0, "max_mult": 4.0, "max_creator": 0.01}


def line(name: str, v: list[float]) -> str:
    if len(v) < 5:
        return f"{name:44} n{len(v):5}"
    return (f"{name:44} n{len(v):5}  avg {S.mean(v):+6.1f}%  se {S.stdev(v) / len(v) ** .5:4.1f}  win {sum(x > 0 for x in v) / len(v):4.0%}"
            f"  crashed {sum(x <= CRASH for x in v) / len(v):4.0%}  big win {sum(x >= BIG for x in v) / len(v):4.0%}")


def skipped(tracks) -> dict[str, list[float]]:
    out = collections.defaultdict(list)
    for p in tracks:
        c = p.cand
        if not c:
            continue
        t = lab.trade(p, c.get("verdict_t") or c["t"], lab.SIZE, lab.CUR_EXIT)
        if t:
            out["passed the safety checks" if c.get("verdict") == "pass" else c.get("reason") or "unchecked"].append(t[0])
    return out


def features(p, d: float) -> dict[str, float]:
    i = bisect_right(p.ts, d) - 1
    back = lambda s: bisect_left(p.ts, p.ts[i] - s)
    return {"price / launch price": p.px[i] / p.cp, "SOL in the coin": p.rs[i], "age, seconds": d, "top 10 holders %": p.cand["top10_pct"],
            "rise in last 10s %": (p.px[i] / p.px[back(10)] - 1) * 100, "rise in last 30s %": (p.px[i] / p.px[back(30)] - 1) * 100,
            "% below its peak": (1 - p.px[i] / max(p.px[:i + 1])) * 100, "SOL gained in last 10s": p.rs[i] - p.rs[back(10)]}


def main() -> None:
    tracks, cands = lab.load(os.path.join(lab.ROOT, "data", "meme", "tracks"))
    print(f"{len(tracks)} launches\n\n=== Skipped coins: what buying them anyway would have done ===")
    for r, v in sorted(skipped(tracks).items(), key=lambda kv: -len(kv[1])):
        print(line(r, v))
    rows = []
    for p in cands:
        d = lab.ember_entry(p, RULE)
        t = lab.trade(p, d, lab.SIZE, lab.CUR_EXIT) if d is not None else None
        if t:
            rows.append((t[0], features(p, d)))
    h = len(rows) // 2
    print(f"\n=== {len(rows)} coins the 2-4x rule buys: each fact split at its median ===")
    for k in rows[0][1]:
        med = S.median(f[k] for _, f in rows)
        for nm, part in (("all", rows), ("older half", rows[:h]), ("newer half", rows[h:])):
            print(line(f"{k} over {med:.2f}, {nm}", [x for x, f in part if f[k] > med]))
            print(line(f"{k} up to {med:.2f}, {nm}", [x for x, f in part if f[k] <= med]))


if __name__ == "__main__":
    main()
