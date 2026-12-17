"""Faster (~1 s) price checks on open paper trades via Helius RPC (env HELIUS_API_KEY; a no-op without it).

Two modes, picked by config strategy.exit_prices:
- absent / anything else (WATCH-ONLY): for every paper position the bot opens, read the same bonding curve about once a
  second and work out when the SAME exit rules would have sold with faster data (same latency, fees, slippage). One row
  per trade goes to meme_fast.csv (source "helius"). Positions are only read, never changed.
- "helius" (LIVE EXITS): the exit rules for every open position are checked on every Helius read (one batched
  getMultipleAccounts per second for all positions). A hit takes the position's `closing` flag (the lock the slow loop
  also uses, so only one sell ever happens) and, once fill latency has passed, the bot books the paper sell at the price
  of the next read through the normal fill path (exits.settle). A position whose Helius reads are older than MAX_GAP_S
  (outage, errors, budget used, key refused) is handed back to the bot's slow price loop, a pending lock included.
  meme_fast.csv then records what the OLD slow checks would have done (source "slow", fed by the bot's slow reads).
Never raises into the bot. The key is part of the request URL, so URLs and exception texts are never logged.
"""
from __future__ import annotations

import asyncio
import base64
import csv
import json
import math
import os
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from . import strategy
from .broker import append_csv, iso, quote_sell
from .chain import Curve, decode_curve

COLS = ["mint", "symbol", "opened_at", "status", "fast_reason", "fast_trigger_s", "fast_hold_s", "fast_pnl_pct", "reads", "max_gap_s", "ticks",
        "source"]        # whose prices the fast_* columns use: "helius" (watch mode; empty on old rows) or "slow" (Helius exits on)
MAX_GAP_S = 5.0          # a longer hole in the prices makes the comparison unfair (row kept, not scored); live: hand back to the slow loop
PICKUP_S = 5.0           # positions first seen later than this (carried over from an earlier session) are ignored
FORCED = ("session_end", "stopped")      # live exits that were not decided by the exit rules


class FastError(Exception):
    def __init__(self, code):
        super().__init__(str(code))
        self.code = code


@dataclass
class Run:
    """One position, followed independently of what the bot does with it."""
    mint: str
    symbol: str
    key: str
    tokens: float
    entry: float
    cost: float
    net_in: float
    opened: float
    peak: float
    last: float                      # time of the last good read (starts at the entry)
    trigger: float | None = None
    reason: str = ""
    gap: float = 0.0
    missing: int = 0
    ticks: list = field(default_factory=list)


@dataclass
class Pending:
    """A Helius-triggered exit waiting out the fill latency. Its position's `closing` flag is held by this module."""
    pos: object
    t: float
    reason: str


def step(r: Run, c: Curve | None, now: float, scfg: dict, fill: dict) -> dict | None:
    """Feed one price read; returns the finished row once the fast exit has filled (or can't be followed), else None."""
    if c is None:
        r.missing += 1
        return row(r, now, "gone") if r.missing >= 3 else None
    r.missing = 0
    r.gap, r.last = max(r.gap, now - r.last), now
    if c.complete:
        return row(r, now, "graduated")          # sold into a DEX pool by the bot; not comparable here
    pnl = strategy.pnl_pct(c.price, r.entry)
    r.ticks.append((now - r.opened, pnl))
    if r.trigger is None:
        r.peak = max(r.peak, c.price)
        why = strategy.exit_reason(pnl, now - r.opened, False, scfg, strategy.pnl_pct(r.peak, r.entry))
        if why:
            r.trigger, r.reason = now, why
        return None
    if now - r.trigger < fill["latency_s"]:
        return None
    q = quote_sell(c, r.tokens, fill, r.net_in)
    if q is None:
        return row(r, now, "nofill")
    got = q.sol - q.priority_sol
    return row(r, now, "gap" if r.gap > MAX_GAP_S else "ok", (got / r.cost - 1.0) * 100.0)


def row(r: Run, now: float, status: str, pnl: float | None = None, source: str = "helius") -> dict:
    return {"source": source, "mint": r.mint, "symbol": r.symbol, "opened_at": iso(r.opened), "status": status, "fast_reason": r.reason,
            "fast_trigger_s": round(r.trigger - r.opened, 1) if r.trigger else "", "fast_hold_s": round(now - r.opened, 1),
            "fast_pnl_pct": "" if pnl is None else round(pnl, 2), "reads": len(r.ticks), "max_gap_s": round(r.gap, 1),
            "ticks": ";".join(f"{t:.1f}:{p:.1f}" for t, p in r.ticks)}


