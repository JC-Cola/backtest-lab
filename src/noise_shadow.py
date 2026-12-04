"""Noise-band SHADOWS: simulated $25,000 books that trade the live Noise-Band Breakout rule with a different sigma.
NO ORDERS are ever placed and no trading endpoint is called (only read-only market data).

    cd src && python noise_shadow.py --once     # act on the latest check / flatten point if not done yet (safe to run twice or late)

Tracks (all on identical simulated fills: the check price, 1 bp per side, floor(equity x 50% / price) shares per symbol):
  live_sim  the live rule: sigma = plain mean of |close/open - 1| over the last 14 sessions (control, same fills as the shadows)
  ewm_h10   study 21's exponentially weighted sigma, half-life 10 sessions over the last 60 (study21_bands.sigma, imported)
  ewm_h3    the same with half-life 3
Everything else is live_noise's rule: checks 10:00..15:00 New York, bands max/min(open, prev close) x (1 +/- sigma[m]), long if
price > max(upper, VWAP), short if < min(lower, VWAP), else flat; flat at the 15:55 flatten point. The schedule and the
once-per-point logic come from live_noise (schedule, plan_once); today's price/VWAP use live_noise.today_bars (IEX).
Market closed (holiday, early close) is detected from stale data: no bar in the last STALE_MIN minutes = closed, so an open
simulated position is closed at the last bar. State: agent_memory/noise_shadow.json, log: agent_memory/noise_shadow.csv.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np

import live_noise as L
import study21_bands as S21

ROOT = L.ROOT
MEM = ROOT / "agent_memory"
STATE = MEM / "noise_shadow.json"
CSV = MEM / "noise_shadow.csv"
NY = L.NY
SYMBOLS = list(L.SYMBOLS)
TRACKS = ["live_sim", "ewm_h10", "ewm_h3"]       # control first, then the two shadows
SHADOWS = ["ewm_h10", "ewm_h3"]
START_EQ = 25_000.0
FRACTION = 0.5
COST = 0.0001                                    # 1 bp per side
HIST = S21.HIST                                  # 60 sessions for the EWMA
LIVE_DAYS = L.LOOKBACK                           # 14 sessions for live_sim
STALE_MIN = 15
TRADES_KEEP = 300
DAILY_KEEP = 800
FIELDS = ["time_ny", "track", "symbol", "price", "vwap", "upper", "lower", "decision", "qty_before", "qty_after", "sim_fill_price", "note"]
LABEL = "shadow · simulated $25k, no orders"
RULE = ("live Noise-band rule (hourly checks 10:00-15:00 NY, flat 15:55, 50% of equity per symbol) with a different sigma; "
        "fills at the check price, 1 bp per side")


# ------------------------------------------------------------------ data (read-only)
def history_moves(data_client, today, sym, sessions=HIST):
    """|close/open - 1| per minute (forward-filled) for the last `sessions` complete sessions before `today` (SIP minute bars):
    (matrix [n, 390] oldest first, previous close, last session date). Same parsing as live_noise.history_bands, longer window."""
    from alpaca.data.enums import Adjustment, DataFeed
    from alpaca.data.requests import StockBarsRequest
    from alpaca.data.timeframe import TimeFrame
    start = datetime.combine(today - timedelta(days=sessions * 2 + 10), datetime.min.time(), NY)
    end = datetime.combine(today, datetime.min.time(), NY)
    df = data_client.get_stock_bars(StockBarsRequest(symbol_or_symbols=sym, timeframe=TimeFrame.Minute, start=start, end=end,
                                                     feed=DataFeed.SIP, adjustment=Adjustment.ALL)).df.droplevel(0)
    df.index = df.index.tz_convert(NY)
    t = df.index.hour * 60 + df.index.minute
    df = df[(t >= 570) & (t < 960)]
    return moves_from_bars(df, sessions)


def moves_from_bars(df, sessions=HIST):
    """df: minute bars (NY index, open/close columns) -> (move matrix, prev close, last day). Pure; used by history_moves and the tests."""
    days = sorted(set(df.index.date))[-sessions:]
    rows, prev_close = [], None
    for d in days:
        x = df[df.index.date == d]
        o = x.open.iloc[0]
        m = ((x.index.hour * 60 + x.index.minute) - 570).values
        row = np.full(390, np.nan)
        row[m] = np.abs(x.close.values / o - 1)
        rows.append(L.pd_ffill(row))
        prev_close = float(x.close.iloc[-1])
    return np.array(rows), prev_close, days[-1]


def sigma_for(track, moves):
    """Per-minute sigma (390) for `track` from the sessions in `moves` (all strictly before today). None if too few sessions."""
    if track == "live_sim":
        return np.nanmean(moves[-LIVE_DAYS:], axis=0) if len(moves) >= LIVE_DAYS else None
    if len(moves) < HIST:
        return None
    col = np.nanmean(moves, axis=0)
    mv = np.where(np.isnan(moves), np.nan_to_num(col)[None, :], moves)   # leading gaps only; live_sim keeps nanmean
    return S21.sigma(mv, len(mv), track)


def market_view(bars, now):
    """From today's completed IEX bars: (open, price, vwap, minute index m), the same formulas as live_noise.act_check."""
    o = float(bars.open.iloc[0])
    m = (now.hour * 60 + now.minute) - 570 - 1
    p = float(bars.close.iloc[-1])
    tp = (bars.high + bars.low + bars.close) / 3
    vol = float(bars.volume.sum())
    vwap = float((tp * bars.volume).sum() / vol) if vol > 0 else p
    return o, p, vwap, m


