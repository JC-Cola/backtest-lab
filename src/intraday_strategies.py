"""Strategy registry + attribution for the Intraday Alpaca account (key ALPACA_INTRADAY_*, Lab live key 'id').

The account is one $25k paper account that can host several strategies. config/intraday_strategies.json lists them
(status live / paper-test / retired; append a line to add one). Every order the account sends carries a client_order_id
starting with its strategy's `order_prefix` (live_noise.py: "noise-<SYM>-..."), which is how fills are attributed.

Attribution of a closed trade (a balance-history ledger row, optionally carrying the closing fill's `order_id`):
  1. order_id -> client_order_id (cids map) -> the strategy whose order_prefix it starts with
  2. client_order_id known but no prefix matches -> "Unattributed" (e.g. a manual order)
  3. no client_order_id known -> the strategy whose symbol list holds the row's symbol (only if exactly one does)
  4. otherwise "Unattributed"
The Unattributed row carries whatever is left, so the strategy rows always sum to the account total.
The same rules are mirrored in report/lab_template.html (attribute()); tests/test_intraday_strategies.py checks parity.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

REGISTRY = Path(__file__).resolve().parent.parent / "config" / "intraday_strategies.json"
STATUSES = ("live", "paper-test", "retired")
UNATTRIBUTED = {"id": "unattributed", "name": "Unattributed", "symbols": [], "status": "", "since": "", "order_prefix": "",
                "describe": "Trades that match no strategy in config/intraday_strategies.json."}
ACCOUNT_LABEL = "Intraday"


def load_registry(path=None):
    """The validated list of strategy dicts. Raises ValueError on a malformed file; a missing file is an empty registry."""
    p = Path(path) if path else REGISTRY
    if not p.exists():
        return []
    data = json.loads(p.read_text())
    if not isinstance(data, list):
        raise ValueError("registry must be a JSON list")
    seen, out = set(), []
    for s in data:
        for k in ("id", "name", "symbols", "status", "order_prefix"):
            if k not in s:
                raise ValueError(f"strategy {s.get('id', '?')}: missing '{k}'")
        if s["status"] not in STATUSES:
            raise ValueError(f"strategy {s['id']}: status must be one of {STATUSES}")
        if s["id"] in seen or s["id"] == UNATTRIBUTED["id"]:
            raise ValueError(f"duplicate or reserved id {s['id']}")
        seen.add(s["id"])
        out.append({"since": "", "describe": "", **s, "symbols": [x.upper() for x in s["symbols"]]})
    return out


def label(strategy):
    """'Intraday · Noise band' (Telegram / report heading for one strategy)."""
    return f"{ACCOUNT_LABEL} · {strategy['name']}" if strategy else ACCOUNT_LABEL


def _norm(sym):
    return str(sym or "").replace("/", "").upper()


def match(registry, client_order_id=None, symbol=None):
    """Strategy dict for an order, or None (= Unattributed). See the module docstring for the rules."""
    cid = client_order_id or ""
    if cid:
        for s in registry:
            if s["order_prefix"] and cid.startswith(s["order_prefix"]):
                return s
        return None
    sym = _norm(symbol)
    owners = [s for s in registry if sym and sym in [_norm(x) for x in s["symbols"]]]
    return owners[0] if len(owners) == 1 else None


def row_symbol(row):
    """Symbol of a ledger row ('Close long position for symbol SPY at price ...')."""
    m = re.search(r"for symbol (\S+)", row.get("action", ""))
    return m.group(1) if m else ""


def attribute(rows, positions, registry, cids=None, orders=None):
    """Per-strategy table for the Intraday account.

    rows: balance-history ledger rows ({realized_pnl, action, order_id?}); positions: [{symbol, qty, pl, ...}];
    cids: {order_id: client_order_id}; orders: recent orders [{symbol, client_order_id?}] newest first, used to
    pick the owner of an open position when several strategies share its symbol.
    Returns {"rows": [one dict per registry strategy + Unattributed], "total": {...}} with keys
    id, name, status, symbols, since, describe, trades, realized, wins, win_rate (None when no trades), open (list of
    {symbol, qty}), plus per row 'tags' (list of strategy ids parallel to `rows` input) as top-level "row_ids"."""
    cids = cids or {}
    by_id = {s["id"]: dict(s, trades=0, realized=0.0, wins=0, open=[]) for s in registry}
    by_id[UNATTRIBUTED["id"]] = dict(UNATTRIBUTED, trades=0, realized=0.0, wins=0, open=[])
    row_ids = []
    for r in rows:
        s = match(registry, cids.get(r.get("order_id")) if r.get("order_id") else None, row_symbol(r))
        sid = s["id"] if s else UNATTRIBUTED["id"]
        row_ids.append(sid)
        t = by_id[sid]
        t["trades"] += 1
        t["realized"] = round(t["realized"] + float(r["realized_pnl"]), 2)
        t["wins"] += 1 if float(r["realized_pnl"]) > 0 else 0
    for p in positions or []:
        if abs(float(p.get("qty") or 0)) < 1e-12:
            continue
        sym = _norm(p["symbol"])
        owners = [s for s in registry if sym in [_norm(x) for x in s["symbols"]]]
        s = owners[0] if len(owners) == 1 else None
        if len(owners) > 1:   # shared symbol: the newest order on it that carries a known prefix decides
            for o in orders or []:
                if _norm(o.get("symbol")) == sym and o.get("client_order_id"):
                    s = match(registry, o["client_order_id"])
                    break
        by_id[s["id"] if s else UNATTRIBUTED["id"]]["open"].append({"symbol": p["symbol"], "qty": float(p["qty"])})
    out = list(by_id.values())
    for t in out:
        t["win_rate"] = t["wins"] / t["trades"] if t["trades"] else None
    total = {"id": "all", "name": "All strategies", "trades": sum(t["trades"] for t in out),
             "realized": round(sum(t["realized"] for t in out), 2), "wins": sum(t["wins"] for t in out),
             "open": [o for t in out for o in t["open"]]}
    total["win_rate"] = total["wins"] / total["trades"] if total["trades"] else None
    return {"rows": out, "total": total, "row_ids": row_ids}


def visible(att):
    """Rows worth showing: every registry strategy, Unattributed only when it holds something."""
    return [t for t in att["rows"] if t["id"] != UNATTRIBUTED["id"] or t["trades"] or t["open"]]


def open_text(t):
    """'SPY +17' / 'flat'."""
    if not t["open"]:
        return "flat"
    return ", ".join(f"{o['symbol']} {o['qty']:+g}" for o in t["open"])


def money(x):
    return ("+" if x >= 0 else "-") + f"${abs(x):,.2f}"


def table_md(att):
    """Markdown table for the daily report."""
    lines = ["| Strategy | Status | Symbols | Since | Trades | Realized P/L | Win rate | Open |", "|---|---|---|---|---|---|---|---|"]
    for t in visible(att):
        wr = f"{t['win_rate'] * 100:.0f}%" if t["win_rate"] is not None else "n/a"
        lines.append(f"| {t['name']} | {t['status'] or 'n/a'} | {'+'.join(t['symbols']) or 'n/a'} | {t['since'] or 'n/a'} | {t['trades']} | "
                     f"{money(t['realized'])} | {wr} | {open_text(t)} |")
    T = att["total"]
    wr = f"{T['win_rate'] * 100:.0f}%" if T["win_rate"] is not None else "n/a"
    lines.append(f"| **All strategies** | | | | {T['trades']} | {money(T['realized'])} | {wr} | {open_text(T)} |")
    return "\n".join(lines)
