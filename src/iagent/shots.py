"""The budgeted held-out protocol of the intraday agent (methods change 2026-11-23, see INTRADAY_AGENT.md).

The deflated Sharpe over ~27.6k trials can never reach 0.95 again, so it no longer gates the held-out test. Instead:
  * at most K_PER_MONTH held-out shots per calendar month;
  * each shot goes to the best not-yet-tested idea by a ROBUSTNESS score computed on the SEARCH years only;
  * a shot may not be a near-duplicate of a tested idea (similar());
  * (2026-12-01) a shot may not share family_of() with a CLEARLY failed (BH q >= 0.5) tested shot of the last 180 days (same market/side/time and its primary entry feature anywhere in the candidate's entry conditions);
  * (2026-12-01) at most 1 shot per PACE_DAYS since the latest shot record (K_PER_MONTH stays the hard cap);
  * a pass needs BH significance across ALL shots ever + beating the live noise band at 2x costs (IMemory.holdout_verdicts).
  * (2026-12-10) the p-value entering BH is the RANDOM-DAYS null (iagent/nulls.py, "random_days_v1"): same timing/structure on randomly
    drawn held-out days. The old coin-flip null (same days, only the entry minute moves) was miscalibrated by the known-answer audit
    and survives only as p_coin_flip (information). Shots spent before the change are re-scored in heldout_rescore.json.
Nothing here touches the held-out years except the injected holdout function, called once per spent shot."""
from __future__ import annotations

import heapq
from datetime import datetime, timedelta, timezone

import numpy as np

from iagent import spec as S

K_PER_MONTH = 5            # hard cap per calendar month (3 until 2026-12-03, raised to 5 when the global markets joined)
FAIL_Q = 0.5               # only a CLEAR failure (BH q >= 0.5) blocks its family; near-misses do not
FAMILY_BLOCK_DAYS = 180    # a family block expires 180 days after the failed shot (new held-out data by then)
PACE_DAYS = 6              # at most 1 shot per 6 days since the latest shot record (9 until 2026-12-03; 6 lets K=5 fit in a month)
MIN_ROBUST_TRADES = 150     # search-year trades (about 1 per 8 trading days) for a fold-level Sharpe to mean anything
SIM_Q = 5                   # percentile tolerance of the similarity rule
MAX_EVALS = 200             # cap on 2x-cost re-evaluations of old journal records per pick


def robustness(t: dict) -> float:
    """0 = not eligible. Else min(median fold Sharpe at 1x costs, median fold Sharpe at 2x costs), where eligible means
    all 3 folds positive (at 1x and, when known, at 2x costs) and at least MIN_ROBUST_TRADES trades. Without
    fold_sharpes_2x (old records) the 1x median is a provisional upper bound (see has_2x)."""
    f1, f2 = t.get("fold_sharpes"), t.get("fold_sharpes_2x")
    if not f1 or len(f1) < 3 or t.get("trades", 0) < MIN_ROBUST_TRADES or min(f1) <= 0:
        return 0.0
    m = float(np.median(f1))
    if f2:
        if min(f2) <= 0:
            return 0.0
        m = min(m, float(np.median(f2)))
    return m


def has_2x(t: dict) -> bool:
    return bool(t.get("fold_sharpes_2x"))


def similar(a: dict, b: dict) -> bool:
    """Near-duplicate rule: same hash, or identical in market/side/time with the same (feature, op) conditions whose
    percentiles each differ by at most SIM_Q (a mere threshold tweak). The exit hold, stop_bp and target_r are ignored: the
    same idea with and without a stop (or another hold/target) is one idea and must not spend a second held-out shot."""
    if S.spec_hash(a) == S.spec_hash(b):
        return True
    a, b = S.canonical(a), S.canonical(b)
    if any(a.get(k) != b.get(k) for k in ("market", "side", "time")):
        return False
    ca, cb = sorted(a["entry"], key=lambda c: (c["feature"], c["op"])), sorted(b["entry"], key=lambda c: (c["feature"], c["op"]))
    if [(c["feature"], c["op"]) for c in ca] != [(c["feature"], c["op"]) for c in cb]:
        return False
    return all(abs(x["q"] - y["q"]) <= SIM_Q for x, y in zip(ca, cb))


