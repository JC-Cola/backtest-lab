"""Blitz: a classic instant sniper, run as a SEPARATE paper account next to Ember for comparison.

It buys a launch as soon as the feed reports it (receipt lag ~1 s + simulated latency), with no RugCheck wait and no
momentum filter; only a cheap dev-buy-size gate. Exits are fast (take profit, stop loss, short time stop). Same paper fill
model as Ember (curve impact, fees, slippage, priority fee), its own ledger / trades CSV / equity curve.

Honesty note: real block-0 snipers buy inside the creation block via bundles; a bot on a public websocket + public RPC
lands seconds later. Blitz models that later entry, so its results are what a non-bundled sniper could expect.
"""
from __future__ import annotations

import asyncio
import hashlib
import time

from .broker import TRADE_COLS, Ledger, PaperBroker, VERIFIED_MODES, append_csv, iso, load_state, quote_sell_pool, \
    reconcile_trades, save_state
from .chain import RpcError, dex_pool, is_sane
from .common import log

DEFAULTS = {"enabled": True, "position_pct_of_start": 1.0, "max_open": 8, "max_dev_buy_sol": 3.0,
            "take_profit_pct": 50.0, "stop_loss_pct": -25.0, "time_stop_s": 90.0, "graduate_haircut_pct": 15.0,
            "max_recent": 30, "close_retry_s": 2.0, "max_entry_slippage_pct": 25.0, "tx_fail_rate": 0.10,
            "serial_creator_max": 3, "serial_creator_window_s": 3600.0}


def tx_fails(mint: str, rate: float) -> bool:
    """Deterministic per-mint draw (reproducible runs): True for ~`rate` of orders (dropped / expired transactions)."""
    return int(hashlib.sha256(("blitz:" + mint).encode()).hexdigest()[:8], 16) % 10000 < rate * 10000


