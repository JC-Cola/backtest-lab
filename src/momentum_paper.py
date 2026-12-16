"""Paper twin of the simulated "momentum-1d" News-trader account: the same rule traded with real PAPER orders on the Alpaca account
the TradingAgents system used (keys ALPACA_TA_API_KEY / ALPACA_TA_SECRET_KEY; TradingAgents is a shadow now).

    python momentum_paper.py [--asof YYYY-MM-DD] [--dry-run]

Runs after news_account.py, after the close; the orders are market DAY orders that queue for the next open. Target = the
momentum/hold-1 trades news_shadow recorded for `asof` (signal_date == asof, status pending), sized like news_account: equal split
of equity x 1.0, each capped at 20% of equity, priced at that day's close, whole shares (floor; 0 -> skipped). Shorts only when the
asset is shortable and easy to borrow. Everything else held (yesterday's entries, leftovers of other systems) is closed: a 1-day
hold. A flip (long <-> short) sends only the close; the new side is skipped and logged (Alpaca rejects one order that flips).
Idempotent: every open order on the account is cancelled first (and waited for), then the delta to the target is sent, so a re-run
the same night yields the same orders. --dry-run reads the account and prints the plan but sends and cancels nothing.
Paper only: the client comes from ta_broker.client_from_env (paper=True, account number must start with "PA"). Never raises into
the workflow: errors are scrubbed, printed and sent as a Telegram line. State: agent_memory/momentum_paper.json (no secrets).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone

import ta_broker

LABEL = "momentum-1d · real paper orders (Alpaca paper, ex-TradingAgents account)"
STARTED = "2026-12-17"      # first trading session of the paper twin
BUDGET = 1.0                # share of equity the day's entries share (news_account.BUDGET[1])
MAX_POS = 0.20              # cap per trade, share of equity (news_account.MAX_POS)
PREFIX = "mom1d-"
WAIT_TRIES, WAIT_STEP = 120, 0.5   # up to ~60 s for cancelled orders to leave the book
KEEP_ORDERS, KEEP_SKIPS = 300, 200


def scrub(msg):
    """An error text safe to print or send: configured secrets removed, long tokens masked, one short line."""
    s = str(msg)
    for k in (ta_broker.KEY, ta_broker.SECRET, "TELEGRAM_BOT_TOKEN"):
        v = os.environ.get(k)
        if v:
            s = s.replace(v, "***")
    return re.sub(r"\s+", " ", re.sub(r"[A-Za-z0-9_\-]{24,}", "***", s))[:200]


def sign(x):
    return (x > 0) - (x < 0)


def candidates(trades, asof):
    """Tonight's momentum 1-day signals as [(symbol, side)] (sorted, one per symbol)."""
    seen = {}
    for t in trades or []:
        if t.get("rule") == "momentum" and t.get("hold") == 1 and t.get("status") == "pending" and t.get("signal_date") == asof:
            seen.setdefault(t["symbol"], t.get("side"))
    return sorted(seen.items())


def size_targets(cands, equity, closes, shortable):
    """({symbol: signed whole shares}, [skip notes]). Equal split of equity x BUDGET over ALL candidates (a skipped one does not
    enlarge the others, as in news_account), each capped at MAX_POS of equity."""
    tgt, skips = {}, []
    if not cands or equity <= 0:
        return tgt, skips
    notional = min(equity * BUDGET / len(cands), equity * MAX_POS)
    for sym, side in cands:
        px = closes.get(sym)
        if not px:
            skips.append({"symbol": sym, "reason": "no close price"})
        elif side not in ("long", "short"):
            skips.append({"symbol": sym, "reason": f"unknown side {side}"})
        elif side == "short" and not shortable(sym):
            skips.append({"symbol": sym, "reason": "short skipped: not shortable / not easy to borrow"})
        elif math.floor(notional / px) < 1:
            skips.append({"symbol": sym, "reason": f"0 shares (${notional:,.0f} < close {px:,.2f})"})
        else:
            tgt[sym] = math.floor(notional / px) * (1 if side == "long" else -1)
    return tgt, skips


