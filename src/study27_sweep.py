"""Study 27: ICT-style "opening sweep reversal" (from a TikTok pitch, 2026-12-17).

Rules fixed before any result was seen (see vault Studies/Study 27). In-sample only: 2016-2020.
2021+ is held out and must not be loaded here; it is run once in January 2027.

Variant A (pdl): in the first 15 minutes (bars 09:30-09:44) price trades beyond the prior day's
  RTH high (or low), then a bar CLOSES back inside. Enter the reversal at the next bar's open.
  Stop = most extreme price since the open. Target = the other side of the prior day's range.
Variant B (or): opening range = 09:30-09:44 high/low. From 09:45 to 10:59 price trades beyond
  it, then within 10 bars a bar closes back inside. Enter at the next bar's open.
  Stop = most extreme price since the break. Target = the other side of the opening range.
Both: one trade per symbol per day (first signal), stop wins ties inside a bar, otherwise exit
  at the 15:59 bar close. Cost 1 bp per side (2x test: 2 bp per side).
Luck check: same number of trades, same directions and entry/exit minutes, on random days.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

DIR = Path.home() / "backtest-lab" / "data" / "intraday"
YEARS = range(2016, 2021)  # in-sample only
SYMS = ["SPY", "QQQ"]
COST = 1e-4
N_SIMS = 2000
OUT = Path(__file__).resolve().parent.parent / "data" / "study27"


def load(sym):
    df = pd.concat([pd.read_pickle(DIR / f"{sym}_{y}.pkl") for y in YEARS]).sort_index()
    assert df.index.max().year <= 2020, "held-out data leaked"
    df = df[~df.index.duplicated()]
    df["m"] = df.index.hour * 60 + df.index.minute - 570  # minutes since 09:30
    df["d"] = df.index.date
    return df


def day_arrays(df):
    out = []
    for d, g in df.groupby("d", sort=True):
        if len(g) < 300 or g["m"].iloc[0] != 0:
            continue  # skip half days / gappy days
        out.append((d, g[["open", "high", "low", "close"]].to_numpy(), g["m"].to_numpy()))
    return out


def run_trade(bars, i_entry, side, stop, target):
    """Walk from the entry bar to the close. Stop is checked first in each bar. Returns (ret, exit_i)."""
    entry = bars[i_entry, 0]
    for j in range(i_entry, len(bars)):
        o, h, l, _ = bars[j]
        if side < 0:
            if h >= stop:
                return entry / max(stop, o) - 1, j
            if l <= target:
                return entry / min(target, o) - 1, j
        else:
            if l <= stop:
                return min(stop, o) / entry - 1, j
            if h >= target:
                return max(target, o) / entry - 1, j
    return side * (bars[-1, 3] / entry - 1), len(bars) - 1


def signals_pdl(days):
    trades = []
    for k in range(1, len(days)):
        _, pb, _ = days[k - 1]
        d, b, _ = days[k]
        pdh, pdl = pb[:, 1].max(), pb[:, 2].min()
        hi, lo, swept = -np.inf, np.inf, 0
        for i in range(15):
            hi, lo = max(hi, b[i, 1]), min(lo, b[i, 2])
            if swept == 0:
                if b[i, 1] > pdh:
                    swept = -1
                elif b[i, 2] < pdl:
                    swept = 1
            if swept == -1 and b[i, 3] < pdh:
                trades.append((d, i + 1, -1, hi, pdl)); break
            if swept == 1 and b[i, 3] > pdl:
                trades.append((d, i + 1, 1, lo, pdh)); break
    return trades


def signals_or(days):
    trades = []
    for d, b, _ in days:
        orh, orl = b[:15, 1].max(), b[:15, 2].min()
        brk, side, ext = None, 0, None
        for i in range(15, 90):
            if brk is None:
                if b[i, 1] > orh:
                    brk, side, ext = i, -1, b[i, 1]
                elif b[i, 2] < orl:
                    brk, side, ext = i, 1, b[i, 2]
                else:
                    continue
            ext = max(ext, b[i, 1]) if side < 0 else min(ext, b[i, 2])
            if i - brk > 10:
                break
            back = b[i, 3] < orh if side < 0 else b[i, 3] > orl
            if back:
                if (side < 0 and b[i, 3] <= orl) or (side > 0 and b[i, 3] >= orh):
                    break  # already through the target
                trades.append((d, i + 1, side, ext, orl if side < 0 else orh)); break
    return trades


def evaluate(days, sigs):
    idx = {d: (b, m) for d, b, m in days}
    rows = []
    for d, ie, side, stop, target in sigs:
        b, m = idx[d]
        if ie >= len(b) or (side < 0 and b[ie, 0] >= stop) or (side > 0 and b[ie, 0] <= stop):
            continue  # opened past the stop: no trade
        g, jx = run_trade(b, ie, side, stop, target)
        rows.append({"day": d, "side": side, "entry_m": int(m[ie]), "exit_m": int(m[jx]), "gross": g})
    return pd.DataFrame(rows)


def sharpe(daily):
    s = daily.std()
    return float(daily.mean() / s * np.sqrt(252)) if s > 0 else 0.0


def random_null(days, t, seed):
    """Same count, same direction mix, same entry/exit minutes, on random days (net of 1x cost)."""
    rng = np.random.default_rng(seed)
    opens = [pd.Series(b[:, 0], index=m) for _, b, m in days]
    closes = [pd.Series(b[:, 3], index=m) for _, b, m in days]
    em, xm, sd = t["entry_m"].to_numpy(), t["exit_m"].to_numpy(), t["side"].to_numpy()
    vals = np.empty(N_SIMS)
    for s in range(N_SIMS):
        pick = rng.integers(0, len(days), len(t))
        tot = 0.0
        for p, e, x, sgn in zip(pick, em, xm, sd):
            o, c = opens[p], closes[p]
            pe = o.asof(e) if e >= o.index[0] else o.iloc[0]
            px = c.asof(x)
            tot += sgn * (px / pe - 1) - 2 * COST
        vals[s] = tot
    return vals


def stat_block(days, t, seed):
    all_days = pd.Index([d for d, _, _ in days])
    res = {"trades": int(len(t))}
    for mult in (1, 2):
        net = t["gross"] - 2 * COST * mult
        daily = net.groupby(t["day"]).sum().reindex(all_days, fill_value=0.0)
        res[f"{mult}x"] = {"sharpe": round(sharpe(daily), 3), "total_pct": round(float(net.sum() * 100), 2),
                           "mean_bp": round(float(net.mean() * 1e4), 2), "win": round(float((net > 0).mean()), 3)}
    net1 = t["gross"] - 2 * COST
    real = float(net1.sum())
    null = random_null(days, t, seed)
    res["p_random_days"] = round(float((1 + (null >= real).sum()) / (1 + N_SIMS)), 4)
    res["null_median_pct"] = round(float(np.median(null) * 100), 2)
    res["per_year_pct"] = {str(y): round(float(v * 100), 2)
                           for y, v in net1.groupby(pd.to_datetime(t["day"]).dt.year).sum().items()}
    res["long_short_pct"] = {("long" if k > 0 else "short"): round(float(v * 100), 2)
                             for k, v in net1.groupby(t["side"]).sum().items()}
    return res


def bh(ps):
    ps = np.asarray(ps, float); n = len(ps); o = np.argsort(ps)
    q = np.empty(n); prev = 1.0
    for r, i in reversed(list(enumerate(o, 1))):
        prev = min(prev, ps[i] * n / r); q[i] = prev
    return q


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    results = {}
    for si, sym in enumerate(SYMS):
        days = day_arrays(load(sym))
        bh_daily = pd.Series([b[-1, 3] / b[0, 0] - 1 for _, b, _ in days])
        for vi, (name, fn) in enumerate([("pdl", signals_pdl), ("or", signals_or)]):
            t = evaluate(days, fn(days))
            r = stat_block(days, t, seed=27 + 10 * si + vi)
            r["rth_buy_hold_sharpe"] = round(sharpe(bh_daily), 3)
            results[f"{sym}_{name}"] = r
            t.to_csv(OUT / f"{sym}_{name}_trades.csv", index=False)
            print(sym, name, "done", flush=True)
    keys = list(results)
    q = bh([results[k]["p_random_days"] for k in keys])
    for k, qq in zip(keys, q):
        r = results[k]; r["q"] = round(float(qq), 4)
        r["candidate"] = bool(r["p_random_days"] < 0.05 and qq < 0.10
                              and r["1x"]["sharpe"] > 0 and r["2x"]["sharpe"] > 0)
    (OUT / "insample.json").write_text(json.dumps(results, indent=2))
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    sys.exit(main())
