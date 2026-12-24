"""Crypto momentum with real PAPER orders on the INTRADAY Alpaca paper account (keys ALPACA_INTRADAY_*), next to the noise band,
so both can run on one funded account (Josh, 2026-12-17). FTMO US lists only BTC, so only BTC is mirrored there (ftmo_mirror.py).

    python crypto_mom_paper.py [--dry-run]

Rule (Study 28 sleeve cmom12, Liu & Tsyvinski 2021; held-out 2021-2026 Sharpe 1.39, 1.30 at double costs):
  for each coin, long when its close is above the close 28 days earlier, else flat (never short).
  Weight per coin = min(1, 20% / its 60-day annualised volatility) / number of coins, so the book is at most 100% invested.
  Closes are UTC days built from Alpaca hourly bars (close of the 23:00 UTC bar), as in the backtest.
Coins: BTC/USD, ETH/USD, SOL/USD. The backtest also held BNB, which Alpaca does not list.
Runs once a day shortly after 00:00 UTC. A coin is traded only when its target moves by more than 2% of equity, or it enters or
exits (saves churn; the backtest rebalanced daily). Market orders, time in force GTC. Buys use notional dollars, sells use
quantity; an exit closes the whole position. Idempotent: client order ids are cmom-<day>-<coin>-<purpose>, so a re-run the same
day re-sends nothing that was accepted.
Kill switch: the 12% drawdown switch in agent_memory/noise_risk.json (live_noise.py) covers this book too. It is checked before
planning (a new kill is persisted here); while killed every target is 0. An unreadable risk file means no buys. The 3% daily
stop does not apply to crypto.
Paper only: paper=True and the account number must start with "PA". Never raises into the workflow; errors are scrubbed and
sent as one Telegram line. State: agent_memory/crypto_mom_paper.json (no secrets).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import live_noise as L

LABEL = "Crypto momentum · real paper orders (Alpaca paper, Intraday account)"
KEY, SECRET = "ALPACA_INTRADAY_API_KEY", "ALPACA_INTRADAY_SECRET_KEY"
COINS = ["BTC/USD", "ETH/USD", "SOL/USD"]
LOOKBACK, VOL_DAYS, VOL_TARGET = 28, 60, 0.20
BUDGET = 0.5         # at most half the account in crypto: the noise band uses the whole account intraday (scale only; Sharpe unchanged)
BAND = 0.02          # trade a coin only if its target changes by more than this share of equity (or it enters / exits)
MIN_ORDER = 10.0     # dollars; Alpaca's crypto minimum is about $1, this avoids dust
PREFIX = "cmom-"
KEEP = 400
MEM = Path(__file__).resolve().parent.parent / "agent_memory"


def scrub(msg):
    s = str(msg)
    for k in (KEY, SECRET, "TELEGRAM_BOT_TOKEN"):
        v = os.environ.get(k)
        if v:
            s = s.replace(v, "***")
    return re.sub(r"\s+", " ", re.sub(r"[A-Za-z0-9_\-]{24,}", "***", s))[:200]


# ------------------------------------------------------------------ pure logic (tested)
def daily_closes(hourly):
    """hourly: [(utc datetime of bar start, close)] -> {utc date: close of the last bar of that day}, complete days only
    (a day counts once its 23:00 bar exists)."""
    by_day, has_last = {}, set()
    for t, c in sorted(hourly):
        by_day[t.date()] = c
        if t.hour == 23:
            has_last.add(t.date())
    return {d: c for d, c in sorted(by_day.items()) if d in has_last}


def coin_weight(closes):
    """closes: daily closes, oldest first, ending at the signal day. Returns (target weight 0..BUDGET/len(COINS), note)."""
    if len(closes) < max(VOL_DAYS, LOOKBACK) + 1:
        return 0.0, "not enough history"
    mom = closes[-1] / closes[-1 - LOOKBACK] - 1
    if mom <= 0:
        return 0.0, f"28-day return {mom:+.1%}: flat"
    rets = [closes[i] / closes[i - 1] - 1 for i in range(len(closes) - VOL_DAYS, len(closes))]
    mu = sum(rets) / len(rets)
    sd = math.sqrt(sum((r - mu) ** 2 for r in rets) / (len(rets) - 1)) * math.sqrt(365)
    w = min(1.0, VOL_TARGET / sd) if sd > 0 else 0.0
    return BUDGET * w / len(COINS), f"28-day return {mom:+.1%}, vol {sd:.0%}: long"


def plan_orders(targets, held_value, held_qty, equity, prices):
    """targets {coin: weight}, held_value {coin: $}, held_qty {coin: qty}. Returns [{coin, side, notional|qty, purpose}]."""
    out = []
    for c in sorted(set(targets) | set(held_value)):
        want = targets.get(c, 0.0) * equity
        have = held_value.get(c, 0.0)
        if want <= 0 and have > MIN_ORDER / 2:
            out.append({"coin": c, "side": "sell", "qty": held_qty.get(c, 0.0), "purpose": "exit"})
            continue
        diff = want - have
        entering = have < MIN_ORDER and want >= MIN_ORDER
        if abs(diff) < MIN_ORDER or (not entering and abs(diff) < BAND * equity):
            continue
        if diff > 0:
            out.append({"coin": c, "side": "buy", "notional": round(diff, 2), "purpose": "enter" if entering else "add"})
        else:
            qty = min(held_qty.get(c, 0.0), -diff / prices[c])
            out.append({"coin": c, "side": "sell", "qty": float(f"{qty:.6f}"), "purpose": "trim"})
    return out


# ------------------------------------------------------------------ broker / data
def client_from_env(env=None, factory=None):
    env = os.environ if env is None else env
    k, s = env.get(KEY), env.get(SECRET)
    if not (k and s):
        return None
    if factory is None:
        from alpaca.trading.client import TradingClient
        factory = lambda key, sec: TradingClient(key, sec, paper=True)   # never paper=False
    c = factory(k, s)
    if not str(getattr(c.get_account(), "account_number", "")).startswith("PA"):
        raise RuntimeError("crypto account is not an Alpaca PAPER account; refusing to trade")
    return c


def fetch_hourly(coins, now):
    from alpaca.data.historical import CryptoHistoricalDataClient
    from alpaca.data.requests import CryptoBarsRequest
    from alpaca.data.timeframe import TimeFrame
    dc = CryptoHistoricalDataClient()
    req = CryptoBarsRequest(symbol_or_symbols=coins, timeframe=TimeFrame.Hour, start=now - timedelta(days=VOL_DAYS + 40), end=now)
    out = {c: [] for c in coins}
    for c, bars in dc.get_crypto_bars(req).data.items():
        out[c] = [(b.timestamp.astimezone(timezone.utc), float(b.close)) for b in bars]
    return out


def positions(client):
    """({coin: market value $}, {coin: qty}, {coin: unrealized P&L $}) for crypto positions only."""
    val, qty, pl = {}, {}, {}
    for p in client.get_all_positions():
        if "crypto" not in str(getattr(p, "asset_class", "crypto")).lower():
            continue  # SPY / QQQ belong to the noise band
        sym = p.symbol if "/" in p.symbol else p.symbol[:-3] + "/" + p.symbol[-3:]
        val[sym], qty[sym] = float(p.market_value), float(p.qty)
        pl[sym] = float(getattr(p, "unrealized_pl", 0) or 0)
    return val, qty, pl


def send(client, orders, day):
    from alpaca.trading.enums import OrderSide, TimeInForce
    from alpaca.trading.requests import MarketOrderRequest
    rows = []
    for o in orders:
        cid = f"{PREFIX}{day}-{o['coin'].split('/')[0]}-{o['purpose']}"
        row = {"date": day, **o}
        try:
            if o["purpose"] == "exit":
                res = client.close_position(o["coin"].replace("/", ""))
            else:
                kw = {"notional": o["notional"]} if "notional" in o else {"qty": o["qty"]}
                res = client.submit_order(MarketOrderRequest(symbol=o["coin"], side=OrderSide(o["side"]),
                                                             time_in_force=TimeInForce.GTC, client_order_id=cid, **kw))
            st = getattr(res, "status", "sent")
            row["status"] = str(getattr(st, "value", st))
        except Exception as ex:
            dup = re.search(r"client.?order.?id|unique|duplicate", str(ex), re.I)
            row["status"] = "already sent today" if dup else "error: " + scrub(ex)[:80]
        rows.append(row)
    return rows


def kill_state(equity, now, dry_run=False):
    """"ok" | "killed" | "unreadable", from the shared risk file, with live_noise's thresholds (no last equity, so the daily stop
    never applies; "halted" is ok here). Persists a new peak or a new kill (and alerts once) unless dry_run."""
    if L.risk_unreadable():
        return "unreadable"  # leave the file alone: it may hold the killed flag
    rs = L.load_risk()
    before = dict(rs)
    if "peak" not in rs:
        rs["peak"] = L.initial_peak(equity)
    rs["peak"] = max(rs["peak"], equity)
    act = L.risk_action(equity, None, rs["peak"], rs, now.date())
    if act == "kill":
        rs.update(L.kill_fields(now.astimezone(L.NY).strftime("%Y-%m-%d %H:%M:%S"), equity, rs["peak"]))
    if not dry_run and rs != before:
        try:
            L.save_risk(rs)  # before the alert, as in live_noise.risk_step
        except OSError as ex:
            print(f"risk file not saved: {scrub(ex)}", file=sys.stderr)  # the exits below must still happen
        if act == "kill":
            L.alert(L.kill_text(equity, rs["peak"]))
    return "killed" if act in ("kill", "killed") else "ok"


def run(client, now, hourly_fn=fetch_hourly, dry_run=False):
    equity = float(client.get_account().equity)
    risk = kill_state(equity, now, dry_run)
    try:
        hourly = hourly_fn(COINS, now)
    except Exception as ex:
        if risk != "killed":
            raise
        print(f"price data failed ({type(ex).__name__}); exiting anyway", file=sys.stderr)
        hourly = {}
    targets, notes, prices, day = {}, {}, {}, None
    for c in COINS:
        dc = daily_closes(hourly.get(c, []))
        if not dc:
            targets[c], notes[c] = 0.0, "no data"
            continue
        day = max(dc) if day is None else max(day, max(dc))
        closes = list(dc.values())
        prices[c] = closes[-1]
        targets[c], notes[c] = coin_weight(closes)
    if risk == "killed":
        targets, notes = {c: 0.0 for c in COINS}, {c: "kill switch" for c in COINS}
    held_val, held_q, held_pl = positions(client)
    for c in held_val:
        prices.setdefault(c, held_val[c] / held_q[c] if held_q.get(c) else 0.0)
    plan = plan_orders(targets, held_val, held_q, equity, prices)
    if risk == "unreadable":
        plan = [o for o in plan if o["side"] == "sell"]
        notes = {c: f"{n}; risk file unreadable: no buys" for c, n in notes.items()}
    day = str(day or (now - timedelta(days=1)).date())
    rows = [{"date": day, **o, "status": "planned"} for o in plan] if dry_run else send(client, plan, day)
    return {"day": day, "equity": equity, "targets": targets, "notes": notes, "held": held_val, "held_pl": held_pl, "orders": rows,
            "risk": risk}


def update_state(prev, res, now):
    prev = prev or {}
    orders = [o for o in prev.get("orders", []) if o.get("date") != res["day"]] + res["orders"]
    hist = [h for h in prev.get("equity_history", []) if h[0] != res["day"]] + [[res["day"], round(res["equity"], 2)]]
    return {"label": LABEL, "started": prev.get("started") or res["day"], "start_equity": prev.get("start_equity") or round(res["equity"], 2),
            "equity": round(res["equity"], 2), "equity_history": hist[-KEEP:], "targets": res["targets"], "notes": res["notes"],
            "held": {k: round(v, 2) for k, v in res["held"].items()},
            "held_pl": {k: round(v, 2) for k, v in (res.get("held_pl") or {}).items()}, "last_run": now.isoformat(timespec="seconds"),
            "orders": orders[-KEEP:]}


def message(res):
    ok = [o for o in res["orders"] if not str(o["status"]).startswith("error")]
    bad = len(res["orders"]) - len(ok)
    parts = [f"{o['side']} {o['coin']} " + (f"${o['notional']:,.0f}" if "notional" in o else f"{o['qty']:g}") for o in ok]
    tgt = ", ".join(f"{c.split('/')[0]} {w:.0%}" for c, w in res["targets"].items())
    flag = {"killed": "KILL SWITCH, exiting all; ", "unreadable": "risk file unreadable, no buys; "}.get(res.get("risk"), "")
    return (f"crypto momentum paper {res['day']}: {flag}targets {tgt}; " + (f"{len(ok)} orders ({'; '.join(parts)})" if ok else "no trades")
            + (f", {bad} failed" if bad else "") + f"; equity ${res['equity']:,.0f}")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    try:
        client = client_from_env()
        if client is None:
            print("crypto_mom_paper: no ALPACA_INTRADAY_* keys; nothing to do")
            return 0
        now = datetime.now(timezone.utc)
        res = run(client, now, dry_run=a.dry_run)
        print(message(res))
        for c, n in res["notes"].items():
            print(f"  {c}: {n}")
        if a.dry_run:
            return 0
        path = MEM / "crypto_mom_paper.json"
        prev = json.loads(path.read_text()) if path.exists() else None
        path.write_text(json.dumps(update_state(prev, res, now), indent=1) + "\n")
        import telegram
        telegram.send(message(res))
    except Exception as ex:
        msg = f"crypto_mom_paper failed: {type(ex).__name__}: {scrub(ex)}"
        print(msg, file=sys.stderr)
        if not a.dry_run:
            try:
                import telegram
                telegram.send(msg)
            except Exception:
                pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
