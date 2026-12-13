"""Faster price checks on open trades, WATCH-ONLY (Helius RPC, env HELIUS_API_KEY; a no-op without it).

For every paper position the bot opens, this reads the same bonding curve about once a second and works out when the SAME
exit rules would have sold with faster data, using the same latency, fees and slippage. One row per trade goes to
meme_fast.csv. It only reads the open positions: it has no way to open, close or change a trade, and never raises.
The key is part of the request URL, so URLs and exception texts are never logged.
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

COLS = ["mint", "symbol", "opened_at", "status", "fast_reason", "fast_trigger_s", "fast_hold_s", "fast_pnl_pct", "reads", "max_gap_s", "ticks"]
MAX_GAP_S = 5.0          # a longer hole in the fast prices makes the comparison unfair: the row is kept but not scored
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


def row(r: Run, now: float, status: str, pnl: float | None = None) -> dict:
    return {"mint": r.mint, "symbol": r.symbol, "opened_at": iso(r.opened), "status": status, "fast_reason": r.reason,
            "fast_trigger_s": round(r.trigger - r.opened, 1) if r.trigger else "", "fast_hold_s": round(now - r.opened, 1),
            "fast_pnl_pct": "" if pnl is None else round(pnl, 2), "reads": len(r.ticks), "max_gap_s": round(r.gap, 1),
            "ticks": ";".join(f"{t:.1f}:{p:.1f}" for t, p in r.ticks)}


class FastWatch:
    def __init__(self, cfg: dict, scfg: dict, fill: dict, csv_path: str, usage_path: str, log):
        self.cfg, self.scfg, self.fill, self.csv_path, self.usage_path, self.log = cfg, dict(scfg), dict(fill), csv_path, usage_path, log
        self._key = os.environ.get("HELIUS_API_KEY", "").strip()
        self.enabled = bool(cfg.get("enabled") and self._key)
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
                append_csv(self.csv_path, COLS, done)

    async def run(self, positions) -> None:
        """`positions` is a function returning the ledger's open positions (read, never written)."""
        if not self.enabled:
            self.log("fast price test: off (no HELIUS_API_KEY)" if self.cfg.get("enabled") else "fast price test: off")
            return
        self.log("fast price test: on (watch-only)")
        every, backoff, loop = self.cfg.get("interval_s", 1.0), 1.0, asyncio.get_running_loop()
        try:
            while True:
                t0, wait = time.monotonic(), every
                try:
                    self.pick_up(positions(), time.time())
                    if not self.runs:
                        wait = 0.25                          # nothing open: no requests, just look again soon
                    elif not self.spend(time.time()):
                        self.log("fast price test: monthly request budget used, off for this session")
                        return
                    else:
                        keys = sorted({r.key for r in self.runs.values()})
                        vals = await loop.run_in_executor(self._pool, self.fetch, keys)
                        self.feed(dict(zip(keys, vals)), time.time())
                        backoff = 1.0
                        due = [r.trigger + self.fill["latency_s"] - time.time() for r in self.runs.values() if r.trigger]
                        wait = max(min([every - (time.monotonic() - t0)] + due), 0.05)
                except FastError as e:
                    self.errors += 1
                    if e.code in (401, 403):
                        self.log(f"fast price test: key refused ({e.code}), off for this session")
                        return
                    if self.errors in (1, 10, 100, 1000):
                        self.log(f"fast price test: read failed ({e.code}), {self.errors} so far")
                    wait, backoff = backoff, min(backoff * 2, 30.0)
                    self.feed_stale(time.time())
                except Exception as e:
                    self.errors += 1
                    if self.errors in (1, 10, 100, 1000):
                        self.log(f"fast price test: {type(e).__name__}, {self.errors} so far")
                await asyncio.sleep(wait)
        finally:
            self.save_usage()
            self._pool.shutdown(wait=False, cancel_futures=True)

    def feed_stale(self, now: float) -> None:
        """Reads are failing: give up on runs that are long past their time limit so they can't pile up."""
        for k, r in list(self.runs.items()):
            if now - r.opened > self.scfg["time_stop_min"] * 60 + 60:
                del self.runs[k]
                append_csv(self.csv_path, COLS, row(r, now, "gap"))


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


def score(trades: list[dict], fast: list[dict]) -> dict:
    """The same trades, sold by the live bot vs by the same rules on faster prices."""
    by = {(t["mint"], t["opened_at"]): t for t in trades}
    all_, stops, unscored = [], [], 0
    for f in fast:
        t = by.get((f["mint"], f["opened_at"]))
        if t is None:
            continue
        if f["status"] != "ok" or str(t["reason"]).startswith(FORCED) or str(t.get("fill_verified")) == "False":
            unscored += 1
            continue
        pair = (float(t["pnl_pct"]), float(f["fast_pnl_pct"]))
        all_.append(pair)
        if t["reason"] == "stop_loss":
            stops.append(pair)
    return {"goal": 30, "unscored": unscored, "all": _pair_stats(all_), "stops": _pair_stats(stops)}


def score_files(trades_csv: str, fast_csv: str) -> dict | None:
    try:
        with open(trades_csv, newline="") as a, open(fast_csv, newline="") as b:
            return score(list(csv.DictReader(a)), list(csv.DictReader(b)))
    except (OSError, KeyError, ValueError):
        return None
