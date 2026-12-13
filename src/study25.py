"""Study 25 (STUDY25_PLAN.md): do the day's losers and winners reverse? Cross-sectional rules on point-in-time S&P 500 stocks. Research only.

    .venv/bin/python src/study25.py --data-check   # R1 gross on 2016-02..2019-12 ONLY (matrices cut before 2020-01-01 first); records meta.json
    .venv/bin/python src/study25.py --search       # 2016-2020 descriptive (matrices cut at 2020-12-31)
    .venv/bin/python src/study25.py --held-out     # 2021-01-04..2026-11-30, once; refuses unless the data check passed and is recorded

Pure functions on aligned matrices (days x symbols): P = {field: array}, M = bool membership, dates, early (bool per day).
Prices: o0930 c1100 c1330 c1430 c1500 o1530 c1530 adj_close raw_close raw_volume (study25_data.py).

Daily rules (R1 data check, R2 test). Prior close = adj close of the previous session. Usable name on day d: member on d, raw prior close >= 5,
|o0930 / prior close - 1| <= 40%, ROD3 = c1430 / prior close - 1 finite, and the prices the rule trades exist. A day is skipped (return 0, kept
in the daily series) if early close or if usable < 90% of members. Sort on ROD3, ties by symbol order; n_leg = floor(n/5) or floor(n/10).
R1: long bottom quintile, short top, c1500 -> c1530 (last trade before 15:30 -> last before 16:00), weights = mean daily raw dollar volume
of the prior calendar month (equal-weight variant also reported). R2: long bottom decile, equal weight, o1530 -> adj close, 2 sides/day.
Monthly rules (R3, R4). Signal day s = last session of month t; trades fill at the adj close of s+1; the old book earns through that close, the
new one from the next close-to-close return. R3 score = compounded c1330->c1530 returns of month t (long lowest decile, short highest);
R4 score = compounded o0930->c1100 returns of months t-12..t-1 (long highest, short lowest). Needs >= 90% of the window's sessions finite
(R3: early closes are not in the denominator: no afternoon bars), member on s, raw close(s) >= 5.
Capital convention: NAV COMPOUNDING. At each rebalance the legs are reset to $1 each per $1 of NAV (equal dollars per name, sized on NAV before that
rebalance's trading cost); between rebalances positions drift; the daily return = dollar P&L / NAV at the previous close, after costs.
Turnover cost = 1 bp x 2x-multiplier x |new - drifted old| dollars (both legs), charged on the fill day. Borrow = 0.30%/252 x multiplier per trading day
on the drifted short notional. A held name whose adj close is missing is closed at its last price (earns 0 from there) with a trading cost on that
day, even if the gap is temporary (causal: the future is not consulted). Moves beyond +-50% in held names are listed, never clipped.
"""
from __future__ import annotations

import argparse
import json
import sys
import warnings
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

import study21_bands as S21
from stats import bh_qvalues

ROOT = Path(__file__).resolve().parent.parent
DIR = ROOT / "data" / "study25"
OUT_JSON, OUT_MD = ROOT / "results" / "study25.json", ROOT / "results" / "study25.md"
SEARCH, HELD = ("2016-01-04", "2020-12-31"), ("2021-01-04", "2026-11-30")
CHECK_WIN, CHECK_BAND, CHECK_END = ("2016-02-01", "2019-12-31"), (1.5, 4.0), "2019-12-31"
COST, BORROW_Y, MIN_COV, MIN_PRICE, MAX_OVERNIGHT, BIG_MOVE = 1e-4, 0.003, 0.90, 5.0, 0.40, 0.50
SEED, DRAWS, Q_MAX, P_R2 = 20261212, 10000, 0.10, 0.05
BLOCK = {"R2": 5, "R3": 21, "R4": 21}
NOISE_DIRS = ["/Users/jccol/backtest-lab/data/intraday", "/Users/jccol/bl-s24/data/intraday"]


# ---------------------------------------------------------------- helpers
def shift1(a):
    out = np.full_like(a, np.nan, dtype=float)
    out[1:] = a[:-1]
    return out


