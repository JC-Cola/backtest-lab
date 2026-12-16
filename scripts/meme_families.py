#!/usr/bin/env python3
"""Search for a strategy that differs from Ember (buy at 2-4x on momentum). Study only: trades nothing.

Five kinds, each with a small grid fixed in advance. Every recorded launch is used (not only Ember's candidates).
Settings are chosen on the oldest 60% of coins (by launch time); each kind's choice is then judged ONCE on the newest 40%.
One entry per coin, the first time its rule fires. Exits use the same paper broker, fees and delay as Ember's replays.
"""
from __future__ import annotations

import os
import statistics as S
import sys
from bisect import bisect_left

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import meme_strategy_lab as lab  # noqa: E402

TRAIN = 0.6
MAX_AGE = 540.0                                     # entries must leave time for an exit inside the 10-minute recording
EXITS = {"quick (TP+50 SL-25 1m trail20)": {"tp": 50, "sl": -25, "hold": 60, "trail": 20},
         "Ember's (TP+100 SL-40 1m trail25)": {"tp": 100, "sl": -40, "hold": 60, "trail": 25},
         "slow (TP+30 SL-20 5m)": {"tp": 30, "sl": -20, "hold": 300, "trail": None}}


def first(p, test, lo=5.0, hi=MAX_AGE):
    """Decision time (s since launch) of the first sample in [lo, hi] where test(i) is true."""
    ts = p.ts
    for i in range(bisect_left(ts, lo), len(ts)):
        if ts[i] > hi:
            return None
        if not p.cmp[i] and test(i):
            return ts[i]
    return None


def back(p, i, s):
    return bisect_left(p.ts, p.ts[i] - s)


def dip(m, drop, sol):
    """Mean reversion: the coin reached m x launch, then fell `drop`% from its peak; buy the bounce if it still holds `sol` SOL."""
    def rule(p):
        peak = [0.0]
        def t(i):
            peak[0] = max(peak[0], p.px[i])
            return peak[0] / p.cp >= m and p.px[i] <= peak[0] * (1 - drop / 100) and p.rs[i] >= sol
        return first(p, t)
    return rule


def survivor(age, near, sol):
    """Late momentum: at least `age` s old, within `near`% of its high, still `sol`+ SOL, and up over the last 30 s."""
    def rule(p):
        peak = [0.0]
        def t(i):
            peak[0] = max(peak[0], p.px[i])
            return p.ts[i] >= age and p.px[i] >= peak[0] * (1 - near / 100) and p.rs[i] >= sol and p.px[i] > p.px[back(p, i, 30)]
        return first(p, t)
    return rule


def inflow(window, sol, max_mult):
    """Early demand: within the first `window` s, `sol`+ SOL came in while the price is still under `max_mult` x."""
    return lambda p: first(p, lambda i: p.rs[i] >= sol and p.px[i] / p.cp < max_mult, 3.0, window)


def near_grad(sol, gained):
    """Graduation run: `sol`+ SOL in the curve and `gained`+ SOL added in the last 30 s (the curve completes near 85 SOL)."""
    return lambda p: first(p, lambda i: p.rs[i] >= sol and p.rs[i] - p.rs[back(p, i, 30)] >= gained)


def breakout(quiet, width, up):
    """Breakout: price stayed inside a `width`% range for `quiet` s, then rose `up`% above that range."""
    def rule(p):
        def t(i):
            if p.ts[i] < quiet + 5:
                return False
            a = back(p, i, quiet)
            seg = p.px[a:i]
            if len(seg) < 5:
                return False
            hi, lo = max(seg), min(seg)
            return hi / lo - 1 <= width / 100 and p.px[i] >= hi * (1 + up / 100)
        return first(p, t)
    return rule


KINDS = {
    "Buy the dip": {f"after {m}x, down {d}%, {s}+ SOL": dip(m, d, s) for m in (2, 3) for d in (30, 50) for s in (10, 20)},
    "Late survivor": {f"{a}s+ old, within {n}% of high, {s}+ SOL": survivor(a, n, s) for a in (180, 300) for n in (5, 15) for s in (15, 30)},
    "Early demand": {f"{s}+ SOL in first {w}s, under {m}x": inflow(w, s, m) for w in (15, 30) for s in (5, 10) for m in (1.5, 2.5)},
    "Graduation run": {f"{s}+ SOL, +{g} SOL in 30s": near_grad(s, g) for s in (40, 60) for g in (5, 10)},
    "Breakout": {f"{q}s inside {w}%, then +{u}%": breakout(q, w, u) for q in (30, 60) for w in (15, 30) for u in (5, 15)},
}


def stats(v):
    if len(v) < 5:
        return None
    v = sorted(v)
    return {"n": len(v), "avg": S.mean(v), "se": S.stdev(v) / len(v) ** .5, "nb3": S.mean(v[:-3]), "won": sum(x > 0 for x in v) / len(v)}


def fmt(s):
    return "too few" if not s else f"n{s['n']:5}  avg {s['avg']:+6.1f}%  se {s['se']:4.1f}  without best 3 {s['nb3']:+6.1f}%  won {s['won']:4.0%}"


def main():
    tracks, _ = lab.load(os.path.join(lab.ROOT, "data", "meme", "tracks"))
    cut = tracks[int(len(tracks) * TRAIN)].created
    days = (tracks[-1].created - tracks[0].created) / 86400
    print(f"{len(tracks)} launches over {days:.1f} days; choosing on the oldest 60%, judging on the newest 40%\n")
    for kind, rules in KINDS.items():
        best, rows = None, []
        for rname, rule in rules.items():
            ents = [(p, rule(p)) for p in tracks]
            ents = [(p, d) for p, d in ents if d is not None]
            for ename, ex in EXITS.items():
                tr, te = [], []
                for p, d in ents:
                    t = lab.trade(p, d, lab.SIZE, ex)
                    if t:
                        (tr if p.created < cut else te).append(t[0])
                s = stats(tr)
                rows.append((rname, ename, s, stats(te)))
                if s and s["n"] >= 60 and (best is None or s["nb3"] > best[2]["nb3"]):
                    best = rows[-1]
        print(f"=== {kind}: {len(rows)} settings tried ===")
        if best:
            print(f"  chosen on older coins: {best[0]} | {best[1]}")
            print(f"    older coins: {fmt(best[2])}")
            print(f"    NEWER coins: {fmt(best[3])}")
        pos = sum(1 for r in rows if r[3] and r[3]["nb3"] > 0)
        print(f"  settings profitable on newer coins without best 3 (for reference, not used to choose): {pos} of {len(rows)}\n")


if __name__ == "__main__":
    main()
