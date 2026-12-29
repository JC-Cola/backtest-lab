"""Study 41: S&P 500 discretionary deletions against additions (Arnott, Brightman, Kalesnik & Wu 2023, FAJ). In-sample only.
Pre-registered in the vault (Studies/Study 41 - S&P 500 deletions). Long deletions, short additions, $1 a side, equal weight
in each leg (reset when a name enters or leaves), entered at the last close before the effective date, held 12 months.
Costs 10 bp per side plus 0.5%/yr borrow; double costs also reported. Prices: Alpaca daily, adjusted, `asof` the event date.

    set -a; . ~/.config/backtest-lab/alpaca.env; set +a
    python src/study41_deletions.py fetch      # prices only, prints coverage, no returns
    python src/study41_deletions.py run        # the in-sample test
"""
from __future__ import annotations

import json
import sys
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import study25_data as DT  # noqa: E402
import study28_book as B  # noqa: E402

DIR = B.ROOT / "data" / "study41"
PX = B.DATA / "study41" / "prices_insample.pkl"  # local cache, not committed
START, IN_END = "2016-01-04", "2020-12-31"
COST, BORROW, N_SIMS = 10e-4, 0.005, 1000
BASE = ["tsmom", "vix", "tom", "fomc", "cmom12", "carry12", "strev", "bab", "noise"]


def events():
    e = pd.read_csv(DIR / "events.csv", parse_dates=["date"], keep_default_na=False)
    return e[(e["discretionary"] == 1) & (e["date"] <= IN_END)].reset_index(drop=True)


def fetch():
    from alpaca.data.enums import Adjustment
    from alpaca.data.timeframe import TimeFrame

    def one(item):
        i, r = item
        asof = max(r["date"] - pd.Timedelta(days=1), pd.Timestamp("2016-01-04"))
        end = min(r["date"] + pd.DateOffset(months=12), pd.Timestamp(IN_END))
        if end < pd.Timestamp(START):
            return None
        d = DT.bars([r["ticker"]], DT.utc("2015-12-01"), DT.utc(str(end.date()), True), TimeFrame.Day, Adjustment.ALL, str(asof.date()))
        if len(d) == 0:
            return None
        d = d.reset_index()
        day = pd.DatetimeIndex(d["timestamp"].dt.tz_convert(DT.NY).dt.tz_localize(None).dt.normalize())
        return i, pd.Series(d["close"].values, index=day)

    with ThreadPoolExecutor(4) as ex:  # DT's shared limiter still caps the request rate
        out = dict(x for x in ex.map(one, events().iterrows()) if x)
    PX.parent.mkdir(parents=True, exist_ok=True)
    pd.to_pickle(out, PX)


def load():
    """events, sessions, and per event: price column plus [entry, exit] session positions."""
    e, raw = events(), pd.read_pickle(PX)
    days, _ = DT.load_calendar()
    days = days[(days >= "2015-12-01") & (days <= IN_END)]
    P = np.full((len(days), len(e)), np.nan)
    for i, s in raw.items():
        P[:, i] = s.reindex(days).values
    # EVHC passed to a different company (AmSurg/Envision merger) on its entry day, a false +210% move: blanked before any result
    P[:, (e["ticker"] == "EVHC") & (e["leg"] == "addition")] = np.nan
    s0 = days.searchsorted(pd.Timestamp(START))
    ent = np.maximum(days.searchsorted(e["date"].values) - 1, s0)  # last session before the effective date (2015 events: the first Alpaca close)
    ex = np.array([days.searchsorted(d + pd.DateOffset(months=12)) - 1 for d in e["date"]])  # last session held
    return e, days, P, ent, np.minimum(ex, len(days) - 1), s0


def coverage(e, days, P, ent, ex):
    rows = []
    for i in range(len(e)):
        if ex[i] <= ent[i]:
            rows.append("expired before start")
        elif not np.isfinite(P[ent[i], i]):
            rows.append("missing")
        else:
            last = np.flatnonzero(np.isfinite(P[: ex[i] + 1, i])).max()
            rows.append("full" if last >= ex[i] - 3 else f"stops {days[last].date()}")
    return pd.Series(rows, index=e.index)


