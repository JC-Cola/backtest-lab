"""Live dashboard snapshot (contract v1): LiveState tracks what the bot is doing, build_snapshot() renders it as the JSON
object pushed to Supabase `meme_put`. Pure (no I/O). PAPER ONLY. All money is SOL, all times ISO-8601 UTC."""
from __future__ import annotations

from .broker import Ledger, iso
from .xbuzz import chip as xchip

V = 1
MAX_RECENT, MAX_EVENTS, MAX_TICKER, MAX_REJECT_KEYS = 30, 20, 12, 40

REASONS = {
    "creator_holds_gt_limit": "dev holds too much", "top10_holders_gt_limit": "top holders too concentrated",
    "mint_authority": "mint authority enabled", "freeze_authority": "freeze authority enabled", "rugged": "flagged as rugged",
    "rugcheck_error": "RugCheck unavailable", "rugcheck_incomplete": "RugCheck data incomplete", "stale_feed": "launch older than the feed showed", "overextended": "already past the max multiple", "rugcheck_queue_full": "RugCheck queue full", "entry_cutoff": "entry window closed",
    "skip_max_open": "max positions open", "skip_low_sol": "not enough SOL in the coin", "skip_too_late": "price already climbed too far", "skip_cold_market": "market not hot", "cold_market": "market not hot", "skip_no_cash": "not enough cash", "skip_already_open": "already holding",
    "cancel_gone": "curve gone", "cancel_complete": "already graduated", "cancel_anomaly": "curve anomaly",
    "cancel_nofill": "no fill", "cancel_rpc": "RPC error",
}


def reason_text(reason: str) -> str:
    return REASONS.get(reason) or reason.removeprefix("risk:").replace("_", " ")


def sell_sub(reason: str, pnl_pct: float) -> str:
    p = f"{pnl_pct:+.0f}%"
    return {"take_profit": f"took profit at {p}", "stop_loss": f"stopped out at {p}", "trailing_stop": f"fell back from its peak, sold at {p}", "time_stop": f"time stop at {p}",
            "graduated": f"graduated, sold at {p}", "stopped": f"session stopped at {p}", "session_end": f"session ended at {p}",
            "account_gone": f"account gone, sold at {p}"}.get(reason, f"{reason} at {p}")


def dev_pct(v) -> str:
    """'12%', '0.4%', '0%': a tiny holding must not read as zero when it is the reason for a skip."""
    v = float(v)
    return f"{v:.0f}%" if v == 0 or v >= 1 else "<0.1%" if v < 0.1 else f"{v:.1f}%"


def reject_note(reason: str, m: dict) -> str:
    if reason == "creator_holds_gt_limit" and "creator_pct" in m:
        return f"skipped · dev held {dev_pct(m['creator_pct'])}"
    if reason == "top10_holders_gt_limit" and "top10_pct" in m:
        return f"skipped · top10 held {float(m['top10_pct']):.0f}%"
    return f"skipped · {reason_text(reason)}"


def rug_chips(ok: bool, reason: str, m: dict, rc: dict) -> list[dict]:
    chips = []
    if "creator_pct" in m:
        chips.append({"text": f"dev {dev_pct(m['creator_pct'])}", "ok": float(m["creator_pct"]) <= rc["max_creator_pct"]})
    if "top10_pct" in m:
        chips.append({"text": f"top10 {float(m['top10_pct']):.0f}%", "ok": float(m["top10_pct"]) <= rc["max_top10_pct_ex_curve"]})
    if ok:
        chips += [{"text": "no mint auth", "ok": True}, {"text": "no freeze auth", "ok": True}]
    elif reason == "mint_authority":
        chips.append({"text": "mint auth", "ok": False})
    elif reason == "freeze_authority":
        chips.append({"text": "freeze auth", "ok": False})
    elif reason == "rugged" or reason.startswith("risk:"):
        chips.append({"text": reason.removeprefix("risk:")[:32], "ok": False})
    return chips


