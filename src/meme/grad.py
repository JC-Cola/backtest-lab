"""WATCH-ONLY recorder for pump.fun coins that graduated (migrated off the bonding curve). No trading, no keys, no orders.

Not used by the paper bot (bot.py must never import this module) and it imports nothing the bot runs.
Feed: PumpPortal `subscribeMigration` (free). A migration message looks like
  {"signature": "...", "mint": "...pump", "txType": "migrate", "pool": "pump-amm"}
(no symbol, no time: migrated_at is our receipt time; the symbol comes from DexScreener).
Tracker: every sample_s, for track_hours after migration, DexScreener tokens/v1 (<= batch mints/request, <= max_requests_per_min).
Output: one file per run, data/meme/grad/<run start UTC, e.g. 2026-12-17T0000Z>.jsonl.gz, written once at the end of the run
(also on SIGTERM); older files are never touched. One line per coin per run:
  {"kind":"grad","run","mint","symbol","migrated_at","signature","pool","cols":[...],"samples":[[...],...],
   "pairs":[[t, dexId, pairAddress], ...],"ended":"done|no_data|run_end|continues"}
samples (this run's only) follow COLS (t = seconds since migration); "pairs" lists the pair on the first sample and whenever
it changes. "continues" = still open at run end; the next run carries on. merge_coins() joins a coin's lines across files.
agent_memory/grad_open.json keeps only the small state needed to continue (no samples).
Live status: Tracker.snapshot() (pure, small) is pushed every live_every_s by grad_live.py (rpc grad_put; no-op without env).
"""
from __future__ import annotations

import asyncio
import collections
import glob
import gzip
import json
import os
import random
import re
import time
import urllib.request
import zlib
from dataclasses import dataclass, field
from typing import Callable

COLS = ["t", "pn", "pu", "liq", "mc", "v5", "v1h", "b5", "s5", "b1h", "s1h", "pc5", "pc1h"]
MINT_RE = re.compile(rb'"mint":"([^"]+)"')
B58 = set("123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz")


# ---- feed ---------------------------------------------------------------------------------------------------------
def parse_migration(msg) -> dict | None:
    """Normalise a migration message; None for acks, other tx types and anything malformed."""
    if not isinstance(msg, dict) or msg.get("txType", "migrate") != "migrate":
        return None
    mint = msg.get("mint")
    if not isinstance(mint, str) or not 32 <= len(mint) <= 44 or not set(mint) <= B58:
        return None
    if "signature" not in msg and "txType" not in msg:       # e.g. {"message": "..."} or {"mint": ...} alone
        return None
    return {"mint": mint, "signature": str(msg.get("signature") or "")[:100], "pool": str(msg.get("pool") or "")[:30],
            "migrated_at": time.time()}


async def run_migrations(cfg: dict, on_migrate: Callable[[dict], None], stop: asyncio.Event, log=print, connect=None) -> None:
    """Until `stop`: connect, subscribe to migrations, hand each parsed one to `on_migrate`. Backoff like feed.py."""
    if connect is None:
        import websockets
        connect = websockets.connect
    delay = cfg["reconnect_min_s"]
    while not stop.is_set():
        try:
            async with connect(cfg["ws_url"], ping_interval=20, ping_timeout=20, max_size=2 ** 20) as ws:
                await ws.send(json.dumps({"method": "subscribeMigration"}))
                log("grad feed: connected")
                delay = cfg["reconnect_min_s"]
                while not stop.is_set():
                    try:
                        raw = await asyncio.wait_for(ws.recv(), timeout=1.0)
                    except asyncio.TimeoutError:
                        continue
                    try:
                        mig = parse_migration(json.loads(raw))
                    except ValueError:
                        continue
                    if mig:
                        on_migrate(mig)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log(f"grad feed: disconnected ({type(e).__name__}); retry in {delay:.0f}s")
        if stop.is_set():
            break
        try:
            await asyncio.wait_for(stop.wait(), timeout=delay + random.uniform(0, 0.5))
        except asyncio.TimeoutError:
            pass
        delay = min(delay * 2, cfg["reconnect_max_s"])


