"""X buzz SHADOW check (X Flux search API): for each token Ember buys, count recent public X posts about it.

Shadow only: the result is recorded (trades CSV, track file, dashboard chip) so the tuner can later learn whether buzz
helps, but it never blocks or changes a trade. Free plan = 30 searches/day, 1/min, so only bought tokens are searched.
Without env XFLUX_API_KEY the checker is disabled and makes no HTTP call.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

SYMBOL_RE = re.compile(r"^[A-Za-z0-9]{2,10}$")
BACKOFF_CODES = {429, 503}


def build_query(mint: str, symbol: str) -> str:
    sym = (symbol or "").strip()
    return f'"{mint}" OR ${sym}' if SYMBOL_RE.match(sym) else f'"{mint}"'


def _ts(v) -> float | None:
    if isinstance(v, (int, float)):
        return float(v) / (1000.0 if v > 1e12 else 1.0)
    if not isinstance(v, str) or not v.strip():
        return None
    v = v.strip()
    try:
        d = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        try:
            d = datetime.strptime(v, "%a %b %d %H:%M:%S %z %Y")      # classic Twitter format
        except ValueError:
            return None
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()


def summarize(body: dict, now: float) -> dict:
    """Counts from a search response {"data": [{id, text, author_id, created_at}], ...}; tolerant of missing fields."""
    posts = body.get("data") if isinstance(body, dict) else None
    posts = [p for p in posts if isinstance(p, dict)] if isinstance(posts, list) else []
    authors = {str(p.get("author_id")) for p in posts if p.get("author_id") not in (None, "")}
    times = [t for t in (_ts(p.get("created_at")) for p in posts) if t is not None]
    newest = max(times) if times else None
    return {"status": "ok", "posts": len(posts), "authors": len(authors),
            "posts_10m": sum(1 for t in times if now - t <= 600),
            "newest_age_s": round(max(0.0, now - newest), 1) if newest is not None else None}


class HttpError(Exception):
    def __init__(self, status: int, code: str, retry_after: float | None):
        super().__init__(f"HTTP {status} {code}")
        self.status, self.code, self.retry_after = status, code, retry_after


def http_search(base_url: str, key: str, q: str, limit: int, timeout: float = 10.0) -> dict:
    url = f"{base_url.rstrip('/')}/search?" + urllib.parse.urlencode({"q": q, "limit": limit})
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}", "Accept": "application/json",
                                               "User-Agent": "ember-paper/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        code = ""
        try:
            code = str(json.loads(e.read().decode("utf-8") or "{}").get("code") or "")
        except (ValueError, AttributeError):
            pass
        ra = e.headers.get("Retry-After") if e.headers else None
        try:
            ra = float(ra) if ra is not None else None
        except ValueError:
            ra = None
        raise HttpError(e.code, code or f"HTTP_{e.code}", ra) from None


class XBuzz:
    """Queue of bought mints -> one search each, within the daily/minute budget. `daily` is the ledger's persisted
    {utc_date: count} dict. `on_result(mint, result)` is called on the event loop for every state change."""

    def __init__(self, cfg: dict, daily: dict, on_result, log, key: str | None = None, search=http_search):
        self.cfg = {"enabled": True, "base_url": "https://www.xfluxapi.com/api/v1", "limit": 20, "min_interval_s": 65,
                    "max_per_day": 28, "max_queue": 5, **(cfg or {})}
        self.key = key if key is not None else os.environ.get("XFLUX_API_KEY", "").strip()
        self.enabled = bool(self.cfg["enabled"] and self.key)
        self.daily, self.on_result, self.log, self.search = daily, on_result, log, search
        self.q: asyncio.Queue = asyncio.Queue()
        self.last_call = 0.0
        self.backoff_until = 0.0
        self.results: dict[str, dict] = {}

    @staticmethod
    def today(now: float) -> str:
        return datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d")

    def used_today(self, now: float) -> int:
        return int(self.daily.get(self.today(now), 0))

    def _done(self, mint: str, res: dict) -> None:
        res["at"] = datetime.fromtimestamp(time.time(), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.results[mint] = res
        self.on_result(mint, res)

    def submit(self, mint: str, symbol: str) -> None:
        if not self.enabled:
            return
        if self.q.qsize() >= self.cfg["max_queue"] or self.used_today(time.time()) >= self.cfg["max_per_day"]:
            return self._done(mint, {"status": "skipped_budget"})
        self.results[mint] = {"status": "pending"}
        self.on_result(mint, self.results[mint])
        self.q.put_nowait((mint, symbol))

    def _count_call(self, now: float) -> None:
        day = self.today(now)
        if day not in self.daily:
            self.daily.clear()                   # keep only today's counter
        self.daily[day] = self.daily.get(day, 0) + 1

    async def run(self, sleep=asyncio.sleep, clock=time.time) -> None:
        while self.enabled:
            mint, symbol = await self.q.get()
            wait = max(self.last_call + self.cfg["min_interval_s"], self.backoff_until) - clock()
            if wait > 0:
                await sleep(wait)
            if not self.enabled:
                self._done(mint, {"status": "unauthorized"})
                break
            if self.used_today(clock()) >= self.cfg["max_per_day"]:
                self._done(mint, {"status": "skipped_budget"})
                continue
            self.last_call = clock()
            self._count_call(self.last_call)
            try:
                body = await asyncio.to_thread(self.search, self.cfg["base_url"], self.key, build_query(mint, symbol),
                                               self.cfg["limit"])
                self._done(mint, summarize(body, clock()))
            except HttpError as e:
                if e.status == 401:
                    self.enabled = False
                    self.log("xbuzz: API key rejected (401); X buzz off for this session")
                elif e.status in BACKOFF_CODES:
                    self.backoff_until = clock() + (e.retry_after or 300.0)
                    self.log(f"xbuzz: {e.code}, backing off {e.retry_after or 300:.0f}s")
                self._done(mint, {"status": (e.code or "error").lower()})
            except Exception as e:  # network/parse errors: record and move on, never touch trading
                self.log(f"xbuzz: search failed ({type(e).__name__})")
                self._done(mint, {"status": "error"})
        while not self.q.empty():                # disabled mid-session: settle anything still queued
            mint, _ = self.q.get_nowait()
            self._done(mint, {"status": "unauthorized"})


def chip(res: dict | None) -> dict | None:
    if not res:
        return None
    if res.get("status") == "pending":
        return {"text": "X checking…", "ok": True}
    if res.get("status") == "ok":
        n = res.get("posts", 0)
        return {"text": f"X {n} post{'s' if n != 1 else ''}", "ok": True}
    return {"text": "X n/a", "ok": True}         # shadow check: never shown as a failure


TRADE_FIELDS = ["x_posts", "x_authors", "x_posts_10m", "x_status"]


def trade_fields(res: dict | None) -> dict:
    if not res:
        return {"x_posts": "", "x_authors": "", "x_posts_10m": "", "x_status": "off"}
    ok = res.get("status") == "ok"
    return {"x_posts": res.get("posts", "") if ok else "", "x_authors": res.get("authors", "") if ok else "",
            "x_posts_10m": res.get("posts_10m", "") if ok else "", "x_status": res.get("status", "")}
