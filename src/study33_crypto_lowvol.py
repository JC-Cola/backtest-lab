"""Study 33: crypto low-volatility ranking (Burggraf & Rudolf 2021). In-sample only.
Pre-registered in the vault (Studies/Study 33 - crypto low volatility). Called by hand: python src/study33_crypto_lowvol.py
Each Monday rank coins by 60-day vol; long the lowest third, short the highest third; legs risk-balanced
(long gross = vs/(vl+vs), short gross = vl/(vl+vs), vl/vs = mean vol of each leg). Same returns and costs as Study 30.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import study28_book as B  # noqa: E402
import study30_crypto_xs as X  # noqa: E402

N_SIMS = 1000


def balanced_weights(rank_score, vol, mondays):
    """Long the top third of rank_score, short the bottom third, legs risk-balanced by their mean vol."""
    w = pd.DataFrame(np.nan, index=vol.index, columns=vol.columns)
    for d in mondays:
        s = rank_score.loc[d].dropna()
        k = len(s)
        if k < 3:
            w.loc[d] = 0.0
            continue
        n = max(1, k // 3)
        o = s.sort_values()
        lg, sh = o.index[-n:], o.index[:n]
        vl, vs = vol.loc[d, lg].mean(), vol.loc[d, sh].mean()
        row = pd.Series(0.0, index=vol.columns)
        row[lg] = vs / (vl + vs) / n
        row[sh] = -vl / (vl + vs) / n
        w.loc[d] = row
    return w.ffill().fillna(0.0)


def main():
    spot, perp, fund = X.load()
    ret, _ = X.asset_returns(spot, perp, fund)
    days = ret.index
    mondays = days[days.dayofweek == 0]
    vol = ret.rolling(60, min_periods=40).std() * np.sqrt(365)
    score = -vol  # low vol = long
    n1, n2 = X.run(balanced_weights(score, vol, mondays), ret)
    live = n1.ne(0).cummax()
    n1, n2 = n1[live], n2[live]
    sh = X.sharpe(n1)
    rng = np.random.default_rng(33)
    hits = 0
    for _ in range(N_SIMS):
        rnd = pd.DataFrame(rng.random(score.shape), index=score.index, columns=score.columns).where(score.notna())
        rn, _ = X.run(balanced_weights(rnd, vol, mondays), ret)
        hits += X.sharpe(rn[live]) >= sh
    p = (hits + 1) / (N_SIMS + 1)
    eq = (1 + n1).cumprod()
    res = {"generated": pd.Timestamp.now().isoformat(timespec="seconds"), "start": str(n1.index.min().date()), "sharpe": sh,
           "sharpe_2x": X.sharpe(n2), "monthly_sharpe": X.monthly_sharpe(n1), "ann_ret_pct": round(float(n1.mean() * 365 * 100), 2),
           "max_dd_pct": round(float((eq / eq.cummax() - 1).min() * 100), 2),
           "per_year": {str(y): X.sharpe(v) for y, v in n1.groupby(n1.index.year)}, "random_p": round(p, 4)}
    res["passes_sleeve"] = bool(p < 0.10 and res["sharpe_2x"] > 0.5)
    # book check: frozen book + Study 30 momentum ranking, then + low vol
    xs1, _ = X.run(X.rank_weights((spot / spot.shift(21) - 1).where(spot.notna()), mondays), ret)
    xs1 = xs1[xs1.ne(0).cummax()]
    old = pd.read_csv(B.CACHE / "sleeves_insample.csv", index_col=0, parse_dates=True)
    for k, s in [("xsmom", xs1), ("lowvol", n1)]:
        old[k] = B.to_trading_days(s, old.index)
        old.loc[old.index < s.index.min(), k] = np.nan
    win = old.index >= "2016-02-01"
    res["corr"] = old.loc[win, ["lowvol", "xsmom", "cmom12", "carry12"]].corr()["lowvol"].round(2).to_dict()
    base = ["tsmom", "vix", "tom", "fomc", "cmom12", "carry12", "strev", "bab", "noise"]
    res["books"] = {}
    for name, cols in [("frozen + xsmom", base + ["xsmom"]), ("frozen + xsmom + lowvol", base + ["xsmom", "lowvol"])]:
        s = pd.Series({k: B.sharpe(old[k]) for k in cols}).clip(0, 2)
        v = pd.Series({k: old[k].dropna().std() for k in cols})
        ww = s / v
        b = B.book(old, cols, ww / ww.sum(), win)
        res["books"][name] = {"sharpe": B.sharpe(b), "monthly_sharpe": B.summarize(b)["monthly_sharpe"]}
    (B.OUT / "study33_insample.json").write_text(json.dumps(res, indent=2))
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    sys.exit(main())