def decide(o, prev_close, p, vwap, sig_m):
    """Live band rule: (upper, lower, side) with side +1 long / -1 short / 0 flat."""
    up = max(o, prev_close) * (1 + sig_m)
    dn = min(o, prev_close) * (1 - sig_m)
    return up, dn, 1 if p > max(up, vwap) else (-1 if p < min(dn, vwap) else 0)


# ------------------------------------------------------------------ state
def new_track(now):
    return {"started": f"{now:%Y-%m-%d}", "start_equity": START_EQ, "equity": START_EQ, "cash": START_EQ, "day": f"{now:%Y-%m-%d}",
            "syms": {s: {"qty": 0, "last_px": None, "done": [], "closed": False} for s in SYMBOLS},
            "last": {}, "daily": [], "trades": []}


def load_state(path=None):
    try:
        s = json.loads((path or STATE).read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        s = {}
    s.setdefault("tracks", {})
    return s


def save_state(s, path=None):
    (path or STATE).write_text(json.dumps(s, indent=1, sort_keys=True))


def ensure_tracks(state, now):
    for t in TRACKS:
        tr = state["tracks"].setdefault(t, new_track(now))
        for s in SYMBOLS:
            tr["syms"].setdefault(s, {"qty": 0, "last_px": None, "done": [], "closed": False})
    return state


def mark(tr):
    """Equity = cash + shares x last known price (marked at the latest price seen for each symbol)."""
    return tr["cash"] + sum(v["qty"] * (v["last_px"] or 0.0) for v in tr["syms"].values())


def sim_to(tr, sym, target, p, stamp, kind):
    """Move the simulated position to `target` shares at p with 1 bp per side. Returns (qty_before, fill price or None)."""
    v = tr["syms"][sym]
    before, delta = v["qty"], target - v["qty"]
    fill = None
    if delta:
        fill = p * (1 + COST * (1 if delta > 0 else -1))
        tr["cash"] -= delta * fill
        v["qty"] = target
        tr["trades"].append({"time": stamp, "symbol": sym, "kind": kind, "shares": delta, "price": round(p, 4), "fill": round(fill, 4),
                             "qty_after": target})
        del tr["trades"][:-TRADES_KEEP]
    v["last_px"] = p
    tr["equity"] = mark(tr)
    return before, fill


def roll_day(tr, today, stamp, rows, track):
    """A new session: a position left from an earlier day (missed flatten) is closed at its last known price; the day's flags reset."""
    if tr["day"] == str(today):
        return
    for sym, v in tr["syms"].items():
        if v["qty"] and v["last_px"]:
            before, fill = sim_to(tr, sym, 0, v["last_px"], stamp, "leftover")
            rows.append({"time_ny": stamp, "track": track, "symbol": sym, "price": round(v["last_px"], 2), "decision": "flatten",
                         "qty_before": before, "qty_after": 0, "sim_fill_price": round(fill, 4),
                         "note": f"left over from {tr['day']} (missed flatten): closed at the last known price"})
        v["done"], v["closed"] = [], False
    tr["day"] = str(today)


def upsert_daily(tr, day):
    d = tr["daily"]
    if d and d[-1][0] == str(day):
        d[-1][1] = round(tr["equity"], 2)
    else:
        d.append([str(day), round(tr["equity"], 2)])
    del d[:-DAILY_KEEP]


# ------------------------------------------------------------------ one run
def run_once(state, now, get_bars, get_moves, log=print):
    """One --once pass at `now`. get_bars(sym) -> today's completed IEX bars; get_moves(sym) -> (moves, prev_close, last_day).
    Both are called at most once per symbol. Mutates `state`, returns (csv rows, whether market data was seen). Does nothing (and fetches nothing) when
    no track has anything due."""
    today, stamp = now.date(), now.strftime("%Y-%m-%d %H:%M:%S")
    pts = L.schedule(now)
    rows, seen = [], False
    ensure_tracks(state, now)
    for t in TRACKS:
        roll_day(state["tracks"][t], today, stamp, rows, t)
    plans = {}
    for t in TRACKS:
        tr = state["tracks"][t]
        sts = {s: {"qty": v["qty"], "done": v["done"], "moc": v["closed"]} for s, v in tr["syms"].items()}
        plans[t] = {a["sym"]: a for a in L.plan_once(now, pts, sts, {s: v["qty"] for s, v in tr["syms"].items()})
                    if a["kind"] in ("check", "flatten_market")}
        # market closed early / for the day while a simulated position is open: handled below once the bars are known
    open_syms = {s for t in TRACKS for s, v in state["tracks"][t]["syms"].items() if v["qty"]}
    for sym in SYMBOLS:
        due = any(sym in plans[t] for t in TRACKS) or sym in open_syms or at_flatten(now)
        if not due or now < pts[0]:
            continue
        bars = get_bars(sym)
        if bars is None or bars.empty:
            log(f"{sym}: no bars yet / market closed; nothing to do")
            continue
        seen = True
        o, p, vwap, m = market_view(bars, now)
        last_bar = bars.index[-1].to_pydatetime()
        stale = now - last_bar > timedelta(minutes=STALE_MIN)
        moves = None
        for t in TRACKS:
            tr, v = state["tracks"][t], state["tracks"][t]["syms"][sym]
            act = plans[t].get(sym)
            if act and act["kind"] == "check" and not stale:
                if moves is None:                       # history ONCE per symbol per run, shared by the three tracks
                    moves = get_moves(sym)
                mv, prev_close, last_day = moves
                sg = sigma_for(t, mv)
                if sg is None:
                    log(f"{t} {sym}: only {len(mv)} sessions of history; skipped")
                    continue
                v["last_px"] = p
                tr["equity"] = mark(tr)
                up, dn, side = decide(o, prev_close, p, vwap, float(sg[min(max(m, 0), 389)]))
                target = side * max(0, math.floor(tr["equity"] * FRACTION / p))
                before, fill = sim_to(tr, sym, target, p, stamp, "check")
                name = {1: "long", -1: "short", 0: "flat"}[side]
                v["done"] = sorted(set(v["done"]) | {act["point"]})
                row = {"time_ny": stamp, "track": t, "symbol": sym, "price": round(p, 2), "vwap": round(vwap, 2), "upper": round(up, 2),
                       "lower": round(dn, 2), "decision": name, "qty_before": before, "qty_after": target,
                       "sim_fill_price": round(fill, 4) if fill else "",
                       "note": f"check {act['point']}; sigma {'14-day mean' if t == 'live_sim' else t} to {last_day}; prev close {prev_close:.2f}; open {o:.2f} (IEX)"}
                tr["last"][sym] = {k: row[k] for k in ("time_ny", "decision", "price", "vwap", "upper", "lower", "qty_after")}
                rows.append(row)
            elif v["qty"] and ((act and act["kind"] == "flatten_market") or stale):
                before, fill = sim_to(tr, sym, 0, p, stamp, "flatten")
                v["closed"] = True
                rows.append({"time_ny": stamp, "track": t, "symbol": sym, "price": round(p, 2), "vwap": round(vwap, 2),
                             "decision": "flatten", "qty_before": before, "qty_after": 0, "sim_fill_price": round(fill, 4),
                             "note": "market closed (stale data): closed at the last bar" if stale else "flatten point"})
    for t in TRACKS:                                    # daily equity: on runs that traded and at the flatten point
        tr = state["tracks"][t]
        tr["equity"] = mark(tr)
        if rows or (seen and at_flatten(now)):
            upsert_daily(tr, today)
    return rows, seen


def attach_account(state):
    """Real Intraday paper account equity (from the committed snapshot), for context only."""
    try:
        d = json.loads(L.SNAPSHOT.read_text())
        state["intraday_account"] = {"equity": d.get("equity"), "start_equity": d.get("start_equity"), "asof": d.get("generated")}
    except (OSError, ValueError):
        pass


def summarize(state, now):
    state.update(label=LABEL, rule=RULE, cost_per_side=COST, fraction=FRACTION, built=now.astimezone().isoformat(timespec="seconds"),
                 asof=f"{now:%Y-%m-%d %H:%M}", start_equity=START_EQ, tracks_order=TRACKS)
    for t, tr in state["tracks"].items():
        tr["return"] = tr["equity"] / tr["start_equity"] - 1
        tr["position"] = {s: v["qty"] for s, v in tr["syms"].items()}
    return state


def append_csv(rows, path=None):
    path = path or CSV
    new = not path.exists()
    with path.open("a", newline="") as f:
        w = csv.DictWriter(f, FIELDS)
        if new:
            w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in FIELDS})


