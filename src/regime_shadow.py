"""Regime SHADOWS: two simulated $25,000 books, regime-etf (SPY + QQQ) and regime-crypto (BTC/USD + ETH/USD).
NO ORDERS are ever placed, no trading endpoint and no broker trading client is used: only read-only Alpaca daily-bar MARKET DATA.

    cd src && python regime_shadow.py                # catch up every completed bar since the last run (safe to run twice or late)
    cd src && python regime_shadow.py --replay       # (re)build the labelled REPLAY block (a backtest, descriptive only, tunes nothing)
    cd src && python regime_shadow.py --state /tmp/x.json   # use another state file (dry runs)

Rules: regime_core.py (classifier) and regime_engine.py (fills, stops, brake, sizing). Decisions use bar t's close, fills are at bar t+1's open.
regime-etf follows the TikTok "One-Person AI Hedge Fund" prompt (@wavaai.feeds) as a rule-based stand-in; regime-crypto follows the "24/7
autonomous crypto agent" prompt, with its LLM judge ("Jev") and AgentKit NOT used. Nothing self-rewrites or self-improves.
Go-live is the first bar after the day the accounts were created; nothing before it is in the account. A halted account stays halted until
someone sets "reset_halt": true on it in the JSON. Output: agent_memory/regime_shadow.json, shaped like finrl_shadow.json (accounts{...}).
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import regime_core as RC
import regime_engine as RE

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "agent_memory" / "regime_shadow.json"
LABEL = "shadow · simulated $25k, no orders"
SHOWN = 300
HIST_KEEP = 800
ACCOUNTS = {
    "regime-etf": {"kind": "etf", "fetch_from": "2014-06-01", "replay_from": "2016-01-04",
                   "rule": ("Regime-switching SPY/QQQ (50% sleeve each): calm trend-follow (SMA50 side, 3xATR trailing stop), ranging Bollinger(20,2) "
                            "to the middle band (2xATR stop), nervous = half risk with 1.5x wider stops, free_fall = no new entries; risk 1% of equity "
                            "per trade; 15% drawdown brake halts the account, 3% day loss blocks next-bar entries; decided on the close, filled at the "
                            "next open, 1 bp per side. Rule-based stand-in for the TikTok 'One-Person AI Hedge Fund' prompt."),
                   "name": "Regime ETF (shadow)"},
    "regime-crypto": {"kind": "crypto", "fetch_from": "2020-01-01", "replay_from": "2021-01-01",
                      "rule": ("Regime-switching BTC/ETH (50% sleeve each): trending/mean_reverting/high_vol/crisis from the same classifier, setup quality "
                               ">= 2 of 3, quarter-Kelly per regime after 20 own trades (else 10% of the sleeve), 2.5xATR stop, 20-bar limit, crisis closes "
                               "everything; 15% drawdown brake, 3% day-loss rule; decided on the close, filled at the next open, 10 bp per side. "
                               "Rule-based stand-in for the TikTok '24/7 autonomous crypto agent' prompt (no LLM, no AgentKit)."),
                      "name": "Regime crypto (shadow)"},
}


# ------------------------------------------------------------------ data
def load_frames(kind, now, fetch, start):
    """{symbol: features frame} of COMPLETED bars only. fetch(symbol, start) -> daily bars (tests inject synthetic ones)."""
    crypto = RE.CFG[kind]["crypto"]
    out = {}
    for s in RE.CFG[kind]["symbols"]:
        df = fetch(s, start)
        if df is None or df.empty:
            continue
        df = df[[RC.bar_complete(d, crypto, now) for d in df.index]]
        if len(df):
            out[s] = RC.features(df)
    return out


def rows_at(frames, day):
    bars, feats = {}, {}
    for s, f in frames.items():
        if day in f.index:
            r = f.loc[day]
            bars[s] = {k: float(r[k]) for k in ("open", "high", "low", "close", "volume")}
            feats[s] = {k: (None if r[k] is None or (isinstance(r[k], float) and r[k] != r[k]) else r[k]) for k in
                        ("close", "volume", "sma20", "sma50", "sma200", "bb_up", "bb_lo", "atr", "adx", "ret20", "vavg20", "regime")}
    return bars, feats


def advance(eng, kind, frames, go_live):
    """Process every bar date > the last processed one and >= go_live, oldest first. Returns how many dates were processed."""
    days = sorted({d for f in frames.values() for d in f.index if d >= go_live and (eng["last_date"] is None or d > eng["last_date"])})
    for d in days:
        bars, feats = rows_at(frames, d)
        RE.step_date(eng, kind, d, bars, feats)
    return len(days)


# ------------------------------------------------------------------ account JSON (finrl_shadow.json shape)
def _epoch(day, hh=16):
    from zoneinfo import ZoneInfo
    y, m, d = map(int, day.split("-"))
    return int(datetime(y, m, d, hh, 0, tzinfo=ZoneInfo("America/New_York")).timestamp())


def build_account(name, eng, frames, go_live, now):
    cfg = ACCOUNTS[name]
    eq = round(RE.equity_of(eng), 2)
    cal, prev = [], RE.START_EQ
    for d, e in eng["equity_hist"][-HIST_KEEP:]:
        cal.append({"date": d, "pl": round(e - prev, 2), "pct": round((e / prev - 1) * 100, 2) if prev else 0.0, "equity": e})
        prev = e
    last_eq = cal[-2]["equity"] if len(cal) > 1 else RE.START_EQ
    pos, opens, unreal, invested = [], [], 0.0, 0.0
    for s, p in eng["pos"].items():
        px = eng["last_px"].get(s, p["entry_px"])
        pl, n = p["qty"] * (px - p["entry_px"]), abs(p["qty"]) * p["entry_px"]
        unreal += pl
        invested += abs(p["qty"]) * px
        side = "long" if p["qty"] > 0 else "short"
        pos.append({"symbol": s, "side": side, "notional": round(n, 2), "entry_px": round(p["entry_px"], 4), "price": px,
                    "value": round(p["qty"] * px, 2), "pl": round(pl, 2), "pl_pct": round(pl / n * 100, 3) if n else 0.0,
                    "shares": round(p["qty"], 6), "stop": round(p["stop"], 4), "regime": p["regime"], "bars": p["bars"]})
        opens.append({"id": f"{s}|{p['entry_date']}|open", "symbol": s, "side": side, "status": "open", "entry_date": p["entry_date"],
                      "entry_px": round(p["entry_px"], 4), "exit_date": None, "exit_px": None, "last_px": px, "notional": round(n, 2),
                      "pl": round(pl, 2), "pct": round(pl / n * 100, 3) if n else 0.0, "headline": f"{p['mode']} · stop {p['stop']:.2f}"})
    closed = [{"id": f"{t['symbol']}|{t['exit_date']}|{k}", "status": "closed", "signal_date": t["exit_date"], "last_px": t["exit_px"],
               "headline": f"{t['mode']} · exit: {t['reason']}", **{x: t[x] for x in ("symbol", "side", "entry_date", "entry_px", "exit_date",
                                                                                    "exit_px", "notional", "pl", "pct", "regime")}}
              for k, t in enumerate(eng["closed"])][::-1]
    realized = sum(t["pl"] for t in eng["closed"])
    rows, bal = [], RE.START_EQ
    for t in eng["closed"]:
        rows.append({"time": f"{t['exit_date']} 00:00:00", "balance_before": round(bal, 2), "balance_after": round(bal + t["pl"], 2),
                     "realized_pnl": t["pl"], "action": f"Close {t['side']} {t['symbol']} at {t['exit_px']} ({t['reason']}; entered {t['entry_date']} at {t['entry_px']})"})
        bal += t["pl"]
    rows.reverse()
    hist = [[_epoch(d), e] for d, e in eng["equity_hist"]]
    wins = sum(1 for t in eng["closed"] if t["pl"] > 0)
    reg = {}
    for s, f in frames.items():
        r = f.iloc[-1]
        reg[s] = {"label": r["regime"] if isinstance(r["regime"], str) else None, "raw": r["raw"] if isinstance(r["raw"], str) else None,
                  "why": r["why"], "asof": f.index[-1]}
    line = " | ".join(f"{s} {v['why']}" for s, v in reg.items())
    return {"variant": name, "rule": cfg["rule"], "name": cfg["name"], "label": LABEL, "mode": "shadow", "started": go_live, "start_equity": RE.START_EQ,
            "equity": eq, "last_equity": last_eq, "cash": round(eng["cash"], 2), "invested": round(invested, 2), "realized": round(realized, 2),
            "unrealized": round(unreal, 2), "regime": reg, "regime_line": line, "positions": pos, "calendar": cal,
            "history": {"ALL": hist[-HIST_KEEP:], "1M": hist[-30:], "1W": hist[-7:], "1D": hist[-2:]},
            "balance_history": {"rows": rows[:SHOWN], "realized": round(realized, 2), "unrealized": round(unreal, 2), "equity": eq,
                                "available": round(eng["cash"], 2), "margin": round(invested, 2), "start_balance": RE.START_EQ},
            "n_trades": len(opens) + len(closed), "n_closed": len(closed), "n_open": len(opens), "win_rate": round(wins / len(closed), 4) if closed else None,
            "trades": opens + closed[:SHOWN], "trades_shown": SHOWN, "halted": eng["halted"], "halt_reason": eng["halt_reason"],
            "reset_halt": False, "pending": eng["pending"], "total_fees": round(eng["fees"], 2), "asof": eng["last_date"],
            "generated": datetime.fromtimestamp(_epoch(cal[-1]["date"]), timezone.utc).isoformat() if cal else None}


# ------------------------------------------------------------------ live step
def new_state(go_live):
    return {"label": LABEL, "kind": "regime-shadow", "go_live": go_live, "started": go_live, "asof": None, "start_equity": RE.START_EQ, "built": None,
            "execution": "decide on the close of bar t, fill at the open of bar t+1", "accounts": {}, "replay": {}}


def _content(state):
    return json.dumps({k: v for k, v in state.items() if k != "built"}, sort_keys=True, default=str)


def run_live(state, now, fetch, go_live=None):
    """Catch both accounts up to the last completed bar. Mutates and returns state; `built` moves only when the content changed."""
    before = _content(state)
    if not state.get("go_live"):
        state.update(new_state(go_live or str((now.astimezone(RC.NY) + timedelta(days=1)).date())) | {"replay": state.get("replay", {})})
    gl = state["go_live"]
    for name, cfg in ACCOUNTS.items():
        acct = state["accounts"].get(name)
        eng = acct["_engine"] if acct else RE.new_engine()
        if acct and acct.get("reset_halt") and eng["halted"]:
            RE.reset_halt(eng)
        frames = load_frames(cfg["kind"], now, fetch, cfg["fetch_from"])
        advance(eng, cfg["kind"], frames, gl)
        if frames:
            state["accounts"][name] = build_account(name, eng, frames, gl, now) | {"_engine": eng}
    asofs = [a["asof"] for a in state["accounts"].values() if a.get("asof")]
    state["asof"] = max(asofs) if asofs else None
    if _content(state) != before:
        state["built"] = now.astimezone(timezone.utc).isoformat(timespec="seconds")
    return state


# ------------------------------------------------------------------ replay (a backtest: labelled, descriptive, never used to tune)
def _slice(hist, a, b):
    """Equity points from the last point before `a` (the base) through `b` (None = end)."""
    i = max([k for k, (d, _) in enumerate(hist) if d < a] or [0])
    return [h for h in hist[i:] if b is None or h[0] <= b]


def _pack(m):
    return {k: (None if v is None else round(v, 4) if isinstance(v, float) else v) for k, v in m.items()}


def replay_one(name, now, fetch, frames=None):
    cfg = ACCOUNTS[name]
    kind, ppy = cfg["kind"], 365 if RE.CFG[cfg["kind"]]["crypto"] else 252
    frames = frames or load_frames(kind, now, fetch, cfg["fetch_from"])
    days = sorted({d for f in frames.values() for d in f.index if d >= cfg["replay_from"]})
    runs = {}
    for mult in (1.0, 2.0):
        eng = RE.new_engine()
        eng["cost_mult"] = mult
        for d in days:
            RE.step_date(eng, kind, d, *rows_at_day(frames, d))
        runs[mult] = eng
    syms = list(frames)
    cost = RE.CFG[kind]["cost"]
    base = {s: float(frames[s].loc[days[0], "close"]) for s in syms}
    bh = [[d, RE.START_EQ * (1 - cost) * sum(float(frames[s].loc[d, "close"]) / base[s] for s in syms if d in frames[s].index) / len(syms)] for d in days]
    if kind == "etf":
        periods = [("2016-2020", cfg["replay_from"], "2020-12-31"), ("2021-latest", "2021-01-01", None)]
    else:
        periods = [(str(y), f"{y}-01-01", f"{y}-12-31") for y in range(int(days[0][:4]), int(days[-1][:4]) + 1)]
    periods = [("full", days[0], None)] + periods

    def table(hist):
        return {lab: _pack(RE.perf(_slice(hist, a, b), ppy)) for lab, a, b in periods}
    e1, e2 = runs[1.0], runs[2.0]
    contrib = {}
    for t in e1["closed"]:
        c = contrib.setdefault(t["regime"], {"trades": 0, "wins": 0, "pl": 0.0})
        c["trades"] += 1
        c["wins"] += t["pl"] > 0
        c["pl"] += t["pl"]
    for s, p in e1["pos"].items():
        c = contrib.setdefault(p["regime"], {"trades": 0, "wins": 0, "pl": 0.0})
        c["pl"] += p["qty"] * (e1["last_px"][s] - p["entry_px"])
    tot = sum(v["pl"] for v in contrib.values()) or 1.0
    contrib = {k: {"trades": v["trades"], "win_rate": round(v["wins"] / v["trades"], 3) if v["trades"] else None, "pl": round(v["pl"], 2),
                   "share_of_total_pl": round(v["pl"] / tot, 3)} for k, v in sorted(contrib.items())}
    tir = {s: {k: round(v / sum(d.values()), 4) for k, v in sorted(d.items())} for s, d in e1["regime_days"].items() for d in [e1["regime_days"][s]]}
    month_end = lambda h: [x for i, x in enumerate(h) if i == len(h) - 1 or h[i + 1][0][:7] != x[0][:7]]
    return {"label": "REPLAY, a backtest (NOT live results, not the shadow account): the same rules run over all history available, decided on "
                     "the close and filled at the next open; descriptive only, no parameter was tuned on it.",
            "first_bar": days[0], "last_bar": days[-1], "start_equity": RE.START_EQ, "cost_per_side": cost, "bars": len(days),
            "symbols": syms, "buy_and_hold": "equal-weight, bought at the first bar's close, one entry cost, never rebalanced",
            "costs_1x": {"strategy": table(e1["equity_hist"]), "buy_and_hold": table(bh), "trades": len(e1["closed"]) + len(e1["pos"]),
                         "total_fees": round(e1["fees"], 2)},
            "costs_2x": {"strategy": table(e2["equity_hist"]), "trades": len(e2["closed"]) + len(e2["pos"]), "total_fees": round(e2["fees"], 2)},
            "regime_contribution_1x": contrib, "time_in_regime": tir,
            "halted": {"share_of_days": round(e1["halted_days"] / max(1, e1["days"]), 4), "days": e1["halted_days"], "reason": e1["halt_reason"],
                       "share_of_days_2x": round(e2["halted_days"] / max(1, e2["days"]), 4)},
            "equity_month_end": {"strategy_1x": month_end(e1["equity_hist"]), "buy_and_hold": [[d, round(v, 2)] for d, v in month_end(bh)]}}


def rows_at_day(frames, d):
    return rows_at(frames, d)


# ------------------------------------------------------------------ CLI
def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--replay", action="store_true", help="(re)build the replay blocks instead of stepping the live accounts")
    ap.add_argument("--state", default=None, help="state file (default agent_memory/regime_shadow.json)")
    ap.add_argument("--go-live", default=None, help="first bar date of a NEW state (default: tomorrow, New York)")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    path = Path(a.state) if a.state else STATE
    state = json.loads(path.read_text()) if path.exists() else {}
    now = datetime.now(timezone.utc)
    fetch = lambda s, start: RC.fetch_daily(s, start, now)
    if a.replay:
        state.setdefault("replay", {})
        frames_cache = {}
        for name in ACCOUNTS:
            state["replay"][name] = replay_one(name, now, fetch)
            r = state["replay"][name]
            print(name, r["first_bar"], "->", r["last_bar"], json.dumps(r["costs_1x"]["strategy"]["full"]), "halted", r["halted"]["share_of_days"])
        if not state.get("go_live"):
            state = run_live(state, now, fetch, a.go_live)
    else:
        state = run_live(state, now, fetch, a.go_live)
        for n, ac in state["accounts"].items():
            print(f"{n}: equity ${ac['equity']:,.2f} asof {ac['asof']} halted={ac['halted']} | {ac['regime_line']}")
    if not a.dry_run:
        path.write_text(json.dumps(state, indent=1, ensure_ascii=False, default=str) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
