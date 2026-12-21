"""Study 37: FOMC cycle even weeks (Cieslak, Morse & Vissing-Jorgensen 2019, JF), Strategy B. In-sample by default.
Pre-registered in the vault (Studies/Study 37 - FOMC cycle even weeks). Run by hand: python src/study37_fomc_cycle.py
Cycle time in weekdays: day 0 = scheduled FOMC announcement; the weekday before the next announcement is day -1.
Long SPY on return days in weeks 0 (days -1..3), 2 (9..13), 4 (19..23), 6 (29..33); flat otherwise.
Costs 2 bp per side (double costs also reported). Random test: each FOMC date moved to a random trading day in its
month, 1,000 times. Book test: frozen 9 sleeves, Study 28 weight rule (Sharpe capped at 2 / vol, window from 2016-02).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import study28_book as B  # noqa: E402

N_SIMS = 1000
IN_END = "2020-12-31"
EVEN = set(range(0, 4)) | set(range(9, 14)) | set(range(19, 24)) | set(range(29, 34))
BASE = ["tsmom", "vix", "tom", "fomc", "cmom12", "carry12", "strev", "bab", "noise"]


def even_flags(days: pd.DatetimeIndex, fdates) -> np.ndarray:
    """True where the day's return falls in an even week of FOMC cycle time."""
    f = np.unique(np.asarray(pd.DatetimeIndex(fdates).values, dtype="datetime64[D]"))
    d = days.values.astype("datetime64[D]")
    nxt = np.searchsorted(f, d, side="left")  # first announcement on or after d
    prv = np.searchsorted(f, d, side="right") - 1  # last announcement on or before d
    out = np.zeros(len(d), dtype=bool)
    for i in range(len(d)):
        if nxt[i] < len(f) and np.busday_count(d[i], f[nxt[i]]) == 1:
            out[i] = True  # day -1 of the next cycle
        elif prv[i] >= 0:
            out[i] = int(np.busday_count(f[prv[i]], d[i])) in EVEN
    return out


def sleeve(days, rets, fdates, cost=B.ETF_COST):
    w = pd.DataFrame({"SPY": B._hold(days, even_flags(days, fdates))})
    g, c = B.apply(w, rets, cost)
    return g - c, g - 2 * c, g


def main(heldout=False):
    px = B.prices()[["SPY"]].dropna()
    rets = px.pct_change().dropna()
    rets = rets.loc["2021-01-01":] if heldout else rets.loc[:IN_END]
    days = rets.index
    fd = pd.to_datetime(pd.read_csv(B.DATA / "fomc_dates.csv")["date"])
    n1, n2, g = sleeve(days, rets, fd)
    flags = even_flags(days, fd)
    res = {"generated": pd.Timestamp.now().isoformat(timespec="seconds"),
           "window": [str(days[0].date()), str(days[-1].date())], "share_days_invested": round(float(flags.mean()), 3)}
    res["main"] = B.summarize(n1) | {"sharpe_2x": B.sharpe(n2), "monthly_sharpe_2x": B.summarize(n2)["monthly_sharpe"],
                                     "sharpe_gross": B.sharpe(g)}
    res["main"]["per_year"] = {str(y): B.sharpe(v) for y, v in n1.groupby(n1.index.year)}
    res["buy_hold_spy"] = B.summarize(rets["SPY"])
    res["odd_week_spy_sharpe"] = B.sharpe(rets["SPY"].where(~flags))
    if not heldout:
        res["sub_2017_2020"] = {"sharpe": B.sharpe(n1.loc["2017":]), "sharpe_2x": B.sharpe(n2.loc["2017":])}
    rng = np.random.default_rng(37)
    by_month = {k: v.values for k, v in pd.Series(days, index=days).groupby([days.year, days.month])}
    f_in = fd[(fd >= days[0]) & (fd <= days[-1])]
    sims = []
    for _ in range(N_SIMS):
        fake = [rng.choice(by_month[(d.year, d.month)]) for d in f_in if (d.year, d.month) in by_month]
        sims.append(B.sharpe(sleeve(days, rets, fake)[0]))
    sims = np.array(sims)
    res["random_p"] = round(float((np.sum(sims >= res["main"]["sharpe"]) + 1) / (N_SIMS + 1)), 4)
    res["random_median"] = round(float(np.median(sims)), 3)
    if not heldout:
        old = pd.read_csv(B.CACHE / "sleeves_insample.csv", index_col=0, parse_dates=True)
        old["fcycle"] = n1.reindex(old.index)
        win = old.index >= "2016-02-01"
        res["corr"] = old.loc[win, BASE + ["fcycle"]].corr()["fcycle"].round(2).to_dict()
        res["books"] = {}
        for name, cols in [("frozen 9", BASE), ("frozen 9 + fcycle", BASE + ["fcycle"])]:
            s = pd.Series({k: B.sharpe(old.loc[win, k]) for k in cols}).clip(0, 2)
            v = pd.Series({k: old.loc[win, k].dropna().std() for k in cols})
            ww = s / v
            b = B.book(old, cols, ww / ww.sum(), win)
            res["books"][name] = {"sharpe": B.sharpe(b), "monthly_sharpe": B.summarize(b)["monthly_sharpe"],
                                  "fcycle_weight_share": round(float((ww / ww.sum()).get("fcycle", 0.0)), 4)}
        res["passes"] = bool(res["main"]["sharpe_2x"] > 0.5 and res["random_p"] < 0.10
                             and res["books"]["frozen 9 + fcycle"]["sharpe"] > res["books"]["frozen 9"]["sharpe"])
    out = B.OUT / ("study37_heldout.json" if heldout else "study37_insample.json")
    out.write_text(json.dumps(res, indent=2, default=str))
    print(json.dumps(res, indent=1, default=str))


if __name__ == "__main__":
    sys.exit(main(heldout="--heldout" in sys.argv))