def plan_orders(target, held):
    """({orders [{symbol, side, qty, purpose}]}, [skip notes]): the delta from `held` to `target` (signed shares)."""
    orders, skips = [], []
    for sym in sorted(set(target) | set(held)):
        cur, want = held.get(sym, 0.0), target.get(sym, 0)
        if cur and want and sign(cur) != sign(want):   # flip: close now, the entry is not sent
            orders.append({"symbol": sym, "side": "sell" if cur > 0 else "buy", "qty": abs(cur), "purpose": "close-flip"})
            skips.append({"symbol": sym, "reason": f"flip: closing {cur:g}, entry of {want:+d} skipped"})
            continue
        diff = want - cur
        if abs(diff) < 1e-9:
            continue
        orders.append({"symbol": sym, "side": "buy" if diff > 0 else "sell", "qty": abs(diff),
                       "purpose": "close" if not want else "open" if not cur else "resize"})
    return orders, skips


def held_positions(client):
    return ta_broker.held_qty(client)


def shortable_fn(client):
    def f(sym):
        try:
            a = client.get_asset(sym)
            return bool(a.shortable) and bool(a.easy_to_borrow)
        except Exception:
            return False
    return f


def clear_book(client, sleep=time.sleep):
    """Cancel every open order and wait until none is open. Returns the number cancelled; raises if some stay open."""
    live = ta_broker.open_orders(client)
    if live:
        ta_broker.cancel_and_wait(client, live, sleep=sleep, tries=WAIT_TRIES)
    for _ in range(WAIT_TRIES):
        if not ta_broker.open_orders(client):
            return len(live)
        sleep(WAIT_STEP)
    raise RuntimeError("open orders still on the book after cancelling; nothing sent")


def send_orders(client, orders, asof):
    """Market DAY orders with client ids mom1d-<asof>-<symbol>-<purpose> (a re-run after a cancel gets a time suffix if Alpaca
    refuses the reused id). Returns log rows with the broker's status."""
    rows = []
    for o in orders:
        cid, row = f"{PREFIX}{asof}-{o['symbol']}-{o['purpose']}", {"date": asof, **o}
        try:
            try:
                res, _ = ta_broker.submit_market(client, o["symbol"], o["side"], o["qty"], cid)
            except Exception as ex:
                if not re.search(r"client.?order.?id|unique|duplicate", str(ex), re.I):
                    raise
                res, _ = ta_broker.submit_market(client, o["symbol"], o["side"], o["qty"], f"{cid}-{datetime.now(timezone.utc):%H%M%S}")
            row["status"] = str(getattr(res.status, "value", res.status))
        except Exception as ex:
            row["status"] = "error: " + scrub(ex)[:80]
        rows.append(row)
    return rows


def get_closes(symbols, asof):
    import news_scan
    bars = news_scan.fetch_bars(sorted(symbols), date.fromisoformat(asof) - timedelta(days=7), date.fromisoformat(asof))
    return {s: next((r[2] for r in reversed(rows) if r[0] == asof), None) for s, rows in bars.items()}


def run(client, trades, asof, closes_fn=get_closes, dry_run=False, sleep=time.sleep):
    """The night's work. Returns {asof, equity, orders (log rows), skips, cancelled, plan}. Sends/cancels nothing when dry_run."""
    equity = float(client.get_account().equity)
    cands = candidates(trades, asof)
    closes = closes_fn([s for s, _ in cands], asof) if cands else {}
    tgt, skips = size_targets(cands, equity, closes, shortable_fn(client))
    held = held_positions(client)
    plan, more = plan_orders(tgt, held)
    skips = [{"date": asof, **s} for s in skips + more]
    if dry_run:
        return {"asof": asof, "equity": equity, "orders": [{"date": asof, **o, "status": "planned"} for o in plan], "skips": skips,
                "cancelled": len(ta_broker.open_orders(client)), "plan": plan, "target": tgt, "held": held}
    cancelled = clear_book(client, sleep)
    rows = send_orders(client, plan, asof)
    return {"asof": asof, "equity": equity, "orders": rows, "skips": skips, "cancelled": cancelled, "plan": plan, "target": tgt, "held": held}