class Sniper:
    def __init__(self, cfg: dict, paths: dict, chain, start_bankroll: float, sol_usd=None):
        self.cfg = {**DEFAULTS, **(cfg.get("sniper") or {})}
        self.fcfg, self.ccfg, self.dcfg = cfg["fill"], cfg["chain"], cfg["dexscreener"]
        self.enabled = bool(self.cfg["enabled"])
        self.paths = {"state": paths.get("sniper_state"), "trades": paths.get("sniper_trades")}
        self.chain, self.broker = chain, PaperBroker(self.fcfg)
        self.ledger: Ledger = load_state(self.paths["state"], start_bankroll) if self.enabled else Ledger(start_bankroll, start_bankroll)
        if self.enabled:
            self.ledger.sessions += 1
            reconcile_trades(self.paths["trades"], self.ledger, log)
        self.pending = 0
        self.stopped = False
        self.session_trades, self.session_pnl = 0, 0.0
        self.tasks: set = set()
        self.creators: dict[str, list[float]] = {}     # creator -> recent launch times (serial-launcher check)
        self.lags: dict[str, dict] = {}                # mint -> {"detect_s", "entry_age_s"} for the Done list

    # ---- entries ----------------------------------------------------------------------------------------------
    def size(self) -> float:
        return round(self.ledger.start_bankroll * self.cfg["position_pct_of_start"] / 100.0, 6)

    def on_create(self, t: dict, entries_open: bool) -> None:
        if not self.enabled or not entries_open or self.stopped:
            return
        why = None
        now = time.time()
        seen = [x for x in self.creators.get(t.get("creator") or "", []) if now - x < self.cfg["serial_creator_window_s"]]
        if t.get("creator"):
            self.creators[t["creator"]] = seen + [now]
            if len(self.creators) > 20000:
                self.creators.pop(next(iter(self.creators)))
        if len(seen) + 1 >= self.cfg["serial_creator_max"]:
            why = "serial_creator"                      # same wallet launching again and again: farm / rug pattern
        elif float(t.get("initial_sol") or 0.0) > self.cfg["max_dev_buy_sol"]:
            why = "dev_buy_too_big"
        elif len(self.ledger.positions) + self.pending >= self.cfg["max_open"]:
            why = "max_open"
        elif self.ledger.cash - self.pending * (self.size() + self.fcfg["priority_fee_sol"]) < self.size() + self.fcfg["priority_fee_sol"]:
            why = "no_cash"
        if why:
            self.ledger.bump("skips", why)
            return
        self.pending += 1                       # reserved now, so launches arriving in the same tick see it
        self._spawn(self.enter(t))

    async def enter(self, t: dict) -> None:
        try:
            await asyncio.sleep(self.fcfg["latency_s"])
            if self.stopped:
                return
            c = (await self.chain.get_curves([t["curve_key"]])).get(t["curve_key"])
            if c is None or c.complete or not is_sane(c, self.ccfg):
                self.ledger.bump("skips", "cancel_curve")
                return
            self.ledger.bump("counters", "orders")
            prio = self.fcfg["priority_fee_sol"]
            if tx_fails(t["mint"], self.cfg["tx_fail_rate"]):
                self.ledger.cash -= prio                # a failed transaction still pays its fees
                self.ledger.bump("skips", "tx_failed")
                return
            if c.price > t["creation_price"] * (1 + self.cfg["max_entry_slippage_pct"] / 100.0):
                self.ledger.cash -= prio                # other bots got there first: our slippage limit rejects it
                self.ledger.bump("skips", "lost_race_slippage")
                return
            fill = self.broker.buy(c, self.size())
            if fill is None:
                self.ledger.bump("skips", "cancel_nofill")
                return
            age = time.time() - t["created_at"]
            self.lags[t["mint"]] = {"entry_age_s": round(age, 1)}
            self._spawn(self.detect_lag(t))
            pos = self.ledger.open(t["curve_key"], t["mint"], t["symbol"], fill, c.price, c.price / t["creation_price"], time.time())
            pos.last_seen = time.time()
            self.ledger.bump("counters", "entries")
            save_state(self.paths["state"], self.ledger)
            log(f"BLITZ BUY  {t['symbol']} {t['mint'][:6]} {self.size()} SOL at {age:.1f}s old")
        except RpcError:
            self.ledger.bump("skips", "cancel_rpc")
        finally:
            self.pending -= 1

    async def detect_lag(self, t: dict) -> None:
        """Launch block time -> our detection: the head start other bots had (recorded per filled entry)."""
        bt = await self.chain.block_time_of(t.get("signature") or "") if hasattr(self.chain, "block_time_of") else None
        if bt is not None and t["mint"] in self.lags:
            lag = max(t["created_at"] - bt, 0.0)
            self.lags[t["mint"]]["detect_s"] = round(lag, 1)
            self.ledger.bump("counters", "detect_n")
            self.ledger.bump("counters", "detect_ms_sum", int(lag * 1000))

    # ---- exits ------------------------------------------------------------------------------------------------
    def keys(self) -> set:
        return {p.curve_key for p in self.ledger.positions.values()}

    def scan(self, curves: dict, now: float) -> None:
        for pos in list(self.ledger.positions.values()):
            c = curves.get(pos.curve_key)
            if c is None or pos.closing:
                continue
            pos.last_seen = now
            if not c.complete:
                pos.last_price = c.price
                q = self.broker.sell(c, pos.tokens, phantom_sol=pos.net_in)
                pos.liq_value = (q.sol - q.priority_sol) if q else 0.0
            pnl = (pos.last_price / pos.entry_price - 1.0) * 100.0 if pos.entry_price > 0 else 0.0
            why = ("graduated" if c.complete else "stop_loss" if pnl <= self.cfg["stop_loss_pct"]
                   else "take_profit" if pnl >= self.cfg["take_profit_pct"]
                   else "time_stop" if now - pos.opened_at >= self.cfg["time_stop_s"] else None)
            if why:
                self._spawn(self.close(pos.mint, why))

    async def close(self, mint: str, reason: str, force_mark: bool = False) -> None:
        pos = self.ledger.positions.get(mint)
        if pos is None or pos.closing:
            return
        pos.closing = True
        await asyncio.sleep(0 if force_mark else self.fcfg["latency_s"])
        c = None
        if not force_mark:
            try:
                c = (await self.chain.get_curves([pos.curve_key])).get(pos.curve_key)
            except RpcError:
                pos.closing = False                 # exit delayed, retried on the next scan (no invented fill)
                self.ledger.bump("skips", "exit_delayed_rpc")
                return
        fill = self.broker.sell(c, pos.tokens, phantom_sol=pos.net_in) if c is not None and not c.complete else None
        if fill is None and c is not None and c.complete:
            pool = await dex_pool(self.dcfg, mint)
            fill = quote_sell_pool(pool[0], pool[1], pos.tokens, self.fcfg) if pool else None
        if fill is None:
            fill = self.broker.sell(None, pos.tokens, pos.last_price * (1 - self.cfg["graduate_haircut_pct"] / 100.0), "haircut")
        trade = self.ledger.close(mint, fill, reason, time.time())
        self.ledger.add_equity_point(time.time(), self.ledger.liq_equity())
        self.session_trades += 1
        self.session_pnl += trade["pnl_sol"]
        why = {"take_profit": "take profit", "stop_loss": "stop loss", "time_stop": "time limit", "graduated": "graduated"}.get(reason, reason.replace("_", " "))
        self.ledger.recent.insert(0, {"kind": "trade", "note": f"{why} · {trade['pnl_pct']:+.1f}% · held {trade['hold_s']:.0f}s",
                                      "symbol": trade["symbol"], "mint": mint, "pnl_sol": trade["pnl_sol"],
                                      "pnl_pct": trade["pnl_pct"], "reason": reason, "at": iso(time.time()),
                                      "verified": fill.mode in VERIFIED_MODES, **self.lags.pop(mint, {})})
        del self.ledger.recent[self.cfg["max_recent"]:]
        save_state(self.paths["state"], self.ledger)
        append_csv(self.paths["trades"], TRADE_COLS, trade)
        log(f"BLITZ SELL {trade['symbol']} {mint[:6]} {reason} pnl={trade['pnl_sol']:+.4f} SOL ({trade['pnl_pct']:+.1f}%)")

    async def close_all(self, why: str) -> None:
        """Session end: observed exits first, then unverified marks for anything still unreadable."""
        self.stopped = True
        for _ in range(3):
            await asyncio.gather(*(self.close(m, why) for m in list(self.ledger.positions)), return_exceptions=True)
            if not self.ledger.positions:
                break
            await asyncio.sleep(self.cfg["close_retry_s"])
        await asyncio.gather(*(self.close(m, why + "_unverified", force_mark=True) for m in list(self.ledger.positions)),
                             return_exceptions=True)

    async def settle(self, timeout: float) -> None:
        if self.tasks:
            _, pending = await asyncio.wait(list(self.tasks), timeout=timeout)
            for t in pending:
                t.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            for p in self.ledger.positions.values():
                p.closing = False

    def save(self) -> None:
        if self.enabled:
            self.ledger.update_drawdown()
            save_state(self.paths["state"], self.ledger)

    def _spawn(self, coro) -> None:
        t = asyncio.create_task(coro)
        self.tasks.add(t)
        t.add_done_callback(self.tasks.discard)

    # ---- dashboard --------------------------------------------------------------------------------------------
    def snapshot(self, now: float) -> dict | None:
        if not self.enabled:
            return None
        L = self.ledger
        c = L.counters
        eq = L.liq_equity()
        return {"name": "Blitz", "rule": f"buys every launch ~{self.fcfg['latency_s'] + 1:.0f}s after creation · "
                                         f"TP +{self.cfg['take_profit_pct']:.0f}% · SL {self.cfg['stop_loss_pct']:.0f}% · "
                                         f"{self.cfg['time_stop_s']:.0f}s max hold",
                "account": {"start_sol": L.start_bankroll, "equity_sol": round(eq, 6), "cash_sol": round(L.cash, 6),
                            "pnl_sol": round(eq - L.start_bankroll, 6)},
                "stats": {"trades": L.n_trades, "wins": L.n_wins, "win_rate": round(L.n_wins / L.n_trades, 4) if L.n_trades else 0.0,
                          "best_sol": round(L.best_pnl or 0.0, 6), "worst_sol": round(L.worst_pnl or 0.0, 6),
                          "max_dd_pct": round(L.max_dd_pct, 2), "open": len(L.positions),
                          "unverified_exits": L.n_unverified, "orders": c.get("orders", 0), "filled": c.get("entries", 0),
                          "lost_race": L.skips.get("lost_race_slippage", 0), "tx_failed": L.skips.get("tx_failed", 0),
                          "avg_detect_s": round(c["detect_ms_sum"] / c["detect_n"] / 1000, 2) if c.get("detect_n") else None},
                "session": {"trades": self.session_trades, "pnl_sol": round(self.session_pnl, 6)},
                "positions": [{"symbol": p.symbol, "pnl_pct": round((p.last_price / p.entry_price - 1) * 100, 1) if p.entry_price else 0.0,
                               "held_s": int(now - p.opened_at), "value_sol": round(p.liq_value, 6) if p.liq_value else None}
                              for p in L.positions.values()][:8],
                "recent": [dict(r) for r in L.recent[:self.cfg["max_recent"]]],
                "equity_curve": [list(p) for p in L.equity_curve]}
