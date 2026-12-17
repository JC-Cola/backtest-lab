"""Session recorder: every watched token's price track (plus rug-check features for candidates) -> gzip JSONL, so the
tuner can replay exits and entries offline. PAPER ONLY, read-only: it only stores what the bot already polls.

File: <tracks_dir>/<UTC yyyy-mm-dd_HHMM>.jsonl.gz. Line 1 = {"kind":"session",...}; then one {"kind":"track",...} per token:
  mint, symbol, creator, created_at (epoch), creation_price, samples [[t_rel_s, vsol, vtok, rsol, complete(0/1)], ...],
  cand (null for non-candidates) = {t, age_s, mcap_mult, real_sol, verdict_t, verdict, reason, creator_pct, top10_pct, rc_score,
  mint_auth, freeze_auth, rugged, fatal_risks, outcome, entered}, plus "truncated": true when the session ended mid-track.
t_rel_s is seconds since the token's creation (== the `age` the live strategy sees).
"""
from __future__ import annotations

import gzip
import json
import os
import time
from dataclasses import dataclass, field

from .strategy import settled_max_mult

FORMAT = 1


def utc_stamp(ts: float) -> str:
    return time.strftime("%Y-%m-%d_%H%M", time.gmtime(ts))


@dataclass
class Track:
    mint: str
    symbol: str
    creator: str
    created_at: float
    creation_price: float
    curve_key: str
    samples: list = field(default_factory=list)
    cand: dict | None = None
    cand_abs: float = 0.0

    def to_dict(self, truncated: bool = False) -> dict:
        d = {"kind": "track", "mint": self.mint, "symbol": self.symbol, "creator": self.creator,
             "created_at": round(self.created_at, 3), "creation_price": float(f"{self.creation_price:.12g}"),
             "samples": self.samples, "cand": self.cand}
        if truncated:
            d["truncated"] = True
        return d