def family_of(spec: dict) -> tuple:
    """Idea family: market, side, time and the PRIMARY entry feature (the first entry condition as written). A failed
    shot blocks its whole family, so swapping the second/third filter cannot escape it."""
    return (spec.get("market"), spec.get("side"), spec.get("time"), spec["entry"][0]["feature"])


def _ts(t: dict) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(t["holdout"].get("ts") or t.get("ts", "")))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def in_family(spec: dict, fam: tuple) -> bool:
    """Order-independent: market/side/time match AND the failed family's primary feature appears anywhere in the
    candidate's entry conditions (so 'consol_30 and gap' is blocked by a failed gap family)."""
    return (spec.get("market"), spec.get("side"), spec.get("time")) == fam[:3] and any(c["feature"] == fam[3] for c in spec["entry"])


def blocked_families(mem, now: datetime | None = None) -> dict:
    """{family: expiry} for tested shots that CLEARLY failed (BH q >= FAIL_Q; near-misses do not block) and are younger
    than FAMILY_BLOCK_DAYS. Fails closed: if verdicts cannot be computed, every tested shot counts as a clear failure; a
    shot without a timestamp never expires."""
    now = now or datetime.now(timezone.utc)
    tests = mem.holdout_tests()
    try:
        q = {v["n"]: v["q"] for v in mem.holdout_verdicts()}
    except Exception:
        q = {}
    out = {}
    for t in tests:
        if q.get(t["n"], 1.0) < FAIL_Q:
            continue
        ts = _ts(t)
        exp = ts + timedelta(days=FAMILY_BLOCK_DAYS) if ts else datetime.max.replace(tzinfo=timezone.utc)
        if exp > now:
            f = family_of(t["spec"])
            out[f] = max(out.get(f, exp), exp)
    return out


def last_shot_ts(mem) -> datetime | None:
    return max(filter(None, map(_ts, mem.holdout_tests())), default=None)


def next_allowed(mem) -> datetime | None:
    """Earliest time the next shot may be spent (None = no shot spent yet)."""
    last = last_shot_ts(mem)
    return last + timedelta(days=PACE_DAYS) if last else None


def paced_ok(mem, now: datetime) -> bool:
    na = next_allowed(mem)
    return na is None or now >= na


def month_key(now: datetime) -> str:
    return now.astimezone(timezone.utc).strftime("%Y-%m")


def shots_this_month(mem, now: datetime) -> int:
    k = month_key(now)
    return sum(1 for t in mem.holdout_tests() if str(t["holdout"].get("ts") or t.get("ts", ""))[:7] == k)


PAPER_SHOTS = 3   # (2026-12-10, owner) of the K_PER_MONTH shots, up to 3 go to paper-sourced ideas first (1 until then)
PAPER = "web"   # journal proposer of ideas taken from published research (SSRN / arXiv / quant blogs, with source_url)


def paper_shot_due(mem, now: datetime) -> bool:
    """Up to PAPER_SHOTS of the K monthly shots go to the best paper-sourced idea first (1 from 2026-12-01, 3 from 2026-12-10):
    due while fewer than PAPER_SHOTS paper ideas were tested this calendar month. Evolved ideas fit the search years harder, so
    on robustness alone they always win. With no eligible paper idea the shot falls back to the best idea of any source."""
    k = month_key(now)
    return sum(1 for t in mem.holdout_tests() if t.get("proposer") == PAPER
               and str(t["holdout"].get("ts") or t.get("ts", ""))[:7] == k) < PAPER_SHOTS


