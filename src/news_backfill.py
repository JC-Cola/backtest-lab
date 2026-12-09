"""One-off backfill of the news-impact memory from study 12's cached news. Run locally by the maintainer; SIMULATED, no orders.

    cd src && python news_memory.py --backfill [--symbols NVDA,AAPL] [--max-new N] [--dry-run]

Needs data/news/<SYM>.jsonl (news_data.py) and daily prices (data.load: data/<SYM>.csv). Rebuilds historical shocks with the SAME
definition as news_shadow (|close-to-close return| >= 2 x the trailing 60-day vol AND a headline in the 16:00 ET window; price >= $5),
labels each with the SAME prompt and schema as news_review.build_prompt / SCHEMA (nothing but that prompt text is sent), using Google
Gemini (env GOOGLE_API_KEY) and falling back to Groq (env GROQ_API_KEY). Keys come from the environment only and are never printed.
Labels are cached one per line in agent_memory/news_backfill_labels.jsonl (key SYM|date), so a re-run resumes and only calls for the
missing ones. Events are tagged source "backfill:<model>" and written to agent_memory/news_impact.json (live events are kept).
"""
from __future__ import annotations

import argparse
import bisect
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime

import news_memory
import news_review
from report import MEM

CACHE = MEM / "news_backfill_labels.jsonl"
GEMINI_MODEL = "gemini-3.5-flash-lite"   # gemini-2.5-flash closed to new users (HTTP 404, 2026-12-09)
GROQ_MODEL = "llama-3.3-70b-versatile"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GEMINI_GAP_S = 6.5          # polite: ~9 requests a minute (free-tier friendly)
GROQ_GAP_S = 2.5            # ~24 a minute
RETRIES = 3
DEAD_AFTER = 8
TIMEOUT = 60


class ProviderError(Exception):
    pass


def http_post(url, headers, body, timeout=TIMEOUT):
    """POST JSON, return parsed JSON. Raises ProviderError with the HTTP status only (never headers or keys)."""
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", **headers}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as ex:
        raise ProviderError(f"HTTP {ex.code}") from None
    except Exception as ex:
        raise ProviderError(type(ex).__name__) from None


def _strip(schema):   # Gemini's responseSchema is an OpenAPI subset: drop min/max (parse_review clamps anyway)
    return {k: (_strip(v) if isinstance(v, dict) else v) for k, v in schema.items() if k not in ("minimum", "maximum")}


class Provider:
    """A labelling backend: `label(prompt)` -> parsed JSON dict, paced by `gap` seconds and retried on rate limits (HTTP 429/5xx)."""

    def __init__(self, name, model, build, parse, gap, post=http_post, sleep=time.sleep, clock=time.monotonic):
        self.name, self.model, self.tag = name, model, f"backfill:{model}"
        self._build, self._parse, self.gap, self._post, self._sleep, self._clock = build, parse, gap, post, sleep, clock
        self._last, self.fails = None, 0

    def label(self, prompt):
        """Raises ProviderError on failure. After DEAD_AFTER consecutive failures the provider is skipped (quota gone / bad key)."""
        if self.fails >= DEAD_AFTER:
            raise ProviderError("disabled after repeated failures")
        try:
            out = self._label(prompt)
            self.fails = 0
            return out
        except ProviderError:
            self.fails += 1
            raise

    def _label(self, prompt):
        err = None
        for attempt in range(RETRIES):
            if self._last is not None:
                wait = self.gap * (2 ** attempt if attempt else 1) - (self._clock() - self._last)
                if wait > 0:
                    self._sleep(wait)
            self._last = self._clock()
            try:
                out = self._parse(self._post(*self._build(prompt)))
                if isinstance(out, dict):
                    return out
                err = ProviderError("unparseable")
            except ProviderError as ex:
                err = ex
                if not any(c in str(ex) for c in ("429", "500", "502", "503", "504")):
                    break
            except (KeyError, IndexError, TypeError, ValueError):
                err = ProviderError("unparseable")
                break
        raise err or ProviderError("failed")


