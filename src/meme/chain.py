"""Solana RPC bonding-curve reader (read-only) plus the DexScreener fallback for graduated tokens.

BondingCurve account layout (verified live, account length 206): 8B discriminator, then little-endian u64
virtual_token_reserves, virtual_sol_reserves, real_token_reserves, real_sol_reserves, token_total_supply,
bool complete @48, creator pubkey @49..81, bool is_mayhem_mode @81. Tokens have 6 decimals, SOL 9.
For normal curves vSol - rSol == 30 SOL and vTok - rTok == 279.9M tokens at all times; mayhem-mode curves (and a few
odd ones) break that invariant, so `is_sane` is the guard before trusting a price.
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import struct
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

MIN_LEN = 82


@dataclass(frozen=True)
class Curve:
    vtok: float      # virtual token reserves (whole tokens)
    vsol: float      # virtual SOL reserves
    rtok: float      # real token reserves
    rsol: float      # real SOL reserves
    supply: float    # total supply (whole tokens)
    complete: bool
    mayhem: bool

    @property
    def price(self) -> float:
        """SOL per token (spot, before price impact)."""
        return self.vsol / self.vtok if self.vtok > 0 else 0.0

    @property
    def mcap_sol(self) -> float:
        return self.price * self.supply


def decode_curve(raw: bytes, token_decimals: int = 6, sol_decimals: int = 9) -> Curve | None:
    """Decode a BondingCurve account; None if the data is too short to be one."""
    if raw is None or len(raw) < MIN_LEN:
        return None
    vt, vs, rt, rs, ts = struct.unpack_from("<5Q", raw, 8)
    td, sd = 10.0 ** token_decimals, 10.0 ** sol_decimals
    return Curve(vt / td, vs / sd, rt / td, rs / sd, ts / td, bool(raw[48]), bool(raw[81]))


def is_sane(c: Curve, cfg: dict) -> bool:
    """Constant-product invariants of a normal pump.fun curve (skipped for completed curves)."""
    if c.vtok <= 0 or c.vsol <= 0:
        return False
    if c.complete:
        return True
    if abs((c.vsol - c.rsol) - cfg["initial_virtual_sol"]) > cfg["reserve_tolerance_sol"]:
        return False
    expect = cfg["initial_virtual_tokens"] - cfg["initial_real_tokens"]
    return abs((c.vtok - c.rtok) - expect) <= cfg["reserve_tolerance_tokens"]


class RpcError(Exception):
    pass


class RpcRateLimited(RpcError):
    pass


class ChainClient:
    """getMultipleAccounts batching with a global request spacing and 429 backoff."""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.url = os.environ.get("SOLANA_RPC_URL") or cfg["rpc_url"]
        self._lock = asyncio.Lock()
        self._last = 0.0
        self._blocked_until = 0.0
        self._backoff = cfg["backoff_min_s"]
        self.errors = 0

    def _post(self, keys: list[str]) -> list:
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "getMultipleAccounts",
                           "params": [keys, {"encoding": "base64", "commitment": self.cfg["commitment"]}]}).encode()
        req = urllib.request.Request(self.url, body, {"Content-Type": "application/json", "User-Agent": "meme-paper/1"})
        try:
            with urllib.request.urlopen(req, timeout=self.cfg["request_timeout_s"]) as r:
                data = json.load(r)
        except urllib.error.HTTPError as e:
            raise (RpcRateLimited if e.code == 429 else RpcError)(f"http {e.code}") from None
        except Exception as e:
            raise RpcError(type(e).__name__) from None
        if "error" in data:
            code = data["error"].get("code") if isinstance(data["error"], dict) else None
            raise (RpcRateLimited if code == 429 else RpcError)(f"rpc error {code}")
        return data["result"]["value"]

    def _call(self, method: str, params: list):
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
        req = urllib.request.Request(self.url, body, {"Content-Type": "application/json", "User-Agent": "meme-paper/1"})
        with urllib.request.urlopen(req, timeout=self.cfg["request_timeout_s"]) as r:
            data = json.load(r)
        if "error" in data:
            raise RpcError(f"{method} error")
        return data.get("result")

    async def block_time_of(self, signature: str) -> float | None:
        """Unix time of the block that holds `signature` (the create tx), or None if unknown/unavailable."""
        if not signature:
            return None
        async with self._lock:
            wait = max(self._blocked_until - time.monotonic(), 0.15 - (time.monotonic() - self._last))
            if wait > 0:
                await asyncio.sleep(wait)
            self._last = time.monotonic()
            try:
                st = await asyncio.to_thread(self._call, "getSignatureStatuses", [[signature], {"searchTransactionHistory": True}])
                v = (st or {}).get("value") or [None]
                slot = v[0].get("slot") if isinstance(v[0], dict) else None
                if slot is None:
                    return None
                bt = await asyncio.to_thread(self._call, "getBlockTime", [slot])
                return float(bt) if isinstance(bt, (int, float)) else None
            except Exception:
                return None

    async def get_curves(self, keys: list[str]) -> dict[str, Curve | None]:
        """Curve per key (None = account missing/undecodable). Raises RpcError on failure (after backoff bookkeeping)."""
        out: dict[str, Curve | None] = {}
        step = self.cfg["max_keys_per_call"]
        for i in range(0, len(keys), step):
            chunk = keys[i:i + step]
            async with self._lock:
                wait = max(self._blocked_until - time.monotonic(), 0.15 - (time.monotonic() - self._last))
                if wait > 0:
                    await asyncio.sleep(wait)
                self._last = time.monotonic()
                try:
                    vals = await asyncio.to_thread(self._post, chunk)
                    self._backoff = self.cfg["backoff_min_s"]
                except RpcRateLimited:
                    self.errors += 1
                    self._blocked_until = time.monotonic() + self._backoff
                    self._backoff = min(self._backoff * 2, self.cfg["backoff_max_s"])
                    raise
                except RpcError:
                    self.errors += 1
                    raise
            for k, acc in zip(chunk, vals):
                raw = base64.b64decode(acc["data"][0]) if acc and acc.get("data") else b""
                out[k] = decode_curve(raw, self.cfg["token_decimals"], self.cfg["sol_decimals"])
        return out


def parse_dex_price(pairs, mint: str) -> float | None:
    """Best SOL price for `mint` from a DexScreener tokens/v1 response (highest-liquidity SOL-quoted pair)."""
    best, best_liq = None, -1.0
    for p in pairs or []:
        try:
            if p.get("baseToken", {}).get("address") != mint:
                continue
            if p.get("quoteToken", {}).get("symbol") not in ("SOL", "WSOL"):
                continue
            price = float(p["priceNative"])
            liq = float((p.get("liquidity") or {}).get("usd") or 0.0)
        except (KeyError, TypeError, ValueError):
            continue
        if price > 0 and liq > best_liq:
            best, best_liq = price, liq
    return best


def parse_dex_pool(pairs, mint: str) -> tuple[float, float] | None:
    """(base_tokens, quote_sol) reserves of the deepest SOL-quoted pool for `mint`, else None."""
    best, best_q = None, -1.0
    for p in pairs or []:
        try:
            if p.get("baseToken", {}).get("address") != mint or p.get("quoteToken", {}).get("symbol") not in ("SOL", "WSOL"):
                continue
            liq = p.get("liquidity") or {}
            b, q = float(liq["base"]), float(liq["quote"])
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if b > 0 and q > 0 and q > best_q:
            best, best_q = (b, q), q
    return best


async def dex_pool(cfg: dict, mint: str) -> tuple[float, float] | None:
    try:
        data = await asyncio.to_thread(_dex_get, cfg["url"] + mint, cfg["timeout_s"])
    except Exception:
        return None
    return parse_dex_pool(data, mint)


def _dex_get(url: str, timeout: float):
    req = urllib.request.Request(url, headers={"User-Agent": "meme-paper/1"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


async def dex_price(cfg: dict, mint: str) -> float | None:
    """Fallback price for a graduated token; None when DexScreener has nothing or errors."""
    try:
        data = await asyncio.to_thread(_dex_get, cfg["url"] + mint, cfg["timeout_s"])
    except Exception:
        return None
    return parse_dex_price(data, mint)