class LiveState:
    """Mutable view of the session for the dashboard. The Bot calls the hooks below as things happen."""

    def __init__(self, ledger: Ledger, cfg: dict, minutes: float, started_at: float, ends_at: float):
        self.ledger, self.rc, self.scfg = ledger, cfg["rugcheck"], cfg["strategy"]
        self.minutes, self.started_at, self.ends_at = minutes, started_at, ends_at
        self.sol_usd: float | None = None
        self.session_trades, self.session_pnl = 0, 0.0
        self.recent: list[dict] = ledger.recent   # shared with the ledger so it is saved and survives sessions
        self.events: list[dict] = []
        self.working: dict | None = None
        self.after5: dict[str, float] = {}
        self.xbuzz: dict[str, dict] = {}         # X buzz shadow results by mint
        self.learning: dict = {"version": 0, "status": "baseline (no learned params yet)", "updated_at": None, "changes": ""}

    # ---- helpers --------------------------------------------------------------------------------------------
    def _w(self, mint: str) -> dict | None:
        return self.working if self.working and self.working["mint"] == mint else None

    def _event(self, kind: str, symbol: str, text: str, sub: str, pnl_sol: float, now: float) -> None:
        self.ledger.event_seq += 1
        self.events.insert(0, {"id": self.ledger.event_seq, "at": iso(now), "kind": kind, "symbol": symbol, "text": text,
                               "sub": sub, "pnl_sol": round(pnl_sol, 6)})
        del self.events[MAX_EVENTS:]

    def _recent(self, entry: dict) -> None:
        self.recent.insert(0, entry)
        del self.recent[MAX_RECENT:]

    def _reject(self, mint: str, symbol: str, reason: str, note: str, now: float) -> None:
        self._recent({"kind": "reject", "symbol": symbol, "mint": mint, "reason": reason, "at": iso(now), "note": note,
                      "after_5m_pct": self.after5.pop(mint, None)})

    # ---- hooks ----------------------------------------------------------------------------------------------
    def candidate_found(self, mint: str, symbol: str, age_s: float, mcap_sol: float, mult: float, real_sol: float) -> None:
        self.working = {"mint": mint, "symbol": symbol, "age_s": int(age_s), "mcap_sol": round(mcap_sol, 2), "mcap_mult": round(mult, 3),
                        "real_sol": round(real_sol, 2), "rug": {"state": "pending", "detail": "queued", "chips": []},
                        "buy": {"state": "pending", "detail": ""}, "exit": {"state": "pending", "detail": ""}}

    def rug_active(self, mint: str) -> None:
        w = self._w(mint)
        if w:
            w["rug"] = {"state": "active", "detail": "checking RugCheck", "chips": []}

    def rug_result(self, mint: str, symbol: str, ok: bool, reason: str, metrics: dict, now: float) -> None:
        w = self._w(mint)
        if w:
            w["rug"] = {"state": "ok" if ok else "fail", "detail": "" if ok else reason_text(reason),
                        "chips": rug_chips(ok, reason, metrics, self.rc)}
            if not ok:
                w["buy"] = {"state": "skip", "detail": reason_text(reason)}
                w["exit"] = {"state": "skip", "detail": ""}
        if not ok:
            self._reject(mint, symbol, reason, reject_note(reason, metrics), now)

    def entry_skipped(self, mint: str, symbol: str, outcome: str, now: float) -> None:
        w = self._w(mint)
        if w:
            w["buy"] = {"state": "skip", "detail": reason_text(outcome)}
            w["exit"] = {"state": "skip", "detail": ""}
        self._reject(mint, symbol, outcome, f"skipped · {reason_text(outcome)}", now)

    def entered(self, mint: str, symbol: str, size_sol: float, mcap_sol: float, now: float) -> None:
        w = self._w(mint)
        if w:
            w["buy"] = {"state": "ok", "detail": f"{size_sol:g} SOL at mc {mcap_sol:.0f} SOL"}
            w["exit"] = {"state": "active", "detail": ""}
        self._event("buy", symbol, f"{symbol} bought · {size_sol:g} SOL", f"at mc {mcap_sol:.0f} SOL", 0.0, now)

    def sold(self, trade: dict, now: float) -> None:
        mint, sym, pnl, pct, reason = trade["mint"], trade["symbol"], trade["pnl_sol"], trade["pnl_pct"], trade["reason"]
        self.session_trades += 1
        self.session_pnl += pnl
        w = self._w(mint)
        if w:
            w["exit"] = {"state": "ok" if pnl >= 0 else "fail", "detail": f"sold {pct:+.0f}% · {sell_sub(reason, pct)}", "sold": True}
        self._recent({"kind": "trade", "symbol": sym, "mint": mint, "pnl_sol": round(pnl, 6), "pnl_pct": round(pct, 2), "reason": reason,
                      "at": iso(now), "note": f"bought · sold {pct:+.0f}%"})
        self._event("sell", sym, f"{sym} sold · {pnl:+.3f} SOL", sell_sub(reason, pct), pnl, now)

    def x_result(self, mint: str, res: dict) -> None:
        self.xbuzz[mint] = res
        if len(self.xbuzz) > 200:
            self.xbuzz.pop(next(iter(self.xbuzz)))
        if res.get("status") == "ok":
            for r in self.recent:
                if r["kind"] == "trade" and r["mint"] == mint:
                    r["x_posts"] = res.get("posts", 0)
                    break

    def after_5m(self, mint: str, pct: float) -> None:
        """Shadow price of a candidate 5 min after it was found (relative to the price at detection)."""
        for r in self.recent:
            if r["kind"] == "reject" and r["mint"] == mint:
                r["after_5m_pct"] = round(pct, 1)
                return
        self.after5[mint] = round(pct, 1)