class FastWatch:
    def __init__(self, cfg: dict, scfg: dict, fill: dict, csv_path: str, usage_path: str, log):
        self.cfg, self.scfg, self.fill, self.csv_path, self.usage_path, self.log = cfg, dict(scfg), dict(fill), csv_path, usage_path, log
        self._key = os.environ.get("HELIUS_API_KEY", "").strip()
        self.enabled = bool(cfg.get("enabled") and self._key)
        self.live = self.enabled and scfg.get("exit_prices") == "helius"     # Helius reads decide the sells
        self.source = "helius"           # whose prices meme_fast.csv rows use; "slow" once live exits are running
        self.live_on = False             # live mode and the read loop is running: owns() may hand exits to Helius
        self.fresh: dict[str, float] = {}    # mint -> time of its last good Helius read
        self.pending: dict[str, Pending] = {}
        self.on_exit = None
        self.runs: dict[str, Run] = {}
        self.seen: set = set()
        self.errors = 0
        self.usage = self._load_usage()
        self._pool = ThreadPoolExecutor(1, "fastwatch") if self.enabled else None     # own thread: can't hold up the bot's reads

    # ---- monthly request budget -----------------------------------------------------------------------------
    def _load_usage(self) -> dict:
        try:
            with open(self.usage_path) as f:
                d = json.load(f)
            return {str(k): int(v) for k, v in d.items()}
        except (OSError, ValueError, AttributeError, TypeError):
            return {}

    def save_usage(self) -> None:
        try:
            with open(self.usage_path, "w") as f:
                json.dump(dict(sorted(self.usage.items())[-6:]), f)
        except OSError:
            pass

    def spend(self, now: float) -> bool:
        m = time.strftime("%Y-%m", time.gmtime(now))
        if self.usage.get(m, 0) >= self.cfg.get("max_requests_per_month", 800000):
            return False
        self.usage[m] = self.usage.get(m, 0) + 1
        if self.usage[m] % 200 == 0:
            self.save_usage()
        return True

    # ---- reading --------------------------------------------------------------------------------------------
    def fetch(self, keys: list[str]) -> list[Curve | None]:
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "getMultipleAccounts",
                           "params": [keys, {"encoding": "base64", "commitment": "confirmed"}]}).encode()
        req = urllib.request.Request(self.cfg["base_url"] + "/?api-key=" + self._key, body,
                                     {"Content-Type": "application/json", "User-Agent": "meme-paper/1"})
        try:
            with urllib.request.urlopen(req, timeout=self.cfg.get("timeout_s", 3.0)) as r:
                data = json.load(r)
            if "error" in data:
                raise FastError((data["error"] or {}).get("code") if isinstance(data["error"], dict) else "rpc")
            vals = data["result"]["value"]
            return [decode_curve(base64.b64decode(a["data"][0])) if a and a.get("data") else None for a in vals]
        except FastError:
            raise
        except urllib.error.HTTPError as e:
            raise FastError(e.code) from None
        except Exception as e:
            raise FastError(type(e).__name__) from None

    def pick_up(self, positions: dict, now: float) -> None:
        for p in list(positions.values()):
            k = f"{p.mint}|{p.opened_at}"
            if k in self.seen:
                continue
            self.seen.add(k)
            if now - p.opened_at <= PICKUP_S:
                self.runs[k] = Run(p.mint, p.symbol, p.curve_key, p.tokens, p.entry_price, p.cost_sol, p.net_in, p.opened_at,
                                   max(p.entry_price, p.last_price), p.opened_at)

    def feed(self, curves: dict, now: float) -> None:
        for k, r in list(self.runs.items()):
            done = step(r, curves.get(r.key), now, self.scfg, self.fill)
            if done is None and now - r.opened > self.scfg["time_stop_min"] * 60 + 60:
                done = row(r, now, "gap")
            if done:
                del self.runs[k]
                done["source"] = self.source
                append_csv(self.csv_path, COLS, done)

    # ---- live exits (strategy.exit_prices = "helius") ------------------------------------------------------------
    def owns(self, mint: str, now: float) -> bool:
        """True while fresh Helius reads decide this position's exit (the slow loop then only watches)."""
        return self.live_on and now - self.fresh.get(mint, -1e18) <= MAX_GAP_S

    def drive(self, positions: dict, curves: dict, now: float) -> None:
        """One batched read: check the exit rules for every open position; fill pending exits whose latency has passed."""
        for mint, p in list(positions.items()):
            c = curves.get(p.curve_key)
            if c is None:
                continue                     # no read: not fresh; the slow loop handles a vanished account
            self.fresh[mint], p.last_seen = now, now
            if not c.complete:
                p.last_price = c.price
            p.peak_price = max(p.peak_price, p.entry_price, p.last_price)
            pend = self.pending.get(mint)
            if pend is not None:
                if pend.pos is not p:        # a different position under the same mint: the old lock is stale
                    del self.pending[mint]
                elif now - pend.t >= self.fill["latency_s"]:
                    del self.pending[mint]
                    try:
                        self.on_exit(p, c, pend.reason)      # books the paper sell at this read (exits.settle)
                    except Exception:
                        p.closing = False                    # could not hand it over: the slow loop keeps the position
                        raise
                continue
            if p.closing:
                continue                     # the slow loop (or shutdown) is already selling it
            pnl = strategy.pnl_pct(p.last_price, p.entry_price)
            why = strategy.exit_reason(pnl, now - p.opened_at, c.complete, self.scfg, strategy.pnl_pct(p.peak_price, p.entry_price))
            if why:
                p.closing = True             # the lock: the slow loop cannot start a second sell from here on
                self.pending[mint] = Pending(p, now, why)
        for mint in [m for m in self.pending if m not in positions]:
            del self.pending[mint]

    def release(self, now: float, everything: bool = False) -> None:
        """Hand pending exits with no fresh read for MAX_GAP_S (or all of them) back to the slow loop."""
        for mint, pend in list(self.pending.items()):
            if everything or now - self.fresh.get(mint, pend.t) > MAX_GAP_S:
                del self.pending[mint]
                pend.pos.closing = False     # the slow loop re-checks the rules on its next read and sells from there
                self.log(f"helius exit: {pend.reason} on {getattr(pend.pos, 'symbol', '?')} handed to the slow loop (no fresh reads)")

    def feed_slow(self, curves: dict, now: float) -> None:
        """Live mode: feed the bot's slow reads to the would-be rows (what the old slow checks would have sold). Never raises."""
        if self.source != "slow":
            return
        try:
            self.feed(curves, now)
        except Exception as e:
            self.errors += 1
            if self.errors in (1, 10, 100, 1000):
                self.log(f"slow-price rows: {type(e).__name__}, {self.errors} so far")

    def _keys(self, positions: dict) -> list[str]:
        if self.live_on:
            return sorted({p.curve_key for p in positions.values()})     # every open position, carried-over ones included
        return sorted({r.key for r in self.runs.values()})

    def _due(self, now: float) -> list[float]:
        if self.live_on:
            return [p.t + self.fill["latency_s"] - now for p in self.pending.values()]
        return [r.trigger + self.fill["latency_s"] - now for r in self.runs.values() if r.trigger]

    async def run(self, positions, on_exit=None) -> None:
        """`positions` is a function returning the ledger's open positions. Watch mode only reads them. Live mode (needs
        `on_exit(pos, curve, reason)`, which books the sell) updates their prices and takes `closing` to sell."""
        if not self.enabled:
            self.log("fast price test: off (no HELIUS_API_KEY)" if self.cfg.get("enabled") else "fast price test: off")
            return
        self.on_exit = on_exit
        self.live_on = self.live and on_exit is not None
        self.source = "slow" if self.live_on else "helius"
        self.log("helius exits: on (sells decided on ~1 s Helius prices, slow loop as fallback)" if self.live_on
                 else "fast price test: on (watch-only)")
        every, backoff, loop = self.cfg.get("interval_s", 1.0), 1.0, asyncio.get_running_loop()
        try:
            while True:
                t0, wait = time.monotonic(), every
                try:
                    pos = positions()
                    self.pick_up(pos, time.time())
                    keys = self._keys(pos)
                    if not keys:
                        wait = 0.25                          # nothing open: no requests, just look again soon
                    elif not self.spend(time.time()):
                        self.log("fast price test: monthly request budget used, off for this session")
                        return
                    else:
                        vals = await loop.run_in_executor(self._pool, self.fetch, keys)
                        curves = dict(zip(keys, vals))
                        if self.live_on:
                            self.drive(positions(), curves, time.time())
                        else:
                            self.feed(curves, time.time())
                        backoff = 1.0
                        wait = max(min([every - (time.monotonic() - t0)] + self._due(time.time())), 0.05)
                except FastError as e:
                    self.errors += 1
                    if e.code in (401, 403):
                        self.log(f"fast price test: key refused ({e.code}), off for this session")
                        return
                    if self.errors in (1, 10, 100, 1000):
                        self.log(f"fast price test: read failed ({e.code}), {self.errors} so far")
                    wait, backoff = backoff, min(backoff * 2, 30.0)
                    if not self.live_on:
                        self.feed_stale(time.time())
                except Exception as e:
                    self.errors += 1
                    if self.errors in (1, 10, 100, 1000):
                        self.log(f"fast price test: {type(e).__name__}, {self.errors} so far")
                if self.pending:
                    self.release(time.time())
                    wait = min(wait, MAX_GAP_S)
                await asyncio.sleep(wait)
        finally:
            if self.live_on:
                self.live_on = False         # every position goes back to the slow loop
                self.release(time.time(), everything=True)
                self.log("helius exits: off for the rest of this session, slow loop sells")
            self.save_usage()
            self._pool.shutdown(wait=False, cancel_futures=True)

    def feed_stale(self, now: float) -> None:
        """Reads are failing: give up on runs that are long past their time limit so they can't pile up."""
        for k, r in list(self.runs.items()):
            if now - r.opened > self.scfg["time_stop_min"] * 60 + 60:
                del self.runs[k]
                append_csv(self.csv_path, COLS, row(r, now, "gap", source=self.source))