# ---- DexScreener --------------------------------------------------------------------------------------------------
def _f(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return float(f"{v:.6g}") if v == v else None


def best_pair(pairs, mint: str) -> dict | None:
    """Highest-liquidity SOL-quoted pair for `mint` (same rule as chain.parse_dex_price), else None."""
    best, best_liq = None, -1.0
    for p in pairs or []:
        try:
            if p.get("baseToken", {}).get("address") != mint or p.get("quoteToken", {}).get("symbol") not in ("SOL", "WSOL"):
                continue
            price = float(p["priceNative"])
            liq = float((p.get("liquidity") or {}).get("usd") or 0.0)
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if price > 0 and liq > best_liq:
            best, best_liq = p, liq
    return best


def extract_sample(p: dict, t: float) -> list:
    """One compact sample row (COLS order) from a DexScreener pair."""
    def g(k1, k2):
        d = p.get(k1)
        return d.get(k2) if isinstance(d, dict) else None

    def tx(w, side):
        d = g("txns", w)
        return int(d.get(side) or 0) if isinstance(d, dict) else None
    mc = p.get("marketCap") if p.get("marketCap") is not None else p.get("fdv")
    return [round(t, 1), _f(p.get("priceNative")), _f(p.get("priceUsd")), _f(g("liquidity", "usd")), _f(mc),
            _f(g("volume", "m5")), _f(g("volume", "h1")), tx("m5", "buys"), tx("m5", "sells"), tx("h1", "buys"),
            tx("h1", "sells"), _f(g("priceChange", "m5")), _f(g("priceChange", "h1"))]


def dex_get(url: str, timeout: float):
    req = urllib.request.Request(url, headers={"User-Agent": "meme-grad/1"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def batches(mints: list[str], size: int) -> list[list[str]]:
    size = max(1, min(int(size), 30))
    return [mints[i:i + size] for i in range(0, len(mints), size)]


class RateLimiter:
    """At most `per_min` requests in any 60 s window."""

    def __init__(self, per_min: int):
        self.per_min = max(1, int(per_min))
        self.sent: collections.deque[float] = collections.deque()

    def delay(self, now: float) -> float:
        while self.sent and now - self.sent[0] >= 60.0:
            self.sent.popleft()
        return 0.0 if len(self.sent) < self.per_min else 60.0 - (now - self.sent[0])

    def note(self, now: float) -> None:
        self.sent.append(now)


# ---- storage ------------------------------------------------------------------------------------------------------
def run_path(out_dir: str, ts: float) -> str:
    """Run file name from the run start (UTC); never an existing file."""
    base = os.path.join(out_dir, time.strftime("%Y-%m-%dT%H%MZ", time.gmtime(ts)))
    path, i = base + ".jsonl.gz", 2
    while os.path.exists(path):
        path, i = f"{base}-{i}.jsonl.gz", i + 1
    return path


def write_lines(path: str, lines: list[str]) -> None:
    """Write a whole run file at once (atomic: tmp + rename)."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(gzip.compress(("\n".join(lines) + "\n").encode("utf-8"), compresslevel=6))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def read_grad(path: str) -> list[dict]:
    """All grad lines of one file; keeps what decodes before a truncated or corrupt tail, skips bad lines."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return []
    text, pos = [], 0
    while pos < len(data):
        d = zlib.decompressobj(wbits=31)
        try:
            text.append(d.decompress(data[pos:]))
            if not d.eof:
                break                                   # truncated tail: keep what decoded
            pos = len(data) - len(d.unused_data)
        except zlib.error:
            nxt = data.find(b"\x1f\x8b\x08", pos + 1)
            if nxt < 0:
                break
            pos = nxt
    out = []
    for line in b"".join(text).split(b"\n"):
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict) and rec.get("kind") == "grad" and isinstance(rec.get("mint"), str):
            out.append(rec)
    return out


def merge_coins(lines: list[dict]) -> list[dict]:
    """Join each mint's lines (from several run files, in file order) into one coin: samples and pair changes in time
    order, the newest non-empty symbol, and the last line's `ended`."""
    coins: dict[str, dict] = {}
    for rec in lines:
        c = coins.get(rec["mint"])
        if c is None:
            c = coins[rec["mint"]] = {k: rec.get(k) for k in ("kind", "mint", "symbol", "migrated_at", "signature", "pool")}
            c.update(cols=rec.get("cols") or COLS, samples=[], pairs=[], runs=[])
        c["samples"] += [r for r in rec.get("samples") or [] if isinstance(r, list) and r]
        c["pairs"] += [p for p in rec.get("pairs") or [] if isinstance(p, list) and len(p) == 3]
        c["symbol"] = rec.get("symbol") or c["symbol"]
        c["ended"] = rec.get("ended")
        c["runs"].append(rec.get("run"))
    for c in coins.values():
        c["samples"].sort(key=lambda r: r[0])
        pairs, last = [], None
        for p in sorted(c["pairs"], key=lambda p: p[0]):
            if p[1:] != last:
                pairs.append(p)
                last = p[1:]
        c["pairs"] = pairs
    return list(coins.values())


def load_dir(out_dir: str) -> list[dict]:
    """Merged coins from every run file in `out_dir` (file names sort in time order)."""
    paths = sorted(glob.glob(os.path.join(out_dir, "*.jsonl.gz")))
    return merge_coins([r for p in paths for r in read_grad(p)])


def write_json_atomic(path: str, obj) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, separators=(",", ":"))
    os.replace(tmp, path)


# ---- tracker ------------------------------------------------------------------------------------------------------
@dataclass
class Coin:
    mint: str
    migrated_at: float
    symbol: str = ""
    signature: str = ""
    pool: str = ""
    pair: list = field(default_factory=list)        # last [dexId, pairAddress] (carried across runs)
    last_t: float | None = None                     # t of the last sample ever (None = never had pair data)
    samples: list = field(default_factory=list)     # this run only
    pairs: list = field(default_factory=list)       # this run only
    first_pu: float | None = None                   # first positive USD price ever seen (carried across runs)

    def state(self) -> dict:
        """Small resume state for grad_open.json (no samples)."""
        return {"mint": self.mint, "migrated_at": round(self.migrated_at, 3), "symbol": self.symbol,
                "signature": self.signature, "pool": self.pool, "pair": self.pair, "last_t": self.last_t,
                "first_pu": self.first_pu}

    @classmethod
    def from_state(cls, d: dict) -> "Coin":
        pair = d.get("pair")
        last_t = d.get("last_t")
        fp = _f(d.get("first_pu"))                  # optional: older grad_open.json files have no first_pu
        return cls(str(d["mint"]), float(d["migrated_at"]), str(d.get("symbol") or ""), str(d.get("signature") or ""),
                   str(d.get("pool") or ""), [str(x) for x in pair][:2] if isinstance(pair, list) else [],
                   float(last_t) if last_t is not None else None, first_pu=fp if fp and fp > 0 else None)

    def line(self, run: str, ended: str) -> str:
        return json.dumps({"kind": "grad", "run": run, "mint": self.mint, "symbol": self.symbol,
                           "migrated_at": round(self.migrated_at, 3), "signature": self.signature, "pool": self.pool,
                           "cols": COLS, "samples": self.samples, "pairs": self.pairs, "ended": ended}, separators=(",", ":"))


class Tracker:
    def __init__(self, gcfg: dict, dcfg: dict, out_dir: str, open_path: str, status_path: str, log=print,
                 fetch: Callable | None = None, run_start: float | None = None):
        self.track_s = float(gcfg["track_hours"]) * 3600
        self.give_up_s = float(gcfg["give_up_no_data_min"]) * 60
        self.max_tracked = int(gcfg["max_tracked"])
        self.batch = int(gcfg["batch"])
        self.rl = RateLimiter(int(gcfg["max_requests_per_min"]))
        self.url, self.timeout = dcfg["url"], float(dcfg["timeout_s"])
        self.out_dir, self.open_path, self.status_path = out_dir, open_path, status_path
        self.fetch = fetch or (lambda mints: dex_get(self.url + ",".join(mints), self.timeout))
        self.log = log
        self.run_start = time.time() if run_start is None else run_start
        self.run = time.strftime("%Y-%m-%dT%H%MZ", time.gmtime(self.run_start))
        self.active: dict[str, Coin] = {}
        self.done: list[str] = []                    # finished coins' lines for this run's file (written at the end)
        self.recent: collections.OrderedDict[str, None] = collections.OrderedDict()   # finished mints (dedupe)
        self.n = {"migrations_seen": 0, "tracked": 0, "finished": 0, "skipped_cap": 0, "dex_errors": 0,
                  "requests": 0, "samples": 0, "resumed": 0}
        self.ended = collections.Counter()
        self.received: collections.deque[float] = collections.deque()   # migration receipt times, last hour only
        self.recorded_before = 0                     # distinct coins in older run files (count_before(), once at startup)

    def add(self, mig: dict) -> bool:
        """Start tracking a parsed migration; False for duplicates or when over the cap."""
        self.n["migrations_seen"] += 1
        self.received.append(float(mig["migrated_at"]))
        self._prune(self.received[-1])
        mint = mig["mint"]
        if mint in self.active or mint in self.recent:
            return False
        if len(self.active) >= self.max_tracked:
            self.n["skipped_cap"] += 1
            return False
        self.active[mint] = Coin(mint, float(mig["migrated_at"]), "", mig.get("signature", ""), mig.get("pool", ""))
        self.n["tracked"] += 1
        return True

    def finish(self, mint: str, ended: str) -> None:
        c = self.active.pop(mint, None)
        if c is None:
            return
        self.done.append(c.line(self.run, ended))
        self.recent[mint] = None
        while len(self.recent) > 5000:
            self.recent.popitem(last=False)
        self.n["finished"] += 1
        self.ended[ended] += 1

    def expire(self, now: float) -> None:
        """Finish coins past track_hours ("done") and coins with no pair data give_up_no_data_min after migration."""
        for mint, c in list(self.active.items()):
            if now >= c.migrated_at + self.track_s:
                self.finish(mint, "done")
            elif c.last_t is None and now >= c.migrated_at + self.give_up_s:
                self.finish(mint, "no_data")

    def apply(self, pairs, mints: list[str], now: float) -> None:
        """Record one sample per mint that DexScreener knows; unknown mints get nothing this tick."""
        for mint in mints:
            c = self.active.get(mint)
            p = best_pair(pairs, mint) if c else None
            if p is None:
                continue
            t = round(now - c.migrated_at, 1)
            row = extract_sample(p, t)
            c.samples.append(row)
            c.last_t = t
            if c.first_pu is None and row[2] is not None and row[2] > 0:
                c.first_pu = row[2]
            self.n["samples"] += 1
            if not c.symbol:
                c.symbol = str((p.get("baseToken") or {}).get("symbol") or "")[:20]
            pair = [str(p.get("dexId") or ""), str(p.get("pairAddress") or "")]
            if c.pair != pair:
                c.pairs.append([t] + pair)
                c.pair = pair

    async def tick(self, stop: asyncio.Event | None = None, clock=time.time) -> None:
        """One sampling round over every active coin, rate limited."""
        self.expire(clock())
        for chunk in batches(list(self.active), self.batch):
            if stop is not None and stop.is_set():
                return
            wait = self.rl.delay(clock())
            if wait > 0:
                await asyncio.sleep(wait)
            self.rl.note(clock())
            self.n["requests"] += 1
            try:
                data = await asyncio.to_thread(self.fetch, chunk)
            except Exception as e:
                self.n["dex_errors"] += 1
                self.log(f"grad: dexscreener error {type(e).__name__}")
                continue
            self.apply(data if isinstance(data, list) else [], chunk, clock())

    # ---- persistence across runs ---------------------------------------------------------------------------------
    def close(self, now: float, resume: bool = True) -> str | None:
        """End of run: write this run's file once (finished coins + open coins as "continues", or as "run_end" without
        resume) and the small resume state. Returns the run file path (None if there was nothing to write)."""
        self.expire(now)
        if not resume:
            for mint in list(self.active):
                self.finish(mint, "run_end")
        lines = self.done + [c.line(self.run, "continues") for c in self.active.values() if c.samples or c.pairs]
        path = None
        if lines:
            path = run_path(self.out_dir, self.run_start)
            write_lines(path, lines)
        write_json_atomic(self.open_path, {"saved_at": round(now, 1), "run": self.run,
                                           "coins": [c.state() for c in self.active.values()]})
        return path

    def load_open(self, now: float) -> int:
        """Resume coins saved by the last run; coins whose window ended during the gap are finished now."""
        try:
            with open(self.open_path) as f:
                coins = json.load(f).get("coins") or []
        except (OSError, ValueError, AttributeError):
            return 0
        for d in coins:
            try:
                c = Coin.from_state(d)
            except (KeyError, TypeError, ValueError):
                continue
            if c.mint not in self.active:
                self.active[c.mint] = c
                self.n["resumed"] += 1
        self.expire(now)
        return self.n["resumed"]

    def status(self, now: float, final: bool = False) -> dict:
        return {"updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)), "run": self.run, "final": final,
                "open": len(self.active), **self.n, "ended": dict(self.ended)}

    def write_status(self, now: float, final: bool = False) -> None:
        write_json_atomic(self.status_path, self.status(now, final))

    # ---- live status (pure; pushed by grad_live.py) ---------------------------------------------------------------
    def _prune(self, now: float) -> None:
        while self.received and now - self.received[0] >= 3600.0:
            self.received.popleft()

    def count_before(self) -> int:
        """Distinct coins in the run files already in out_dir (a coin spanning runs counts once). Once, at startup."""
        mints: set = set()
        for p in glob.glob(os.path.join(self.out_dir, "*.jsonl.gz")):
            try:
                with gzip.open(p, "rb") as f:
                    for line in f:
                        m = MINT_RE.search(line, 0, 300) if line.startswith(b'{"kind":"grad"') else None
                        if m:
                            mints.add(m.group(1).decode("ascii", "replace"))
            except (OSError, EOFError, zlib.error):
                mints.update(d.get("mint") for d in read_grad(p) if d.get("mint"))   # truncated or corrupt
        self.recorded_before = len(mints)
        return self.recorded_before

    def _coin_view(self, c: Coin, now: float) -> dict:
        last = c.samples[-1] if c.samples else None
        pu = last[2] if last else None
        mult = round(pu / c.first_pu, 3) if pu and c.first_pu else None
        v = {"mint": c.mint, "symbol": c.symbol, "age_s": int(now - c.migrated_at), "pu": pu, "mult": mult}
        for k in ("liq", "mc", "v5", "b5", "s5", "pc5", "pc1h"):
            v[k] = last[COLS.index(k)] if last else None
        v.update(dex=c.pair[0] if c.pair else "", n=len(c.samples))
        return v

    def snapshot(self, now: float, ends_at: float) -> dict:
        """Small live view (well under 200 KB): counts, last-hour migrations, the 40 newest open coins, top 5 movers."""
        self._prune(now)
        views = [self._coin_view(c, now) for c in sorted(self.active.values(), key=lambda c: c.migrated_at, reverse=True)]
        movers = sorted((v for v in views if v["mult"] is not None and v["n"] >= 3), key=lambda v: v["mult"], reverse=True)
        return {"v": 1, "at": _iso(now), "run": self.run, "started_at": _iso(self.run_start), "ends_at": _iso(ends_at),
                "counts": {"open": len(self.active), **{k: self.n[k] for k in ("migrations_seen", "tracked", "finished",
                           "samples", "requests", "dex_errors", "resumed", "skipped_cap")}},
                "ended": dict(self.ended), "last_hour": sum(1 for t in self.received if t <= now),
                "recorded_before": self.recorded_before, "coins": views[:40], "movers": movers[:5]}


def _iso(ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


async def run(cfg: dict, minutes: float, paths: dict, stop: asyncio.Event, log=print, resume: bool = True) -> Tracker:
    """Record migrations for `minutes` (or until `stop`), then write the run file, the resume state and the status.
    Live status goes to Supabase every live_every_s ("running") and once at the end ("idle"); a no-op without env vars."""
    from .grad_live import publish_loop, push      # watch-only publisher; imports nothing the bot runs
    g = cfg["grad"]
    t0 = time.time()
    tr = Tracker(g, cfg["dexscreener"], paths["out_dir"], paths["open"], paths["status"], log, run_start=t0)
    log(f"grad: resumed {tr.load_open(t0)} open coins ({tr.n['finished']} finished during the gap)")
    log(f"grad: {tr.count_before()} coins in earlier run files")
    end, last_status = t0 + minutes * 60, 0.0
    feed = asyncio.create_task(run_migrations(cfg["feed"], tr.add, stop, log))
    pub = asyncio.create_task(publish_loop(tr, end, stop, float(g.get("live_every_s", 30)), log))
    try:
        while not stop.is_set() and time.time() < end:
            start = time.time()
            await tr.tick(stop)
            if time.time() - last_status >= float(g.get("status_every_s", 300)):
                tr.write_status(time.time())
                last_status = time.time()
                log(f"grad: open={len(tr.active)} " + " ".join(f"{k}={v}" for k, v in tr.n.items()))
            pause = max(0.0, min(float(g["sample_s"]) - (time.time() - start), end - time.time()))
            try:
                await asyncio.wait_for(stop.wait(), timeout=pause)
            except asyncio.TimeoutError:
                pass
    finally:
        stop.set()
        for task in (feed, pub):
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        path = tr.close(time.time(), resume)
        tr.write_status(time.time(), final=True)
        log(f"grad: wrote {path or 'no run file (nothing recorded)'}")
        await push(tr, "idle", time.time(), end, log)
    return tr
