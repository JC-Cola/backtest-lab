"""Study 20 (STUDY20_PLAN.md): US extended-hours and overnight sessions on SPY and QQQ. Research only: no orders.

    python src/study20.py              # SPY, QQQ -> results/study20.json
    python src/study20.py --lockbox    # also run a candidate on IWM, DIA (downloads their extended-hours bars + spreads)

Column j = the bar starting at 04:00 + j minutes (see study20_data). A decision on the close of bar m is acted on from bar
m+1. Extended-hours legs are marketable LIMIT DAY orders (see fill_leg); regular-session legs pay 1 bp per side.
"""
from __future__ import annotations

import itertools
import json
import math
import sys
import warnings
import zlib
from datetime import datetime, timezone

import numpy as np
import pandas as pd

import intraday as I
import intraday11 as I11
import study20_data as SD
from run import fisher_p
from stats import bh_qvalues, deflated_sharpe
from study20_data import RTH0, RTH1, ExtDays

OUT = I.ROOT / "results" / "study20.json"
IS_END, OOS_START = "2020-12-31", "2021-01-01"
COST = I.COST                       # 1 bp per side, regular session
COLLAR = 5e-4                       # limit = last price +/- 5 bp
WINDOW = 5                          # bars an order is tried before it is cancelled (entry) or re-priced (exit)
LOOKBACK, MIN_HIST = 14, 7
N_SIMS, SEED, MIN_IS_TRADES = 2000, 20261201, 50
N_BOOT, BLOCK, BOOT_SEED = 10000, 10, 20261201
PRE_END, PRE_FLAT = RTH0, 325       # 09:30 ; the 09:25 flatten
POST_START, POST_FLAT, POST_END = RTH1, 955, 960   # 16:00 ; 19:55 ; 20:00
LOCKBOX = ["IWM", "DIA"]


