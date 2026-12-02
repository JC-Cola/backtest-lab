"""Study 19 (STUDY19_PLAN.md): the Noise band and two classic session rules in the London, Frankfurt and Tokyo sessions
(FTSE / DAX / Nikkei CFDs, EURUSD and GBPUSD in London, USDJPY in Tokyo), Dukascopy minute bars (src/global_data.py).

    .venv/bin/python src/study19.py        # writes results/study19.json
"""
from __future__ import annotations

import json
import math
import os
import zlib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

import global_data
from stats import bh_qvalues

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "results" / "study19.json"
N_SIMS, SEED = 2000, 20261201
LOOKBACK, CHECK = 14, 60
SEARCH = ("2021-01-01", "2022-12-31")
HELD = ("2023-01-01", "2026-11-30")


def configure(held_start: str | None = None, held_end: str | None = None):
    """Set the windows (the plan's option-2 amendment moves the held-out start; the search window is everything before it)."""
    global SEARCH, HELD
    HELD = (held_start or HELD[0], held_end or HELD[1])
    SEARCH = ("2021-01-01", str((pd.Timestamp(HELD[0]) - pd.Timedelta(days=1)).date()))
    return SEARCH, HELD


configure(os.environ.get("STUDY19_HELD_START"), os.environ.get("STUDY19_HELD_END"))
# id -> instrument, tz, session open/close (local h, m), minutes of pre-window kept before the open, minimum traded-minute share, rules
MARKETS = {
    "FTSE": dict(inst="GBRIDXGBP", tz="Europe/London", start=(8, 0), end=(16, 30), pre=0, cover=0.60, rules=("noise", "orb")),
    "DAX": dict(inst="DEUIDXEUR", tz="Europe/Berlin", start=(9, 0), end=(17, 30), pre=0, cover=0.60, rules=("noise", "orb")),
    "N225": dict(inst="JPNIDXJPY", tz="Asia/Tokyo", start=(9, 0), end=(15, 30), pre=0, cover=0.60, rules=("noise", "orb")),
    "EURUSD-L": dict(inst="EURUSD", tz="Europe/London", start=(8, 0), end=(16, 30), pre=480, cover=0.90, rules=("noise", "orb", "asian")),
    "GBPUSD-L": dict(inst="GBPUSD", tz="Europe/London", start=(8, 0), end=(16, 30), pre=480, cover=0.90, rules=("noise", "orb", "asian")),
    "USDJPY-T": dict(inst="USDJPY", tz="Asia/Tokyo", start=(9, 0), end=(15, 30), pre=0, cover=0.90, rules=("noise", "orb")),
}
ASIAN_END_MIN = 420        # 00:00-06:59 London = the 420 minutes before 07:00; the pre-window is 00:00-08:00
ASIAN_EXIT_M = 480         # 16:00 London = session minute 480 (open 08:00)
ASIAN_ENTRY_LAST = 239     # decisions on bars 08:00-11:59


# ------------------------------------------------------------------ session windows (pure)
def session_bounds_utc(day: date, tz: str, start_hm, end_hm, pre_min: int = 0):
    """UTC start (pre_min minutes before the local open) and end of one trading date's window, DST-aware."""
    z = ZoneInfo(tz)
    s = datetime(day.year, day.month, day.day, start_hm[0], start_hm[1], tzinfo=z).astimezone(timezone.utc)
    e = datetime(day.year, day.month, day.day, end_hm[0], end_hm[1], tzinfo=z).astimezone(timezone.utc)
    return pd.Timestamp(s - timedelta(minutes=pre_min)), pd.Timestamp(e)


# ------------------------------------------------------------------ the session matrix
def _minutes(idx: pd.DatetimeIndex) -> np.ndarray:
    """UTC minutes since the epoch, whatever the index resolution (ns / us)."""
    return idx.tz_convert("UTC").tz_localize(None).values.astype("datetime64[m]").astype("int64")