# ---- scoring (used by scripts/meme_strategy_lab.py) ---------------------------------------------------------------
def _pair_stats(pairs: list[tuple[float, float]]) -> dict:
    n = len(pairs)
    if not n:
        return {"n": 0, "live": None, "fast": None, "diff": None, "se": None}
    d = [f - l for l, f in pairs]
    m = sum(d) / n
    se = math.sqrt(sum((x - m) ** 2 for x in d) / (n - 1) / n) if n > 1 else None
    return {"n": n, "live": round(sum(l for l, _ in pairs) / n, 1), "fast": round(sum(f for _, f in pairs) / n, 1),
            "diff": round(m, 1), "se": None if se is None else round(se, 1)}


def score(trades: list[dict], fast: list[dict], mode: str = "watch") -> dict:
    """The same trades on slow vs ~1 s prices. Stats keys keep their meaning in both modes: "live" = slow price checks,
    "fast" = ~1 s Helius prices, diff = fast - live.
    mode "watch": Ember sold on its slow checks; meme_fast.csv rows (source "helius" or empty) say what Helius would have done.
    mode "live" (strategy.exit_prices = "helius"): Ember sold on Helius (trades with exit_source "helius"); rows with
    source "slow" say what the old slow checks would have done. Stop-losses = trades the slow checks sold (would sell) on a stop."""
    live = mode == "live"
    want = "slow" if live else "helius"
    by = {(t["mint"], t["opened_at"]): t for t in trades}
    all_, stops, unscored = [], [], 0
    for f in fast:
        if (f.get("source") or "helius") != want:
            continue
        t = by.get((f["mint"], f["opened_at"]))
        if t is None:
            continue
        if (f["status"] != "ok" or str(t["reason"]).startswith(FORCED) or str(t.get("fill_verified")) == "False"
                or (live and t.get("exit_source") != "helius")):
            unscored += 1
            continue
        pair = (float(f["fast_pnl_pct"]), float(t["pnl_pct"])) if live else (float(t["pnl_pct"]), float(f["fast_pnl_pct"]))
        all_.append(pair)
        if (f.get("fast_reason") if live else t["reason"]) == "stop_loss":
            stops.append(pair)
    return {"goal": 30, "mode": "live" if live else "watch", "unscored": unscored, "all": _pair_stats(all_), "stops": _pair_stats(stops)}


def score_files(trades_csv: str, fast_csv: str, mode: str = "watch") -> dict | None:
    try:
        with open(trades_csv, newline="") as a, open(fast_csv, newline="") as b:
            return score(list(csv.DictReader(a)), list(csv.DictReader(b)), mode)
    except (OSError, KeyError, ValueError):
        return None