def _working(ls: LiveState, now: float) -> dict | None:
    w = ls.working
    if not w:
        return None
    pos = ls.ledger.positions.get(w["mint"])
    ex, buy, rug = w["exit"], w["buy"], w["rug"]
    if ex["state"] == "active" and pos is not None:
        pnl = (pos.last_price / pos.entry_price - 1.0) * 100.0 if pos.entry_price > 0 else 0.0
        ex = {"state": "active", "detail": f"{pnl:+.0f}% live · target +{ls.scfg['take_profit_pct']:.0f}%"}
    steps = [
        {"key": "found", "label": "Found on pump.fun", "state": "ok",
         "detail": f"new launch · {w['age_s']}s old · mc {w['mcap_sol']:.0f} SOL"},
        {"key": "rug", "label": "Rug check", "state": rug["state"], "detail": rug["detail"], "chips": rug["chips"]},
        {"key": "buy", "label": {"ok": "Bought", "skip": "Skipped"}.get(buy["state"], "Buy"), "state": buy["state"], "detail": buy["detail"]},
        {"key": "exit", "label": "Holding" if ex["state"] == "active" else "Sold" if ex.get("sold") else "Exit",
         "state": ex["state"], "detail": ex["detail"]},
    ]
    xc = xchip(ls.xbuzz.get(w["mint"]))
    if xc and buy["state"] == "ok":
        steps[2]["chips"] = [xc]
    return {"symbol": w["symbol"], "mint": w["mint"], "age_s": w["age_s"], "mcap_sol": w["mcap_sol"], "mcap_mult": w["mcap_mult"],
            "real_sol": w["real_sol"], "steps": steps}


def build_snapshot(ls: LiveState, tokens: list[dict], now: float) -> dict:
    """tokens: watched tokens as {symbol, mint, mult, created_at}. Returns the v1 snapshot."""
    L = ls.ledger
    eq = L.liq_equity()          # what the account would hold after selling everything now (dashboard headline)
    positions = [{"symbol": p.symbol, "mint": p.mint,
                  "pnl_pct": round((p.last_price / p.entry_price - 1.0) * 100.0 if p.entry_price > 0 else 0.0, 2),
                  "held_s": int(now - p.opened_at), "cost_sol": round(p.cost_sol, 6), "value_sol": round(p.liq_value if p.liq_value > 0 else p.tokens * p.last_price, 6),
                  "unobserved_s": int(now - p.last_seen) if p.last_seen else None}
                 for p in L.positions.values()]
    ticker = [{"symbol": t["symbol"], "mint": t["mint"], "mult": round(t["mult"], 3), "age_s": int(now - t["created_at"])}
              for t in sorted(tokens, key=lambda t: t["created_at"], reverse=True)[:MAX_TICKER]]
    rejects = dict(sorted(L.rejects.items(), key=lambda kv: -kv[1])[:MAX_REJECT_KEYS])
    c = L.counters
    return {
        "v": V, "at": iso(now), "paper": True,
        "session": {"n": L.sessions, "started_at": iso(ls.started_at), "ends_at": iso(ls.ends_at), "minutes": round(ls.minutes, 2),
                    "trades": ls.session_trades, "pnl_sol": round(ls.session_pnl, 6)},
        "account": {"start_usd": L.start_usd, "start_sol": L.start_bankroll, "equity_sol": round(eq, 6), "cash_sol": round(L.cash, 6),
                    "pnl_sol": round(eq - L.start_bankroll, 6), "mult": round(eq / L.start_bankroll, 4) if L.start_bankroll else 1.0,
                    "sol_usd": ls.sol_usd, "spot_equity_sol": round(L.equity(), 6)},
        "stats": {"trades": L.n_trades, "wins": L.n_wins, "win_rate": round(L.n_wins / L.n_trades, 4) if L.n_trades else 0.0,
                  "unverified_exits": L.n_unverified, "unverified_pnl_sol": round(L.unverified_pnl, 6),
                  "max_unobserved_s": L.max_unobserved_s,
                  "best_sol": round(L.best_pnl or 0.0, 6), "worst_sol": round(L.worst_pnl or 0.0, 6),
                  "max_dd_pct": round(L.max_dd_pct, 2), "open": len(L.positions)},
        "equity_curve": [list(p) for p in L.equity_curve],
        "ticker": ticker,
        "working": _working(ls, now),
        "positions": positions,
        "recent": [dict(r) for r in ls.recent[:MAX_RECENT]],
        "rejects": rejects,
        "counters": {"tokens_seen": c.get("tokens_seen", 0), "candidates": c.get("candidates", 0), "entries": c.get("entries", 0)},
        "events": [dict(e) for e in ls.events[:MAX_EVENTS]],
        "learning": dict(ls.learning),
    }