class Sess:
    """Valid sessions x minutes. O/H/L/C/V are n x W (W = session minutes); P[d, m] = open of bar m, P[d, W] = session close.
    pre_hi/pre_lo = high/low of the first `ASIAN_END_MIN` minutes of the pre-window (Asian range), if a pre-window exists."""

    @classmethod
    def from_arrays(cls, dates, O, H, L, C, V, pre_hi=None, pre_lo=None):
        self = cls.__new__(cls)
        self.dates = pd.DatetimeIndex(dates)
        self.O, self.H, self.L, self.C, self.V = O, H, L, C, V
        self.n, self.W = O.shape
        self.pre_hi = np.full(self.n, np.nan) if pre_hi is None else pre_hi
        self.pre_lo = np.full(self.n, np.nan) if pre_lo is None else pre_lo
        P = np.empty((self.n, self.W + 1))
        P[:, :self.W] = O
        P[:, self.W] = C[:, -1]
        self.P = P
        self.close = C[:, -1]
        self.prev_close = np.r_[np.nan, self.close[:-1]]
        tp = (H + L + C) / 3
        cv = np.cumsum(V, axis=1)
        self.vwap = np.where(cv > 0, np.cumsum(tp * V, axis=1) / np.where(cv > 0, cv, 1), C)
        self.move = np.abs(C / O[:, :1] - 1)
        return self

    @classmethod
    def build(cls, df: pd.DataFrame, tz, start_hm, end_hm, pre=0, cover=0.6, first=None, last=None):
        """Matrix of every Monday-Friday local date in [first, last] that has data and passes the validity rule
        (PLAN: first 5 minutes traded, last 5 minutes traded, >= cover traded minutes; Asian pre-window >= 0.90 traded)."""
        ts = _minutes(df.index)                                   # UTC minutes since the epoch
        first = first or df.index[0].date()
        last = last or df.index[-1].date()
        days = [d.date() for d in pd.date_range(first, last, freq="B")]
        W = int((datetime(2000, 1, 1, *end_hm) - datetime(2000, 1, 1, *start_hm)).total_seconds() // 60)
        s0 = _minutes(pd.DatetimeIndex([session_bounds_utc(d, tz, start_hm, end_hm)[0] for d in days]))

        def gather(starts, length):
            """Row positions of `length` consecutive minutes from `starts`; ok = the whole run exists contiguously."""
            pos = np.minimum(np.searchsorted(ts, starts), len(ts) - length)
            ok = (ts[pos] == starts) & (ts[pos + length - 1] - ts[pos] == length - 1)
            return pos[:, None] + np.arange(length)[None, :], ok

        idx, ok = gather(s0, W)
        A = {k: df[k].values[idx] for k in ("open", "high", "low", "close", "volume")}
        traded = A["volume"] > 0
        ok &= traded[:, :5].any(1) & traded[:, -5:].any(1) & (traded.mean(1) >= cover)
        keep = np.flatnonzero(ok)
        pre_hi = pre_lo = None
        if pre:                      # Asian range: needs the pre-window (kept NaN where incomplete, so that rule skips those days)
            pidx, pok = gather(s0 - pre, pre)
            pok &= (df["volume"].values[pidx] > 0).mean(1) >= 0.90
            pre_hi = np.where(pok, df["high"].values[pidx][:, :ASIAN_END_MIN].max(1), np.nan)[keep]
            pre_lo = np.where(pok, df["low"].values[pidx][:, :ASIAN_END_MIN].min(1), np.nan)[keep]
        return cls.from_arrays(pd.DatetimeIndex([pd.Timestamp(days[i]) for i in keep]), A["open"][keep], A["high"][keep],
                               A["low"][keep], A["close"][keep], A["volume"][keep], pre_hi, pre_lo), len(days), int(len(keep))


# ------------------------------------------------------------------ rules: gross trades (day, entry_m, exit_m, dir)
def _trades(rows):
    if not rows:
        return {k: np.array([]) for k in ("day", "entry_m", "exit_m", "dir")}
    a = np.array(rows, dtype=float)
    return {"day": a[:, 0].astype(int), "entry_m": a[:, 1].astype(int), "exit_m": a[:, 2].astype(int), "dir": a[:, 3]}


def noise_checks(W, check=CHECK):
    """Decision bars: 30 minutes after the open, then every `check` minutes, while m < W - 1 (the live rule's 10:00, 11:00, ... on the session clock)."""
    return [m for m in range(29, W - 1) if (m + 1 - 30) % check == 0]


def noise_decisions(S, d, lookback=LOOKBACK, check=CHECK):
    """[(m, side, price, vwap, upper, lower)] for session d: the logic of intraday.noise_decisions, any session length."""
    sig = S.move[d - lookback:d].mean(axis=0)
    up = max(S.O[d, 0], S.prev_close[d]) * (1 + sig)
    dn = min(S.O[d, 0], S.prev_close[d]) * (1 - sig)
    out = []
    for m in noise_checks(S.W, check):
        p, vw = S.C[d, m], S.vwap[d, m]
        out.append((m, 1.0 if p > max(up[m], vw) else (-1.0 if p < min(dn[m], vw) else 0.0), p, vw, up[m], dn[m]))
    return out


def noise_trades(S, lookback=LOOKBACK, check=CHECK):
    rows = []
    for d in range(lookback, S.n):
        decs = noise_decisions(S, d, lookback, check)
        side = np.zeros(S.W)
        for i, (m, cur, *_) in enumerate(decs):
            nxt = decs[i + 1][0] if i + 1 < len(decs) else S.W - 1
            side[m + 1: nxt + 1] = cur
        m = 0
        while m < S.W:
            if side[m] == 0:
                m += 1
                continue
            j = m
            while j < S.W and side[j] == side[m]:
                j += 1
            rows.append((d, m, j, side[m]))
            m = j
    return _trades(rows)


def opening_range(S, d, or_min=30):
    return S.H[d, :or_min].max(), S.L[d, :or_min].min()


def orb_trades(S, or_min=30, tail=30):
    """First bar (m = or_min .. W - 1 - tail) whose close is beyond the opening range triggers a trade at the next open; held to the close."""
    rows = []
    for d in range(S.n):
        hi, lo = opening_range(S, d, or_min)
        c = S.C[d, or_min:S.W - tail]
        brk = np.flatnonzero((c > hi) | (c < lo))
        if len(brk):
            m = or_min + int(brk[0])
            rows.append((d, m + 1, S.W, 1.0 if S.C[d, m] > hi else -1.0))
    return _trades(rows)


def asian_trades(S):
    """FX London: first bar close beyond the 00:00-06:59 range during 08:00-11:59 -> trade at next open, exit at the 16:00 open."""
    rows = []
    for d in range(S.n):
        c = S.C[d, :ASIAN_ENTRY_LAST + 1]
        brk = np.flatnonzero((c > S.pre_hi[d]) | (c < S.pre_lo[d]))
        if len(brk):
            m = int(brk[0])
            rows.append((d, m + 1, ASIAN_EXIT_M, 1.0 if S.C[d, m] > S.pre_hi[d] else -1.0))
    return _trades(rows)


RULES = {"noise": noise_trades, "orb": orb_trades, "asian": asian_trades}


# ------------------------------------------------------------------ costs and returns
def trade_returns(S, t, cost_side_by_day, k=1.0):
    """Net return of each trade: dir * (exit / entry - 1) - 2 * k * cost_per_side (one full spread per round trip at k = 1)."""
    if not len(t["day"]):
        return np.array([])
    d = t["day"]
    gross = t["dir"] * (S.P[d, t["exit_m"]] / S.P[d, t["entry_m"]] - 1)
    return gross - 2 * k * np.asarray(cost_side_by_day)[d]


def spread_minutes(W, asian=False):
    """Fill minutes where the spread is read: the session open, every check + 1, the last minute, and 16:00 for the Asian rule."""
    ms = {0, W - 1} | {m + 1 for m in noise_checks(W)}
    return sorted(ms | ({ASIAN_EXIT_M} if asian else set()))


def median_spread_rel(bid: pd.DataFrame, ask: pd.DataFrame, dates, cfg, period):
    """Median (ask open - bid open) / bid open at the decision minutes on the ASK-sample days of `period` (bp, or None if no sample)."""
    ms = spread_minutes(int((datetime(2000, 1, 1, *cfg["end"]) - datetime(2000, 1, 1, *cfg["start"])).total_seconds() // 60), "asian" in cfg["rules"])
    lo, hi = pd.Timestamp(period[0]), pd.Timestamp(period[1])
    vals = []
    for d in dates[(dates >= lo) & (dates <= hi)]:
        s, _ = session_bounds_utc(d.date(), cfg["tz"], cfg["start"], cfg["end"])
        if s.normalize() not in ask_days(ask):
            continue
        tt = [s + pd.Timedelta(minutes=m) for m in ms]
        b, a = bid["open"].reindex(tt).values, ask["open"].reindex(tt).values
        v = (a - b) / b
        vals += list(v[np.isfinite(v)])
    return float(np.median(vals)) if vals else None, len(vals)


_ASK_DAYS: dict[int, set] = {}


def ask_days(ask):
    k = id(ask)
    if k not in _ASK_DAYS:
        _ASK_DAYS[k] = set(ask.index.normalize().unique())
    return _ASK_DAYS[k]


# ------------------------------------------------------------------ statistics
def sharpe(r) -> float:
    r = np.asarray(r, float)
    sd = r.std(ddof=1) if len(r) > 1 else 0.0
    return float(r.mean() / sd * math.sqrt(252)) if sd > 1e-12 else 0.0


def max_dd(r) -> float:
    eq = np.cumprod(1 + np.asarray(r, float))
    return float((eq / np.maximum.accumulate(np.r_[1.0, eq])[1:] - 1).min()) if len(eq) else 0.0


def daily_returns(n, t, rets, sl: slice):
    r = np.zeros(n)
    if len(rets):
        np.add.at(r, t["day"], rets)
    return r[sl]


def coin_p(S, t, c_side_day, k=2.0, seed=SEED, n_sims=N_SIMS):
    """Repo coin-flip: same days, same trade count, same holding times, shuffled long/short mix, entry minute uniform in the
    session; value = sum of trade returns net of costs at k x. p = (1 + #sims >= strategy) / (1 + n_sims)."""
    kk = len(t["day"])
    if kk == 0:
        return None, 0.0, 0.0
    rng = np.random.default_rng(seed)
    day, h = t["day"], np.maximum(1, t["exit_m"] - t["entry_m"])
    span = np.maximum(S.W + 1 - h, 1)
    cost = 2 * k * np.asarray(c_side_day)[day]
    strat = float(trade_returns(S, t, c_side_day, k).sum())
    vals = np.empty(n_sims)
    for a in range(0, n_sims, 200):
        b = min(n_sims, a + 200)
        e = (rng.random((b - a, kk)) * span).astype(int)
        dirs = np.take_along_axis(np.tile(t["dir"], (b - a, 1)), np.argsort(rng.random((b - a, kk)), axis=1), axis=1)
        vals[a:b] = (dirs * (S.P[day, e + h] / S.P[day, e] - 1) - cost).sum(1)
    return (1 + int((vals >= strat).sum())) / (1 + n_sims), strat, float(np.median(vals))


def window_slice(S, period, min_idx=0):
    lo, hi = pd.Timestamp(period[0]), pd.Timestamp(period[1])
    a = max(int(S.dates.searchsorted(lo)), min_idx)
    return slice(a, int(S.dates.searchsorted(hi, "right")))


# ------------------------------------------------------------------ evaluation of one candidate
def evaluate(mid, rule, S, c_day, cost_bp):
    t = RULES[rule](S)
    sS, sH = window_slice(S, SEARCH, LOOKBACK), window_slice(S, HELD, LOOKBACK)
    r1, r2 = trade_returns(S, t, c_day, 1), trade_returns(S, t, c_day, 2)
    in_h = (t["day"] >= sH.start) & (t["day"] < sH.stop) if len(t["day"]) else np.array([], bool)
    th = {k: v[in_h] for k, v in t.items()}
    p, strat, med = coin_p(S, th, c_day, 2, SEED + zlib.crc32(f"{mid}{rule}".encode()) % 100000)
    d1h, d2h = daily_returns(S.n, t, r1, sH), daily_returns(S.n, t, r2, sH)
    d1s, d2s = daily_returns(S.n, t, r1, sS), daily_returns(S.n, t, r2, sS)
    bh_gross = (S.P[:, S.W] / S.P[:, 0] - 1)
    bh_net = bh_gross - 2 * c_day
    yrs = S.dates[sH].year
    yearly = {int(y): sharpe(d2h[yrs == y]) for y in sorted(set(yrs))}
    return {"market": mid, "rule": rule,
            "search": {"sessions": int(sS.stop - sS.start), "sharpe_1x": sharpe(d1s), "sharpe_2x": sharpe(d2s),
                       "bh_gross_sharpe": sharpe(bh_gross[sS]), "trades": int(((t["day"] >= sS.start) & (t["day"] < sS.stop)).sum())},
            "held": {"sessions": int(sH.stop - sH.start), "sharpe_1x": sharpe(d1h), "sharpe_2x": sharpe(d2h),
                     "total_2x": float(np.prod(1 + d2h) - 1), "max_dd_2x": max_dd(d2h), "trades": int(in_h.sum()),
                     "avg_trade_bp_1x": float(r1[in_h].mean() * 1e4) if in_h.any() else None,
                     "avg_trade_bp_2x": float(r2[in_h].mean() * 1e4) if in_h.any() else None,
                     "days_traded": float(len(set(th["day"].tolist())) / max(1, sH.stop - sH.start)),
                     "bh_gross_sharpe": sharpe(bh_gross[sH]), "bh_net_sharpe_1x": sharpe(bh_net[sH]),
                     "coin_flip_p_2x": p, "strategy_value_2x": strat, "median_random_value_2x": med, "yearly_sharpe_2x": yearly},
            "spread_bp": cost_bp, "_d2h": d2h}


def finish(rows):
    ps = [r["held"]["coin_flip_p_2x"] for r in rows]
    for r, q in zip(rows, bh_qvalues([1.0 if p is None else p for p in ps])):
        h = r["held"]
        h["coin_flip_q"] = float(q)
        r["pass"] = bool(q < 0.05 and h["sharpe_2x"] > h["bh_gross_sharpe"] and h["sharpe_2x"] > 0)
        r["inconsistent"] = bool(r["pass"] and r["search"]["sharpe_2x"] <= 0)
        r["verdict"] = ("PASS (inconsistent across windows)" if r["inconsistent"] else "PASS") if r["pass"] else "not shown"
    return rows


# ------------------------------------------------------------------ US comparison (context)
def us_comparison():
    """The live Noise rule on SPY/QQQ with this study's windows; if the minute cache is absent (the cloud runner), quote the repo's
    committed plain-rule numbers (results/intraday11.json, 2021 to its run date, 1 bp / 2 bp per side) instead."""
    try:
        return _us_live()
    except Exception as e:   # no data/intraday cache, no Alpaca keys
        f = ROOT / "results" / "intraday11.json"
        ref = json.loads(f.read_text())["plain_rule"] if f.exists() else []
        return {"source": f"results/intraday11.json plain rule (2021-01-01..its run; windows differ from this study's): {type(e).__name__}",
                "rows": [{"asset": r["asset"], "trades": r["trades"], "sharpe_1x": r["cost1x"]["sharpe"], "sharpe_2x": r["cost2x"]["sharpe"],
                          "buy_hold_sharpe": r["buy_hold"]["sharpe"]} for r in ref]}


def _us_live():
    import intraday
    out = {}
    for sym in ("SPY", "QQQ"):
        D = intraday.Days(sym)
        t = intraday.noise_breakout(D, LOOKBACK, CHECK)
        res = {}
        for name, per in (("search", SEARCH), ("held", HELD)):
            sl = slice(int(D.dates.searchsorted(pd.Timestamp(per[0]))), int(D.dates.searchsorted(pd.Timestamp(per[1]), "right")))
            r = intraday.daily_returns(D, t, sl)
            r2 = r.copy()
            m = (t["day"] >= sl.start) & (t["day"] < sl.stop)
            np.subtract.at(r2, t["day"][m] - sl.start, 2 * intraday.COST)
            bh = (D.close / D.O[:, 0] - 1)[sl]
            res[name] = {"sharpe_1x": sharpe(r), "sharpe_2x": sharpe(r2), "trades": int(m.sum()), "intraday_bh_gross_sharpe": sharpe(bh)}
        out[sym] = res
    return out


def search_complete() -> bool:
    """True when every wanted file of the search window is cached (the cloud job then writes its last, `final` results)."""
    return not global_data.missing(date.fromisoformat(SEARCH[0]), date.fromisoformat(SEARCH[1]))


# ------------------------------------------------------------------ main
def prepare(mid, cfg):
    """Session matrix, per-day cost per side, spread report and coverage of one market (data checks only, no rule is run)."""
    bid = global_data.load(cfg["inst"], "bid")
    ask = global_data.load(cfg["inst"], "ask")
    S, n_days, n_valid = Sess.build(bid, cfg["tz"], cfg["start"], cfg["end"], cfg["pre"], cfg["cover"])
    spreads, nobs = {}, {}
    for name, per in (("search", SEARCH), ("held", HELD)):
        spreads[name], nobs[name] = median_spread_rel(bid, ask, S.dates, cfg, per)
    if all(v is None for v in spreads.values()):
        raise RuntimeError(f"{mid}: no ASK-sample minutes, cannot estimate the spread")
    fallback = {k: (v if v is not None else next(x for x in spreads.values() if x is not None)) for k, v in spreads.items()}
    c_day = np.where(S.dates < pd.Timestamp(HELD[0]), fallback["search"], fallback["held"]) / 2
    cost_bp = {k: fallback[k] * 1e4 for k in fallback} | {"observations": nobs, "fallback_used": [k for k, v in spreads.items() if v is None]}
    held_sess = int(window_slice(S, HELD).stop - window_slice(S, HELD).start)
    search_sess = int(window_slice(S, SEARCH, LOOKBACK).stop - window_slice(S, SEARCH, LOOKBACK).start)
    cov = {"first": str(S.dates[0].date()), "last": str(S.dates[-1].date()), "weekdays_in_range": n_days, "valid_sessions": n_valid,
           "dropped": n_days - n_valid, "held_sessions": held_sess, "search_sessions": search_sess}
    return S, c_day, cost_bp, cov


def data_freeze():
    """Per-market coverage and spread report for the plan's freeze section; looks at data only, never at a rule's result."""
    out = {}
    for mid, cfg in MARKETS.items():
        _, _, cost, cov = prepare(mid, cfg)
        out[mid] = {"coverage": cov, "spread_bp": cost}
    return out


def run_market(mid, cfg):
    S, c_day, cost_bp, cov = prepare(mid, cfg)
    return [evaluate(mid, r, S, c_day, cost_bp) for r in cfg["rules"]], cov


def main():
    rows, cov = [], {}
    for mid, cfg in MARKETS.items():
        r, cov[mid] = run_market(mid, cfg)
        rows += r
        print(mid, cov[mid], flush=True)
    finish(rows)
    for r in rows:
        h, s = r["held"], r["search"]
        print(f"{r['market']:9s} {r['rule']:6s} search {s['sharpe_1x']:5.2f}/{s['sharpe_2x']:5.2f} | held {h['sharpe_1x']:5.2f}/{h['sharpe_2x']:5.2f} "
              f"bh {h['bh_gross_sharpe']:5.2f} trades {h['trades']:5d} p={h['coin_flip_p_2x']:.3f} q={h['coin_flip_q']:.3f} {r['verdict']}", flush=True)
    us = us_comparison()
    passing = [f"{r['market']} {r['rule']}" for r in rows if r["pass"]]
    summary = [
        "Study 19: does trading the London, Frankfurt or Tokyo session earn money? (CFD/FX minute data from Dukascopy; costs = the real quoted spread, 1x and 2x.)",
        ("Candidates passing the pre-registered gate (held-out BH q < 0.05 at 2x costs AND 2x Sharpe above buy-and-hold AND above 0): "
         + (", ".join(passing) if passing else "none") + "."),
        f"{len(rows)} candidates tested on {HELD[0]} .. {HELD[1]}; search window {SEARCH[0]} .. {SEARCH[1]} is descriptive (no parameters were tuned).",
        "Alpaca cannot trade these instruments; anything that passed would need another paper broker (e.g. Interactive Brokers paper).",
    ]
    for r in rows:
        r.pop("_d2h", None)
    res = {"summary": summary, "study": 19, "plan": "STUDY19_PLAN.md", "generated": datetime.now(timezone.utc).isoformat(),
           "windows": {"search": SEARCH, "held_out": HELD}, "n_sims": N_SIMS, "final": search_complete(), "search_complete": search_complete(), "coverage": cov, "verdict_table": rows, "us_noise_reference": us}
    OUT.write_text(json.dumps(res, default=float, indent=1))
    return res


if __name__ == "__main__":
    main()