def sharpe(r):
    r = np.asarray(r, float)
    sd = r.std(ddof=1) if len(r) > 1 else 0.0
    return float(r.mean() / sd * np.sqrt(252)) if sd > 1e-12 else 0.0


def max_dd(r):
    eq = np.cumprod(1 + np.asarray(r, float))
    return float((eq / np.maximum.accumulate(eq) - 1).min()) if len(eq) else 0.0


def tstat(r):
    r = np.asarray(r, float)
    sd = r.std(ddof=1) if len(r) > 1 else 0.0
    return float(r.mean() / (sd / np.sqrt(len(r)))) if sd > 1e-12 else 0.0


def window(dates, span):
    return slice(int(dates.searchsorted(pd.Timestamp(span[0]))), int(dates.searchsorted(pd.Timestamp(span[1]), "right")))


def cut(P, M, dates, early, last_date):
    """Everything up to and including last_date (done BEFORE any portfolio calculation in --data-check / --search)."""
    n = int(dates.searchsorted(pd.Timestamp(last_date), "right"))
    return {k: v[:n] for k, v in P.items()}, M[:n], dates[:n], early[:n]


def pick(score, ok, div):
    """(lowest, highest) floor(n/div) names by score among ok; ties broken by symbol order (stable sort)."""
    idx = np.flatnonzero(ok)
    k = len(idx) // div
    if k < 1:
        return idx[:0], idx[:0]
    s = score[idx]
    return idx[np.argsort(s, kind="stable")[:k]], idx[np.argsort(-s, kind="stable")[:k]]


def prior_month_mean(x, dates):
    """Per day: mean over sessions of the previous calendar month of x (days x symbols); NaN if that month has no data."""
    mid = np.asarray(dates.year * 12 + dates.month)
    out = np.full(x.shape, np.nan)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        for m in np.unique(mid):
            rows = mid == m + 1
            src = mid == m
            if rows.any() and src.any():
                out[rows] = np.nanmean(x[src], axis=0)
    return out


# ---------------------------------------------------------------- daily rules: R1 (data check) and R2
def daily_rules(P, M, early, dates):
    """Per-session series (length = days) for R1 (vw / ew, long, short), R2, the usable-universe benchmark, plus skip counts and big moves."""
    n, k = P["adj_close"].shape
    prev_adj, prev_raw = shift1(P["adj_close"]), shift1(P["raw_close"])
    with np.errstate(invalid="ignore", divide="ignore"):
        ov = P["o0930"] / prev_adj - 1
        rod3 = P["c1430"] / prev_adj - 1
        r_last = P["c1530"] / P["c1500"] - 1
        r_r2 = P["adj_close"] / P["o1530"] - 1
    base = M & np.isfinite(prev_adj) & (prev_raw >= MIN_PRICE) & (np.abs(ov) <= MAX_OVERNIGHT) & np.isfinite(rod3)
    ok1 = base & np.isfinite(r_last)
    ok2 = base & np.isfinite(r_r2)
    dv = prior_month_mean(P["raw_close"].astype(float) * P["raw_volume"].astype(float), dates)
    nm = M.sum(axis=1)
    out = {k_: np.zeros(n) for k_ in ("r1_vw", "r1_ew", "r1_long", "r1_short", "r2", "uni")}
    out["t1"], out["t2"] = np.zeros(n, bool), np.zeros(n, bool)
    out["skip_early"], out["skip_cov"], out["skip_cov2"] = int(early.sum()), 0, 0
    big = []
    out["sel1"], out["sel2"] = {}, {}
    for d in range(n):
        if early[d] or nm[d] == 0:
            continue
        need = MIN_COV * nm[d]
        if ok1[d].sum() < need:
            out["skip_cov"] += 1
        else:
            lo, hi = pick(rod3[d], ok1[d], 5)
            out["sel1"][d] = (lo, hi)
            if len(lo):
                w_l, w_s = np.nan_to_num(dv[d, lo]), np.nan_to_num(dv[d, hi])
                if w_l.sum() > 0 and w_s.sum() > 0:
                    L, S = float(w_l @ r_last[d, lo] / w_l.sum()), float(w_s @ r_last[d, hi] / w_s.sum())
                    out["r1_vw"][d], out["r1_long"][d], out["r1_short"][d] = L - S, L, -S
                    out["r1_ew"][d] = r_last[d, lo].mean() - r_last[d, hi].mean()
                    out["t1"][d] = True
        if ok2[d].sum() < need:
            out["skip_cov2"] += 1
            continue
        lo2, _ = pick(rod3[d], ok2[d], 10)
        out["sel2"][d] = lo2
        if len(lo2):
            out["r2"][d], out["uni"][d], out["t2"][d] = r_r2[d, lo2].mean(), r_r2[d, ok2[d]].mean(), True
            for j in lo2[np.abs(r_r2[d, lo2]) > BIG_MOVE]:
                big.append((str(dates[d].date()), int(j), float(r_r2[d, j])))
    out["big_moves"] = big
    return out