# ---------------------------------------------------------------- pure pieces
def bucket(col: int) -> str:
    """Clock-hour key of a bar column for the half-spread table ('925' for 09:25-09:29, else the hour of day)."""
    t = 240 + int(col)
    return "925" if 565 <= t < 570 else str(t // 60)


def leg_cost(col: int, hs: dict, regular: bool = False) -> float:
    """Per-side cost of a fill in bar `col`: 1 bp inside the regular session, else that hour's half-spread."""
    if regular or RTH0 <= col < RTH1:
        return COST
    return hs.get(bucket(col), SD.SPREAD_FALLBACK_EXT)


def fill_leg(O, H, L, F, start, side, ref, end, window=WINDOW, retry=False):
    """Marketable LIMIT DAY order, side +1 buy / -1 sell, tried from bar `start` for `window` bars (to `end` at most):
    buy limit ref x (1 + COLLAR), sell limit ref x (1 - COLLAR). A bar fills it when it opens through the limit (fill at its
    open) or trades through it (buy: low < limit, sell: high > limit; fill at the limit). Bars with no print never fill.
    retry=True re-prices from the last price F[j-1] every `window` bars until `end`. Returns (column, price) or None."""
    j = start
    while j < end:
        lim = ref * (1 + side * COLLAR)
        for k in range(j, min(j + window, end)):
            o = O[k]
            if np.isnan(o):
                continue
            if side > 0:
                if o <= lim:
                    return k, float(o)
                if L[k] < lim:
                    return k, float(lim)
            else:
                if o >= lim:
                    return k, float(o)
                if H[k] > lim:
                    return k, float(lim)
        if not retry:
            return None
        j += window
        if j < end:
            ref = F[j - 1]
    return None


def px_open(E, d, col):
    """Regular-session price at the open of bar `col` (last price if that bar printed nothing)."""
    v = E.O[d, col]
    return float(v) if not np.isnan(v) else float(E.F[d, col - 1])


def next_session(E, d, max_gap=5):
    """Index of the session after d if it is at most `max_gap` calendar days later, else None."""
    if d + 1 >= E.n or (E.dates[d + 1] - E.dates[d]).days > max_gap:
        return None
    return d + 1


def band_sigma(rel, d, idx, min_hist=MIN_HIST):
    """sigma(m) = nanmean over the history sessions idx of rel[., m]; NaN where fewer than min_hist sessions printed."""
    h = rel[idx]
    cnt = (~np.isnan(h)).sum(axis=0)
    with np.errstate(invalid="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        s = np.nanmean(np.where(np.isnan(h), np.nan, h), axis=0) if len(idx) else np.full(rel.shape[1], np.nan)
    return np.where(cnt >= min_hist, s, np.nan)


def session_vwap(E, d, c0, c1):
    """Cumulative VWAP of session d from column c0 through c1-1 (typical price x volume); NaN before any volume."""
    tp = (E.H[d, c0:c1] + E.L[d, c0:c1] + E.C[d, c0:c1]) / 3
    v = np.nan_to_num(E.V[d, c0:c1])
    cv = np.cumsum(v)
    num = np.cumsum(np.nan_to_num(tp) * v)
    return np.where(cv > 0, num / np.where(cv > 0, cv, 1), np.nan)


# ---------------------------------------------------------------- trade book
class Book:
    """Closed trades (booking day = the session the trade ends in) plus fill accounting."""

    def __init__(self):
        self.rows = []              # (booking day, entry day, dir, u = p_out/p_in - 1, cost 1x, entry col, exit col)
        self.entries = []           # (day, filled)
        self.exits = []             # (day, first_order_filled, fell_through)

    def add(self, bday, eday, d, p_in, p_out, c_in, c_out, ecol, xcol):
        self.rows.append((bday, eday, d, p_out / p_in - 1, c_in + c_out, ecol, xcol))

    def arrays(self):
        if not self.rows:
            return {k: np.array([]) for k in ("day", "eday", "dir", "u", "cost", "ecol", "xcol")}
        a = np.array(self.rows, float)
        return {"day": a[:, 0].astype(int), "eday": a[:, 1].astype(int), "dir": a[:, 2], "u": a[:, 3], "cost": a[:, 4],
                "ecol": a[:, 5].astype(int), "xcol": a[:, 6].astype(int)}


def net(t, mult=1):
    return t["dir"] * t["u"] - t["cost"] * mult


def daily(t, n, sl, mult=1):
    r = np.zeros(n)
    if len(t["u"]):
        np.add.at(r, t["day"], net(t, mult))
    return r[sl]


def ext_entry(E, hs, bk, d, side, start, end):
    """Entry order from bar `start`: (price, cost, col) if filled within WINDOW bars, else None. Logged in the book."""
    f = fill_leg(E.O[d], E.H[d], E.L[d], E.F[d], start, side, E.F[d, start - 1], min(start + WINDOW, end))
    bk.entries.append((d, f is not None))
    return None if f is None else (f[1], leg_cost(f[0], hs), f[0])


def ext_exit(E, hs, bk, d, pos, start, end, to_next_day):
    """Exit of a position `pos` (+1 long) with an extended-hours order from `start`, re-priced until `end`; if the session
    ends first, a market order at the next 09:30 open (same day for pre-market exits, next session if to_next_day).
    Returns (price, cost, col, booking day, fell_through) or None (no next session to fall through to)."""
    f = fill_leg(E.O[d], E.H[d], E.L[d], E.F[d], start, -pos, E.F[d, start - 1], end, retry=True)
    if f is not None:
        bk.exits.append((d, f[0] < start + WINDOW, False))
        return f[1], leg_cost(f[0], hs), f[0], d, False
    nd = d if not to_next_day else next_session(E, d)
    if nd is None:
        return None
    bk.exits.append((d, False, True))
    return px_open(E, nd, RTH0), COST, RTH0, nd, True


# ---------------------------------------------------------------- the candidates
def _sessions(E, kind):
    if kind == "pre":
        return list(range(1, E.n)), np.r_[np.nan, E.rth_close[:-1]], 0, PRE_END
    return [d for d in range(E.n) if E.full[d]], E.rth_close, POST_START, POST_END


def noise_ext(E, hs, kind, check):
    """noise_pre / noise_post: the Noise band on that session's own history of |last / anchor - 1| (14 sessions)."""
    sess, anchor, c0, c1 = _sessions(E, kind)
    rel = np.abs(E.F / anchor[:, None] - 1)
    rel[:, :c0] = np.nan
    rel[:, c1:] = np.nan
    if kind == "pre":
        first, last_check, flat, end, to_next = 60, 300, PRE_FLAT, PRE_END, False
    else:
        first, last_check, flat, end, to_next = 750, 900, POST_FLAT, POST_END, True
    bounds = list(range(first, last_check + 1, check))
    bk = Book()
    pos_in_sess = {d: i for i, d in enumerate(sess)}
    for d in sess:
        i = pos_in_sess[d]
        if i < LOOKBACK or np.isnan(anchor[d]):
            continue
        sig = band_sigma(rel, d, sess[i - LOOKBACK:i])
        vw = session_vwap(E, d, c0, c1)
        pos, ent = 0, None
        done = False
        for b in bounds:
            p, v, s = E.F[d, b - 1], vw[b - 1 - c0], sig[b - 1]
            if np.isnan(p) or np.isnan(s):
                cur = 0
            elif np.isnan(v):
                cur = 0
            else:
                up, dn = anchor[d] * (1 + s), anchor[d] * (1 - s)
                cur = 1 if p > max(up, v) else (-1 if p < min(dn, v) else 0)
            if cur == pos:
                continue
            if pos != 0:
                x = ext_exit(E, hs, bk, d, pos, b, end, to_next)
                if x is not None:
                    bk.add(x[3], d, pos, ent[0], x[0], ent[1], x[1], ent[2], x[2])
                pos = 0
                if x is None or x[4]:
                    done = True
                    break
            if cur != 0:
                e = ext_entry(E, hs, bk, d, cur, b, flat)
                if e is not None:
                    pos, ent = cur, e
        if done:
            continue
        if pos != 0:
            x = ext_exit(E, hs, bk, d, pos, flat, end, to_next)
            if x is not None:
                bk.add(x[3], d, pos, ent[0], x[0], ent[1], x[1], ent[2], x[2])
    return bk


def overnight(E, hs, side=1, to0925=False):
    """Buy (side 1) or short (-1) the close, exit at the next 09:30 open, or with an extended-hours order at 09:25."""
    bk = Book()
    for d in range(E.n - 1):
        nd = next_session(E, d)
        if nd is None or np.isnan(E.rth_close[d]) or np.isnan(E.rth_open[nd]):
            continue
        if to0925:
            x = ext_exit(E, hs, bk, nd, side, PRE_FLAT, PRE_END, False)
            p_out, c_out, xc = x[0], x[1], x[2]
        else:
            p_out, c_out, xc = px_open(E, nd, RTH0), COST, RTH0
        bk.add(nd, d, side, E.rth_close[d], p_out, COST, c_out, RTH1 - 1, xc)
    return bk


def pregap(E, hs, mode, exit_, thr):
    """Direction of (last price 09:25) / (open of the first 04:00-04:14 bar) - 1, traded 09:30 -> 10:30 open or the close."""
    bk = Book()
    for d in range(E.n):
        seg = E.O[d, :15]
        ok = ~np.isnan(seg)
        if not ok.any():
            continue
        r = E.F[d, PRE_FLAT - 1] / seg[np.argmax(ok)] - 1
        if np.isnan(r) or abs(r) <= thr:
            continue
        s = (1.0 if r > 0 else -1.0) * (1 if mode == "continue" else -1)
        if exit_ == "1030":
            p_out, xc = px_open(E, d, 390), 390
        else:
            p_out, xc = E.rth_close[d], E.rth_last[d] + 1
        bk.add(d, d, s, px_open(E, d, RTH0), p_out, COST, COST, RTH0, xc)
    return bk


def postmom(E, hs, thr, hold):
    """Direction of (last price 16:30) / close - 1, entered at 16:30 with an extended-hours order, held to 19:55 or to the
    next 09:30 open."""
    bk = Book()
    for d in range(E.n):
        if not E.full[d]:
            continue
        r = E.F[d, 749] / E.rth_close[d] - 1
        if np.isnan(r) or abs(r) <= thr:
            continue
        s = 1.0 if r > 0 else -1.0
        e = ext_entry(E, hs, bk, d, s, 750, 755)
        if e is None:
            continue
        if hold == "20":
            x = ext_exit(E, hs, bk, d, s, POST_FLAT, POST_END, True)
            if x is None:
                continue
            bk.add(x[3], d, s, e[0], x[0], e[1], x[1], e[2], x[2])
        else:
            nd = next_session(E, d)
            if nd is None:
                continue
            bk.add(nd, d, s, e[0], px_open(E, nd, RTH0), e[1], COST, e[2], RTH0)
    return bk


def grid(**axes):
    return [dict(zip(axes, v)) for v in itertools.product(*axes.values())]


FAMILIES = [
    {"id": "noise_pre", "fn": lambda E, hs, **p: noise_ext(E, hs, "pre", **p), "grid": grid(check=[30, 60]), "coin": "timing",
     "window": (60, PRE_FLAT), "plain": "The Noise band on pre-market moves from yesterday's close, flat at 09:25."},
    {"id": "noise_post", "fn": lambda E, hs, **p: noise_ext(E, hs, "post", **p), "grid": grid(check=[30, 60]), "coin": "timing",
     "window": (750, POST_FLAT), "plain": "The Noise band on after-hours moves from today's close, flat at 19:55."},
    {"id": "ovn_long", "fn": lambda E, hs, **p: overnight(E, hs, 1), "grid": [{}], "coin": "fixed",
     "plain": "Buy the close, sell the next open."},
    {"id": "ovn_short", "fn": lambda E, hs, **p: overnight(E, hs, -1), "grid": [{}], "coin": "fixed",
     "plain": "Short the close, cover at the next open."},
    {"id": "ovn_long_0925", "fn": lambda E, hs, **p: overnight(E, hs, 1, True), "grid": [{}], "coin": "fixed",
     "plain": "Buy the close, sell at 09:25 pre-market with a limit order."},
    {"id": "pregap", "fn": pregap, "grid": grid(mode=["continue", "fade"], exit_=["1030", "close"], thr=[0.0, 0.001]), "coin": "signal",
     "plain": "Trade the open in the direction of (or against) the 04:00-09:25 pre-market move, out at 10:30 or the close."},
    {"id": "postmom_20", "fn": lambda E, hs, **p: postmom(E, hs, hold="20", **p), "grid": grid(thr=[0.0, 0.0005]), "coin": "signal",
     "plain": "Follow the 16:00-16:30 after-hours move until 19:55."},
    {"id": "postmom_ovn", "fn": lambda E, hs, **p: postmom(E, hs, hold="ovn", **p), "grid": grid(thr=[0.0, 0.0005]), "coin": "signal",
     "plain": "Follow the 16:00-16:30 after-hours move until the next open."},
]


# ---------------------------------------------------------------- coin flips (2x costs)
def coin_vals(E, t, kind, window, seed, n_sims=N_SIMS):
    """Random baseline values (sum of trade returns net of 2x per-trade costs) for the tuned variant's trades.
    timing: entry column redrawn uniformly in `window` with the same hold, long/short mix shuffled (same-day trades only);
    signal: the trades' directions randomly permuted; fixed: every direction a fair coin."""
    k = len(t["u"])
    rng = np.random.default_rng(seed)
    if k == 0:
        return np.zeros(n_sims), 0.0
    cost2 = t["cost"] * 2
    if kind == "timing":
        keep = (t["eday"] == t["day"]) & (t["xcol"] > t["ecol"])
        e, x, d, dr, c = t["ecol"][keep], t["xcol"][keep], t["day"][keep], t["dir"][keep], cost2[keep]
        h = x - e
        lo, hi = window
        span = np.maximum(hi - h - lo + 1, 1)
        vals = np.empty(n_sims)
        for a in range(0, n_sims, 200):
            b = min(n_sims, a + 200)
            ne = lo + (rng.random((b - a, len(e))) * span).astype(int)
            p_in, p_out = E.F[d, ne - 1], E.F[d, np.minimum(ne + h - 1, SD.NCOL - 1)]
            dirs = np.take_along_axis(np.tile(dr, (b - a, 1)), np.argsort(rng.random((b - a, len(e))), axis=1), axis=1)
            vals[a:b] = np.nansum(dirs * (p_out / p_in - 1) - c, axis=1)
        return vals, float((dr * t["u"][keep] - c).sum())
    u, dr = t["u"], t["dir"]
    vals = np.empty(n_sims)
    for a in range(0, n_sims, 200):
        b = min(n_sims, a + 200)
        if kind == "signal":
            dirs = np.take_along_axis(np.tile(dr, (b - a, 1)), np.argsort(rng.random((b - a, k)), axis=1), axis=1)
        else:
            dirs = np.where(rng.random((b - a, k)) < 0.5, 1.0, -1.0)
        vals[a:b] = (dirs * u - cost2).sum(axis=1)
    return vals, float((dr * u - cost2).sum())


def coin_p(vals, strat, n_sims=N_SIMS):
    return (1 + int(np.sum(vals >= strat - 1e-12))) / (1 + n_sims)


# ---------------------------------------------------------------- evaluation
def window_slices(E):
    is_ = slice(0, int(E.dates.searchsorted(pd.Timestamp(IS_END), "right")))
    xs = slice(int(E.dates.searchsorted(pd.Timestamp(OOS_START))), E.n)
    return is_, xs


def in_win(t, sl):
    return (t["day"] >= sl.start) & (t["day"] < sl.stop)


def sub(t, m):
    return {k: v[m] for k, v in t.items()}


def fill_stats(bk, sl):
    en = [f for d, f in bk.entries if sl.start <= d < sl.stop]
    ex = [(a, b) for d, a, b in bk.exits if sl.start <= d < sl.stop]
    return {"entry_attempts": len(en), "entry_fill_rate": (sum(en) / len(en)) if en else None,
            "ext_exits": len(ex), "exits_first_order": sum(a for a, _ in ex), "exits_fell_to_open": sum(b for _, b in ex)}


def noise_benchmark(sym, E, xs):
    """Live regular-session Noise band (lookback 14, check 60) daily returns on E's held-out days, 1x and 2x."""
    f = SD.load_frame(sym)
    m = f.index.hour * 60 + f.index.minute
    D = I.Days.from_frame(f[(m >= 570) & (m < 960)])          # the regular-session bars of the same download
    t = I.noise_breakout(D, lookback=14, check=60)
    out = {}
    for mult in (1, 2):
        r = pd.Series(I11.daily_w(D, t, np.ones(D.n), slice(0, D.n), mult), index=D.dates)
        out[mult] = r.reindex(E.dates).fillna(0.0).values[xs]
    return out


def evaluate_family(fam, sym, E, hs, bench, idx):
    is_, xs = window_slices(E)
    runs = [(p, fam["fn"](E, hs, **p)) for p in fam["grid"]]
    arr = [bk.arrays() for _, bk in runs]
    is_r = [daily(t, E.n, is_, 1) for t in arr]
    is_sh = [I.sharpe(r) for r in is_r]
    is_n = [int(in_win(t, is_).sum()) for t in arr]
    ok = [i for i in range(len(runs)) if is_n[i] >= MIN_IS_TRADES] or list(range(len(runs)))
    b = max(ok, key=lambda i: is_sh[i])
    params, bk, t = runs[b][0], runs[b][1], arr[b]
    tx = sub(t, in_win(t, xs))
    r1, r2 = daily(t, E.n, xs, 1), daily(t, E.n, xs, 2)
    seed = SEED + zlib.crc32(f"{fam['id']}{sym}".encode()) % 100000
    vals, sval = coin_vals(E, tx, fam["coin"], fam.get("window"), seed)
    n = len(tx["u"])
    p = coin_p(vals, sval) if n else 1.0
    bh = np.r_[0.0, E.rth_close[1:] / E.rth_close[:-1] - 1][xs]
    hold_pnl = net(tx, 1)
    row = {"family": fam["id"], "asset": sym, "params": params, "n_trials": len(runs), "plain": fam["plain"],
           "search": {"sharpe": is_sh[b], "trades": is_n[b], "window": [str(E.dates[0].date()), IS_END]},
           "held_out": {"window": [str(E.dates[xs.start].date()), str(E.dates[-1].date())], "trades": n,
                        "win_rate": float((hold_pnl > 0).mean()) if n else None,
                        "avg_trade_bp_1x": float(hold_pnl.mean() * 1e4) if n else None,
                        "avg_trade_bp_2x": float(net(tx, 2).mean() * 1e4) if n else None,
                        "avg_cost_bp_per_trade_1x": float(tx["cost"].mean() * 1e4) if n else None,
                        "days_traded": float(len(set(tx["day"].tolist())) / max(1, xs.stop - xs.start))},
           "fills": fill_stats(bk, xs), "cost1x": I11.stats(r1), "cost2x": I11.stats(r2), "buy_hold": I11.stats(bh),
           "noise_live": {"cost1x": I11.stats(bench[1]), "cost2x": I11.stats(bench[2])},
           "coin_flip_2x": {"p_value": p, "strategy_value": sval, "median_random": float(np.median(vals)), "kind": fam["coin"]},
           "vs_noise_cost1x": I11.paired_p(r1, bench[1], idx), "vs_noise_cost2x": I11.paired_p(r2, bench[2], idx),
           "grid_heldout_sharpe_2x": [{"params": q, "sharpe": I.sharpe(daily(arr[i], E.n, xs, 2)), "search_sharpe": is_sh[i]}
                                      for i, (q, _) in enumerate(runs)],
           "deflated_sharpe_2x": deflated_sharpe(r2, np.array([s / math.sqrt(252) for s in is_sh])),
           "equity": {"dates": [str(x.date()) for x in E.dates[xs][::5]], "strategy_2x": [round(float(v), 4) for v in np.cumprod(1 + r2)[::5]],
                      "noise_2x": [round(float(v), 4) for v in np.cumprod(1 + bench[2])[::5]],
                      "buy_hold": [round(float(v), 4) for v in np.cumprod(1 + bh)[::5]]}}
    return row


def mark(rows):
    """BH q across all tests, then the candidate rule."""
    for r, q in zip(rows, bh_qvalues([r["coin_flip_2x"]["p_value"] for r in rows])):
        r["coin_flip_2x"]["q_value"] = float(q)
        r["beats_noise_2x"] = bool(r["cost2x"]["sharpe"] > r["noise_live"]["cost2x"]["sharpe"])
        r["candidate"] = bool(q < 0.05 and r["cost2x"]["sharpe"] > 0 and r["beats_noise_2x"])
    return rows


def run_symbol(sym, hs, families=FAMILIES):
    E = ExtDays.load(sym)
    is_, xs = window_slices(E)
    bench = noise_benchmark(sym, E, xs)
    idx = I11.block_index(xs.stop - xs.start, np.random.default_rng(BOOT_SEED + zlib.crc32(sym.encode()) % 100000), N_BOOT, BLOCK)
    return E, [evaluate_family(f, sym, E, hs, bench, idx) for f in families]


# ---------------------------------------------------------------- descriptive readouts
def session_drift(E):
    """Gross mean return (bp) and t-stat of each leg of the close-to-open round, by era (no costs, no fills)."""
    d = np.arange(E.n)
    ok0 = ~np.isnan(E.O[:, :15])
    p0 = np.where(ok0.any(axis=1), E.O[d, np.argmax(ok0, axis=1)], np.nan)
    nxt = np.array([next_session(E, i) if i < E.n else None for i in d], dtype=object)
    has = np.array([x is not None for x in nxt])
    n1 = np.where(has, [x if x is not None else 0 for x in nxt], 0)
    legs = {
        "after_hours_16:00-19:55": np.where(E.full, E.F[:, 954] / E.rth_close - 1, np.nan),
        "dark_20:00-first_pre_print": np.where(has & E.full, p0[n1] / E.F[:, 959] - 1, np.nan),
        "pre_market_first_print-09:25": E.F[:, PRE_FLAT - 1] / p0 - 1,
        "open_auction_09:25-09:30": E.O[:, RTH0] / E.F[:, PRE_FLAT - 1] - 1,
        "regular_09:30-close": E.rth_close / E.O[:, RTH0] - 1,
        "overnight_close-next_open": np.where(has, E.O[n1, RTH0] / E.rth_close - 1, np.nan)}
    out = {}
    for name, v in legs.items():
        out[name] = {}
        for era, m in (("2016-2020", E.dates.year <= 2020), ("2021+", E.dates.year >= 2021)):
            x = v[m]
            x = x[np.isfinite(x)]
            out[name][era] = {"days": int(len(x)), "mean_bp": float(x.mean() * 1e4) if len(x) else None,
                              "t_stat": float(x.mean() / x.std(ddof=1) * math.sqrt(len(x))) if len(x) > 2 and x.std(ddof=1) > 0 else None}
    return out


def boats_summary(sym, E):
    b = SD.boats_overnight(sym, E.dates)
    if b.empty:
        return None
    r = b.last_close / b.first_open - 1
    return {"first_night": str(b.index.min().date()), "nights": int(len(b)), "median_bars_per_night": float(b.n_bars.median()),
            "share_nights_30plus_bars": float((b.n_bars >= 30).mean()), "mean_first_to_last_bp": float(r.mean() * 1e4),
            "t_stat": float(r.mean() / r.std(ddof=1) * math.sqrt(len(r))) if len(r) > 2 else None,
            "note": "BOATS 20:00-04:00 bars, first bar open to last bar close of the night; descriptive only (history too short, no fills modelled)"}


# ---------------------------------------------------------------- lockbox
def lockbox(fam_id, symbols=LOCKBOX):
    fam = next(f for f in FAMILIES if f["id"] == fam_id)
    out = []
    for sym in symbols:
        SD.download_bars(sym)
        if sym not in SD.cost_table():
            SD.sample_spreads([sym], {sym: SD.sample_dates(ExtDays.load(sym).dates)})
        _, rows = run_symbol(sym, SD.cost_table()[sym], [fam])
        r = rows[0]
        out.append({"asset": sym, "params": r["params"], "p_value": r["coin_flip_2x"]["p_value"], "sharpe_2x": r["cost2x"]["sharpe"]})
    fp = fisher_p([o["p_value"] for o in out])
    med = float(np.median([o["sharpe_2x"] for o in out]))
    return {"markets": out, "fisher_p": fp, "median_sharpe_2x": med, "confirmed": bool(fp < 0.05 and med > 0)}


# ---------------------------------------------------------------- main
def summary_text(rows, drift):
    cands = [r for r in rows if r["candidate"]]
    best = sorted(rows, key=lambda r: r["cost2x"]["sharpe"], reverse=True)[:3]
    noise = {r["asset"]: r["noise_live"]["cost2x"]["sharpe"] for r in rows}
    lines = [f"{len(rows)} tests (8 families x 2 markets), held-out {rows[0]['held_out']['window'][0]} to {rows[0]['held_out']['window'][1]}, "
             f"2x costs. Live regular-session Noise band 2x Sharpe: " + ", ".join(f"{k} {v:.2f}" for k, v in noise.items()) + "."]
    if cands:
        lines.append("CANDIDATES (BH q < 0.05 at 2x, Sharpe > 0, beats the live Noise band): "
                     + "; ".join(f"{r['family']} {r['asset']} Sharpe {r['cost2x']['sharpe']:.2f} q {r['coin_flip_2x']['q_value']:.3f}" for r in cands)
                     + ". Promising, not proven until the lockbox confirms.")
    else:
        lines.append("No candidate: nothing passed BH q < 0.05 at 2x costs while also beating the live Noise band. Verdict: not shown.")
    lines.append("Best held-out Sharpe at 2x (not a selection): " + "; ".join(
        f"{r['family']} {r['asset']} {r['cost2x']['sharpe']:.2f} (q {r['coin_flip_2x']['q_value']:.2f}, fill "
        f"{'n/a' if r['fills']['entry_fill_rate'] is None else format(r['fills']['entry_fill_rate'], '.0%')})" for r in best) + ".")
    return " ".join(lines)


def main(do_lockbox=False, symbols=("SPY", "QQQ")):
    table = SD.cost_table()
    rows, drift, boats, spreads = [], {}, {}, {}
    for sym in symbols:
        E, rs = run_symbol(sym, table.get(sym, {}))
        rows += rs
        drift[sym], boats[sym] = session_drift(E), boats_summary(sym, E)
        spreads[sym] = {"per_side_1x_bp": {k: round(v * 1e4, 2) for k, v in table.get(sym, {}).items()}}
        print(f"== {sym}: {E.n} sessions {E.dates[0].date()}..{E.dates[-1].date()}", flush=True)
    mark(rows)
    for r in rows:
        h, c = r["held_out"], r["cost2x"]
        print(f"  {r['family']:14s} {r['asset']:4s} {str(r['params']):42s} search Sh {r['search']['sharpe']:5.2f} | held 1x {r['cost1x']['sharpe']:5.2f} "
              f"2x {c['sharpe']:5.2f} (noise {r['noise_live']['cost2x']['sharpe']:5.2f}) n={h['trades']:5d} fill "
              f"{'-' if r['fills']['entry_fill_rate'] is None else format(r['fills']['entry_fill_rate'], '.2f')} "
              f"p={r['coin_flip_2x']['p_value']:.3f} q={r['coin_flip_2x']['q_value']:.3f} {'CANDIDATE' if r['candidate'] else ''}", flush=True)
    lb = {}
    if do_lockbox:
        for fid in sorted({r["family"] for r in rows if r["candidate"]}):
            lb[fid] = lockbox(fid)
            print("lockbox", fid, lb[fid], flush=True)
    try:
        raw_spreads = json.loads(SD.SPREAD_FILE.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        raw_spreads = None
    res = {"summary": summary_text(rows, drift), "study": 20, "plan": "STUDY20_PLAN.md",
           "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "data": {"feed": "Alpaca SIP minute bars 04:00-19:59 NY, adjusted; IEX has no extended-hours history; BOATS 20:00-04:00 from ~2024-09 (descriptive)",
                    "search": f"2016-2020", "held_out": f"{OOS_START} on", "collar_bp": COLLAR * 1e4, "window_bars": WINDOW},
           "candidates": [f"{r['family']} {r['asset']}" for r in rows if r["candidate"]],
           "cost_per_side_1x_bp": spreads, "spread_samples": raw_spreads, "results": rows,
           "session_drift_gross": drift, "boats_overnight": boats, "lockbox": lb}
    OUT.write_text(json.dumps(res, default=float))
    print(res["summary"])
    return res


if __name__ == "__main__":
    main(do_lockbox="--lockbox" in sys.argv)
