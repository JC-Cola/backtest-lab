#!/usr/bin/env python3
"""WATCH-ONLY: record what graduated pump.fun coins do for 6 h after migration (src/meme/grad.py). No trading, no keys.

Runs on its own (workflow meme_grad), never next to the bot. Writes only one new data/meme/grad/<run start>.jsonl.gz per run,
agent_memory/grad_open.json (small resume state) and agent_memory/grad_status.json.
usage: meme_grad.py --minutes N [--no-resume]      |      meme_grad.py --summary [--dir data/meme/grad]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import signal
import statistics
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
from meme import grad  # noqa: E402

BUCKETS = [(-100, -90), (-90, -50), (-50, -10), (-10, 10), (10, 100), (100, 400), (400, float("inf"))]


def log(msg: str) -> None:
    print(time.strftime("%H:%M:%S ", time.gmtime()) + msg, flush=True)


def load_cfg(path: str) -> dict:
    with open(path) as f:
        return json.load(f)


def change_at(rec: dict, hours: float, tol_s: float = 300) -> float | None:
    """% price change (priceNative) from the first sample to the first sample at or after `hours` (minus tol_s)."""
    cols = rec.get("cols") or grad.COLS
    it, ip = cols.index("t"), cols.index("pn")
    rows = [r for r in rec.get("samples") or [] if isinstance(r, list) and len(r) > ip and r[ip]]
    if not rows:
        return None
    later = [r for r in rows if r[it] >= hours * 3600 - tol_s]
    return (later[0][ip] / rows[0][ip] - 1) * 100 if later else None


def summary(out_dir: str) -> str:
    recs = grad.load_dir(out_dir)                       # one merged coin per mint across all run files
    lines = [f"coins recorded: {len(recs)}"]
    if not recs:
        return "\n".join(lines)
    ended: dict[str, int] = {}
    for r in recs:
        ended[r.get("ended", "?")] = ended.get(r.get("ended", "?"), 0) + 1
    lines.append("ended: " + ", ".join(f"{k}={v}" for k, v in sorted(ended.items())))
    lines.append(f"median samples per coin: {statistics.median(len(r.get('samples') or []) for r in recs):g}")
    for h in (1, 3, 6):
        ch = [c for c in (change_at(r, h) for r in recs) if c is not None]
        lines.append(f"reached {h}h: {len(ch)}" + (f"  median change {statistics.median(ch):+.1f}%" if ch else ""))
        if ch:
            parts = []
            for lo, hi in BUCKETS:
                n = sum(1 for c in ch if lo <= c < hi)
                parts.append(f"{lo:g}..{hi:g}%: {n}")
            lines.append("    " + " | ".join(parts))
    return "\n".join(lines)


async def record(cfg: dict, minutes: float, resume: bool) -> None:
    g = cfg["grad"]
    paths = {k: os.path.join(ROOT, g[k]) for k in ("out_dir", "open", "status")}
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    tr = await grad.run(cfg, minutes, paths, stop, log, resume)
    log("grad: done " + json.dumps(tr.status(time.time(), final=True)))


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=345.0)
    ap.add_argument("--config", default=os.path.join(ROOT, "config", "meme_paper.json"))
    ap.add_argument("--no-resume", action="store_true", help="end open coins as run_end instead of continuing them next run")
    ap.add_argument("--summary", action="store_true")
    ap.add_argument("--dir", default=None, help="grad data dir for --summary (default from config)")
    a = ap.parse_args(argv)
    cfg = load_cfg(a.config)
    if a.summary:
        print(summary(a.dir or os.path.join(ROOT, cfg["grad"]["out_dir"])))
        return
    if not 0 < a.minutes <= 600:
        ap.error("--minutes must be in (0, 600]")
    asyncio.run(record(cfg, a.minutes, not a.no_resume))


if __name__ == "__main__":
    main()
