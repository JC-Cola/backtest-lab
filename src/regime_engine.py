"""Simulation engine for the regime SHADOW accounts (regime_shadow.py). Pure functions on plain dicts; NO ORDERS, no broker, no network.

One call to step_date() processes ONE daily bar date for every symbol of an account, in this order:
  1. a decision made at the previous close is filled at THIS bar's OPEN (never at the bar it was decided on);
  2. stops are checked against this bar's low/high (a stop fills at the stop price, or at the open when the bar gaps through it);
  3. equity is marked at the close, the drawdown brake (>= 15% from peak: close everything at the next open, halt) and the day-loss
     rule (>= 3% down on the day: no new entries decided at this close) are evaluated;
  4. exits and entries are decided from THIS close and queued for the next open.
Costs: `cost` per side on every fill (1 bp ETFs, 10 bp crypto). Shorts are simulated with no borrow cost and no dividends.
"""
from __future__ import annotations

import math

START_EQ = 25_000.0
SLEEVE = 0.5
BRAKE_DD = 0.15
DAY_LOSS = 0.03
MAX_HOLD = 20
KELLY_MIN_TRADES = 20
CRYPTO_MAP = {"calm": "trending", "ranging": "mean_reverting", "nervous": "high_vol", "free_fall": "crisis"}

CFG = {"etf": {"symbols": ["SPY", "QQQ"], "cost": 0.0001, "crypto": False},
       "crypto": {"symbols": ["BTC/USD", "ETH/USD"], "cost": 0.0010, "crypto": True}}


def new_engine():
    return {"cash": START_EQ, "peak": START_EQ, "prev_equity": START_EQ, "halted": False, "halt_reason": None, "last_date": None, "pos": {}, "pending": {},
            "last_px": {}, "closed": [], "equity_hist": [], "regime_days": {}, "fees": 0.0, "cost_mult": 1.0, "halted_days": 0, "days": 0}


def equity_of(eng):
    return eng["cash"] + sum(p["qty"] * eng["last_px"].get(s, p["entry_px"]) for s, p in eng["pos"].items())


# ------------------------------------------------------------------ fills
def fill(eng, sym, delta, px, cost):
    """Buy (+) / sell (-) `delta` units at price px with `cost` per side. Returns the fill price (cost already in it)."""
    f = px * (1 + cost * (1 if delta > 0 else -1))
    eng["cash"] -= delta * f
    eng["fees"] += abs(delta) * px * cost
    return f


def close_pos(eng, sym, px, cost, date, reason):
    p = eng["pos"].pop(sym)
    f = fill(eng, sym, -p["qty"], px, cost)
    pl = p["qty"] * (f - p["entry_px"])
    notional = abs(p["qty"]) * p["entry_px"]
    eng["closed"].append({"symbol": sym, "side": "long" if p["qty"] > 0 else "short", "qty": p["qty"], "entry_date": p["entry_date"],
                          "entry_px": round(p["entry_px"], 4), "exit_date": date, "exit_px": round(f, 4), "pl": round(pl, 2),
                          "pct": round(pl / notional * 100, 3) if notional else 0.0, "reason": reason, "regime": p["regime"], "mode": p["mode"],
                          "bars": p["bars"], "notional": round(notional, 2)})


def kelly_fraction(closed, regime, min_trades=KELLY_MIN_TRADES):
    """Quarter Kelly from the account's own closed trades entered in `regime`: f = 0.25 (p - (1-p)/b), b = avg win / avg loss, floored at 0,
    capped at 1. None while there are fewer than `min_trades` of them (the caller then uses the fixed 10%)."""
    r = [t["pct"] for t in closed if t.get("regime") == regime]
    if len(r) < min_trades:
        return None
    w, l = [x for x in r if x > 0], [-x for x in r if x <= 0]
    p = len(w) / len(r)
    if not w:
        return 0.0
    f = 0.25 * p if not l or sum(l) == 0 else 0.25 * (p - (1 - p) / ((sum(w) / len(w)) / (sum(l) / len(l))))
    return min(1.0, max(0.0, f))


