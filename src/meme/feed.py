"""PumpPortal new-token websocket (free tier: subscribeNewToken only). Reconnects with exponential backoff."""
from __future__ import annotations

import asyncio
import json
import random
import time
from typing import Awaitable, Callable

import websockets


def parse_create(msg) -> dict | None:
    """Normalise a create message; None for anything else (subscribe ack, other pools, malformed)."""
    if not isinstance(msg, dict) or msg.get("txType") != "create":
        return None
    mint, curve = msg.get("mint"), msg.get("bondingCurveKey")
    if not mint or not curve or msg.get("pool", "pump") != "pump":
        return None
    try:
        vtok, vsol = float(msg["vTokensInBondingCurve"]), float(msg["vSolInBondingCurve"])
    except (KeyError, TypeError, ValueError):
        return None
    if vtok <= 0 or vsol <= 0:
        return None
    return {"mint": mint, "curve_key": curve, "creator": msg.get("traderPublicKey") or "",
            "symbol": str(msg.get("symbol") or "")[:20], "name": str(msg.get("name") or "")[:40],
            "creation_price": vsol / vtok, "creation_vsol": vsol, "mayhem": bool(msg.get("is_mayhem_mode")),
            "initial_sol": float(msg.get("solAmount") or 0.0), "signature": str(msg.get("signature") or ""),
            "created_at": time.time()}       # receipt time; the chain block time is checked for candidates (feed lag)


async def run_feed(cfg: dict, on_create: Callable[[dict], Awaitable[None] | None], stop: asyncio.Event, log=print) -> None:
    """Forever (until `stop`): connect, subscribe, hand each parsed create to `on_create`."""
    delay = cfg["reconnect_min_s"]
    while not stop.is_set():
        try:
            async with websockets.connect(cfg["ws_url"], ping_interval=20, ping_timeout=20, max_size=2 ** 20) as ws:
                await ws.send(json.dumps({"method": "subscribeNewToken"}))
                log("feed: connected")
                delay = cfg["reconnect_min_s"]
                while not stop.is_set():
                    try:
                        raw = await asyncio.wait_for(ws.recv(), timeout=1.0)
                    except asyncio.TimeoutError:
                        continue
                    try:
                        tok = parse_create(json.loads(raw))
                    except ValueError:
                        continue
                    if tok:
                        res = on_create(tok)
                        if asyncio.iscoroutine(res):
                            await res
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log(f"feed: disconnected ({type(e).__name__}); retry in {delay:.0f}s")
        if stop.is_set():
            break
        try:
            await asyncio.wait_for(stop.wait(), timeout=delay + random.uniform(0, 0.5))
        except asyncio.TimeoutError:
            pass
        delay = min(delay * 2, cfg["reconnect_max_s"])
