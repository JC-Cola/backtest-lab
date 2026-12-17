"""Study 30: crypto cross-section, pre-registered in the vault (Studies/Study 30 - crypto cross-section). In-sample only.

  xsmom  Liu, Tsyvinski & Wu (2022): each Monday rank coins by 21-day return; long top third, short bottom third,
         0.5 of capital per side, equal weights. Perp returns + funding where a perp exists, spot before that.
  xsfund Schmeling, Schrimpf & Todorov (2023) style: each Monday rank coins by 7-day mean funding; long the lowest third,
         short the highest third through perps (needs at least 3 coins with funding), same sizing.
Costs 10 bp per side (double reported). Calendar-day returns, Sharpe scaled by sqrt(365).
Luck check: the same schedule with random rankings, 1,000 times; Benjamini-Hochberg over the two rules.
Called by hand only: python src/study30_crypto_xs.py
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATA = Path.home() / "backtest-lab" / "data" / "study28"
COINS = ["BTC", "ETH", "BNB", "XRP", "ADA", "LTC", "DOGE", "SOL"]
COST = 10e-4
IS_START, IS_END = pd.Timestamp("2018-01-01"), pd.Timestamp("2020-12-31")
N_SIMS = 1000


def sharpe(r):
    r = r.dropna()
    return round(float(r.mean() / r.std() * math.sqrt(365)), 3) if len(r) > 30 and r.std() > 0 else 0.0


def monthly_sharpe(r):
    m = (1 + r.dropna()).resample("ME").prod() - 1
    return round(float(m.mean() / m.std() * math.sqrt(12)), 3) if len(m) > 2 and m.std() > 0 else None


def load(end=IS_END):
    """Returns (spot closes, perp closes, daily funding), calendar days x coins."""
    spot, perp, fund = {}, {}, {}
    for c in COINS:
        p = DATA / "binance" / f"{c}.csv"
        if not p.exists():
            continue
        d = pd.read_csv(p, index_col=0, parse_dates=True)
        e = DATA / "binance" / f"{c}_early.csv"
        sp = d["spot"]
        if e.exists():
            sp = pd.concat([pd.read_csv(e, index_col=0, parse_dates=True)["spot"], sp])
            sp = sp[~sp.index.duplicated(keep="last")]
        spot[c], perp[c], fund[c] = sp.sort_index(), d["perp"], d["funding"]
    days = pd.date_range(IS_START, end, freq="D")
    f = lambda x: pd.DataFrame(x).reindex(days)
    return f(spot), f(perp), f(fund)


def asset_returns(spot, perp, fund):
    """Perp return minus funding paid by a long where the perp trades; spot return before that."""
    rp, rs = perp.pct_change(fill_method=None), spot.pct_change(fill_method=None)
    has_perp = perp.notna() & perp.shift(1).notna()
    long_ret = rs.where(~has_perp, rp - fund.fillna(0.0))
    return long_ret, has_perp


def rank_weights(score, mondays, need=3):
    """Weekly long-top-third / short-bottom-third weights from a score panel (higher score = long)."""
    w = pd.DataFrame(np.nan, index=score.index, columns=score.columns)
    for d in mondays:
        s = score.loc[d].dropna()
        k = len(s)
        if k < need:
            w.loc[d] = 0.0
            continue
        n = max(1, k // 3)
        o = s.sort_values()
        row = pd.Series(0.0, index=score.columns)
        row[o.index[-n:]] = 0.5 / n
        row[o.index[:n]] = -0.5 / n
        w.loc[d] = row
    return w.ffill().fillna(0.0)


def run(w, ret, cost=COST):
    gross = (w.shift(1) * ret.fillna(0.0)).sum(axis=1)
    c = w.diff().abs().sum(axis=1).shift(1).fillna(0.0) * cost
    return gross - c, gross - 2 * c


def random_p(score, ret, mondays, actual, rng, need=3):
    """Share of random rankings (same coins available each Monday) with Sharpe >= the rule's."""
    hits = 0
    avail = score.notna()
    for _ in range(N_SIMS):
        rnd = pd.DataFrame(rng.random(score.shape), index=score.index, columns=score.columns).where(avail)
        n1, _ = run(rank_weights(rnd, mondays, need), ret)
        hits += sharpe(n1[n1.ne(0).cummax()]) >= actual
    return (hits + 1) / (N_SIMS + 1)


def bh(ps, q=0.10):
    order = sorted(range(len(ps)), key=lambda i: ps[i])
    m, passed = len(ps), [False] * len(ps)
    k = max([r + 1 for r, i in enumerate(order) if ps[i] <= q * (r + 1) / m], default=0)
    for r, i in enumerate(order):
        passed[i] = r < k
    return passed


def main():
    spot, perp, fund = load()
    ret, has_perp = asset_returns(spot, perp, fund)
    days = ret.index
    mondays = days[days.dayofweek == 0]
    scores = {"xsmom": (spot / spot.shift(21) - 1).where(spot.notna()),
              "xsfund": fund.rolling(7, min_periods=5).mean().where(has_perp) * -1}  # low funding = long
    res, ps = {"generated": pd.Timestamp.now().isoformat(timespec="seconds"), "rules": {}}, []
    rng = np.random.default_rng(30)
    sleeves = {}
    for k, sc in scores.items():
        w = rank_weights(sc, mondays)
        n1, n2 = run(w, ret)
        live = n1.ne(0).cummax()
        n1, n2 = n1[live], n2[live]
        sh = sharpe(n1)
        p = random_p(sc, ret, mondays, sh, rng)
        ps.append(p)
        sleeves[k] = n1
        eq = (1 + n1).cumprod()
        res["rules"][k] = {"start": str(n1.index.min().date()), "sharpe": sh, "sharpe_2x": sharpe(n2),
                           "monthly_sharpe": monthly_sharpe(n1), "ann_ret_pct": round(float(n1.mean() * 365 * 100), 2),
                           "ann_vol_pct": round(float(n1.std() * math.sqrt(365) * 100), 2),
                           "max_dd_pct": round(float((eq / eq.cummax() - 1).min() * 100), 2),
                           "turnover_per_year": round(float(w.diff().abs().sum(axis=1).sum() / len(w) * 365), 2),
                           "per_year": {str(y): sharpe(v) for y, v in n1.groupby(n1.index.year)}, "random_p": round(p, 4)}
    for k, ok in zip(res["rules"], bh(ps)):
        r = res["rules"][k]
        r["passes"] = bool(ok and r["sharpe_2x"] > 0.5)
    old = pd.read_csv(DATA / "sleeves_insample.csv", index_col=0, parse_dates=True)[["cmom12", "carry12"]]
    wk = pd.DataFrame({k: (1 + v).resample("W").prod() - 1 for k, v in sleeves.items()})
    wk = wk.join((1 + old.fillna(0)).resample("W").prod() - 1, how="inner")
    res["weekly_corr"] = wk.dropna().corr().round(2).to_dict()
    out = ROOT / "results" / "study30_insample.json"
    out.write_text(json.dumps(res, indent=2))
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    sys.exit(main())