# ---------------------------------------------------------------- monthly rules: R3 / R4 signals and targets
def month_scores(ret, dates, kind, early=None, min_cov=MIN_COV):
    """Compounded return of `ret` (days x symbols) per month-end signal. kind 'month': sessions of month t (R3); '12-1': months t-12..t-1 (R4).
    Returns (signal day indexes, scores (nsig x k), coverage (nsig x k)); NaN score where coverage < min_cov. Early closes are left out of the
    denominator for 'month' only if `early` is given. Signals whose window is not fully inside the data are dropped."""
    mid = np.asarray(dates.year * 12 + dates.month)
    last = np.flatnonzero(np.r_[mid[1:] != mid[:-1], True])      # last session of each month
    first = np.r_[0, last[:-1] + 1]
    fin = np.isfinite(ret)
    L = np.where(fin, np.log1p(np.maximum(np.where(fin, ret, 0.0), -1 + 1e-12)), 0.0)
    cL, cF = np.vstack([np.zeros(ret.shape[1]), np.cumsum(L, 0)]), np.vstack([np.zeros(ret.shape[1]), np.cumsum(fin, 0)])
    ce = np.r_[0, np.cumsum(early)] if early is not None else None
    sig, sc, cov = [], [], []
    for m in range(len(last)):
        if kind == "month":
            lo, hi = first[m], last[m] + 1
        else:
            if m < 12 or mid[first[m]] - mid[first[m - 12]] != 12:
                continue
            lo, hi = first[m - 12], first[m]
        exp = (hi - lo) - (int(ce[hi] - ce[lo]) if (ce is not None and kind == "month") else 0)
        c = (cF[hi] - cF[lo]) / max(exp, 1)
        s = np.expm1(cL[hi] - cL[lo])
        sig.append(last[m])
        sc.append(np.where(c >= min_cov, s, np.nan))
        cov.append(c)
    return np.array(sig, int), np.array(sc).reshape(len(sig), ret.shape[1]), np.array(cov).reshape(len(sig), ret.shape[1])


def monthly_targets(score, sig, P, M, n_days, long_low):
    """Targets from scores: long/short index arrays per signal; fill day = signal day + 1 (signals without a next session are dropped)."""
    fills, longs, shorts = [], [], []
    for s_i, d in enumerate(sig):
        if d + 1 >= n_days:
            continue
        ok = M[d] & (P["raw_close"][d] >= MIN_PRICE) & np.isfinite(score[s_i])
        lo, hi = pick(score[s_i], ok, 10)
        if len(lo) == 0:
            continue
        fills.append(d + 1)
        longs.append(lo if long_low else hi)
        shorts.append(hi if long_low else lo)
    return {"fills": np.array(fills, int), "longs": longs, "shorts": shorts}


