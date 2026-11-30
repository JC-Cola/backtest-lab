"""Simulated $25,000 accounts for the News trader shadow test: NO orders are ever placed.

    python news_account.py [--asof YYYY-MM-DD] [--dry-run]

One account per (rule, hold): momentum/reversal/llm x 1d/5d, each starting at START on news_shadow's "started" date. The
trades are the ones agent_memory/news_shadow.json already records (entry at the open of the session after the signal, exit
at the open `hold` sessions later); this module only sizes them in dollars and marks them to market.

Sizing (fully invested, no leverage, dollar notional, shorts allowed): on each entry date the variant's trades entering that
day share a budget of start-of-day equity x BUDGET[hold] (1.0 for 1d, 0.2 for 5d, so five overlapping days of 5d trades are
about 100%), split equally, each capped at MAX_POS of start-of-day equity. Cost: COST per side on the entry notional, so a
closed trade's dollar P&L is exactly notional x its recorded pnl_pct. Open trades are marked at the daily close (entry cost
already paid); closed ones are realized at the recorded exit price. Day P&L = change of the day's closing equity, so the
calendar of any month adds up to the balance change. Output: agent_memory/news_account.json.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, time, timedelta, timezone

START = 25_000.0
BUDGET = {1: 1.0, 5: 0.2}   # share of start-of-day equity a day's entries may use, by holding time
MAX_POS = 0.20              # cap per trade, share of start-of-day equity
COST = 0.0005               # per side, on the entry notional (same as news_shadow)
RULES = ("momentum", "reversal", "llm")
HOLDS = (1, 5)
LABEL = "shadow · simulated $25k, no orders"
MARKET = "SPY"


def variants():
    return [(r, h) for r in RULES for h in HOLDS]


def vname(rule, hold):
    return f"{rule}-{hold}d"


def _r2(x):
    return round(x + 0.0, 2)


def _ny_epoch(d, hh=16, mm=0):
    from zoneinfo import ZoneInfo
    return int(datetime.combine(date.fromisoformat(d), time(hh, mm), ZoneInfo("America/New_York")).astimezone(timezone.utc).timestamp())


def size_day(equity, hold, n):
    """Dollar notional of each of `n` trades entering one day, given start-of-day equity: equal split of the day's budget, capped."""
    if n <= 0 or equity <= 0:
        return 0.0
    return min(equity * BUDGET[hold] / n, equity * MAX_POS)


def trade_pl(side, notional, entry_px, px, closed):
    """Dollar P&L of one trade at price `px`: signed move on the notional, minus the entry cost, minus the exit cost once closed."""
    move = px / entry_px - 1
    return notional * (move if side == "long" else -move) - notional * COST * (2 if closed else 1)


