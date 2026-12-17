"""Study 32: 8-coin crypto time-series momentum (Liu & Tsyvinski 2021). In-sample only.
Pre-registered in the vault (Studies/Study 32 - 8-coin crypto trend). Called by hand: python src/study32_crypto_ts.py
Each Monday hold each coin whose 21-day return > 0 (else flat, never short); weight 0.20 / vol60 / N coins with data,
total capped at 1. Spot returns, 10 bp per side. Luck check: random in/out schedules with each coin's own in-market share.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import study28_book as B  # noqa: E402
import study30_crypto_xs as X  # noqa: E402

N_SIMS = 1000


def weights(signal, spot, mondays):
    r = spot.pct_change(fill_method=None)
    vol = r.rolling(60, min_periods=20).std() * math.sqrt(365)
    n = spot.notna().sum(axis=1).replace(0, np.nan)
    w = (signal * (0.20 / vol)).div(n, axis=0)
    tot = w.sum(axis=1)
    w = w.div(tot.clip(lower=1.0), axis=0)
    flag = pd.Series(w.index.isin(mondays), index=w.index)
    return w.where(flag).ffill().fillna(0.0), r


def run(w, r, cost=X.COST):
    gross = (w.shift(1) * r.fillna(0.0)).sum(axis=1)
    c = w.diff().abs().sum(axis=1).shift(1).fillna(0.0) * cost
    return gross - c, gross - 2 * c


def main():
    spot, _, _ = X.load()
    days = spot.index
    mondays = days[days.dayofweek == 0]
    sig = ((spot / spot.shift(21) - 1) > 0).astype(float).where(spot.shift(21).notna())
    w, r = weights(sig, spot, mondays)
    n1, n2 = run(w, r)
    live = n1.ne(0).cummax()
    n1, n2 = n1[live], n2[live]
    sh = X.sharpe(n1)
    share = sig.loc[mondays].mean()  # each coin's share of Mondays in the market
    rng = np.random.default_rng(32)
    hits = 0
    for _ in range(N_SIMS):
        rnd = pd.DataFrame((rng.random(sig.shape) < share.values).astype(float), index=sig.index, columns=sig.columns)
        rw, _ = weights(rnd.where(sig.notna()), spot, mondays)
        rn, _ = run(rw, r)
        hits += X.sharpe(rn[live]) >= sh
    p = (hits + 1) / (N_SIMS + 1)
    eq = (1 + n1).cumprod()
    res = {"generated": pd.Timestamp.now().isoformat(timespec="seconds"), "start": str(n1.index.min().date()), "sharpe": sh,
           "sharpe_2x": X.sharpe(n2), "monthly_sharpe": X.monthly_sharpe(n1), "ann_ret_pct": round(float(n1.mean() * 365 * 100), 2),
           "ann_vol_pct": round(float(n1.std() * math.sqrt(365) * 100), 2), "max_dd_pct": round(float((eq / eq.cummax() - 1).min() * 100), 2),
           "per_year": {str(y): X.sharpe(v) for y, v in n1.groupby(n1.index.year)}, "random_p": round(p, 4)}
    res["passes_sleeve"] = bool(p < 0.10 and res["sharpe_2x"] > 0.5)
    old = pd.read_csv(B.CACHE / "sleeves_insample.csv", index_col=0, parse_dates=True)
    old["ts8"] = B.to_trading_days(n1, old.index)
    old.loc[old.index < n1.index.min(), "ts8"] = np.nan
    win = old.index >= "2016-02-01"
    res["corr_with_cmom12"] = round(float(old.loc[win, ["ts8", "cmom12"]].dropna().corr().iloc[0, 1]), 2)
    base = ["tsmom", "vix", "tom", "fomc", "cmom12", "carry12", "strev", "bab", "noise"]
    res["books"] = {}
    for name, cols in [("frozen book", base), ("+ ts8", base + ["ts8"]), ("ts8 instead of cmom12", [c for c in base if c != "cmom12"] + ["ts8"])]:
        s = pd.Series({k: B.sharpe(old[k]) for k in cols}).clip(0, 2)
        v = pd.Series({k: old[k].dropna().std() for k in cols})
        ww = s / v
        b = B.book(old, cols, ww / ww.sum(), win)
        res["books"][name] = {"sharpe": B.sharpe(b), "monthly_sharpe": B.summarize(b)["monthly_sharpe"]}
    (B.OUT / "study32_insample.json").write_text(json.dumps(res, indent=2))
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    sys.exit(main())
