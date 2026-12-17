"""Live status push for the WATCH-ONLY graduated-coin recorder (grad.py) to Supabase (rpc grad_put).

Needs BACKTEST_LIVE_URL, BACKTEST_LIVE_KEY, BACKTEST_LIVE_TOKEN (same as live.py; the small bits are copied so this imports
nothing the bot runs); a no-op without them. Never raises, never logs secrets, never blocks the sampling loop (the HTTP call
runs in a thread). Only reports state: nothing here trades, signs or holds keys.

    grad_put({"p_token", "p_status": running|idle, "p_snapshot", "p_started_at", "p_ends_at"}) -> {"ok": true}
"""
from __future__ import annotations

import asyncio
import json
import os
import time
import urllib.request

VARS = ("BACKTEST_LIVE_URL", "BACKTEST_LIVE_KEY", "BACKTEST_LIVE_TOKEN")
TIMEOUT = 5
WARN_EVERY_S = 60.0
_last_warn: list[float | None] = [None]


def enabled() -> bool:
    return all(os.environ.get(v) for v in VARS)


def _warn(e: Exception, log=print) -> None:
    if _last_warn[0] is None or time.monotonic() - _last_warn[0] >= WARN_EVERY_S:
        _last_warn[0] = time.monotonic()
        try:
            log(f"grad live: grad_put failed ({type(e).__name__}{getattr(e, 'code', '')})")
        except Exception:
            pass


def put(status: str, snapshot: dict, started_at: str | None, ends_at: str | None, timeout: float = TIMEOUT,
        log=print) -> bool:
    """POST one status; True when accepted. False when disabled or on any error (warned at most once a minute)."""
    if not enabled():
        return False
    url, key, token = (os.environ[v] for v in VARS)
    try:
        body = json.dumps({"p_token": token, "p_status": status, "p_snapshot": snapshot, "p_started_at": started_at,
                           "p_ends_at": ends_at}, separators=(",", ":"), default=str).encode()
        req = urllib.request.Request(f"{url.rstrip('/')}/rest/v1/rpc/grad_put", data=body, method="POST", headers={
            "apikey": key, "Content-Type": "application/json", "User-Agent": "backtest-lab-grad/1"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            r.read()
        return True
    except Exception as e:
        _warn(e, log)
        return False


async def push(tr, status: str, now: float, ends_at: float, log=print) -> bool:
    """Snapshot on the event-loop thread (no race with the tracker), POST in a worker thread. Never raises."""
    if not enabled():
        return False
    try:
        snap = tr.snapshot(now, ends_at)
        return await asyncio.to_thread(put, status, snap, snap["started_at"], snap["ends_at"], TIMEOUT, log)
    except asyncio.CancelledError:
        raise
    except Exception as e:
        _warn(e, log)
        return False


async def publish_loop(tr, ends_at: float, stop: asyncio.Event, every_s: float = 30.0, log=print, clock=time.time) -> None:
    """Push "running" every `every_s` until `stop` (first push right away). Returns at once when disabled."""
    if not enabled():
        return
    every_s = max(1.0, float(every_s))
    while not stop.is_set():
        await push(tr, "running", clock(), ends_at, log)
        try:
            await asyncio.wait_for(stop.wait(), timeout=every_s)
        except asyncio.TimeoutError:
            pass
