"""Study 29: more breadth for the Study 28 book from free data. In-sample only (to 2020-12-31); held-out needs Josh's OK.

  tsmom39  Moskowitz, Ooi & Pedersen (2012) rule (sign of 12-month return, 40%/vol per asset / N, monthly) on 39 ETFs:
           US, developed and emerging country equity, Treasuries, credit, TIPS, EM and world bonds, gold, silver, oil, gas,
           agriculture, base metals, copper, broad commodities, dollar, six currency ETFs, REITs.
  fxcarry  Lustig & Verdelhan (2007) style G10 carry on currency ETFs (FXE, FXY, FXB, FXA, FXC, FXF): each month-end, rank
           by the OECD 3-month interbank rate (FRED IR3TIB01*, the value two months back, for publication lag); long the two
           highest-rate currencies, short the two lowest, 0.5 per side. Currency ETFs already earn their own deposit rate.
Costs 3 bp per side blended for tsmom39, 5 bp for fxcarry; double costs reported too.
Then: does adding them lift the Study 28 book in-sample (same weight rule: Sharpe clipped to [0, 2] / vol)?
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import study28_book as B  # noqa: E402

CACHE = B.CACHE
IS_END = pd.Timestamp("2020-12-31")
FX = {"FXE": "EUR", "FXY": "JPY", "FXB": "GBP", "FXA": "AUD", "FXC": "CAD", "FXF": "CHF"}
WIDE_COST = 3e-4  # blended: equity/bond ETFs 2 bp, currency/commodity ETFs 5 bp
FX_COST = 5e-4


def load():
    px = pd.read_pickle(CACHE / "wide_closes.pkl")
    px = px[px.index <= IS_END]
    rates = pd.read_csv(CACHE / "fred_rates.csv", index_col=0, parse_dates=True)
    return px, rates


def sleeve_tsmom39(px, days):
    p = px.reindex(days).ffill()
    r = p.pct_change()
    sig = np.sign(p / p.shift(252) - 1)
    n = sig.notna().sum(axis=1).replace(0, np.nan)
    w = (sig * (0.40 / B.vol(r))).div(n, axis=0)
    w = w.where(pd.Series(B.month_end_flags(days), index=days), np.nan).ffill()
    return B.apply(w.clip(-2, 2), r, WIDE_COST)


def fx_weights(p, rates, days):
    rt = rates[list(FX.values())].copy()
    rt.columns = list(FX)
    me = B.month_end_flags(days)
    w = pd.DataFrame(np.nan, index=days, columns=list(FX))
    for d in days[me]:
        known = rt[rt.index <= (d - pd.DateOffset(months=2))].ffill()
        if known.empty:
            continue
        row = known.iloc[-1].where(p.loc[d].notna())
        k = int(row.notna().sum())
        if k < 4:
            w.loc[d] = 0.0
            continue
        rk = row.rank(method="first")
        w.loc[d] = np.where(rk > k - 2, 0.5, np.where(rk <= 2, -0.5, 0.0))
    return w.ffill().fillna(0.0)


def sleeve_fxcarry(px, rates, days):
    p = px[list(FX)].reindex(days).ffill()
    return B.apply(fx_weights(p, rates, days), p.pct_change(), FX_COST)


def main():
    px, rates = load()
    days = px["SPY"].dropna().index
    new = {"tsmom39": sleeve_tsmom39(px, days), "fxcarry": sleeve_fxcarry(px, rates, days)}
    old = pd.read_csv(CACHE / "sleeves_insample.csv", index_col=0, parse_dates=True)
    old = old[old.index <= IS_END]
    res = {"generated": pd.Timestamp.now().isoformat(timespec="seconds"), "sleeves": {}}
    for k, (g, c) in new.items():
        n1, n2 = g - c, g - 2 * c
        n1 = n1[n1.ne(0).cummax()]  # start when the sleeve first holds something
        n2 = n2.reindex(n1.index)
        win = n1.index >= "2016-02-01"
        res["sleeves"][k] = {"full": B.summarize(n1), "full_2x_sharpe": B.sharpe(n2),
                             "2016_2020_sharpe": B.sharpe(n1[win]), "2016_2020_2x_sharpe": B.sharpe(n2[win]),
                             "per_year": {str(y): B.sharpe(v) for y, v in n1.groupby(n1.index.year)}}
        old[k] = n1.reindex(old.index)
    win = old.index >= "2016-02-01"
    cc = ["tsmom39", "fxcarry", "tsmom", "noise", "cmom12", "carry12", "vix", "tom"]
    res["corr_2016_2020"] = old.loc[win, cc].corr().round(2).to_dict()
    base = ["tsmom", "vix", "tom", "fomc", "cmom12", "carry12", "strev", "bab", "noise"]
    swap = [c for c in base if c != "tsmom"]
    res["books"] = {}
    for name, cols in [("frozen book", base), ("tsmom39 instead of tsmom", swap + ["tsmom39"]),
                       ("+ fxcarry", base + ["fxcarry"]), ("tsmom39 + fxcarry", swap + ["tsmom39", "fxcarry"])]:
        s_est = pd.Series({c: B.sharpe(old[c]) for c in cols}).clip(0, 2)  # same rule as Study 28: full in-sample history
        v_est = pd.Series({c: old[c].dropna().std() for c in cols})
        w = s_est / v_est
        b = B.book(old, cols, w / w.sum(), win)
        res["books"][name] = {"sharpe": B.sharpe(b), "monthly_sharpe": B.summarize(b)["monthly_sharpe"]}
    out = B.OUT / "study29_insample.json"
    out.write_text(json.dumps(res, indent=2, default=str))
    print(json.dumps({k: v for k, v in res.items() if k != "corr_2016_2020"}, indent=1))
    print(pd.DataFrame(res["corr_2016_2020"]).to_string())


if __name__ == "__main__":
    sys.exit(main())