def run_book(adj, T, cost, borrow, dates=None):
    """Daily simulation of a monthly long-short book (conventions in the module docstring). cost = per side (e.g. 1e-4), borrow = annual rate
    on shorts. Returns net / gross-of-cost / long-leg / short-leg daily returns, per-rebalance traded dollars per $ NAV, and diagnostics."""
    n = adj.shape[0]
    net, gross, lg, sh = (np.zeros(n) for _ in range(4))
    nav, idx, D = 1.0, np.empty(0, int), np.empty(0)
    fm = {int(f): i for i, f in enumerate(T["fills"])}
    turn, big, miss, exits, first = [], [], 0, [], None
    for t in range(n):
        nav0, cost_t = nav, 0.0
        if len(idx):
            p1 = adj[t, idx]
            gone = ~np.isfinite(p1)
            rt = np.where(gone, 0.0, p1 / adj[t - 1, idx] - 1)
            pnl = D * rt
            gross[t], lg[t], sh[t] = pnl.sum() / nav0, pnl[D > 0].sum() / nav0, pnl[D < 0].sum() / nav0
            cost_t += borrow / 252 * (-D[D < 0].sum())
            for j in np.flatnonzero(~gone & (np.abs(rt) > BIG_MOVE)):
                big.append((str(dates[t].date()) if dates is not None else int(t), int(idx[j]), float(rt[j])))
            cost_t += cost * np.abs(D[gone]).sum()
            for j in np.flatnonzero(gone):      # (day, symbol index, $ per $ NAV held when the price vanished): failures hide here
                exits.append((str(dates[t].date()) if dates is not None else int(t), int(idx[j]), float(D[j] / nav0)))
            D = (D * (1 + rt))[~gone]
            idx = idx[~gone]
            nav = nav0 + pnl.sum() - cost_t
        if t in fm:
            i = fm[t]
            names, side = [], []
            for arr, sgn in ((T["longs"][i], 1.0), (T["shorts"][i], -1.0)):
                okf = np.isfinite(adj[t, arr])
                miss += int((~okf).sum())
                names.append(arr[okf]), side.append(np.full(int(okf.sum()), sgn))
            names, side = np.concatenate(names), np.concatenate(side)
            nl = len(T["longs"][i])
            Dn = side * nav / max(nl, 1)
            old = dict(zip(idx.tolist(), D.tolist()))
            new = dict(zip(names.tolist(), Dn.tolist()))
            traded = sum(abs(new.get(j, 0.0) - old.get(j, 0.0)) for j in set(old) | set(new))
            turn.append((int(t), traded / nav))
            nav -= traded * cost
            idx, D = names, Dn
            first = t if first is None else first
        net[t] = (nav - nav0) / nav0
    return {"net": net, "gross": gross, "long": lg, "short": sh, "turnover": turn, "big_moves": big, "fill_missing": miss,
            "exits": exits, "first": first}


# ---------------------------------------------------------------- statistics
def stats_of(r):
    r = np.asarray(r, float)
    return {"mean_bp": float(r.mean() * 1e4) if len(r) else 0.0, "sharpe": sharpe(r), "max_dd": max_dd(r), "n_days": int(len(r))}


def by_year(r, dates):
    y = np.asarray(dates.year)
    return {int(u): {"mean_bp": float(r[y == u].mean() * 1e4), "sharpe": sharpe(r[y == u]), "n": int((y == u).sum())} for u in np.unique(y)}


def breakeven_monthly(adj, T, sl, lo=0.0, hi=100e-4):
    """Per-side cost (bp) at which mean daily net return over window sl is 0 (borrow at 1x); None if gross is already <= 0."""
    f = lambda c: run_book(adj, T, c, BORROW_Y)["net"][sl].mean()
    if f(lo) <= 0:
        return None
    if f(hi) > 0:
        return float(hi * 1e4)
    for _ in range(30):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if f(mid) > 0 else (lo, mid)
    return float(0.5 * (lo + hi) * 1e4)


def boot_p(x, rule, draws):
    """One-sided stationary-bootstrap p that mean(x) > 0 (null by recentring; mean block 5 days R2, 21 days R3/R4); 1.0 for an empty window."""
    x = np.asarray(x, float)
    return 1.0 if len(x) < 2 else S21.stationary_bootstrap_p(x, draws, SEED, BLOCK[rule])[0]


