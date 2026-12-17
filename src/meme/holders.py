"""Holder data from Helius RPC for coins RugCheck has not indexed yet (env HELIUS_API_KEY; a no-op without it). READ-ONLY.

Since 2026-12-17 RugCheck answers brand-new pump.fun coins with 200 but `topHolders: []`, `creatorBalance: 0` and no creator
(they fill in later), so every candidate failed as rugcheck_incomplete. When RugCheck answered (a report with a `risks` list)
but has no usable holder list, `fill` reads the same facts on chain and merges them in, so `rugcheck.evaluate` applies the
SAME rules: 3 RPC calls in 2 rounds (largest token accounts + mint, then the owners of those accounts plus the creator's
standard token accounts). No RugCheck answer (400 / error) is never filled: its risk checks would be missing.
Anything unreadable gives None and the coin stays rejected as before (unknown is never safe). Never raises.
The key is part of the request URL, so URLs and exception texts are never logged.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import urllib.error
import urllib.request

B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
ATA = "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL"
TOKEN_PROGRAMS = ("TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb", "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA")
P = 2 ** 255 - 19


def _unb58(s: str) -> bytes:
    n = 0
    for c in s:
        n = n * 58 + B58.index(c)
    return n.to_bytes(32, "big")


def _b58(b: bytes) -> str:
    n, s = int.from_bytes(b, "big"), ""
    while n:
        n, r = divmod(n, 58)
        s = B58[r] + s
    return "1" * (len(b) - len(b.lstrip(b"\0"))) + s


def _on_curve(b: bytes) -> bool:
    y = int.from_bytes(b, "little") & (2 ** 255 - 1)
    u, v = (y * y - 1) % P, (-121665 * pow(121666, P - 2, P) * y * y + 1) % P
    x2 = u * pow(v, P - 2, P) % P
    return x2 == 0 or pow(x2, (P - 1) // 2, P) == 1


def token_account(owner: str, mint: str, program: str) -> str:
    """The wallet's standard token account address for a mint (own copy: the bot never imports the insider study)."""
    for bump in range(255, -1, -1):
        h = hashlib.sha256(_unb58(owner) + _unb58(program) + _unb58(mint) + bytes([bump]) + _unb58(ATA) + b"ProgramDerivedAddress").digest()
        if not _on_curve(h):
            return _b58(h)
    raise ValueError("no address")


class HolderError(Exception):
    """Carries only a status / error code, never the URL."""


def needs_fill(report) -> bool:
    """RugCheck answered (has its risks list) but listed no holders."""
    if not isinstance(report, dict) or not isinstance(report.get("risks"), list):
        return False
    raw = report.get("topHolders")
    return not (isinstance(raw, list) and any(isinstance(h, dict) for h in raw))


def _int(x) -> int | None:
    try:
        v = int(str(x))
    except (TypeError, ValueError):
        return None
    return v if v >= 0 else None


def _parsed(acc, kind: str) -> dict | None:
    try:
        p = acc["data"]["parsed"]
        return p["info"] if p.get("type") == kind and isinstance(p.get("info"), dict) else None
    except (TypeError, KeyError, AttributeError):
        return None


def build(mint: str, creator: str, mint_acc, largest: list, accounts: list, extra: list) -> dict | None:
    """Report fields in RugCheck's shape from raw RPC values; None if anything needed is missing or malformed.

    `largest` = getTokenLargestAccounts value, `accounts` = jsonParsed accounts for those addresses (same order), `extra` =
    the creator's standard token accounts (address, account-or-None). Holders are summed per owner (stricter than per account)."""
    info = _parsed(mint_acc, "mint")
    if not creator or info is None or "mintAuthority" not in info or "freezeAuthority" not in info:
        return None
    supply = _int(info.get("supply"))
    if not supply or not isinstance(largest, list) or not isinstance(accounts, list) or len(accounts) != len(largest):
        return None
    by_owner: dict[str, list] = {}
    seen: dict[str, tuple[str, int]] = {}
    for item, acc in zip(largest, accounts):
        addr = item.get("address") if isinstance(item, dict) else None
        a = _parsed(acc, "account")
        amt = _int(((a or {}).get("tokenAmount") or {}).get("amount"))
        if not addr or a is None or a.get("mint") != mint or not a.get("owner") or amt is None:
            return None                                  # an account we can't attribute: the holder picture is unknown
        seen[addr] = (a["owner"], amt)
    for addr, acc in extra:
        if addr in seen or acc is None:                  # no such account = the creator holds nothing there
            continue
        a = _parsed(acc, "account")
        amt = _int(((a or {}).get("tokenAmount") or {}).get("amount"))
        if a is None or a.get("mint") != mint or amt is None:
            return None
        seen[addr] = (a.get("owner") or creator, amt)
    for addr, (owner, amt) in seen.items():
        row = by_owner.setdefault(owner, [addr, 0])
        row[1] += amt
    holders = sorted(({"owner": o, "address": addr, "amount": amt, "pct": amt / supply * 100.0}
                      for o, (addr, amt) in by_owner.items()), key=lambda h: -h["amount"])
    return {"topHolders": holders, "mintAuthority": info["mintAuthority"], "freezeAuthority": info["freezeAuthority"],
            "creatorBalance": by_owner.get(creator, [None, 0])[1], "supply": supply, "decimals": info.get("decimals")}


