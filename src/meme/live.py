"""Live push of the paper bot's state to Supabase (rpc meme_put) so the dashboard can show it and press Stop.

Needs BACKTEST_LIVE_URL, BACKTEST_LIVE_KEY, BACKTEST_LIVE_TOKEN (same as src/live.py); a no-op without them. Never raises and never
logs secrets. PAPER ONLY: this only reports state; nothing here signs, holds keys or places orders.

    meme_put({"p_token", "p_status": running|stopping|idle, "p_snapshot", "p_started_at", "p_ends_at"}) -> {"stop": bool}
"""
from __future__ import annotations

import asyncio
import json
import math
import os
import time
import urllib.request
from typing import Callable

VARS = ("BACKTEST_LIVE_URL", "BACKTEST_LIVE_KEY", "BACKTEST_LIVE_TOKEN")
TIMEOUT = 5
MIN_GAP_S = 1.0          # when something changed: at most one push per second
HEARTBEAT_S = 5.0        # push even if nothing changed
PRICE_EVERY_S = 60.0
WARN_EVERY_S = 60.0
SOL_MINT = "So11111111111111111111111111111111111111112"
PRICE_SOURCES = (f"https://lite-api.jup.ag/price/v3?ids={SOL_MINT}",
                 "https://api.coingecko.com/api/v3/simple/price?ids=solana&vs_currencies=usd")
_last_warn: list[float | None] = [None]


def enabled() -> bool:
    return all(os.environ.get(v) for v in VARS)


def _warn(e: Exception) -> None:
    if _last_warn[0] is None or time.monotonic() - _last_warn[0] >= WARN_EVERY_S:
        _last_warn[0] = time.monotonic()
        print(f"live: meme_put failed ({type(e).__name__}{getattr(e, 'code', '')})", flush=True)


def parse_stop(raw) -> bool:
    """The meme_put response -> stop flag. Accepts {"stop": bool}, [{"stop": bool}] or a bare bool; anything else is False."""
    try:
        d = json.loads(raw) if isinstance(raw, (bytes, str)) else raw
    except ValueError:
        return False
    if isinstance(d, list):
        d = d[0] if d else None
    if isinstance(d, dict):
        d = d.get("stop")
    return d is True