def gemini(key, model=GEMINI_MODEL, **kw):
    def build(prompt):
        return (GEMINI_URL.format(model=model), {"x-goog-api-key": key},
                {"contents": [{"parts": [{"text": prompt}]}],
                 "generationConfig": {"responseMimeType": "application/json", "responseSchema": _strip(news_review.SCHEMA), "temperature": 0}})

    def parse(j):
        return json.loads(j["candidates"][0]["content"]["parts"][0]["text"])
    return Provider("gemini", model, build, parse, GEMINI_GAP_S, **kw)


def groq(key, model=GROQ_MODEL, **kw):
    system = ("Reply with ONE JSON object only, matching this JSON schema (no prose, no markdown): " + json.dumps(news_review.SCHEMA))

    def build(prompt):
        return (GROQ_URL, {"Authorization": f"Bearer {key}"},
                {"model": model, "temperature": 0, "response_format": {"type": "json_object"},
                 "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]})

    def parse(j):
        return json.loads(j["choices"][0]["message"]["content"])
    return Provider("groq", model, build, parse, GROQ_GAP_S, **kw)


def providers_from_env(env=os.environ):
    out = []
    if env.get("GOOGLE_API_KEY"):
        out.append(gemini(env["GOOGLE_API_KEY"]))
    if env.get("GROQ_API_KEY"):
        out.append(groq(env["GROQ_API_KEY"]))
    return out


def label_one(sh, providers):
    """(review dict, source tag) from the first provider that returns a valid review; (None, None) when all fail. Never raises."""
    prompt = news_review.build_prompt(sh)
    for p in providers:
        try:
            r = news_review.parse_review(p.label(prompt))
        except Exception:
            r = None
        if r:
            return r, p.tag
    return None, None


# ---------- cache ----------
def load_cache(path=CACHE):
    out = {}
    try:
        for line in open(path):
            try:
                d = json.loads(line)
                out[d["key"]] = d
            except (ValueError, KeyError, TypeError):
                continue
    except OSError:
        pass
    return out


def append_cache(path, key, review, source):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as f:
        f.write(json.dumps({"key": key, "source": source, "review": review}, ensure_ascii=False) + "\n")


# ---------- historical shocks ----------
def local_fetcher(articles):
    """news_feed.fetch-compatible fetcher over cached articles {sym: [article dicts]}; time-window filtered with bisect."""
    idx = {}
    for sym, arts in articles.items():
        rows = []
        for a in arts:
            try:
                rows.append((datetime.fromisoformat(str(a.get("created_at", "")).replace("Z", "+00:00")).timestamp(), a))
            except ValueError:
                continue
        rows.sort(key=lambda r: r[0])
        idx[sym] = ([r[0] for r in rows], [r[1] for r in rows])

    def fetch(symbols, start, end=None):
        out = []
        for s in symbols:
            ts, arts = idx.get(s, ([], []))
            lo = bisect.bisect_left(ts, start.timestamp())
            hi = bisect.bisect_right(ts, end.timestamp()) if end else len(ts)
            out += arts[lo:hi]
        return out
    return fetch


def historical_shocks(symbols, bars, articles, first_day=None):
    """Every historical shock (with extras) for `symbols` from `bars` {sym: [(date, open, close[, vol])]} (must include SPY) and cached
    articles {sym: [...]}. Same definition and record layout as news_shadow.candidates; no per-night cap."""
    import news_shadow as ns
    fetch = local_fetcher(articles)
    news_fn = lambda sym, prev, day: ns.shock_headlines(sym, prev, day, fetcher=fetch, n=6)
    out = []
    for sym in symbols:
        rows = bars.get(sym) or []
        for i in range(ns.MIN_RETURNS + 1, len(rows)):
            day = rows[i][0]
            if first_day and day < first_day:
                continue
            if not ns.detect_shock(rows[max(0, i - ns.VOL_DAYS - 2):i + 1], day):
                continue
            out += ns.candidates({sym: rows[max(0, i - 130):i + 1], ns.MARKET: bars.get(ns.MARKET, [])}, day, news_fn, [sym])
    out.sort(key=lambda r: (r["date"], r["symbol"]))
    return out


def run(symbols, bars, articles, providers, cache_path=CACHE, mem=None, max_new=None, log=print, today=None):
    """Label the missing shocks (resumable), build backfill events with their outcomes, merge into `mem` (live events kept).
    Returns the summary dict. `mem` is mutated; the caller saves it."""
    shocks = historical_shocks(symbols, bars, articles)
    cache = load_cache(cache_path)
    labeled = failed = skipped = 0
    for sh in shocks:
        key = f"{sh['symbol']}|{sh['date']}"
        if key in cache:
            continue
        if max_new is not None and labeled + failed >= max_new:
            skipped += 1
            continue
        r, tag = label_one(sh, providers)
        if r:
            append_cache(cache_path, key, r, tag)
            cache[key] = {"key": key, "source": tag, "review": r}
            labeled += 1
        else:
            failed += 1
        if (labeled + failed) % 25 == 0:
            log(f"  {labeled} labeled, {failed} failed so far ({len(shocks)} shocks)")
    events = []
    for sh in shocks:
        c = cache.get(f"{sh['symbol']}|{sh['date']}")
        ev = news_memory.make_event({**sh, "review": c["review"]}, c["source"]) if c else None
        if ev:
            events.append(ev)
    news_memory.fill_outcomes(events, bars)
    if mem is not None:
        live = [e for e in mem["events"] if not str(e.get("source", "")).startswith("backfill")]
        liveids = {e["id"] for e in live}
        mem["events"] = live + [e for e in events if e["id"] not in liveids]
        if today:
            mem["table"] = news_memory.build_table(mem["events"], today)
            mem["asof"] = str(today)
    cats = {}
    for e in events:
        cats[e["catalyst"]] = cats.get(e["catalyst"], 0) + 1
    return {"shocks": len(shocks), "events": len(events), "labeled": labeled, "failed": failed, "not_attempted": skipped,
            "with_5d_outcome": sum("5" in e["out"] for e in events), "per_catalyst": dict(sorted(cats.items(), key=lambda kv: -kv[1]))}


def load_inputs(symbols):
    """(bars, articles) from data.load daily prices and the data/news jsonl cache. Prices are (date, open, close); no volume."""
    import data
    import news_data
    rows = lambda s: [(str(d)[:10], float(r.Open), float(r.Close)) for d, r in data.load(s, max_age_s=10 ** 9).iterrows()]
    bars = {s: rows(s) for s in [*symbols, news_memory.MARKET]}
    arts = {}
    for s in symbols:
        p = news_data.path(s)
        arts[s] = [json.loads(l) for l in open(p)] if p.exists() else []
    return bars, arts


def main(argv=None):
    ap = argparse.ArgumentParser(prog="news_memory.py --backfill")
    ap.add_argument("--symbols", help="comma list; default every data/news/<SYM>.jsonl")
    ap.add_argument("--max-new", type=int, help="label at most this many new shocks this run (resume later)")
    ap.add_argument("--dry-run", action="store_true", help="do everything except writing news_impact.json (labels are still cached)")
    a = ap.parse_args(argv)
    import news_data
    symbols = [s.strip().upper() for s in a.symbols.split(",")] if a.symbols else sorted(p.stem for p in news_data.DIR.glob("*.jsonl"))
    provs = providers_from_env()
    if not provs:
        print("backfill: set GOOGLE_API_KEY (Gemini) and/or GROQ_API_KEY (Groq) in the environment", file=sys.stderr)
        return 1
    print(f"backfill: {len(symbols)} symbols; providers: " + ", ".join(f"{p.name}/{p.model}" for p in provs))
    bars, arts = load_inputs(symbols)
    mem = news_memory.load()
    s = run(symbols, bars, arts, provs, mem=mem, max_new=a.max_new, today=datetime.now().date().isoformat())
    print(json.dumps(s, indent=1))
    if not a.dry_run:
        news_memory.save(mem)
        print(f"wrote {news_memory.PATH}")
    return 0