# ------------------------------------------------------------------ decisions (from the close of the bar, queued for the next open)
def decide_etf(f, pos):
    """ETF rules. Returns ('entry', plan) / ('exit', reason) / None. `f` = feature row (dict-like), `pos` = open position or None."""
    reg = f["regime"]
    if pos:
        if pos["mode"] == "range":                       # the strategy's own exit: close crosses the middle band (SMA20)
            if (pos["qty"] > 0 and f["close"] >= f["sma20"]) or (pos["qty"] < 0 and f["close"] <= f["sma20"]):
                return "exit", "middle band"
        return None                                      # trend positions: only their trailing stop (a regime switch never force-closes)
    if reg in (None, "free_fall"):
        return None
    nerv = reg == "nervous"
    mode = "trend" if reg == "calm" or (nerv and f["adx"] >= 25) else "range"
    if mode == "trend":
        side = 1 if f["close"] > f["sma50"] else -1 if f["close"] < f["sma50"] else 0
        mult = 3.0
    else:
        side = 1 if f["close"] < f["bb_lo"] else -1 if f["close"] > f["bb_up"] else 0
        mult = 2.0
    if not side:
        return None
    if nerv:
        mult *= 1.5
    return "entry", {"side": side, "mode": mode, "dist": mult * f["atr"], "risk": 0.005 if nerv else 0.01, "regime": reg}


def decide_crypto(f, pos, closed):
    """Crypto stand-in rules (no LLM judge). Same return shape as decide_etf; the plan carries the quarter-Kelly / fixed fraction of the sleeve."""
    reg = f["regime"]
    cr = CRYPTO_MAP.get(reg)
    if pos:
        if cr == "crisis":
            return "exit", "crisis"
        if pos["bars"] >= MAX_HOLD:
            return "exit", f"{MAX_HOLD} bars"
        if pos["mode"] == "mean_reverting" and ((pos["qty"] > 0 and f["close"] >= f["sma20"]) or (pos["qty"] < 0 and f["close"] <= f["sma20"])):
            return "exit", "middle band"
        return None
    if cr in (None, "high_vol", "crisis"):
        return None
    if cr == "trending":
        side = 1 if f["close"] > f["sma50"] else -1
    else:
        side = 1 if f["close"] < f["bb_lo"] else -1 if f["close"] > f["bb_up"] else 0
    if not side:
        return None
    q = int(side * (f["close"] - f["sma200"]) > 0) + int(side * f["ret20"] > 0) + int(f["volume"] > f["vavg20"])
    if q < 2:
        return None
    kf = kelly_fraction(closed, cr)
    return "entry", {"side": side, "mode": cr, "dist": 2.5 * f["atr"], "frac": 0.10 if kf is None else kf, "kelly": kf is not None,
                     "quality": q, "regime": cr}


# ------------------------------------------------------------------ one bar date
def _entry(eng, kind, sym, plan, o, cost, date):
    eq = eng["prev_equity"]
    if kind == "etf":
        qty = plan["risk"] * eq / plan["dist"]
        qty = min(qty, SLEEVE * eq / o)
    else:
        qty = min(plan["frac"], 1.0) * SLEEVE * eq / o
    if qty * o < 1e-9:
        return
    qty *= plan["side"]
    f = fill(eng, sym, qty, o, cost)
    stop = f - plan["side"] * plan["dist"]
    eng["pos"][sym] = {"qty": qty, "entry_px": f, "entry_date": date, "stop": stop, "dist": plan["dist"], "best": f, "mode": plan["mode"],
                       "regime": plan["regime"], "bars": 0, "trail": plan["mode"] in ("trend", "trending")}