def next_shot(mem, evaluate, exclude=(), now: datetime | None = None, proposer: str | None = None):
    """Best untested, non-duplicate trial by robustness, or None. `evaluate(spec) -> {fold_sharpes, fold_sharpes_2x,
    trades}` fills in 2x-cost folds for old records (written back to the journal). Lazy greedy: 2x costs can only lower
    a score, so the best provisional candidate is re-scored until the top one is exact. `proposer`: only that source's ideas."""
    tested = [t["spec"] for t in mem.holdout_tests()] + list(exclude)
    banned = set(blocked_families(mem, now)) | {family_of(x) for x in exclude}
    heap = [(-robustness(t), t["n"]) for t in mem.scored()
            if not t.get("holdout") and robustness(t) > 0 and (proposer is None or t.get("proposer") == proposer)]
    heapq.heapify(heap)
    evals, upd = 0, {}
    try:
        while heap:
            _, n = heapq.heappop(heap)
            t = mem.trials[n - 1]
            if not has_2x(t):
                if evals >= MAX_EVALS:
                    continue
                evals += 1
                r = evaluate(t["spec"])
                if r:
                    t.update(r)
                    upd[n] = r
                    if robustness(t) > 0:
                        heapq.heappush(heap, (-robustness(t), n))
                continue
            if any(in_family(t["spec"], f) for f in banned) or any(similar(t["spec"], x) for x in tested):
                continue
            return t
        return None
    finally:
        mem.update_many(upd)


def plan(mem, evaluate, k: int = K_PER_MONTH, now: datetime | None = None) -> list[dict]:
    """What the next shots WOULD be (no held-out access): each pick excludes near-duplicates and families of the earlier
    picks. Pacing allows one shot per run, so at most 1 pick, and none while paced out or the month's cap is spent."""
    now = now or datetime.now(timezone.utc)
    out = []
    if not paced_ok(mem, now):
        return out
    for _ in range(min(k, 1, K_PER_MONTH - shots_this_month(mem, now))):
        ex = [x["spec"] for x in out]
        t = (next_shot(mem, evaluate, ex, now, proposer=PAPER) if paper_shot_due(mem, now) else None) or next_shot(mem, evaluate, ex, now)
        if t is None:
            break
        out.append(t)
    return out


def spend(mem, market, evaluate, holdout_fn, now: datetime | None = None, log=lambda *a: None, emit=None, extra=None) -> list[int]:
    """Spend the remaining shots of this calendar month. market(spec) -> Market; holdout_fn(market, spec, hash) -> dict;
    extra(market, spec) -> dict merged into the held-out record (single-stock benchmark, lockbox confirmation)."""
    now = now or datetime.now(timezone.utc)
    spent = []

    def shoot(t, more=None):
        s, h = t["spec"], t["hash"]
        if emit:
            emit(s, 2, "busy", "one-shot held-out test", {"source": t.get("proposer"), "market": s["market"]})
        mk = market(s)
        ho = holdout_fn(mk, s, h) | (extra(mk, s) if extra else {}) | {"ts": now.isoformat(timespec="seconds"), "robustness": round(robustness(t), 3)} | (more or {})
        mem.update(t["n"], status="promoted", holdout=ho)
        log(f"  held-out shot #{t['n']} (robustness {robustness(t):.2f}): {S.describe(s)}")
        spent.append(t["n"])

    for t, r in requested(mem):   # owner-requested shots: outside the monthly cap/pacing, but counted in BH like every other shot
        shoot(t, {"owner_request": r.get("reason") or "requested by the owner"})
    while shots_this_month(mem, now) < K_PER_MONTH and paced_ok(mem, now):
        t = (next_shot(mem, evaluate, now=now, proposer=PAPER) if paper_shot_due(mem, now) else None) or next_shot(mem, evaluate, now=now)
        if t is None:
            break
        shoot(t)
    return spent


REQUESTS = "shot_requests.json"


def requested(mem) -> list[tuple[dict, dict]]:
    """[(trial, request)] from <root>/shot_requests.json ([{n, hash, reason, requested}]) still untested; a request whose hash
    doesn't match trial n is ignored (stale or mistyped), so a request can never test a different idea than the one named."""
    import json
    from pathlib import Path
    try:
        reqs = json.loads((Path(mem.root) / REQUESTS).read_text())
    except (OSError, ValueError):
        return []
    out = []
    for r in reqs if isinstance(reqs, list) else []:
        n = r.get("n") if isinstance(r, dict) else None
        if isinstance(n, int) and 0 < n <= len(mem.trials):
            t = mem.trials[n - 1]
            if t.get("n") == n and t.get("hash") == r.get("hash") and not t.get("holdout"):
                out.append((t, r))
    return out
