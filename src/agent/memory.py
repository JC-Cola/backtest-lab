"""The agent's memory on disk (agent_memory/). Read at the start of every session, appended to
after every trial, so a new session continues where the last one stopped.

- journal.jsonl (+ journal.part-NNNN.jsonl shards, <= PART_MAX each): one line per trial: spec, hash, scores, status, rejection reason, holdout result
- lessons.md    : a plain-language summary rewritten at the end of each session
"""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from agent import spec as S
from stats import bh_qvalues, deflated_sharpe_moments

ROOT = Path(__file__).resolve().parents[2] / "agent_memory"
PART_MAX = 40 * 1024 * 1024   # GitHub rejects files > 100 MB; the journal is sharded into immutable parts of <= this


def journal_files(root) -> list[Path]:
    """Journal shards in record order: journal.part-0001.jsonl, -0002, ..., then the live journal.jsonl."""
    root = Path(root)
    out = sorted(root.glob("journal.part-*.jsonl"))
    cur = root / "journal.jsonl"
    return out + [cur] if cur.exists() else out


def iter_records(root):
    """Every journal record (parsed dict) across all shards, in order; blank lines skipped."""
    for f in journal_files(root):
        with f.open() as fh:
            for line in fh:
                if line.strip():
                    yield json.loads(line)


def rotate_journal(root) -> list[tuple[Path, int]]:
    """If journal.jsonl > PART_MAX, move its lines into new parts of <= PART_MAX bytes (line boundaries),
    then empty it. Returns [(part path, line count)]. Parts are written complete (tmp + rename) before the truncate."""
    root = Path(root)
    cur = root / "journal.jsonl"
    if not cur.exists() or cur.stat().st_size <= PART_MAX:
        return []
    chunks, buf, size = [], [], 0
    for line in cur.read_bytes().splitlines():
        if not line.strip():
            continue
        line += b"\n"
        if buf and size + len(line) > PART_MAX:
            chunks.append(buf)
            buf, size = [], 0
        buf.append(line)
        size += len(line)
    if buf:
        chunks.append(buf)
    nums = [int(f.name.split("-")[1].split(".")[0]) for f in root.glob("journal.part-*.jsonl")]
    nxt, out = max(nums, default=0) + 1, []
    for i, c in enumerate(chunks):
        dst = root / f"journal.part-{nxt + i:04d}.jsonl"
        tmp = dst.with_suffix(".tmp")
        tmp.write_bytes(b"".join(c))
        tmp.replace(dst)
        out.append((dst, len(c)))
    cur.write_text("")
    return out


def _write_atomic(path: Path, recs):
    tmp = path.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(t, default=float) + "\n" for t in recs))
    tmp.replace(path)


