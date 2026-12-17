"""RugCheck client (<= 1 req/s) and the rug filter. Filter is pure: `evaluate(report, ...)`.

Observed in live reports: topHolders[] has {owner, pct (of total supply), ...} and the pump.fun bonding curve shows up as
a holder (owner == bondingCurveKey) with ~50-99% -> RugCheck's own "Single holder ownership" / "High holder concentration"
risks are false positives for us and are NOT fatal; we recompute concentration excluding the curve. Fatal risks seen:
"Creator history of rugged tokens", "Copycat token". An error never passes a candidate (reason "rugcheck_error").
"""
from __future__ import annotations

import asyncio
import json
import time
import urllib.error
import urllib.request


class RugCheckClient:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self._lock = asyncio.Lock()
        self._next = 0.0

    def _get(self, mint: str):
        url = f"{self.cfg['base_url']}/{mint}/report"
        req = urllib.request.Request(url, headers={"User-Agent": "meme-paper/1", "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=self.cfg["timeout_s"]) as r:
            return json.load(r)

    async def report(self, mint: str):
        """Full report dict, or None on any error (rate limit spacing is shared across callers)."""
        async with self._lock:
            wait = self._next - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            self._next = time.monotonic() + self.cfg["min_interval_s"]
            try:
                return await asyncio.to_thread(self._get, mint)
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    self._next = time.monotonic() + 5 * self.cfg["min_interval_s"]
                return None
            except Exception:
                return None


def _num(x) -> float | None:
    """A finite number, else None (never silently 0: missing data must not look safe)."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v and v not in (float("inf"), float("-inf")) else None


REQUIRED_KEYS = ("topHolders", "mintAuthority", "freezeAuthority", "creatorBalance", "token")


def evaluate(report, creators: set[str], curve_key: str, cfg: dict) -> tuple[bool, str, dict]:
    """(passed, reason, metrics). reason is 'ok' when passed. Holder maths exclude the bonding curve.

    Incomplete or malformed reports are rejected as 'rugcheck_incomplete' (unknown is never treated as safe): the
    authority keys must be present (null = revoked), every holder pct must be a number in [0, 100], at least one
    non-curve holder must be listed, and creatorBalance/supply must be numbers."""
    if not isinstance(report, dict) or "topHolders" not in report:
        return False, "rugcheck_error", {}
    missing = [k for k in REQUIRED_KEYS if k not in report]
    raw = report.get("topHolders")
    holders = [h for h in raw if isinstance(h, dict)] if isinstance(raw, list) else []
    holders = [h for h in holders if h.get("owner") != curve_key and h.get("address") != curve_key]
    pcts = [_num(h.get("pct")) for h in holders]
    supply = _num((report.get("token") or {}).get("supply")) if isinstance(report.get("token"), dict) else None
    cbal = _num(report.get("creatorBalance"))
    bad = (missing or not isinstance(raw, list) or any(not isinstance(h, dict) for h in raw) or not holders or any(p is None or not 0.0 <= p <= 100.0 for p in pcts) or not supply or supply <= 0 or cbal is None
           or cbal < 0)
    if bad:
        return False, "rugcheck_incomplete", {"missing": missing, "holders_from": report.get("holders_from", "rugcheck")}
    creators = {c for c in creators if c} | ({report["creator"]} if report.get("creator") else set())
    creator_pct = sum(p for h, p in zip(holders, pcts) if h.get("owner") in creators)
    creator_pct = max(creator_pct, cbal / supply * 100.0)
    top10 = sorted(pcts, reverse=True)[:10]
    names = [str(r.get("name", "")) for r in (report.get("risks") or []) if isinstance(r, dict)]
    exact, subs = set(cfg["fatal_risk_names"]), cfg["fatal_risk_substrings"]
    fatal = [n.lower() for n in names if n.lower() in exact or any(s in n.lower() for s in subs)]
    m = {"creator_pct": round(creator_pct, 3), "top10_pct": round(sum(top10), 3),
         "rc_score": report.get("score_normalised"), "n_holders": report.get("totalHolders"),
         "mint_auth": bool(report.get("mintAuthority")), "freeze_auth": bool(report.get("freezeAuthority")),
         "rugged": bool(report.get("rugged")), "fatal_risks": fatal,      # raw facts, so replay can re-judge them
         "holders_from": report.get("holders_from", "rugcheck")}
    if report.get("rugged"):
        return False, "rugged", m
    if fatal:
        return False, f"risk:{fatal[0]}", m
    if report.get("mintAuthority"):
        return False, "mint_authority", m
    if report.get("freezeAuthority"):
        return False, "freeze_authority", m
    if creator_pct > cfg["max_creator_pct"]:
        return False, "creator_holds_gt_limit", m
    if m["top10_pct"] > cfg["max_top10_pct_ex_curve"]:
        return False, "top10_holders_gt_limit", m
    return True, "ok", m
