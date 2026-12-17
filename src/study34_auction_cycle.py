"""Study 34: Treasury auction cycle (Lou, Yan & Zhang 2013, RFS). In-sample only by default.
Pre-registered in the vault (Studies/Study 34 - Treasury auction cycle). Called by hand: python src/study34_auction_cycle.py
Short SHY / long beta*IEF on the 10 trading days ending at each 2-year auction close (t-9..t),
long SHY / short beta*IEF on t+1..t+10; pre-auction window wins overlaps. beta = 120-day rolling beta, lagged one day.
Costs 2 bp per side on every weight change (double costs also reported).
Random test: each auction moved to a random trading day in its own month, 1,000 times.
Book test: frozen 9 sleeves with the Study 28 weight rule (Sharpe capped at 2 / vol, window from 2016-02), with vs without.
"""
from __future__ import annotations

import json
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import study28_book as B  # noqa: E402

N_SIMS = 1000
WIN = 10
COST = B.ETF_COST
IN_END = "2020-12-31"
DATA = B.DATA / "study34"
API = ("https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/od/auctions_query"
       "?fields=auction_date,security_type,security_term&filter=security_term:eq:{term}&sort=auction_date&page%5Bsize%5D=2000")


def auctions(term: str) -> pd.DatetimeIndex:
    """Auction dates for one note term, cached. Polite: one request per term, pause, back off on errors."""
    DATA.mkdir(parents=True, exist_ok=True)
    f = DATA / f"auctions_{term}.csv"
    if not f.exists():
        url = API.format(term=term)
        for attempt in range(4):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "backtest-lab-research"})
                with urllib.request.urlopen(req, timeout=60) as r:
                    rows = json.load(r)["data"]
                break
            except Exception:  # noqa: BLE001
                time.sleep(10 * 2 ** attempt)
        else:
            raise RuntimeError(f"auction download failed for {term}")
        pd.DataFrame(rows).to_csv(f, index=False)
        time.sleep(2)
    return pd.DatetimeIndex(pd.to_datetime(pd.read_csv(f)["auction_date"]).unique()).sort_values()


def signal(days: pd.DatetimeIndex, adates) -> np.ndarray:
    """Position held over each day's return: -1 on t-9..t, +1 on t+1..t+10, pre-window wins."""
    pos = np.zeros(len(days))
    idx = np.searchsorted(days.values, np.asarray(adates, dtype="datetime64[ns]"), side="left")
    idx = idx[(idx < len(days))]
    for i in idx:  # post windows first
        pos[i + 1:i + 1 + WIN] = 1.0
    for i in idx:  # pre windows overwrite
        pos[max(0, i - WIN + 1):i + 1] = -1.0
    return pos


def sleeve(pos, beta, rets, cost):
    s = pd.Series(pos, index=rets.index)
    w = pd.DataFrame({"SHY": s, "IEF": -s * beta}).shift(-1).fillna(0.0)  # weight on day d earns day d+1
    g, c = B.apply(w, rets, cost)
    return g - c, g - 2 * c


def main(heldout=False):
    px = pd.read_pickle(B.CACHE / "wide_closes.pkl")[["SHY", "IEF"]].dropna()
    rets = px.pct_change().dropna()
    beta = (rets["SHY"].rolling(120).cov(rets["IEF"]) / rets["IEF"].rolling(120).var()).shift(1)
    rets, beta = rets[beta.notna()], beta.dropna()
    if heldout:
        rets, beta = rets.loc["2021-01-01":], beta.loc["2021-01-01":]
    else:
        rets, beta = rets.loc[:IN_END], beta.loc[:IN_END]
    days = rets.index
    res = {"generated": pd.Timestamp.now().isoformat(timespec="seconds"), "window": [str(days[0].date()), str(days[-1].date())],
           "mean_beta": round(float(beta.mean()), 3)}
    a2 = auctions("2-Year")
    n1, n2 = sleeve(signal(days, a2), beta, rets, COST)
    res["main"] = B.summarize(n1) | {"sharpe_2x": B.sharpe(n2), "monthly_sharpe_2x": B.summarize(n2)["monthly_sharpe"]}
    res["main"]["per_year"] = {str(y): B.sharpe(v) for y, v in n1.groupby(n1.index.year)}
    # gross event profile: mean hedged SHY return by day relative to auction (bp), descriptive
    h = rets["SHY"] - beta * rets["IEF"]
    a_in = a2[(a2 >= days[0]) & (a2 <= days[-1])]
    idx = np.searchsorted(days.values, a_in.values.astype("datetime64[ns]"))
    prof = {}
    for k in range(-WIN + 1, WIN + 1):
        j = idx + k
        j = j[(j >= 0) & (j < len(days))]
        prof[k] = round(float(h.iloc[j].mean() * 1e4), 2)
    res["event_profile_bp"] = prof
    # random calendars
    rng = np.random.default_rng(34)
    by_month = {k: v.values for k, v in pd.Series(days, index=days).groupby([days.year, days.month])}
    hits, sims = 0, []
    for _ in range(N_SIMS):
        fake = [rng.choice(by_month[(d.year, d.month)]) for d in a_in if (d.year, d.month) in by_month]
        rn, _ = sleeve(signal(days, fake), beta, rets, COST)
        sh = B.sharpe(rn)
        sims.append(sh)
        hits += sh >= res["main"]["sharpe"]
    res["random_p"] = round((hits + 1) / (N_SIMS + 1), 4)
    res["random_median"] = round(float(np.median(sims)), 3)
    # descriptive: 5y and 10y auctions, same instrument pair
    for term in ["5-Year", "10-Year"]:
        d1, d2 = sleeve(signal(days, auctions(term)), beta, rets, COST)
        res[f"descr_{term}"] = {"sharpe": B.sharpe(d1), "sharpe_2x": B.sharpe(d2)}
    if not heldout:
        old = pd.read_csv(B.CACHE / "sleeves_insample.csv", index_col=0, parse_dates=True)
        old["auction"] = n1.reindex(old.index)
        win = old.index >= "2016-02-01"
        base = ["tsmom", "vix", "tom", "fomc", "cmom12", "carry12", "strev", "bab", "noise"]
        res["corr"] = old.loc[win, base + ["auction"]].corr()["auction"].round(2).to_dict()
        res["books"] = {}
        for name, cols in [("frozen 9", base), ("frozen 9 + auction", base + ["auction"])]:
            s = pd.Series({k: B.sharpe(old.loc[win, k]) for k in cols}).clip(0, 2)
            v = pd.Series({k: old.loc[win, k].dropna().std() for k in cols})
            ww = s / v
            b = B.book(old, cols, ww / ww.sum(), win)
            res["books"][name] = {"sharpe": B.sharpe(b), "monthly_sharpe": B.summarize(b)["monthly_sharpe"],
                                  "auction_weight_share": round(float((ww / ww.sum()).get("auction", 0.0)), 4)}
        res["passes"] = bool(res["main"]["sharpe_2x"] > 0.5 and res["random_p"] < 0.10
                             and res["books"]["frozen 9 + auction"]["sharpe"] > res["books"]["frozen 9"]["sharpe"])
    out = B.OUT / ("study34_heldout.json" if heldout else "study34_insample.json")
    out.write_text(json.dumps(res, indent=2, default=str))
    print(json.dumps(res, indent=1, default=str))


if __name__ == "__main__":
    sys.exit(main(heldout="--heldout" in sys.argv))
