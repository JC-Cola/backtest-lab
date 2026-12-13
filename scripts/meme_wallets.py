#!/usr/bin/env python3
"""Watch-only: look up launch insiders (meme/wallets.py) for every recorded coin the v5 buy rule would have taken.

Runs on its own (workflow meme_wallets), never next to the bot's reads. Appends to agent_memory/meme_wallets.csv; resumable.
usage: meme_wallets.py [--limit N] [--max-min M] [--out CSV]
"""
from __future__ import annotations

import argparse
import csv
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import meme_strategy_lab as lab  # noqa: E402
from meme import wallets  # noqa: E402
from meme.broker import append_csv, iso  # noqa: E402

RULE = {"mult": 2.0, "max_mult": 4.0, "max_creator": 0.01}      # fixed on purpose: later rule changes keep the sample comparable


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tracks", default=os.path.join(lab.ROOT, "data", "meme", "tracks"))
    ap.add_argument("--out", default=os.path.join(lab.ROOT, "agent_memory", "meme_wallets.csv"))
    ap.add_argument("--limit", type=int, default=400)
    ap.add_argument("--max-min", type=float, default=60.0)
    a = ap.parse_args(argv)
    done = set()
    if os.path.exists(a.out):
        with open(a.out, newline="") as f:
            done = {r["mint"] for r in csv.DictReader(f)}
    todo = [(p, d) for p in lab.load(a.tracks)[1] if p.mint not in done for d in [lab.ember_entry(p, RULE)] if d is not None]
    rpc, t0, n = wallets.Rpc(), time.time(), 0
    print(f"{len(todo)} coins to look up, {len(done)} already done")
    for p, d in todo[::-1][:a.limit]:                           # newest first
        if time.time() - t0 > a.max_min * 60:
            break
        try:
            r = wallets.analyse(rpc, p.mint, p.creator, p.created + d)
        except (RuntimeError, KeyError, TypeError, IndexError) as e:
            print(f"{p.symbol} {p.mint[:6]}: {type(e).__name__} {e}")       # not written: tried again next time
            continue
        append_csv(a.out, wallets.COLS, {"mint": p.mint, "symbol": p.symbol, "decided_at": iso(p.created + d), **r})
        n += 1
    print(f"{n} coins done, {rpc.calls} requests, {(time.time() - t0) / 60:.1f} min")


if __name__ == "__main__":
    main()