class Memory:
    S = S  # spec module; subclasses swap in another grammar
    TITLE = "What the agent has learned so far"
    BEST_TITLE = "Best ideas on the search years (deflated by every trial run)"

    def __init__(self, root: Path = ROOT):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        self.path = root / "journal.jsonl"
        self.trials, self._loc = [], []   # _loc[i] = the shard file trial i lives in (never written into the record)
        for f in journal_files(root):
            for x in f.read_text().splitlines():
                if x.strip():
                    self.trials.append(json.loads(x))
                    self._loc.append(f)
        self.seen = {t["hash"] for t in self.trials if t.get("hash")}
        self._sr_cache = {}

    # ---------------------------------------------------------------- writing
    def add(self, rec: dict) -> dict:
        rec = {"n": len(self.trials) + 1, "ts": datetime.now(timezone.utc).isoformat(timespec="seconds")} | rec
        self.trials.append(rec)
        if rec.get("hash"):
            self.seen.add(rec["hash"])
        with self.path.open("a") as f:
            f.write(json.dumps(rec, default=float) + "\n")
        self._loc.append(self.path)
        self._rotate()
        return rec

    def _rotate(self):
        parts = rotate_journal(self.root)
        if parts:
            idx = [i for i, p in enumerate(self._loc) if p == self.path]
            k = 0
            for dst, cnt in parts:
                for i in idx[k:k + cnt]:
                    self._loc[i] = dst
                k += cnt

    def _rewrite(self, files):
        for f in files:
            _write_atomic(f, [t for t, p in zip(self.trials, self._loc) if p == f])

    def update(self, n: int, **fields):
        self.trials[n - 1].update(fields)
        self._rewrite({self._loc[n - 1]})

    # ---------------------------------------------------------------- reading
    def scored(self, market=None):
        return [t for t in self.trials if t.get("status") in ("scored", "promoted")
                and (market is None or t["spec"]["market"] == market)]

    def trial_sharpes(self, market: str) -> list[float]:
        """Every scored trial ever run on this market counts toward the deflation."""
        return [t["daily_sr"] for t in self.trials if t.get("daily_sr") is not None and t["spec"]["market"] == market]

    def current_reward(self, t: dict) -> float:
        """A trial's reward re-deflated against EVERY trial run on its market so far, so an early
        lucky find loses its shine as the search grows."""
        if "T" not in t:
            return t.get("reward", 0.0)
        srs = self._sr_cache.setdefault(t["spec"]["market"], self.trial_sharpes(t["spec"]["market"]))
        d = deflated_sharpe_moments(t["daily_sr"], t["T"], t["skew"], t["kurt"], srs)
        return float(d if t.get("consistent") else d * 0.5)

    def top(self, k=10, market=None):
        self._sr_cache = {}
        return sorted(self.scored(market), key=lambda t: -self.current_reward(t))[:k]

    def signal(self, t: dict) -> float:
        """The per-trial number feature_weights learns from (higher = better). Default: the deflated reward;
        subclasses whose reward has collapsed to a constant (the intraday agent) override it."""
        return t["reward"]

    def feature_weights(self) -> dict:
        """Learned preference: features that appear in well-scoring trials get proposed more."""
        acc = defaultdict(list)
        sc = self.scored()
        for t in sc:
            sg = self.signal(t)
            for f in self.S.features_used(t["spec"]):
                acc[f].append(sg)
        base = np.mean([self.signal(t) for t in sc]) if sc else 0.0  # relative weights
        return {f: float(np.clip(np.exp(4 * (np.mean(v) - base)), 0.2, 5.0)) for f, v in acc.items()}

    def holdout_tests(self):
        return [t for t in self.trials if t.get("holdout")]

    def prior_window_pvalues(self) -> list[float]:
        """Coin-flip p-values of every human-hunt test already run on the same held-out years."""
        f = ROOT.parent / "results" / "results.json"
        if not f.exists():
            return []
        res = json.loads(f.read_text())["results"]
        return [r["coin_flip"]["p_value"] for r in res if r.get("coin_flip")]

    def update_many(self, upd: dict):
        """upd = {trial n: fields}; one journal rewrite for all of them."""
        if upd:
            for n, f in upd.items():
                self.trials[n - 1].update(f)
            self._rewrite({self._loc[n - 1] for n in upd})

    def holdout_p(self, t: dict) -> float:
        """The p-value that enters BH for one shot (subclasses may swap the null)."""
        return t["holdout"]["p_value"]

    def holdout_verdicts(self) -> list[dict]:
        """Benjamini-Hochberg across EVERY test ever run on the held-out years: the agent's shots
        plus all earlier hunt tests, because those years have already been searched."""
        hs = self.holdout_tests()
        if not hs:
            return []
        prior = self.prior_window_pvalues()
        qs = bh_qvalues([self.holdout_p(t) for t in hs] + prior)[: len(hs)]
        out = []
        for t, q in zip(hs, qs):
            h = t["holdout"]
            ok = q < 0.10 and h["sharpe"] > 0 and h["sharpe_2x_cost"] > 0
            out.append({"n": t["n"], "hash": t["hash"], "q": float(q), "pass": bool(ok), "spec": t["spec"]})
        return out

    # ---------------------------------------------------------------- lessons
    def lesson_line(self, t: dict) -> str:
        return (f"- reward now {self.current_reward(t):.3f} (when found {t['reward']:.3f}) | folds {t['fold_sharpes']} "
                f"| {self.S.describe(t['spec'])}")

    def write_lessons(self, session_note: str = ""):
        sc = self.scored()
        rej = [t for t in self.trials if t.get("status") == "rejected"]
        reasons = defaultdict(int)
        for t in rej:
            reasons[t["reason"].split(" (")[0].split(":")[0]] += 1
        w = sorted(self.feature_weights().items(), key=lambda x: -x[1])
        hv = self.holdout_verdicts()
        lines = [
            f"# {self.TITLE}", "",
            f"Updated {datetime.now(timezone.utc).date()}. {len(self.trials)} trials in total: "
            f"{len(sc)} scored, {len(rej)} rejected, {len(hv)} sent to the held-out test, "
            f"{sum(v['pass'] for v in hv)} passed it.", "",
            f"## {self.BEST_TITLE}", "",
        ]
        for t in self.top(10):
            lines.append(self.lesson_line(t))
        lines += ["", "## Features that tend to help (learned weights, 1 = average)", ""]
        lines += [f"- {f}: {v:.2f}" for f, v in w[:8]]
        lines += ["", "## Features that tend to hurt", ""]
        lines += [f"- {f}: {v:.2f}" for f, v in w[-5:]]
        lines += ["", "## Why ideas were rejected", ""]
        lines += [f"- {k}: {v}" for k, v in sorted(reasons.items(), key=lambda x: -x[1])]
        lines += ["", f"## Held-out tests (one shot each; BH-corrected together with the "
                  f"{len(self.prior_window_pvalues())} earlier hunt tests on the same years)", ""]
        for v in hv:
            lines.append(f"- {'PASS' if v['pass'] else 'fail'} (q={v['q']:.2f}) {self.S.describe(v['spec'])}")
        if session_note:
            lines += ["", "## Last session", "", session_note]
        (self.root / "lessons.md").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    import sys
    if len(sys.argv) == 3 and sys.argv[1] == "--rotate":
        for f, n in rotate_journal(sys.argv[2]):
            print(f"{f.name}: {n} records, {f.stat().st_size} bytes")
    else:
        sys.exit("usage: python -m agent.memory --rotate <root>")
