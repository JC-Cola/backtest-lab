"""Off-hours stop-exit for the System C plan monitor (PAPER account only, no model calls).

Since 2026-12-06 US exchanges trade 23/5 (overnight 21:00-04:00 ET, pre 04:00-09:30, post 16:00-20:00), but a resting GTC stop
only triggers in the regular session. When the market is closed, ta_monitor.monitor() calls monitor() here, which acts only inside
a trading session (broker calendar; holidays/weekends -> none, early close -> post starts at that close, 20:00-21:00 break -> none):

  * price = last COMPLETED 5-min SIP bar ending >=16 min ago (free plan: no recent SIP); older than 45 min -> no action
  * stop breached (long: close <= stop, short: close >= stop) -> cancel the symbol's protective orders, then a LIMIT order,
    DAY + extended_hours (market orders are rejected off-hours), 1% through the close, client id tap-nx-SYM-PLANDATE-YYYYMMDDHHMM
  * later runs: filled -> plan "exited"; still open but the price ran >0.5% past its limit -> cancel + replace (max 6 tries);
    dead (canceled/expired/rejected) -> re-placed if still breached; partial fills -> only the remaining shares
  * regular session: handoff() cancels any open tap-nx order, sync_protection then re-places the stop or market-exits if breached
State lives on the plan record (rec["offhours_exit"], rec["offhours_note"]); the file only changes when something happened.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, time as dtime, timedelta, timezone
from zoneinfo import ZoneInfo

import ta_broker as TB

NY = ZoneInfo("America/New_York")
DATA_URL = "https://data.alpaca.markets/v2/stocks/bars"
NX = "tap-nx-"
OURS = ("tap-stop-", "tap-oco-", "tap-tp-", NX)
BAR_MIN, DELAY_MIN, STALE_MIN, LOOKBACK_MIN = 5, 16, 45, 180
SLIP, ADVERSE, MAX_TRIES = 0.01, 0.005, 6
PRE_START, POST_END, OVERNIGHT_START = dtime(4, 0), dtime(20, 0), dtime(21, 0)


# ---------- session ----------
def _t(x):
    if isinstance(x, datetime):
        return x.time()
    return dtime.fromisoformat(x) if isinstance(x, str) else x


def trading_days(broker, day):
    """{date: (open time, close time)} (New York wall clock) for day-1 .. day+1 from the broker's calendar."""
    from alpaca.trading.requests import GetCalendarRequest
    out = {}
    for c in broker.get_calendar(GetCalendarRequest(start=day - timedelta(days=1), end=day + timedelta(days=1))):
        d = c.date.date() if isinstance(c.date, datetime) else (c.date if isinstance(c.date, date) else date.fromisoformat(str(c.date)[:10]))
        out[d] = (_t(c.open), _t(c.close))
    return out


def session_at(broker, now):
    """'pre' | 'post' | 'overnight' | None. Overnight = 21:00 on the evening before a trading day until 04:00 on it."""
    t = now.astimezone(NY)
    day, tm = t.date(), t.time()
    cal = trading_days(broker, day)
    if day in cal:
        opens, closes = cal[day]
        if tm < PRE_START:
            return "overnight"
        if tm < opens:
            return "pre"
        if closes <= tm < POST_END:
            return "post"
    if tm >= OVERNIGHT_START and day + timedelta(days=1) in cal:
        return "overnight"
    return None