def gate(sharpe_1x, sharpe_2x, q):
    """Gate 1 and 2: Sharpe > 0 at 1x and 2x costs, BH q < 0.10 across the 3 tests."""
    return bool(sharpe_1x > 0 and sharpe_2x > 0 and q < Q_MAX)


def noise_daily(dates, dirs=NOISE_DIRS):
    """Live noise band (SPY+QQQ 50/50, study 24's way: intraday.noise_breakout, 14 sessions, hourly, 1x costs) on `dates`; 0 where missing."""
    import intraday as I
    import study24_data as D24
    out = np.zeros(len(dates))
    for s in ("SPY", "QQQ"):
        parts = []
        for d in dirs:
            for f in (Path(d) / f"{s}.pkl", Path(d) / f"{s}_ext24.pkl"):
                if f.exists():
                    parts.append(pd.read_pickle(f))
        df = pd.concat(parts)
        df = df[~df.index.duplicated(keep="first")].sort_index()
        df = df[df.index < (dates[-1] + pd.Timedelta(days=1)).tz_localize(df.index.tz)]   # nothing is computed beyond the matrices' last day
        D = I.Days.from_frame(df)
        out += 0.5 * D24.onto(D, D24.daily(D, D24.r1_trades(D), 1), dates)
    return out


# ---------------------------------------------------------------- evaluation
def evaluate(P, M, dates, early, span, noise=None, draws=DRAWS):
    """All rules on window `span` (the matrices may extend before it for formation). Gate and BH over R2, R3, R4. Returns a JSON-able dict."""
    sl = window(dates, span)
    adj = P["adj_close"]
    dr = daily_rules(P, M, early, dates)
    res = {"window": list(span), "n_sessions": int(sl.stop - sl.start), "rules": {}}
    series = {}
    # R2 (gross; net = gross - 2 sides x cost on traded days)
    t2 = dr["t2"].astype(float)
    r2 = {m: dr["r2"] - t2 * 2 * COST * m for m in (1, 2)} | {c: dr["r2"] - t2 * 2 * c * 1e-4 for c in (3, 5)}
    series["R2"] = {"gross": dr["r2"], "1x": r2[1], "2x": r2[2], "3bp": r2[3], "5bp": r2[5]}
    traded = float(t2[sl].mean())
    be = float(dr["r2"][sl].mean() / (2 * traded) * 1e4) if traded > 0 else None
    res["rules"]["R2"] = {"traded_days": int(t2[sl].sum()), "skipped_cov": dr["skip_cov2"], "break_even_bp_per_side": be if be and be > 0 else None,
                          "legs": {"long_gross_bp": float(dr["r2"][sl].mean() * 1e4)}, "universe_gross_bp": float(dr["uni"][sl].mean() * 1e4),
                          "turnover": "2 sides per traded day", "big_moves_over_50pct": dr["big_moves"]}
    # R1 (description only)
    res["r1"] = {k: {"gross": stats_of(dr[k][sl]), "net_1x": stats_of(dr[k][sl] - dr["t1"][sl] * 4 * COST), "by_year_gross": by_year(dr[k][sl], dates[sl])}
                 for k in ("r1_vw", "r1_ew")}
    # R3 / R4
    plain = {}
    ret_d = adj / shift1(adj) - 1
    with np.errstate(invalid="ignore", divide="ignore"):
        specs = {"R3": (P["c1530"] / P["c1330"] - 1, "month", early, True), "R4": (P["c1100"] / P["o0930"] - 1, "12-1", None, False)}
        plain_spec = {"R3": (ret_d, "month", None, True), "R4": (ret_d, "12-1", None, False)}
    for rule, (ret, kind, ear, low) in specs.items():
        for tag, (rr, kk, ee, ll) in (("rule", (ret, kind, ear, low)), ("plain", plain_spec[rule])):
            sig, sc, _ = month_scores(rr, dates, kk, ee)
            T = monthly_targets(sc, sig, P, M, len(dates), ll)
            runs = {"gross": run_book(adj, T, 0.0, 0.0, dates), "1x": run_book(adj, T, COST, BORROW_Y, dates),
                    "2x": run_book(adj, T, 2 * COST, 2 * BORROW_Y, dates), "3bp": run_book(adj, T, 3e-4, BORROW_Y, dates),
                    "5bp": run_book(adj, T, 5e-4, BORROW_Y, dates)}
            if tag == "plain":
                plain[rule] = {k: stats_of(runs[k]["net"][max(sl.start, runs["gross"]["first"] or 0):sl.stop]) for k in ("gross", "1x")}
                continue
            first = runs["gross"]["first"]
            series[rule] = {k: v["net"] for k, v in runs.items()}
            s0 = max(sl.start, first if first is not None else sl.stop)
            tn = [v for d, v in runs["1x"]["turnover"] if sl.start <= d < sl.stop]
            res["rules"][rule] = {"first_fill": str(dates[first].date()) if first is not None else None, "n_rebalances_in_window": len(tn),
                                  "turnover_per_rebalance_x_nav": float(np.mean(tn)) if tn else 0.0,
                                  "turnover_per_year_x_nav": float(np.sum(tn) / max(1e-9, (sl.stop - s0) / 252)),
                                  "legs": {"long_gross_bp": float(np.mean(runs["gross"]["long"][s0:sl.stop]) * 1e4) if s0 < sl.stop else 0.0,
                                           "short_gross_bp": float(np.mean(runs["gross"]["short"][s0:sl.stop]) * 1e4) if s0 < sl.stop else 0.0},
                                  "break_even_bp_per_side": breakeven_monthly(adj, T, slice(s0, sl.stop)) if first is not None else None,
                                  "fill_missing": runs["1x"]["fill_missing"], "exits": runs["gross"]["exits"],
                                  "big_moves_over_50pct": runs["1x"]["big_moves"], "start_index": int(s0), "plain": None}
    for rule in ("R3", "R4"):
        res["rules"][rule]["plain"] = plain[rule]
    # window statistics, bootstrap p at 2x, BH, gate
    for rule, ser in series.items():
        a = res["rules"][rule].get("start_index", sl.start)
        a = max(a, sl.start)
        w = slice(a, sl.stop)
        R = res["rules"][rule]
        R["stats"] = {k: stats_of(v[w]) for k, v in ser.items()}
        R["by_year_1x"] = by_year(ser["1x"][w], dates[w])
        R["p_2x"] = boot_p(ser["2x"][w], rule, draws)
        if noise is not None:
            c = np.corrcoef(noise[w], ser["1x"][w])[0, 1]
            R["corr_with_noise_band"] = float(c) if np.isfinite(c) else None
    names = ["R2", "R3", "R4"]
    q = bh_qvalues([res["rules"][k]["p_2x"] for k in names])
    for k, qq in zip(names, q):
        R = res["rules"][k]
        R["q"] = float(qq)
        R["pass"] = gate(R["stats"]["1x"]["sharpe"], R["stats"]["2x"]["sharpe"], qq)
    w2 = slice(sl.start, sl.stop)
    diff = dr["r2"][w2] - dr["uni"][w2]
    p_uni, obs = boot_p(diff, "R2", draws), float(diff.mean())
    res["rules"]["R2"]["vs_universe"] = {"mean_diff_bp": obs * 1e4, "p": p_uni, "pass": bool(p_uni < P_R2)}
    res["rules"]["R2"]["pass"] = bool(res["rules"]["R2"]["pass"] and p_uni < P_R2)
    for k in names:
        R = res["rules"][k]
        be = R["break_even_bp_per_side"]
        R["fragile"] = bool(R["pass"] and (be is None or be < 3.0))
    res["passed"] = [k for k in names if res["rules"][k]["pass"]]
    return res