def leg(P, ent, ex, idx):
    """Daily gross return and one-way turnover of an equal-weight leg; equal weights reset when membership changes."""
    n = len(P)
    ret, turn = np.zeros(n), np.zeros(n)
    Q = P[:, idx]
    live = np.zeros(Q.shape, bool)
    for k, i in enumerate(idx):
        if ex[i] > ent[i] and np.isfinite(Q[ent[i], k]):
            last = np.flatnonzero(np.isfinite(Q[: ex[i] + 1, k])).max()
            live[ent[i] : last, k] = True  # held from close t to close t+1
    F = pd.DataFrame(Q).ffill().values
    R = np.zeros(Q.shape)
    R[1:] = np.nan_to_num(F[1:] / F[:-1] - 1)
    w, prev = np.zeros(len(idx)), np.zeros(len(idx), bool)
    for t in range(n):  # at close t: earn on old weights, then trade to the new ones
        g = float(w @ R[t])
        ret[t] = g
        w = w * (1 + R[t]) / (1 + g) if w.any() else w
        if (live[t] != prev).any():
            c = live[t].sum()
            new = live[t] / c if c else np.zeros(len(idx))
            turn[t] = np.abs(new - w).sum()
            w, prev = new, live[t].copy()
    return ret, turn, live.sum(axis=1)


def strategy(P, ent, ex, is_del, s0, mult=1.0):
    """Net daily return of $1 long deletions / $1 short additions from START; costs fall on the day of the trade."""
    a, ta, na = leg(P, ent, ex, np.flatnonzero(is_del))
    b, tb, nb = leg(P, ent, ex, np.flatnonzero(~is_del))
    net = a - b - mult * (COST * (ta + tb) + BORROW / 252 * (nb > 0))
    return net[s0:], a[s0:], b[s0:], na[s0:], nb[s0:]


def _sim_chunk(job):
    A, picks, ent, ex, is_del, s0 = job
    return [B.sharpe(pd.Series(strategy(A[:, p], ent, ex, is_del, s0)[0])) for p in picks]


def random_sims(e, days, ent, ex, is_del, s0):
    z = np.load(DT.DIR / "membership.npz")
    alld, syms, M = pd.DatetimeIndex(z["dates"]), list(z["syms"]), z["M"]
    adj = DT.load_panel(syms, alld)["adj_close"]
    pos = alld.get_indexer(days)
    A, M = adj[pos], M[pos].astype(bool)
    pools = [np.flatnonzero(M[max(t, s0)] & np.isfinite(A[t]) & (np.array(syms) != tk)) for t, tk in zip(ent, e["ticker"])]
    rng = np.random.default_rng(41)
    picks = np.array([[rng.choice(p) for p in pools] for _ in range(N_SIMS)])  # drawn here, so workers can't change the result
    with ProcessPoolExecutor(4) as pool:
        parts = pool.map(_sim_chunk, [(A, c, ent, ex, is_del, s0) for c in np.array_split(picks, 4)])
        return np.concatenate(list(parts))