def put(status: str, snapshot: dict, started_at: str | None, ends_at: str | None, timeout: float = TIMEOUT) -> tuple[bool, bool]:
    """(accepted, stop_requested). (False, False) when disabled or failed."""
    if not enabled():
        return False, False
    url, key, token = (os.environ[v] for v in VARS)
    try:
        body = json.dumps({"p_token": token, "p_status": status, "p_snapshot": snapshot, "p_started_at": started_at,
                           "p_ends_at": ends_at}, default=str).encode()
        req = urllib.request.Request(f"{url.rstrip('/')}/rest/v1/rpc/meme_put", data=body, method="POST", headers={
            "apikey": key, "Content-Type": "application/json", "User-Agent": "backtest-lab-live/1"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return True, parse_stop(r.read())
    except Exception as e:
        _warn(e)
        return False, False


# ---- SOL/USD (display only) ----------------------------------------------------------------------------------
def parse_jup(d) -> float | None:
    return _pos(d[SOL_MINT]["usdPrice"])


def parse_coingecko(d) -> float | None:
    return _pos(d["solana"]["usd"])


def _pos(x) -> float | None:
    v = float(x)
    return v if math.isfinite(v) and v > 0 else None


def fetch_sol_usd() -> float | None:
    for url, parse in zip(PRICE_SOURCES, (parse_jup, parse_coingecko)):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "meme-paper/1", "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                v = parse(json.load(r))
            if v:
                return v
        except Exception:
            continue
    return None


# ---- decisions (pure) ----------------------------------------------------------------------------------------
def decide_stop(push_stop: bool | None, elapsed_s: float, stop_after_s: float | None) -> bool:
    """True when the session must stop: the push said so, or the hidden --stop-after-s timer elapsed (simulated Stop)."""
    return bool(push_stop) or (stop_after_s is not None and elapsed_s >= stop_after_s)


def signature(snap: dict) -> str:
    """Snapshot identity ignoring fields that tick every second (clock, ages, hold times)."""
    d = {k: v for k, v in snap.items() if k != "at"}
    d["ticker"] = [{k: v for k, v in t.items() if k != "age_s"} for t in snap.get("ticker", [])]
    d["positions"] = [{k: v for k, v in p.items() if k != "held_s"} for p in snap.get("positions", [])]
    return json.dumps(d, sort_keys=True, default=str)


class Publisher:
    """Pushes snapshots from a background thread: one in flight at a time, <= 1/s when changed, heartbeat every 5 s."""

    def __init__(self, build: Callable[[], dict], get_status: Callable[[], str], state, started_at: str, ends_at: str,
                 log: Callable[[str], None], on_stop: Callable[[], None], stop_after_s: float | None = None,
                 snap_path: str | None = None):
        self.build, self.get_status, self.state = build, get_status, state       # state.sol_usd is set by the price loop
        self.started_at, self.ends_at, self.log, self.on_stop = started_at, ends_at, log, on_stop
        self.stop_after_s, self.snap_path = stop_after_s, snap_path
        self.lock = asyncio.Lock()
        self.t0 = time.monotonic()
        self.closed = self.stopped = False
        self.n_ok = self.n_fail = 0
        self.last_push: float | None = None
        self.last_sig: str | None = None
        self.last_status: str | None = None
        self.last_snapshot: dict | None = None

    async def _push(self, status: str | None = None) -> bool:
        snap, status = self.build(), status or self.get_status()
        window = (None, None) if status == "idle" else (self.started_at, self.ends_at)
        ok, stop = await asyncio.to_thread(put, status, snap, *window)
        if enabled():
            self.n_ok, self.n_fail = self.n_ok + ok, self.n_fail + (not ok)
        self.last_push, self.last_sig, self.last_status, self.last_snapshot = time.monotonic(), signature(snap), status, snap
        return stop

    async def push_now(self) -> None:
        async with self.lock:
            if self.closed:
                return
            stop = await self._push()
        await self._after(stop)

    async def _after(self, push_stop: bool | None) -> None:
        if self.stopped or not decide_stop(push_stop, time.monotonic() - self.t0, self.stop_after_s):
            return
        self.stopped = True
        self.log("live: stop requested" + ("" if push_stop else " (simulated --stop-after-s)") + "; ending session")
        self.on_stop()
        await self.push_now()      # status is now "stopping"

    async def run(self) -> None:
        px = asyncio.create_task(self._price_loop()) if enabled() else None
        try:
            while not self.closed:
                await asyncio.sleep(0.5)
                now = time.monotonic()
                changed = signature(self.build()) != self.last_sig or self.get_status() != self.last_status
                gap = float("inf") if self.last_push is None else now - self.last_push
                if gap >= HEARTBEAT_S or (changed and gap >= MIN_GAP_S):
                    await self.push_now()
                else:
                    await self._after(None)
        finally:
            if px:
                px.cancel()

    async def _price_loop(self) -> None:
        while True:
            self.state.sol_usd = await asyncio.to_thread(fetch_sol_usd)
            await asyncio.sleep(PRICE_EVERY_S)

    async def close(self) -> None:
        """Final push: status idle with the final snapshot (waits for an in-flight push so it cannot land after this)."""
        if self.closed:
            return
        self.closed = True
        async with self.lock:
            await self._push("idle")
        if self.snap_path and self.last_snapshot:
            try:
                with open(self.snap_path, "w") as f:
                    json.dump(self.last_snapshot, f, indent=1)
            except OSError:
                pass
        if enabled():
            self.log(f"live: pushes ok={self.n_ok} failed={self.n_fail}; final status idle")