def book_gate(passed, res):
    raise NotImplementedError("Book gate (noise band alone vs noise band + passing rules; FTMO 2-Step replay, study 24 machinery) is not built: "
                              "only needed if a rule passes. Josh handles it.")


# ---------------------------------------------------------------- data check, guard, CLI
def data_check(P, M, dates, early):
    """R1 gross (dollar-volume weights) over CHECK_WIN on matrices cut BEFORE 2020-01-01. Mean over all sessions of the window (skipped days = 0)."""
    P, M, dates, early = cut(P, M, dates, early, CHECK_END)
    assert dates[-1] <= pd.Timestamp(CHECK_END)
    dr = daily_rules(P, M, early, dates)
    sl = window(dates, CHECK_WIN)
    r, tr = dr["r1_vw"][sl], dr["t1"][sl]
    bp = float(r.mean() * 1e4)
    return {"bp_per_day": bp, "t": tstat(r), "n_days": int(len(r)), "traded_days": int(tr.sum()), "skipped_coverage_days": dr["skip_cov"],
            "traded_days_mean_bp": float(r[tr].mean() * 1e4) if tr.any() else None, "ew_bp_per_day": float(dr["r1_ew"][sl].mean() * 1e4),
            "by_year_bp": {y: v["mean_bp"] for y, v in by_year(r, dates[sl]).items()}, "band": list(CHECK_BAND),
            "pass": bool(CHECK_BAND[0] <= bp <= CHECK_BAND[1]), "window": list(CHECK_WIN)}