# ---------- bars ----------
def fetch_5min_delayed(symbols, now=None, urlopen=urllib.request.urlopen):
    """{symbol: (bar start ISO, close)} of the last COMPLETED 5-minute SIP bar ending at or before now-16 min (the free plan
    refuses SIP data newer than 15 minutes; IEX has no overnight bars). Same key handling as ta_monitor.fetch_5min."""
    now = now or datetime.now(timezone.utc)
    if not symbols:
        return {}
    try:
        import alpaca_keys
        key, sec = alpaca_keys.data_keys()
    except Exception:
        key, sec = os.environ.get("ALPACA_API_KEY"), os.environ.get("ALPACA_SECRET_KEY")
    if not (key and sec):
        raise RuntimeError("no Alpaca keys")
    end = now - timedelta(minutes=DELAY_MIN)
    q = {"symbols": ",".join(sorted(set(symbols))), "timeframe": f"{BAR_MIN}Min", "feed": "sip", "adjustment": "raw", "limit": 1000,
         "start": (end - timedelta(minutes=LOOKBACK_MIN)).strftime("%Y-%m-%dT%H:%M:%SZ"), "end": end.strftime("%Y-%m-%dT%H:%M:%SZ")}
    req = urllib.request.Request(f"{DATA_URL}?{urllib.parse.urlencode(q)}", headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": sec})
    with urlopen(req, timeout=20) as r:
        j = json.load(r)
    out = {}
    for sym, rows in (j.get("bars") or {}).items():
        done = sorted((b for b in rows if datetime.fromisoformat(b["t"].replace("Z", "+00:00")) + timedelta(minutes=BAR_MIN) <= end),
                      key=lambda b: b["t"])
        if done:
            out[sym] = (done[-1]["t"], float(done[-1]["c"]))
    return out


def _close(bar, now):
    """The bar's close, or None when there is no bar or it ended more than 45 minutes ago."""
    if not bar:
        return None
    if datetime.fromisoformat(bar[0].replace("Z", "+00:00")) + timedelta(minutes=BAR_MIN) < now - timedelta(minutes=STALE_MIN):
        return None
    return bar[1]


# ---------- helpers ----------
def _cid(o):
    return str(getattr(o, "client_order_id", "") or "")


def _limit(px, side):
    return round(px * (1 - SLIP) if side == "sell" else px * (1 + SLIP), 4 if px < 1 else 2)


def _note(rec, kind):
    """Remember why we did nothing, once (state only, never Telegram); kind None clears it."""
    if kind is None:
        rec.pop("offhours_note", None)
    else:
        rec["offhours_note"] = kind
    return []


def _log(rec, now, text):
    rec["log"] = (rec.get("log", []) + [f"{now.date()}: {text}"])[-20:]


def _overnight_ok(broker, sym, cache):
    if sym not in cache:
        try:
            cache[sym] = "overnight_tradable" in [str(getattr(a, "value", a)).lower() for a in (broker.get_asset(sym).attributes or [])]
        except Exception:
            cache[sym] = False
    return cache[sym]


def _place(broker, sym, rec, qty, px, session, now, tries):
    """Limit DAY extended-hours exit for all shares. Returns (record or None, event text)."""
    from alpaca.trading.enums import OrderSide, TimeInForce
    from alpaca.trading.requests import LimitOrderRequest
    side, n, stop = TB.exit_side(qty), int(abs(qty)), rec["plan"]["stop"]
    limit = _limit(px, side)
    cid = f"{NX}{sym}-{rec['date']}-{now.astimezone(timezone.utc):%Y%m%d%H%M}"
    try:
        try:
            o = broker.submit_order(LimitOrderRequest(symbol=sym, qty=n, side=OrderSide.SELL if side == "sell" else OrderSide.BUY,
                                                      time_in_force=TimeInForce.DAY, limit_price=limit, extended_hours=True, client_order_id=cid))
        except Exception as ex:
            if "unique" not in str(ex).lower() and "duplicate" not in str(ex).lower():
                raise
            o = broker.get_order_by_client_id(cid)   # we already sent this one (state not saved): adopt it
    except Exception as ex:
        return None, f"{sym}: off-hours exit order FAILED: {str(ex)[:90]}; retry next run"
    ox = {"order_id": str(o.id), "cid": cid, "stop": stop, "price": px, "limit": limit, "qty": n, "side": side, "session": session,
          "tries": tries + 1, "at": now.isoformat(timespec="seconds")}
    _log(rec, now, f"{session}: ${px:g} through ${stop:g} stop, {side} {n} limit ${limit:g} (order {ox['order_id'][:8]}, try {tries + 1})")
    return ox, (f"{sym}: price ${px:g} is through the plan's ${stop:g} stop; placed {side.upper()} LIMIT {n} sh @ ${limit:g} "
                f"(DAY, extended hours, order {ox['order_id'][:8]}, try {tries + 1})")


def _adopt(o, rec, session, now):
    return {"order_id": str(o.id), "cid": _cid(o), "stop": rec["plan"].get("stop"), "price": None, "limit": float(o.limit_price or 0),
            "qty": int(float(o.qty)), "side": TB._v(o.side), "session": session, "tries": 1, "at": now.isoformat(timespec="seconds"),
            "adopted": True}


# ---------- one symbol ----------
def _follow(broker, sym, rec, ox, qty, px, now, sleep):
    """Handle our open/finished tap-nx order. Returns events, or None when the order is dead and a fresh evaluation is needed."""
    try:
        o = broker.get_order_by_id(ox["order_id"])
        st, fq = TB._v(o.status), float(o.filled_qty or 0)
    except Exception:
        return []
    if st == "filled":
        rec["status"] = "exited"
        ox["filled_at"] = now.isoformat(timespec="seconds")
        _log(rec, now, f"{ox['session']}: off-hours exit filled, {ox['side']} {int(fq or ox['qty'])} at limit ${ox['limit']:g}")
        return [f"{sym}: off-hours exit FILLED, {ox['side'].upper()} {int(fq or ox['qty'])} sh (limit ${ox['limit']:g}, order {ox['order_id'][:8]})"]
    if st not in TB.LIVE:
        if not qty:
            if fq:
                rec["status"] = "exited"
                _log(rec, now, f"off-hours exit order {st}, position flat")
            return []
        return None
    if px is None:
        return []
    side, lim = ox["side"], ox["limit"]
    if not (px < lim * (1 - ADVERSE) if side == "sell" else px > lim * (1 + ADVERSE)):
        return []
    if ox["tries"] >= MAX_TRIES:
        if rec.get("offhours_note") == "max_tries":
            return []
        _note(rec, "max_tries")
        return [f"{sym}: off-hours exit order still unfilled after {MAX_TRIES} tries (price ${px:g}, limit ${lim:g}); left in place, needs attention"]
    if not TB.cancel_and_wait(broker, [o], sleep):
        return [f"{sym}: price ${px:g} ran past the exit limit ${lim:g} but the order could not be cancelled (retry next run)"]
    ev = [f"{sym}: cancelled off-hours exit order {ox['order_id'][:8]} (price ${px:g} ran past its ${lim:g} limit)"]
    left = TB.held_qty(broker).get(sym, 0.0)
    if not int(abs(left)):
        rec["status"] = "exited"
        _log(rec, now, "off-hours exit filled while being replaced")
        return ev
    new, e = _place(broker, sym, rec, left, px, ox["session"], now, ox["tries"])
    if new:
        rec["offhours_exit"] = new
    return ev + [e]


def _one(broker, sym, rec, qty, orders, px, session, now, sleep, cache):
    nx = [o for o in orders if o.symbol == sym and _cid(o).startswith(NX) and TB._v(o.status) in TB.LIVE]
    ox = rec.get("offhours_exit")
    if not ox and nx:
        ox = rec["offhours_exit"] = _adopt(nx[0], rec, session, now)
    if ox:
        r = _follow(broker, sym, rec, ox, qty, px, now, sleep)
        if r is not None:
            return r
    tries = ox["tries"] if ox else 0
    stop, n, pside = rec["plan"].get("stop"), int(abs(qty)), rec["plan"].get("side")
    if not stop or n < 1 or (pside == "long" and qty < 0) or (pside == "short" and qty > 0):
        return []
    if px is None:
        return _note(rec, "stale")
    if not (px <= stop if qty > 0 else px >= stop):
        _note(rec, None)
        if ox:
            rec.pop("offhours_exit")
            _log(rec, now, "off-hours exit order ended and the price is back inside the stop")
            return [f"{sym}: off-hours exit order ended unfilled and the price (${px:g}) is back inside the ${stop:g} stop; stop handling resumes"]
        return []
    if session == "overnight" and not _overnight_ok(broker, sym, cache):
        return _note(rec, "not_overnight_tradable")
    prot = [o for o in TB.protective_orders(orders, sym, qty) if not _cid(o).startswith(NX)]
    pend = [o for o in orders if o.symbol == sym and TB._v(o.status) in TB.LIVE and not _cid(o).startswith(OURS)
            and o not in TB.protective_orders(orders, sym, qty)]   # same rule as sync_protection's `pend`
    if pend:
        return _note(rec, "pending")
    if tries >= MAX_TRIES:
        if rec.get("offhours_note") == "max_tries":
            return []
        _note(rec, "max_tries")
        return [f"{sym}: off-hours exit failed {MAX_TRIES} times; leaving it for the regular session"]
    ev = []
    if prot:
        if not TB.cancel_and_wait(broker, prot, sleep):
            return [f"{sym}: price ${px:g} is through the ${stop:g} stop but the protective orders could not be cancelled (retry next run)"]
        rec["placed"] = None
        ev.append(f"{sym}: cancelled {len(prot)} protective order(s) before the off-hours exit")
    _note(rec, None)
    new, e = _place(broker, sym, rec, qty, px, session, now, tries)
    if new:
        rec["offhours_exit"] = new
    return ev + [e]


def run(broker, state, bars, session, now, sleep=time.sleep):
    """One off-hours pass over `state`. Returns the event strings (each prefixed with the session)."""
    held, orders, events, cache = TB.held_qty(broker), TB.open_orders(broker), [], {}
    for sym, rec in sorted(state["plans"].items()):
        if rec.get("status") != "active" or not (held.get(sym) or rec.get("offhours_exit")):
            continue
        b = bars.get(sym)
        events += [f"[{session}] {e}" for e in _one(broker, sym, rec, held.get(sym, 0.0), orders, _close(b, now), session, now, sleep, cache)]
    return events


def monitor(broker, state_path, bars_fn=None, send=None, now=None, sleep=time.sleep):
    """Entry from ta_monitor.monitor() when the market is closed."""
    import ta_monitor as M
    now = now or datetime.now(timezone.utc)
    try:
        session = session_at(broker, now)
    except Exception as ex:
        print(f"ta_monitor: calendar unavailable ({type(ex).__name__})", file=sys.stderr)
        session = None
    if not session:
        print("ta_monitor: no session")
        return 0
    state = M.load(state_path)
    before = json.dumps(state, sort_keys=True)
    held = TB.held_qty(broker)
    syms = sorted(s for s, r in state["plans"].items() if r.get("status") == "active" and (held.get(s) or r.get("offhours_exit")))
    if not syms:
        print(f"ta_monitor: {session} session, no active plan with a position")
        return 0
    try:
        bars = (bars_fn or fetch_5min_delayed)(syms, now)
    except Exception as ex:
        print(f"ta_monitor: delayed bars unavailable ({type(ex).__name__}); nothing checked", file=sys.stderr)
        bars = {}
    events = run(broker, state, bars, session, now, sleep)
    if json.dumps(state, sort_keys=True) != before:
        M.save(state, state_path)
    if events:
        print("\n".join(events))
        if send is None:
            import telegram
            send = telegram.send
        send(M.message(events, now))
    else:
        print(f"ta_monitor: {session} session, {len(syms)} position(s), nothing to do")
    return 0


# ---------- regular-session hand-off (called from ta_monitor.run_once) ----------
def handoff(broker, state, orders, now, sleep, events):
    """At the open: cancel every live tap-nx order so sync_protection (stop re-placed, or market exit if breached) takes over."""
    nx = [o for o in orders if _cid(o).startswith(NX) and TB._v(o.status) in TB.LIVE]
    if not nx:
        return orders
    ok = TB.cancel_and_wait(broker, nx, sleep)
    for o in nx:
        events.append(f"{o.symbol}: market open, cancelled the off-hours exit order {str(o.id)[:8]}; regular stop handling takes over" if ok
                      else f"{o.symbol}: market open but the off-hours exit order {str(o.id)[:8]} could not be cancelled yet (retry next run)")
    return TB.open_orders(broker)


def after_sync(sym, rec, ev, now):
    """After sync_protection in a regular session: clear rec["offhours_exit"] once the stop is back (or the market exit went out)."""
    if not rec.get("offhours_exit") or (rec.get("status") == "active" and not rec.get("placed")):
        return ev
    rec.pop("offhours_exit")
    rec.pop("offhours_note", None)
    msg = "recovered before the open" if rec.get("status") == "active" else "still through the stop at the open, regular market exit sent"
    _log(rec, now, f"off-hours exit order cancelled, {msg}")
    return f"{ev} [{msg}]" if ev else f"{sym}: {msg}"
