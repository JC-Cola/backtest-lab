#!/usr/bin/env python3
"""Can a model (LightGBM, with logistic regression as the simple baseline) pick better Ember trades? Study only: trades nothing.

Coins: every recorded coin that passes v5's buy rules (2-4x, creator holds nothing), replayed with the current sell rules.
Facts: only what was known when the buy would go out. Test: walk-forward, so each block of coins is scored by a model
trained only on older coins. Settings are fixed in advance (below); changing them after seeing the results makes the test worthless.
"""
from __future__ import annotations

import os
import statistics as S
import sys
from bisect import bisect_left, bisect_right

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import meme_strategy_lab as lab  # noqa: E402

RULE = {"mult": 2.0, "max_mult": 4.0, "max_creator": 0.01}
FOLDS, KEEP = 5, 0.5                       # 5 test blocks after a first training block; the model keeps its top half
LGB = dict(n_estimators=200, learning_rate=0.03, num_leaves=7, min_child_samples=30, subsample=0.8, subsample_freq=1,
           colsample_bytree=0.8, reg_lambda=1.0, verbose=-1, random_state=7)
NAMES = ["price / launch", "SOL in coin", "age s", "top10 %", "creator %", "rise 10s %", "rise 30s %", "below peak %",
         "SOL gained 10s", "biggest 2s drop %", "hot share 30m", "coins settled 30m", "launches 10m", "hour UTC"]


def market(tracks):
    """Sorted settle times of coins that reached 2x (and whether they reached 4x), and sorted launch times."""
    two = sorted((p.created + 600, p.maxmult >= 4) for p in tracks if p.maxmult >= 2)
    return [t for t, _ in two], np.cumsum([0] + [h for _, h in two]), sorted(p.created for p in tracks)


def features(p, d, mk):
    st, hot4, launches = mk
    i = bisect_right(p.ts, d) - 1
    back = lambda s: bisect_left(p.ts, p.ts[i] - s)
    now = p.created + d
    a, b = bisect_left(st, now - 1800), bisect_right(st, now)
    n = b - a
    return [p.px[i] / p.cp, p.rs[i], d, p.cand["top10_pct"], p.cand.get("creator_pct") or 0.0,
            (p.px[i] / p.px[back(10)] - 1) * 100, (p.px[i] / p.px[back(30)] - 1) * 100, (1 - p.px[i] / max(p.px[:i + 1])) * 100,
            p.rs[i] - p.rs[back(10)], -min([p.px[k] / p.px[k - 1] - 1 for k in range(1, i + 1)] or [0]) * 100,
            (hot4[b] - hot4[a]) / n if n else np.nan, n, bisect_right(launches, now) - bisect_left(launches, now - 600),
            (now // 3600) % 24]


def line(name, v):
    v = sorted(v)
    if len(v) < 5:
        return f"{name:36} n{len(v):4}"
    return (f"{name:36} n{len(v):4}  avg {S.mean(v):+6.1f}%  se {S.stdev(v) / len(v) ** .5:4.1f}  without best 3 {S.mean(v[:-3]):+6.1f}%"
            f"  won {sum(x > 0 for x in v) / len(v):4.0%}")


def main():
    import lightgbm as lgb
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    from sklearn.impute import SimpleImputer

    tracks, cands = lab.load(os.path.join(lab.ROOT, "data", "meme", "tracks"))
    mk, rows = market(tracks), []
    for p in cands:
        d = lab.ember_entry(p, RULE)
        t = lab.trade(p, d, lab.SIZE, lab.CUR_EXIT) if d is not None else None
        if t:
            rows.append((p.created, t[0], features(p, d, mk)))
    rows.sort(key=lambda r: r[0])
    t0 = np.array([r[0] for r in rows]); y = np.array([r[1] for r in rows]); X = np.array([r[2] for r in rows], float)
    print(f"{len(rows)} coins, {time_span(t0)}")
    edges = np.linspace(0, len(rows), FOLDS + 2).astype(int)
    out = {"all coins": [], "LightGBM keeps": [], "LightGBM skips": [], "logistic keeps": [], "logistic skips": [],
           "both keep": [], "22+ SOL and under 2.5x (v7)": [], "hot market only": []}
    imp = np.zeros(len(NAMES))
    for k in range(1, FOLDS + 1):
        tr, te = slice(0, edges[k]), slice(edges[k], edges[k + 1])
        win = (y[tr] > 0).astype(int)
        g = lgb.LGBMClassifier(**LGB).fit(X[tr], win)
        lr = make_pipeline(SimpleImputer(), StandardScaler(), LogisticRegression(C=0.3, max_iter=2000)).fit(X[tr], win)
        imp += g.booster_.feature_importance("gain")
        sg, sl = g.predict_proba(X[te])[:, 1], lr.predict_proba(X[te])[:, 1]
        cg, cl = np.quantile(sg, 1 - KEEP), np.quantile(sl, 1 - KEEP)
        yt, Xt = y[te], X[te]
        print(f"block {k}: trained on {edges[k]}, tested on {len(yt)}  |  LightGBM keeps {yt[sg >= cg].mean():+.1f}% skips {yt[sg < cg].mean():+.1f}%"
              f"  |  logistic keeps {yt[sl >= cl].mean():+.1f}% skips {yt[sl < cl].mean():+.1f}%  |  all {yt.mean():+.1f}%")
        out["all coins"] += list(yt); out["LightGBM keeps"] += list(yt[sg >= cg]); out["LightGBM skips"] += list(yt[sg < cg])
        out["logistic keeps"] += list(yt[sl >= cl]); out["logistic skips"] += list(yt[sl < cl])
        out["both keep"] += list(yt[(sg >= cg) & (sl >= cl)])
        out["22+ SOL and under 2.5x (v7)"] += list(yt[(Xt[:, 1] >= 22) & (Xt[:, 0] < 2.5)])
        out["hot market only"] += list(yt[np.nan_to_num(Xt[:, 10]) > 0.41])
    print("\n=== Coins the models never saw (all test blocks together) ===")
    for n, v in out.items():
        print(line(n, v))
    print("\nWhat LightGBM leaned on most:", ", ".join(NAMES[i] for i in np.argsort(-imp)[:6]))
    rng, a, b = np.random.default_rng(1), np.array(out["LightGBM keeps"]), np.array(out["LightGBM skips"])
    pool, gap = np.concatenate([a, b]), a.mean() - b.mean()
    sh = [(lambda z: z[:len(a)].mean() - z[len(a):].mean())(rng.permutation(pool)) for _ in range(5000)]
    print(f"Keeps minus skips {gap:+.1f} points; a gap this big by luck: {np.mean(np.abs(sh) >= abs(gap)):.1%}")


def time_span(t):
    import time
    f = lambda x: time.strftime("%b %d %H:%M", time.gmtime(x))
    return f"{f(t[0])} to {f(t[-1])} UTC"


if __name__ == "__main__":
    main()