def make_fetchers(now):
    """Read-only Alpaca data client (created on first use, so quiet runs need no keys)."""
    box = {}

    def client():
        if "c" not in box:
            from alpaca.data.historical import StockHistoricalDataClient
            k, s = os.environ.get("ALPACA_INTRADAY_API_KEY"), os.environ.get("ALPACA_INTRADAY_SECRET_KEY")
            if not (k and s):
                raise SystemExit("ALPACA_INTRADAY_API_KEY / ALPACA_INTRADAY_SECRET_KEY not set (read-only data use)")
            box["c"] = StockHistoricalDataClient(k, s)
        return box["c"]

    def bars(sym):
        df = L.today_bars(client(), now, sym)
        t = df.index.hour * 60 + df.index.minute
        return df[(t >= 570) & (t < 960)]

    return bars, lambda sym: history_moves(client(), now.date(), sym)


def at_flatten(now):
    pts = L.schedule(now)
    return pts[-1] <= now < now.replace(hour=16, minute=0, second=0, microsecond=0)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", required=True)
    ap.add_argument("--state", default=None, help="override the state path (tests)")
    a = ap.parse_args(argv)
    now = datetime.now(NY)
    if now.weekday() >= 5:
        return
    path = Path(a.state) if a.state else STATE
    state = load_state(path)
    bars, moves = make_fetchers(now)
    rows, seen = run_once(state, now, bars, moves)
    if not rows and not (seen and at_flatten(now)):
        return                                           # nothing was due (or the market is closed): exit quietly
    attach_account(state)
    save_state(summarize(state, now), path)              # state first: a crash must not make the next run act twice
    if rows:
        append_csv(rows, CSV if path == STATE else path.with_suffix(".csv"))
    for r in rows:
        print(" | ".join(f"{k}={r[k]}" for k in FIELDS if r.get(k) not in (None, "")), flush=True)


if __name__ == "__main__":
    main()
