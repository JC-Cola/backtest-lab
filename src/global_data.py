"""Study 19 data: Dukascopy's free historical feed (documented bi5 files), 1-minute candles, cached under data/global/.

    https://datafeed.dukascopy.com/datafeed/<INSTRUMENT>/<YYYY>/<MM-1, 2 digits>/<DD>/<BID|ASK>_candles_min_1.bi5

One file = one UTC day, LZMA-compressed, records of 24 bytes big-endian: seconds since 00:00 UTC, open, close, low, high
(integers = price x SCALE), float32 volume. Raw files are kept in data/global/raw/ (0-byte file = the server has no data that
day), merged per instrument into data/global/<INST>_bid.pkl / <INST>_ask.pkl (UTC bar-start index).

BID is downloaded for every weekday; ASK only for every ASK_EVERY-th weekday (a spread sample; the server is slow, ~0.7 files/s).
START = 2021-01-01 (study 19 window), newest day first so an interrupted run still covers the most recent years.

    .venv/bin/python src/global_data.py            # download everything missing, build the pickles (resumable)
"""
from __future__ import annotations

import json
import lzma
import os
import random
import struct
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DIR = ROOT / "data" / "global"
RAW = DIR / "raw"
BASE = "https://datafeed.dukascopy.com/datafeed"
START = date(2021, 1, 1)
ASK_EVERY = 20
WORKERS, LOW_WORKERS = int(os.environ.get("STUDY22_WORKERS") or os.environ.get("STUDY19_WORKERS", 8)), 4   # 8 by owner's instruction; env override for a latency-bound server
# instrument -> integer price scale of the bi5 records (checked against known prices: USDJPY 132.343, EURUSD 1.07xxx)
SCALE = {"DEUIDXEUR": 1000, "GBRIDXGBP": 1000, "JPNIDXJPY": 1000, "EURUSD": 100000, "GBPUSD": 100000, "USDJPY": 1000}
INSTRUMENTS = list(SCALE)
# Study 22 (2026-12-07): US index CFDs for the overnight session. Their integer price scale is NOT known in advance, so it is
# checked on the first downloaded day (detect_scale) and recorded in data/global/scales.json; they are deliberately NOT in SCALE /
# INSTRUMENTS, so study 19 (which iterates INSTRUMENTS) behaves exactly as before.
INSTRUMENTS22 = ["USA500IDXUSD", "USATECHIDXUSD"]
SCALE_CANDIDATES = (1, 10, 100, 1000)
PLAUSIBLE = {"USA500IDXUSD": (1500.0, 10000.0), "USATECHIDXUSD": (3000.0, 40000.0)}     # SPX / NDX levels
SCALES_FILE = "scales.json"
REC = struct.Struct(">IIIIIf")
REC_DT = np.dtype([("t", ">u4"), ("o", ">u4"), ("c", ">u4"), ("l", ">u4"), ("h", ">u4"), ("v", ">f4")])  # file order: time, open, close, low, high, volume


SUNDAY_FX = ("EURUSD", "GBPUSD")      # Monday's 00:00 London is Sunday 23:00 UTC in summer: the Asian-range rule needs Sunday's file


def weekdays(start: date, end: date, sundays=False):
    d = start
    while d <= end:
        if d.weekday() < 5 or (sundays and d.weekday() == 6):
            yield d
        d += timedelta(days=1)


