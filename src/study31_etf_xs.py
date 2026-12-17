"""Study 31: ETF cross-sectional momentum within asset classes (Asness, Moskowitz & Pedersen 2013). In-sample only.
Pre-registered in the vault (Studies/Study 31 - ETF cross-sectional momentum). Called by hand: python src/study31_etf_xs.py
Each month-end, within each class rank by 12-1 month return; long top third, short bottom third, equal weights;
each class scaled to 10% yearly vol by its trailing 60-day vol; classes equally weighted.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import study28_book as B  # noqa: E402

IS_END = pd.Timestamp("2020-12-31")
CLASSES = {"countries": (["SPY", "EWJ", "EWG", "EWU", "EWC", "EWA", "EWZ", "FXI", "EWY", "EWT", "EEM", "INDA"], 3e-4),
           "currencies": (["FXE", "FXY", "FXB", "FXA", "FXC", "FXF"], 5e-4),
           "commodities": (["GLD", "SLV", "USO", "UNG", "DBA", "DBB", "CPER"], 5e-4)}
N_SIMS = 1000


def class_weights(p, score, me_days):
    """Unscaled long/short weights (+1/n top third, -1/n bottom third) set at month-ends, held to the next."""
    w = pd.DataFrame(np.nan, index=p.index, columns=p.columns)
    for d in me_days:
        s = score.loc[d].dropna()
        k = len(s)
        if k < 3:
            w.loc[d] = 0.0
            continue
        n = max(1, k // 3)
        o = s.sort_values()
        row = pd.Series(0.0, index=p.columns)
        row[o.index[-n:]], row[o.index[:n]] = 1.0 / n, -1.0 / n
        w.loc[d] = row
    return w.ffill().fillna(0.0)


def class_sleeve(p, score, me_days, cost):
    r = p.pct_change(fill_method=None)
    w = class_weights(p, score, me_days)
    raw = (w.shift(1) * r.fillna(0.0)).sum(axis=1)
    lev = (0.10 / (raw.rolling(60, min_periods=20).std() * np.sqrt(252))).clip(upper=3.0)
    lev = lev.where(pd.Series(B.month_end_flags(p.index), index=p.index)).ffill()  # resize only at month-ends
    wl = w.mul(lev, axis=0).fillna(0.0)
    return B.apply(wl, r, cost)


def build(px, days, rng=None):
    me = days[B.month_end_flags(days)]
    g_all, c_all = [], []
    for tick, cost in CLASSES.values():
        p = px[tick].reindex(days).ffill()
        score = (p.shift(21) / p.shift(252) - 1).where(p.notna() & p.shift(252).notna())
        if rng is not None:
            score = pd.DataFrame(rng.random(score.shape), index=score.index, columns=score.columns).where(score.notna())
        g, c = class_sleeve(p, score, me, cost)
        g_all.append(g)
        c_all.append(c)
    return sum(g_all) / len(g_all), sum(c_all) / len(c_all)


def main():
    px = pd.read_pickle(B.CACHE / "wide_closes.pkl")
    px = px[px.index <= IS_END]
    days = px["SPY"].dropna().index
    g, c = build(px, days)
    n1, n2 = g - c, g - 2 * c
    live = n1.ne(0).cummax()
    n1, n2 = n1[live], n2[live]
    sh = B.sharpe(n1)
    rng = np.random.default_rng(31)
    hits = 0
    for _ in range(N_SIMS):
        rg, rc = build(px, days, rng)
        hits += B.sharpe((rg - rc)[live]) >= sh
    p = (hits + 1) / (N_SIMS + 1)
    res = {"generated": pd.Timestamp.now().isoformat(timespec="seconds"), "full": B.summarize(n1), "sharpe_2x": B.sharpe(n2),
           "2016_2020_sharpe": B.sharpe(n1[n1.index >= "2016-02-01"]), "2016_2020_2x": B.sharpe(n2[n2.index >= "2016-02-01"]),
           "per_year": {str(y): B.sharpe(v) for y, v in n1.groupby(n1.index.year)}, "random_p": round(p, 4)}
    res["passes"] = bool(p < 0.10 and res["sharpe_2x"] > 0.5)
    old = pd.read_csv(B.CACHE / "sleeves_insample.csv", index_col=0, parse_dates=True)
    old = old[old.index <= IS_END]
    old["etfxs"] = n1.reindex(old.index)
    win = old.index >= "2016-02-01"
    res["corr_2016_2020"] = old.loc[win, ["etfxs", "tsmom", "noise", "cmom12", "carry12", "vix"]].corr()["etfxs"].round(2).to_dict()
    base = ["tsmom", "vix", "tom", "fomc", "cmom12", "carry12", "strev", "bab", "noise"]
    res["books"] = {}
    for name, cols in [("frozen book", base), ("+ etfxs", base + ["etfxs"])]:
        s = pd.Series({k: B.sharpe(old[k]) for k in cols}).clip(0, 2)
        v = pd.Series({k: old[k].dropna().std() for k in cols})
        w = s / v
        b = B.book(old, cols, w / w.sum(), win)
        res["books"][name] = {"sharpe": B.sharpe(b), "monthly_sharpe": B.summarize(b)["monthly_sharpe"]}
    (B.OUT / "study31_insample.json").write_text(json.dumps(res, indent=2))
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    sys.exit(main())