def require_data_check(meta):
    dc = meta.get("data_check")
    if not dc or dc.get("pass") is not True:
        raise SystemExit("--held-out refused: no passing data check recorded in data/study25/meta.json (run --data-check first)")


def load_all():
    import study25_data as DT
    z = np.load(DT.DIR / "membership.npz")
    dates, syms, M = pd.DatetimeIndex(z["dates"]), list(z["syms"]), z["M"]
    cd, early = DT.load_calendar()
    return DT.load_panel(syms, dates), M, dates, early[cd.get_indexer(dates)], syms


def merge_json(key, val):
    old = json.loads(OUT_JSON.read_text()) if OUT_JSON.exists() else {}
    old[key] = val
    old["generated"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    OUT_JSON.parent.mkdir(exist_ok=True)
    OUT_JSON.write_text(json.dumps(old, indent=1, default=float))
    import study25_md
    OUT_MD.write_text(study25_md.markdown(old))
    return old


def main(argv=None):
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    for f in ("--data-check", "--search", "--held-out"):
        g.add_argument(f, action="store_true")
    ap.add_argument("--noise-dir", action="append", help="dir with SPY/QQQ minute pickles (default: the lab cache + study 24 extension)")
    a = ap.parse_args(argv)
    import study25_data as DT
    if a.held_out:
        require_data_check(DT.load_meta())      # before touching any data
    P, M, dates, early, syms = load_all()
    if a.data_check:
        r = data_check(P, M, dates, early)
        DT.meta_update(data_check=r)
        merge_json("data_check", r)
        print(f"R1 gross {r['bp_per_day']:.2f} bp/day (t {r['t']:.2f}, {r['n_days']} days, {r['traded_days']} traded) band {CHECK_BAND} -> "
              f"{'PASS' if r['pass'] else 'FAIL'}; by year {({y: round(v, 2) for y, v in r['by_year_bp'].items()})}")
        return
    if a.held_out:
        span, key = HELD, "held_out"
    else:
        span, key = SEARCH, "search"
        P, M, dates, early = cut(P, M, dates, early, SEARCH[1])
    noise = noise_daily(dates, a.noise_dir or NOISE_DIRS)
    res = evaluate(P, M, dates, early, span, noise)
    merge_json(key, res)
    for k, v in res["rules"].items():
        if k.startswith("R") and "stats" in v:
            print(k, f"1x {v['stats']['1x']['sharpe']:.2f} 2x {v['stats']['2x']['sharpe']:.2f} q {v['q']:.3f} pass {v['pass']}")
    if res["passed"]:
        book_gate(res["passed"], res)


if __name__ == "__main__":
    main()