def want_ask(d: date) -> bool:
    """Deterministic spread sample: every ASK_EVERY-th weekday (rotates through the weekdays)."""
    return (d.toordinal() // 7 * 5 + d.weekday()) % ASK_EVERY == 0


def raw_path(inst: str, d: date, side: str) -> Path:
    return RAW / inst / f"{d.year}" / f"{d.month:02d}" / f"{d.day:02d}_{side}.bi5"


def url(inst: str, d: date, side: str) -> str:
    return f"{BASE}/{inst}/{d.year}/{d.month - 1:02d}/{d.day:02d}/{side}_candles_min_1.bi5"


class ScaleError(RuntimeError):
    """No candidate integer scale puts the instrument's mid in its plausible price range (or the check has no data)."""


def detect_scale(inst: str, bid_blob: bytes, ask_blob: bytes | None = None, d: date | None = None) -> int:
    """Pick the scale in SCALE_CANDIDATES that puts the median mid close of one day's file(s) inside PLAUSIBLE[inst].
    Exactly one fitting scale -> it. Several fit (NDX's range spans more than 10x) -> the one nearest the range's geometric centre.
    None fits, or the day is empty -> ScaleError (never guesses)."""
    lo, hi = PLAUSIBLE[inst]
    closes = []
    for blob in (bid_blob, ask_blob):
        if blob:
            a = np.frombuffer(lzma.decompress(blob), dtype=REC_DT)
            if len(a):
                closes.append(np.median(a["c"].astype(float)))
    if not closes:
        raise ScaleError(f"{inst}: the scale check day has no data")
    raw = float(np.mean(closes))
    fit = [sc for sc in SCALE_CANDIDATES if lo <= raw / sc <= hi]
    if not fit:
        raise ScaleError(f"{inst}: median raw close {raw:.0f} / {SCALE_CANDIDATES} = {[round(raw / sc, 2) for sc in SCALE_CANDIDATES]} "
                         f"never falls in the plausible range {lo:.0f}..{hi:.0f}{f' (day {d})' if d else ''}")
    centre = (lo * hi) ** 0.5
    return min(fit, key=lambda sc: abs(np.log(raw / sc / centre)))


def scale_of(inst: str) -> int:
    """Integer scale of an instrument: the fixed table for study 19's, the recorded check result (scales.json) for study 22's."""
    if inst in SCALE:
        return SCALE[inst]
    f = DIR / SCALES_FILE
    got = json.loads(f.read_text()) if f.exists() else {}
    if inst not in got:
        raise ScaleError(f"{inst}: price scale not checked yet (run detect_scale on the first downloaded day)")
    return int(got[inst])


def record_scale(inst: str, scale: int) -> None:
    f = DIR / SCALES_FILE
    got = json.loads(f.read_text()) if f.exists() else {}
    got[inst] = int(scale)
    DIR.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(got))


def parse_bi5(blob: bytes, d: date, scale: int) -> pd.DataFrame:
    """Decode one day's file into a frame indexed by UTC bar-start time (open/high/low/close/volume as floats)."""
    if not blob:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
    raw = lzma.decompress(blob)
    if len(raw) % REC.size:
        raise ValueError(f"bi5 length {len(raw)} not a multiple of {REC.size}")
    a = np.frombuffer(raw, dtype=REC_DT)
    out = pd.DataFrame({"open": a["o"] / scale, "high": a["h"] / scale, "low": a["l"] / scale, "close": a["c"] / scale,
                        "volume": a["v"].astype(float)})
    out.index = pd.DatetimeIndex(pd.Timestamp(d, tz="UTC") + pd.to_timedelta(a["t"].astype(np.int64), unit="s"), name="ts")
    return out


def fetch(inst: str, d: date, side: str, tries=5, timeout=40):
    """Download one file into the raw cache (skips what exists). Returns (bytes stored: 0 = no data that day, -1 = gave up;
    attempts made; failed attempts). Exponential backoff with jitter on 429/5xx/timeouts, at most `tries` attempts."""
    p = raw_path(inst, d, side)
    if p.exists():
        return p.stat().st_size, 0, 0
    p.parent.mkdir(parents=True, exist_ok=True)
    bad = 0
    for k in range(tries):
        try:
            req = urllib.request.Request(url(inst, d, side), headers={"User-Agent": "Mozilla/5.0"})
            b = urllib.request.urlopen(req, timeout=timeout).read()
            if b:
                lzma.decompress(b)                       # validate before caching
            tmp = p.with_suffix(".tmp")
            tmp.write_bytes(b)
            tmp.replace(p)                               # atomic: a stopped run never leaves a half file
            return len(b), k + 1 + 0, bad
        except urllib.error.HTTPError as e:
            if e.code == 404:
                p.write_bytes(b"")
                return 0, k + 1, bad
            bad += 1
        except Exception:
            bad += 1
        time.sleep(min(30, 2 ** (k + 1)) * (0.5 + random.random()))   # exponential backoff + jitter
    return -1, tries, bad


def job_list(start: date = START, end: date | None = None, insts=INSTRUMENTS):
    """Every (instrument, day, side) file the study wants in [start, end]: BID each weekday (plus Sundays for the London FX pairs),
    ASK on the spread-sample days."""
    end = end or (date.today() - timedelta(days=1))
    jobs = []
    for inst in insts:
        for d in weekdays(start, end, inst in SUNDAY_FX):
            jobs.append((inst, d, "BID"))
            if d.weekday() < 5 and want_ask(d):
                jobs.append((inst, d, "ASK"))
    return jobs