class Recorder:
    def __init__(self, rcfg: dict, scfg: dict, out_dir: str, start: float, end: float, cutoff: float, meta: dict | None = None,
                 log=print):
        self.max_tracked = int(rcfg.get("max_tracked", 300))
        self.track_s = float(rcfg.get("track_seconds", 600))
        self.partial_s = float(rcfg.get("partial_flush_s", 600))
        self.watch_s = float(scfg["watch_seconds"])
        self.path = os.path.join(out_dir, utc_stamp(start) + ".jsonl.gz")
        self.header = {"kind": "session", "format": FORMAT, "start": round(start, 3), "end": round(end, 3),
                       "cutoff": round(cutoff, 3), "watch_seconds": self.watch_s, "track_seconds": self.track_s, **(meta or {})}
        self.active: dict[str, Track] = {}
        self.done: list[str] = []           # finished tracks, already serialised (compact in memory)
        self.settled: list[tuple[float, float]] = []   # finished tracks as (created_at, max multiple in their first ten minutes)
        self.n_done = self.n_cand = self.n_samples = self.n_skipped_cap = 0
        self.last_flush = time.time()
        self.log = log

    # ---- recording ------------------------------------------------------------------------------------------
    def start(self, mint: str, symbol: str, creator: str, created_at: float, creation_price: float, curve_key: str) -> Track | None:
        """Begin a track for a watched (non-skipped) token. Capped at max_tracked concurrent tracks."""
        if mint in self.active:
            return self.active[mint]
        if len(self.active) >= self.max_tracked:
            self.n_skipped_cap += 1
            return None
        tr = self.active[mint] = Track(mint, symbol, creator, created_at, creation_price, curve_key)
        return tr

    def drop(self, mint: str) -> None:
        """Token turned out anomalous (not a normal curve): forget it, nothing is written."""
        self.active.pop(mint, None)

    def _end_t(self, tr: Track) -> float:
        end = tr.created_at + self.watch_s + 5          # matches the bot's watchlist expiry
        return max(end, tr.cand_abs + self.track_s) if tr.cand else end

    def keys(self, now: float) -> set[str]:
        """Curve keys that need polling only for the recorder: candidates past the watch window (<= max_tracked of them)."""
        out: set[str] = set()
        for tr in self.active.values():
            if tr.cand and now > tr.created_at + self.watch_s + 5 and now <= self._end_t(tr):
                out.add(tr.curve_key)
                if len(out) >= self.max_tracked:
                    break
        return out

    def sample_all(self, curves: dict, now: float) -> None:
        """Append one sample per active track from this poll's curves; finish tracks whose window has passed."""
        for mint, tr in list(self.active.items()):
            c = curves.get(tr.curve_key)
            if c is not None and now <= self._end_t(tr):
                tr.samples.append([round(now - tr.created_at, 1), round(c.vsol, 5), round(c.vtok), round(c.rsol, 5), int(c.complete)])
                self.n_samples += 1
            if now >= self._end_t(tr):
                self._finish(mint)

    def _finish(self, mint: str) -> None:
        tr = self.active.pop(mint, None)
        if tr is None or len(tr.samples) < 2:
            return
        self.done.append(json.dumps(tr.to_dict(), separators=(",", ":")))
        self.settled.append((tr.created_at, settled_max_mult(tr.samples, tr.creation_price)))
        self.n_done += 1

    def candidate(self, tok, now: float, age: float, mult: float, real_sol: float) -> None:
        """`tok` has mint/symbol/creator/created_at/creation_price/curve_key. Starts a track if the cap had skipped it."""
        tr = self.active.get(tok.mint) or self.start(tok.mint, tok.symbol, tok.creator, tok.created_at, tok.creation_price,
                                                     tok.curve_key)
        if tr is None or tr.cand is not None:
            return
        tr.cand_abs = now
        tr.cand = {"t": round(age, 1), "age_s": round(age, 1), "mcap_mult": round(mult, 4), "real_sol": round(real_sol, 4),
                   "verdict_t": None, "verdict": "unchecked", "reason": "", "creator_pct": None, "top10_pct": None,
                   "rc_score": None, "mint_auth": None, "freeze_auth": None, "rugged": None, "fatal_risks": [],
                   "outcome": "", "entered": False}
        self.n_cand += 1

    def verdict(self, mint: str, now: float, ok: bool, reason: str, metrics: dict) -> None:
        tr = self.active.get(mint)
        if tr is None or tr.cand is None:
            return
        m = metrics or {}
        if not ok:
            tr.cand["outcome"] = "rejected"
        tr.cand.update({"verdict_t": round(now - tr.created_at, 1), "verdict": "pass" if ok else "reject", "reason": reason,
                        "creator_pct": m.get("creator_pct"), "top10_pct": m.get("top10_pct"), "rc_score": m.get("rc_score"),
                        "mint_auth": m.get("mint_auth"), "freeze_auth": m.get("freeze_auth"), "rugged": m.get("rugged"),
                        "fatal_risks": list(m.get("fatal_risks") or []),
                        "feed_lag_s": m.get("feed_lag_s"), "holders_from": m.get("holders_from")})

    def xbuzz(self, mint: str, res: dict) -> None:
        """X buzz shadow result for a bought token: stored as a candidate feature for later tuning (not used to filter)."""
        tr = self.active.get(mint)
        if tr is not None and tr.cand is not None:
            tr.cand["x"] = {k: res.get(k) for k in ("status", "posts", "authors", "posts_10m", "newest_age_s")}

    def outcome(self, mint: str, outcome: str) -> None:
        tr = self.active.get(mint)
        if tr is not None and tr.cand is not None:
            tr.cand["outcome"], tr.cand["entered"] = outcome, outcome == "entered"

    def coins(self) -> list[tuple[float, float]]:
        """Every coin this session's file will hold (finished + in-progress tracks with 2+ samples, as replay.prepare keeps them) as
        (created_at, max multiple in its first ten minutes): the live input of strategy.HotMarket, same as replay builds from the file."""
        return self.settled + [(tr.created_at, settled_max_mult(tr.samples, tr.creation_price)) for tr in self.active.values()
                               if len(tr.samples) >= 2]

    # ---- persistence ----------------------------------------------------------------------------------------
    def due(self, now: float) -> bool:
        return now - self.last_flush >= self.partial_s

    def prepare(self, final: bool = False) -> list[str]:
        """All lines to write (header + finished + in-progress tracks). Call from the event-loop thread."""
        self.last_flush = time.time()
        live = [json.dumps(tr.to_dict(truncated=final), separators=(",", ":")) for tr in self.active.values()
                if len(tr.samples) >= 2]
        head = dict(self.header, final=final, written_at=round(time.time(), 1), n_tracks=len(self.done) + len(live))
        return [json.dumps(head, separators=(",", ":"))] + list(self.done) + live

    def write(self, lines: list[str]) -> str:
        """Atomic gzip write (safe to run in a worker thread)."""
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=6) as f:
            f.write("\n".join(lines) + "\n")
        os.replace(tmp, self.path)
        return self.path

    def flush(self, final: bool = False) -> str:
        return self.write(self.prepare(final))

    def stats(self) -> str:
        return (f"tracks={self.n_done + len(self.active)} samples={self.n_samples} candidates={self.n_cand} "
                f"cap_skipped={self.n_skipped_cap}")


def read_tracks(path: str) -> tuple[dict, list[dict]]:
    """(session header, track dicts) from one recorder file; tolerates a truncated gzip tail / bad lines."""
    head, tracks = {}, []
    try:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            for line in f:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if d.get("kind") == "session":
                    head = d
                elif d.get("kind") == "track":
                    tracks.append(d)
    except (OSError, EOFError):
        pass
    return head, tracks