def build_account(rule, hold, trades, bars, sessions, asof, start=START, headlines=None):
    """One account. trades: news_shadow trade dicts (any variant; filtered here). bars: {sym: [(date, open, close, vol)]}.
    sessions: sorted trading dates from the first day on, up to and including `asof`."""
    headlines = headlines or {}
    sessions = [d for d in sessions if d <= asof]
    mine = [t for t in trades if t.get("rule") == rule and t.get("hold") == hold and t.get("status") in ("open", "closed")
            and t.get("entry_date") and t["entry_date"] <= asof and t.get("entry_px")]
    mine.sort(key=lambda t: (t["entry_date"], t["symbol"], t["id"]))
    close = {s: {r[0]: r[2] for r in rows} for s, rows in bars.items()}

    def last_close(sym, day):   # the close on `day`, else the latest earlier one (a missing bar never invents a move)
        c = close.get(sym, {})
        if day in c:
            return c[day]
        prior = [d for d in c if d <= day]
        return c[max(prior)] if prior else None

    def is_closed(t, day):
        return t["status"] == "closed" and t["exit_date"] <= day and t.get("exit_px")

    eq_close = {}
    notionals = {}
    prev_eq = start
    for day in sessions:
        todays = [t for t in mine if t["entry_date"] == day]
        for t in todays:   # sized once, off the previous close's equity
            notionals[t["id"]] = size_day(prev_eq, hold, len(todays))
        realized = unreal = 0.0
        for t in mine:
            if t["entry_date"] > day:
                break
            n = notionals[t["id"]]
            if is_closed(t, day):
                realized += trade_pl(t["side"], n, t["entry_px"], t["exit_px"], True)
            else:
                px = last_close(t["symbol"], day)
                unreal += trade_pl(t["side"], n, t["entry_px"], px if px else t["entry_px"], False)
        eq_close[day] = start + realized + unreal
        prev_eq = eq_close[day]

    last_day = sessions[-1] if sessions else None
    eq_now = eq_close[last_day] if last_day else start
    # calendar: equity rounded to cents first, then differenced, so the days add up to the balance change exactly
    cal, prev = [], _r2(start)
    for day in sessions:
        e = _r2(eq_close[day])
        pl = _r2(e - prev)
        cal.append({"date": day, "pl": pl, "pct": round(pl / prev * 100, 2) if prev else 0.0, "equity": e})
        prev = e
    last_eq = cal[-2]["equity"] if len(cal) > 1 else _r2(start)

    out_trades, positions, realized, unreal, invested, net_mv = [], [], 0.0, 0.0, 0.0, 0.0
    for t in mine:
        n = notionals[t["id"]]
        closed = bool(last_day and is_closed(t, last_day))
        px = t["exit_px"] if closed else (last_close(t["symbol"], last_day) or t["entry_px"])
        pl = trade_pl(t["side"], n, t["entry_px"], px, closed)
        sign = 1 if t["side"] == "long" else -1
        if closed:
            realized += pl
        else:
            unreal += pl
            invested += n * px / t["entry_px"]
            net_mv += sign * n * px / t["entry_px"]
            positions.append({"symbol": t["symbol"], "side": t["side"], "notional": _r2(n), "entry_px": t["entry_px"], "price": px,
                              "value": _r2(n * px / t["entry_px"]), "pl": _r2(pl), "pl_pct": round(pl / n * 100, 3) if n else 0.0})
        out_trades.append({"id": t["id"], "symbol": t["symbol"], "side": t["side"], "status": "closed" if closed else "open",
                           "signal_date": t["signal_date"], "entry_date": t["entry_date"], "entry_px": t["entry_px"],
                           "exit_date": t["exit_date"] if closed else None, "exit_px": px if closed else None, "last_px": px,
                           "notional": _r2(n), "pl": _r2(pl), "pct": round(pl / n * 100, 3) if n else 0.0,
                           "headline": headlines.get(f"{t['symbol']}|{t['signal_date']}", "")})
    closed_t = sorted((x for x in out_trades if x["status"] == "closed"), key=lambda x: (x["exit_date"], x["id"]), reverse=True)
    open_t = sorted((x for x in out_trades if x["status"] == "open"), key=lambda x: (x["entry_date"], x["id"]), reverse=True)
    out_trades = open_t + closed_t   # open on top, then newest exit first

    rows, bal = [], start   # the ledger of closed trades, oldest first, newest shown first
    for x in sorted(closed_t, key=lambda x: (x["exit_date"], x["id"])):
        rows.append({"time": f"{x['exit_date']} 09:30:00", "balance_before": _r2(bal), "balance_after": _r2(bal + x["pl"]), "realized_pnl": x["pl"],
                     "action": f"Close {x['side']} position for symbol {x['symbol']} at price {x['exit_px']} (entered {x['entry_date']} at {x['entry_px']}, ${x['notional']:,.0f})"})
        bal += x["pl"]
    rows.reverse()
    hist = [[_ny_epoch(sessions[0], 9, 30), _r2(start)]] + [[_ny_epoch(c["date"]), c["equity"]] for c in cal] if cal else []
    history = {"ALL": hist, "1M": hist[-23:], "1W": hist[-6:], "1D": hist[-2:]}
    wins = sum(1 for x in closed_t if x["pl"] > 0)
    equity = _r2(eq_now)
    return {"variant": vname(rule, hold), "rule": rule, "hold": hold, "label": LABEL, "mode": "shadow", "start_equity": _r2(start), "equity": equity,
            "last_equity": last_eq, "cash": _r2(eq_now - net_mv), "invested": _r2(invested), "realized": _r2(realized), "unrealized": _r2(unreal),
            "positions": positions, "calendar": cal, "history": history,
            "balance_history": {"rows": rows, "realized": _r2(realized), "unrealized": _r2(unreal), "equity": equity,
                                "available": _r2(eq_now - net_mv), "margin": _r2(invested), "start_balance": _r2(start)},
            "n_trades": len(out_trades), "n_closed": len(closed_t), "n_open": len(open_t),
            "win_rate": round(wins / len(closed_t), 4) if closed_t else None, "trades": out_trades,
            "generated": datetime.fromtimestamp(_ny_epoch(last_day), timezone.utc).isoformat() if last_day else None}


def build(state, bars, asof, start=START):
    """All six accounts from the news_shadow state and daily bars. Pure. Empty state -> six untouched accounts."""
    started = (state or {}).get("started")
    trades = (state or {}).get("trades") or []
    heads = {s.get("id"): (s.get("headlines") or [""])[0] for s in (state or {}).get("shocks") or [] if isinstance(s, dict)}
    asof = str(asof)
    sessions = sorted({r[0] for r in bars.get(MARKET, []) if started and started <= r[0] <= asof})
    if started and not sessions:
        sessions = [started] if started <= asof else []
    accts = {vname(r, h): build_account(r, h, trades, bars, sessions, asof, start, heads) for r, h in variants()}
    return {"label": LABEL, "started": started, "asof": sessions[-1] if sessions else None, "start_equity": start,
            "built": datetime.now(timezone.utc).isoformat(timespec="seconds"), "accounts": accts}


def main(argv=None):
    import news_scan
    from report import MEM, NY
    ap = argparse.ArgumentParser()
    ap.add_argument("--asof", help="treat this date as 'today' (YYYY-MM-DD)")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    state = json.loads((MEM / "news_shadow.json").read_text()) if (MEM / "news_shadow.json").exists() else {}
    now = datetime.now(NY)
    today = date.fromisoformat(a.asof) if a.asof else now.date()
    if not a.asof and now.time() < time(16, 15):
        today -= timedelta(days=1)
    if not state.get("started"):
        print("news_account: no news_shadow state yet; nothing to account")
        return 0
    syms = sorted({t["symbol"] for t in state.get("trades", [])} | {MARKET})
    try:
        bars = news_scan.fetch_bars(syms, date.fromisoformat(state["started"]) - timedelta(days=5), today)
    except Exception as ex:
        print(f"news_account: price bars unavailable ({type(ex).__name__}: {str(ex)[:80]})", file=sys.stderr)
        return 0
    res = build(state, bars, str(today))
    for k, v in res["accounts"].items():
        print(f"{k:13s} equity ${v['equity']:>10,.2f}  realized {v['realized']:+9.2f}  open {v['n_open']:3d}  closed {v['n_closed']:3d}")
    if not a.dry_run:
        (MEM / "news_account.json").write_text(json.dumps(res, indent=1, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