def merge(report: dict, h: dict) -> dict:
    """RugCheck's report with the chain facts filled in. Keeps RugCheck's risks and other fields; an authority counts as
    set if either source reports it; the creator balance is the larger of the two."""
    out = dict(report)
    out["topHolders"] = h["topHolders"]
    for k in ("mintAuthority", "freezeAuthority"):
        out[k] = report.get(k) or h[k]
    rc_bal = _int(report.get("creatorBalance"))
    out["creatorBalance"] = max(h["creatorBalance"], rc_bal or 0)
    tok = dict(report["token"]) if isinstance(report.get("token"), dict) else {}
    tok["supply"] = h["supply"]                         # same units as the holder amounts and creatorBalance
    if h.get("decimals") is not None:
        tok["decimals"] = h["decimals"]
    out["token"] = tok
    out["holders_from"] = "helius"
    return out


class HolderClient:
    def __init__(self, cfg: dict, log=None):
        self.cfg, self.log = cfg or {}, log or (lambda _m: None)
        self._key = os.environ.get("HELIUS_API_KEY", "").strip()
        self.enabled = bool(self.cfg.get("enabled", True) and self._key and self.cfg.get("base_url"))
        self.filled = self.failed = 0

    def _rpc(self, method: str, params: list):
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
        req = urllib.request.Request(self.cfg["base_url"] + "/?api-key=" + self._key, body,
                                     {"Content-Type": "application/json", "User-Agent": "meme-paper/1"})
        try:
            with urllib.request.urlopen(req, timeout=self.cfg.get("timeout_s", 5.0)) as r:
                data = json.load(r)
        except urllib.error.HTTPError as e:
            raise HolderError(str(e.code)) from None
        except Exception as e:
            raise HolderError(type(e).__name__) from None
        if not isinstance(data, dict) or data.get("error") or not isinstance(data.get("result"), dict):
            err = data.get("error") if isinstance(data, dict) else None
            raise HolderError(str(err.get("code")) if isinstance(err, dict) else "rpc")
        return data["result"].get("value")

    async def _call(self, method: str, params: list):
        return await asyncio.to_thread(self._rpc, method, params)

    async def _read(self, mint: str, creator: str) -> dict | None:
        opts = {"encoding": "jsonParsed", "commitment": "confirmed"}
        largest, mint_acc = await asyncio.gather(self._call("getTokenLargestAccounts", [mint, {"commitment": "confirmed"}]),
                                                 self._call("getAccountInfo", [mint, opts]))
        if not isinstance(largest, list):
            return None
        addrs = [x.get("address") for x in largest if isinstance(x, dict)]
        extra = [a for a in dict.fromkeys(token_account(creator, mint, p) for p in TOKEN_PROGRAMS) if a not in addrs]
        accs = await self._call("getMultipleAccounts", [addrs + extra, opts])
        if not isinstance(accs, list) or len(accs) != len(addrs) + len(extra):
            return None
        return build(mint, creator, mint_acc, largest, accs[:len(addrs)], list(zip(extra, accs[len(addrs):])))

    async def fetch(self, mint: str, creator: str) -> dict | None:
        """Chain holder facts for `mint`, or None (disabled, timeout, any error or anything malformed)."""
        if not self.enabled or not creator:
            return None
        try:
            h = await asyncio.wait_for(self._read(mint, creator), self.cfg.get("timeout_s", 5.0))
        except HolderError as e:
            h = None
            self.log(f"holders: helius read failed for {mint[:6]} ({e})")
        except Exception as e:      # timeout or anything unexpected; only the type name, never its text
            h = None
            self.log(f"holders: helius read failed for {mint[:6]} ({type(e).__name__})")
        if h is None:
            self.failed += 1
        return h

    async def fill(self, report, tok):
        """`report` with holder data from Helius when RugCheck answered without holders; otherwise `report` unchanged."""
        if not self.enabled or not needs_fill(report):
            return report
        h = await self.fetch(tok.mint, tok.creator)
        if h is None:
            return report
        self.filled += 1
        return merge(report, h)