def job_list22(start: date, end: date, insts=INSTRUMENTS22):
    """Study 22: BID and ASK for every weekday (the overnight session of day d lies inside UTC day d; the 16:00 ET close of the
    previous weekday inside its UTC day), no spread sampling."""
    return [(inst, d, side) for inst in insts for d in weekdays(start, end) for side in ("BID", "ASK")]


def missing(start: date, end: date, insts=INSTRUMENTS, jobs=None):
    """Wanted files not in the raw cache yet (a 0-byte file counts as present: the server had no data that day)."""
    return [j for j in (jobs if jobs is not None else job_list(start, end, insts)) if not raw_path(*j).exists()]


def complete_span(end: date, insts=INSTRUMENTS, floor: date = START):
    """Earliest date D (>= floor) such that every wanted file in [D, end] exists for ALL instruments (None if even `end` is missing),
    found by walking back from `end` to the newest missing file."""
    miss = missing(floor, end, insts)
    if not miss:
        return floor
    newest = max(j[1] for j in miss)
    return None if newest >= end else newest + timedelta(days=1)


def download(end: date | None = None, workers=WORKERS, insts=INSTRUMENTS, chunk=48, start: date = START, deadline: float | None = None,
             jobs_fn=None):
    """Newest-first parallel fetch. Starts with `workers` threads; if more than ~10% of a chunk's files exhaust their retries the
    pool drops to LOW_WORKERS for the rest of the run. Existing files are skipped, so the run is resumable. `deadline` = a
    time.time() value after which no new chunk is started (the caller still has to save its cache)."""
    end = end or (date.today() - timedelta(days=1))
    todo = sorted(missing(start, end, insts, jobs=jobs_fn(start, end, insts) if jobs_fn else None), key=lambda j: (-j[1].toordinal(), j[0], j[2]))  # newest first
    print(f"{len(todo)} files to fetch, {workers} workers", flush=True)
    done = failed = 0
    t0 = time.time()
    for a in range(0, len(todo), chunk):
        if deadline is not None and time.time() > deadline:
            print("  deadline reached, stopping (resumable)", flush=True)
            break
        with ThreadPoolExecutor(workers) as ex:
            res = list(ex.map(lambda j: fetch(*j), todo[a:a + chunk]))
        gave_up = sum(r[0] < 0 for r in res)
        done += len(res)
        failed += gave_up
        # Dukascopy answers many first attempts with 503/429 even when healthy (retries succeed), so the drop rule counts files
        # that exhausted all their retries, not individual failed attempts (which ran ~40% and would pin the pool at 4 workers).
        if workers > LOW_WORKERS and gave_up / len(res) > 0.10:
            workers = LOW_WORKERS
            print(f"  {gave_up}/{len(res)} files gave up after retries (>10%): dropping to {workers} workers", flush=True)
        if (a // chunk) % 4 == 3:
            print(f"  {done}/{len(todo)}  failed {failed}  {done / (time.time() - t0):.2f} files/s  workers {workers}", flush=True)
    print(f"fetched {done - failed}, failed {failed}", flush=True)
    return failed


def build(inst: str, side: str) -> pd.DataFrame:
    parts = []
    for p in sorted((RAW / inst).glob(f"*/*/*_{side}.bi5")):
        if p.stat().st_size == 0:
            continue
        d = date(int(p.parent.parent.name), int(p.parent.name), int(p.name[:2]))
        parts.append(parse_bi5(p.read_bytes(), d, scale_of(inst)))
    df = pd.concat(parts).sort_index() if parts else pd.DataFrame()
    df = df[~df.index.duplicated()]
    df.to_pickle(DIR / f"{inst}_{side.lower()}.pkl")
    return df


def load(inst: str, side: str = "bid") -> pd.DataFrame:
    """Cached UTC minute bars of one instrument (build() must have run)."""
    return pd.read_pickle(DIR / f"{inst}_{side}.pkl")


if __name__ == "__main__":
    DIR.mkdir(parents=True, exist_ok=True)
    bad = download()
    for inst in INSTRUMENTS:
        for side in ("BID", "ASK"):
            df = build(inst, side)
            print(inst, side, len(df), df.index.min(), df.index.max(), flush=True)
    sys.exit(1 if bad else 0)