def update_state(prev, res, snap=None, now=None):
    """The state file's new content: start_equity kept from the first run, the order/skip logs appended (one entry per
    (date, symbol, purpose); a re-run replaces that night's rows)."""
    prev = prev or {}
    day = res["asof"]
    orders = [o for o in prev.get("orders", []) if o.get("date") != day] + res["orders"]
    skips = [s for s in prev.get("skips", []) if s.get("date") != day] + res["skips"]
    out = {"label": LABEL, "started": STARTED, "start_equity": prev.get("start_equity") or round(res["equity"], 2),
           "equity": round(res["equity"], 2), "last_run": {"asof": day, "at": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"),
           "cancelled": res["cancelled"], "n_orders": len(res["orders"]), "n_skips": len(res["skips"])},
           "orders": orders[-KEEP_ORDERS:], "skips": skips[-KEEP_SKIPS:]}
    for k in ("calendar", "positions"):
        if snap and snap.get(k) is not None:
            out[k] = snap[k]
        elif prev.get(k) is not None:
            out[k] = prev[k]
    return out


def message(res):
    sent = [o for o in res["orders"] if not str(o.get("status", "")).startswith("error")]
    bad = len(res["orders"]) - len(sent)
    txt = ", ".join(f"{o['side']} {o['qty']:g} {o['symbol']}" for o in sent[:8]) + (" ..." if len(sent) > 8 else "")
    return (f"momentum-1d paper {res['asof']}: {len(sent)} orders sent" + (f", {bad} failed" if bad else "") + (f" ({txt})" if txt else "")
            + f"; {len(res['skips'])} skipped; equity ${res['equity']:,.0f}")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--asof", help="treat this date as 'today' (YYYY-MM-DD)")
    ap.add_argument("--dry-run", action="store_true", help="print the plan; send and cancel nothing")
    a = ap.parse_args(argv)
    try:
        from report import MEM, NY
        import telegram
        now = datetime.now(NY)
        today = date.fromisoformat(a.asof) if a.asof else now.date()
        if not a.asof and now.time() < datetime.strptime("16:15", "%H:%M").time():
            today -= timedelta(days=1)
        asof = str(today)
        client = ta_broker.client_from_env()
        if client is None:
            print("momentum_paper: no ALPACA_TA_* keys; nothing to do")
            return 0
        path = MEM / "momentum_paper.json"
        state_file = MEM / "news_shadow.json"
        trades = (json.loads(state_file.read_text()) if state_file.exists() else {}).get("trades", [])
        res = run(client, trades, asof, dry_run=a.dry_run)
        if a.dry_run:
            print(f"momentum_paper DRY RUN {asof}: equity ${res['equity']:,.2f}, target {res['target']}, held {res['held']}, "
                  f"would cancel {res['cancelled']} open orders")
            for o in res["plan"]:
                print(f"  {o['purpose']:10s} {o['side']:4s} {o['qty']:g} {o['symbol']}")
            for s in res["skips"]:
                print(f"  skip {s['symbol']}: {s['reason']}")
            return 0
        try:
            snap = ta_broker.snapshot(client)
        except Exception as ex:
            print(f"momentum_paper: snapshot unavailable ({scrub(ex)})", file=sys.stderr)
            snap = None
        prev = json.loads(path.read_text()) if path.exists() else None
        path.write_text(json.dumps(update_state(prev, res, snap), indent=1, ensure_ascii=False) + "\n")
        print(message(res))
        telegram.send(message(res))
    except Exception as ex:
        msg = f"momentum_paper failed: {type(ex).__name__}: {scrub(ex)}"
        print(msg, file=sys.stderr)
        try:
            import telegram
            if not a.dry_run:
                telegram.send(msg)
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