def main():
    e, days, P, ent, ex, s0 = load()
    is_del = (e["leg"] == "deletion").values
    cov = coverage(e, days, P, ent, ex)
    act = cov != "expired before start"
    miss = float((cov[act & is_del] == "missing").mean())
    res = {"generated": pd.Timestamp.now().isoformat(timespec="seconds"), "window": [START, IN_END],
           "events": {"deletions": int((act & is_del).sum()), "additions": int((act & ~is_del).sum())},
           "missing_share_deletions": round(miss, 3), "missing": e.loc[cov == "missing", "ticker"].tolist(),
           "stopped_early": {f"{e.ticker[i]} {e.date[i].date()}": cov[i] for i in e.index if cov[i].startswith("stops")}}
    if miss > 0.10:
        res["verdict"] = "not testable: too many missing deletions"
        print(json.dumps(res, indent=1))
        return
    idx = days[s0:]
    net, a, b, na, nb = (pd.Series(x, index=idx) for x in strategy(P, ent, ex, is_del, s0))
    net2 = pd.Series(strategy(P, ent, ex, is_del, s0, 2.0)[0], index=idx)
    spy = B.prices()["SPY"].dropna().pct_change().reindex(idx)
    res["main"] = B.summarize(net) | {"sharpe_2x": B.sharpe(net2), "sharpe_gross": B.sharpe(a - b),
                                      "per_year": {str(y): B.sharpe(v) for y, v in net.groupby(idx.year)}}
    res["legs_gross"] = {"deletions": B.summarize(a), "additions": B.summarize(b), "spy": B.summarize(spy),
                         "deletions_minus_spy_sharpe": B.sharpe(a - spy), "spy_minus_additions_sharpe": B.sharpe(spy - b),
                         "names_long_min_median": [int(na.min()), float(na.median())], "names_short_min_median": [int(nb.min()), float(nb.median())]}
    F = pd.DataFrame(P).ffill().values
    full = [i for i in e.index if days[0] < e.date[i] and act[i] and cov[i] != "missing" and e.date[i] >= pd.Timestamp(START)
            and e.date[i] + pd.DateOffset(months=12) <= pd.Timestamp(IN_END)]
    ev = pd.Series({i: F[ex[i], i] / F[ent[i], i] - 1 for i in full})
    res["event_12m"] = {k: {"n": int(m.sum()), "mean_pct": round(float(ev[m].mean() * 100), 1), "median_pct": round(float(ev[m].median() * 100), 1)}
                        for k, m in [("deletions", is_del[full]), ("additions", ~is_del[full])]}
    sims = random_sims(e, days, ent, ex, is_del, s0)
    res["random_p"] = round(float((np.sum(sims >= res["main"]["sharpe"]) + 1) / (N_SIMS + 1)), 4)
    res["random_median"] = round(float(np.median(sims)), 3)
    old = pd.read_csv(B.CACHE / "sleeves_insample.csv", index_col=0, parse_dates=True)
    old["del500"] = net.reindex(old.index)
    win = old.index >= "2016-02-01"
    res["corr"] = old.loc[win, BASE + ["del500"]].corr()["del500"].round(2).to_dict()
    res["books"] = {}
    for name, cols in [("frozen 9", BASE), ("frozen 9 + del500", BASE + ["del500"])]:
        s = pd.Series({k: B.sharpe(old.loc[win, k]) for k in cols}).clip(0, 2)
        v = pd.Series({k: old.loc[win, k].dropna().std() for k in cols})
        ww = s / v / (s / v).sum()
        bk = B.book(old, cols, ww, win)
        res["books"][name] = {"sharpe": B.sharpe(bk), "monthly_sharpe": B.summarize(bk)["monthly_sharpe"],
                              "del500_weight_share": round(float(ww.get("del500", 0.0)), 4)}
    res["passes"] = bool(res["main"]["sharpe_2x"] > 0.5 and res["random_p"] < 0.10
                         and res["books"]["frozen 9 + del500"]["sharpe"] > res["books"]["frozen 9"]["sharpe"])
    (B.OUT / "study41_insample.json").write_text(json.dumps(res, indent=2, default=str))
    print(json.dumps(res, indent=1, default=str))


if __name__ == "__main__":
    if sys.argv[1:] == ["fetch"]:
        fetch()
        e, days, P, ent, ex, _ = load()
        c = coverage(e, days, P, ent, ex)
        print(c.groupby([e["leg"], c.str.split().str[0]]).size())
        print(pd.concat([e, c.rename("cov")], axis=1).query("cov != 'full' and cov != 'expired before start'").to_string())
    elif sys.argv[1:] == ["run"]:
        main()
    else:
        print(__doc__)