def step_date(eng, kind, date, bars, feats):
    """Process one bar date. bars/feats: {symbol: row dict} (a symbol without a bar that date is skipped). Mutates eng; returns it."""
    cfg = CFG[kind]
    cost = cfg["cost"] * eng.get("cost_mult", 1.0)
    for sym, b in bars.items():
        pend = eng["pending"].pop(sym, None)
        if pend:
            if pend["kind"] == "exit" and sym in eng["pos"]:
                close_pos(eng, sym, b["open"], cost, date, pend["reason"])
            elif pend["kind"] == "entry" and sym not in eng["pos"] and not eng["halted"]:
                _entry(eng, kind, sym, pend["plan"], b["open"], cost, date)
        p = eng["pos"].get(sym)
        if p:                                            # stop, checked on every bar after the fill (the entry bar included)
            long_ = p["qty"] > 0
            if (long_ and b["open"] <= p["stop"]) or (not long_ and b["open"] >= p["stop"]):
                close_pos(eng, sym, b["open"], cost, date, "stop (gap)")
            elif (long_ and b["low"] <= p["stop"]) or (not long_ and b["high"] >= p["stop"]):
                close_pos(eng, sym, p["stop"], cost, date, "stop")
        eng["last_px"][sym] = b["close"]
    eq = equity_of(eng)
    day_loss = eq / eng["prev_equity"] - 1 <= -DAY_LOSS
    eng["peak"] = max(eng["peak"], eq)
    if not eng["halted"] and eq / eng["peak"] - 1 <= -BRAKE_DD:
        eng["halted"], eng["halt_reason"] = True, f"drawdown {eq / eng['peak'] - 1:.1%} from peak on {date}"
        eng["pending"] = {}
    for sym, b in bars.items():
        f, p = feats.get(sym), eng["pos"].get(sym)
        if p:
            p["bars"] += 1
            p["best"] = max(p["best"], b["close"]) if p["qty"] > 0 else min(p["best"], b["close"])
            if p["trail"]:                                # trailing stop only ever tightens; active from the next bar
                p["stop"] = max(p["stop"], p["best"] - p["dist"]) if p["qty"] > 0 else min(p["stop"], p["best"] + p["dist"])
        if f is not None:
            eng["regime_days"].setdefault(sym, {})
            k = f["regime"] or "none"
            eng["regime_days"][sym][k] = eng["regime_days"][sym].get(k, 0) + 1
        if eng["halted"]:
            if p:
                eng["pending"][sym] = {"kind": "exit", "reason": "drawdown brake"}
            continue
        if f is None or f["regime"] is None and not p:
            continue
        dec = decide_etf(f, p) if kind == "etf" else decide_crypto(f, p, eng["closed"])
        if dec is None:
            continue
        if dec[0] == "exit":
            eng["pending"][sym] = {"kind": "exit", "reason": dec[1]}
        elif not day_loss:
            eng["pending"][sym] = {"kind": "entry", "plan": dec[1]}
    eng["prev_equity"], eng["last_date"] = eq, date
    eng["days"] = eng.get("days", 0) + 1
    eng["halted_days"] = eng.get("halted_days", 0) + int(eng["halted"])
    eng["equity_hist"].append([date, round(eq, 2)])
    return eng


def reset_halt(eng):
    """Manual re-arm (the JSON flag): clears the halt and restarts the peak at the current equity."""
    eng["halted"], eng["halt_reason"] = False, None
    eng["peak"] = eng["prev_equity"] = equity_of(eng)


# ------------------------------------------------------------------ metrics
def perf(hist, ppy):
    """hist: [[date, equity], ...] -> total return, CAGR, Sharpe (daily, rf 0, x sqrt(ppy)), max drawdown."""
    from datetime import date
    eq = [e for _, e in hist]
    if len(eq) < 2:
        return {"total_return": None, "cagr": None, "sharpe": None, "max_drawdown": None, "days": len(eq)}
    r = [b / a - 1 for a, b in zip(eq, eq[1:])]
    m = sum(r) / len(r)
    sd = math.sqrt(sum((x - m) ** 2 for x in r) / (len(r) - 1)) if len(r) > 1 else 0.0
    peak, mdd = eq[0], 0.0
    for e in eq:
        peak = max(peak, e)
        mdd = min(mdd, e / peak - 1)
    yrs = (date.fromisoformat(hist[-1][0]) - date.fromisoformat(hist[0][0])).days / 365.25
    return {"total_return": eq[-1] / eq[0] - 1, "cagr": (eq[-1] / eq[0]) ** (1 / yrs) - 1 if yrs > 0 and eq[-1] > 0 else None,
            "sharpe": m / sd * math.sqrt(ppy) if sd > 0 else None, "max_drawdown": mdd, "days": len(eq)}
