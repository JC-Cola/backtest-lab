"""Offline self-learning for the paper bot.  Run from src/:  python -m meme.tuner [--tracks-dir D] [--out FILE]

Loads every recorded session (data/meme/tracks/*.jsonl.gz), replays the strategy on the candidates that carry rug metrics
(meme.replay), and searches a small neighbourhood of the CURRENT parameters. A new set is accepted only if it beats the current
set on the oldest 70% of candidates (train) AND on the newest 30% (held-out) by a margin, with enough held-out trades, and no
parameter moves more than 25% of its hard range per tune. Writes config/meme_learned.json (the bot reads it at start).
PAPER ONLY: this only edits simulation thresholds. Nothing here signs, holds keys or places orders.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import random
import sys
import time

from . import learned, replay
from .broker import iso
from .common import ROOT
from .recorder import read_tracks

MIN_CANDIDATES = 300
TRAIN_FRAC = 0.7
MAX_COMBOS = 400
MIN_HOLDOUT_TRADES = 20
MIN_MARGIN_SOL = 0.02
MARGIN_FRAC = 0.01          # of bankroll
STEP_FRAC = 0.25            # max move per tune, as a share of the hard range
MIN_AGE_GAP_S = 10.0
MIN_PROSPECTIVE_TRADES = 20  # a proposal is judged only on sessions recorded AFTER it was made (never seen by selection)


def clamp_step(cur: float, new: float, lo: float, hi: float, frac: float = STEP_FRAC) -> float:
    """`new` limited to cur +- frac*(hi-lo) and to [lo, hi]."""
    lim = frac * (hi - lo)
    return min(max(min(max(new, cur - lim), cur + lim), lo), hi)


def clamp_params(cur: dict, new: dict) -> dict:
    out = {}
    for k, (_, lo, hi) in learned.BOUNDS.items():
        out[k] = clamp_step(cur[k], new.get(k, cur[k]), lo, hi)
    return out


def decide(cur_train: float, cur_hold: float, best_train: float, best_hold: float, hold_trades: int, bankroll: float) -> tuple[bool, str]:
    """Accept rule. Returns (accepted, reason text)."""
    if best_train <= cur_train + 1e-9:
        return False, "no candidate beat current on train"
    if hold_trades < MIN_HOLDOUT_TRADES:
        return False, f"best candidate has {hold_trades}<{MIN_HOLDOUT_TRADES} held-out trades"
    margin = max(MIN_MARGIN_SOL, MARGIN_FRAC * bankroll)
    if best_hold < cur_hold + margin - 1e-9:
        return False, f"best candidate failed held-out ({best_hold:+.2f} vs {cur_hold:+.2f})"
    return True, f"held-out {best_hold:+.2f} vs {cur_hold:+.2f} SOL, {hold_trades} trades"


# ---- data ---------------------------------------------------------------------------------------------------------
def load_sets(tracks_dir: str) -> tuple[list, dict]:
    """(replayable candidate PTracks sorted by creation time, info{n_files, watch_s, track_s, n_tracks, n_unknown_cands})."""
    files = sorted(glob.glob(os.path.join(tracks_dir, "*.jsonl.gz")))
    pts, info = [], {"n_files": 0, "watch_s": 0.0, "track_s": 0.0, "n_tracks": 0, "n_cand_no_metrics": 0}
    for fp in files:
        head, tracks = read_tracks(fp)
        if not head:
            continue
        info["n_files"] += 1
        info["watch_s"] = max(info["watch_s"], float(head.get("watch_seconds") or 0))
        info["track_s"] = max(info["track_s"], float(head.get("track_seconds") or 0))
        info["n_tracks"] += len(tracks)
        for p in replay.prepare([t for t in tracks if t.get("cand")], head, context=tracks):
            if p.has_metrics:
                pts.append(p)
            else:
                info["n_cand_no_metrics"] += 1
    pts.sort(key=lambda p: p.created)
    return pts, info


def split(pts: list) -> tuple[list, list]:
    n = int(len(pts) * TRAIN_FRAC)
    return pts[:n], pts[n:]


def start_bankroll(cfg: dict, state_path: str | None) -> float:
    try:
        with open(state_path or "") as f:
            return float(json.load(f)["account"]["start_bankroll_sol"])
    except (OSError, ValueError, KeyError, TypeError):
        return float(cfg["account"]["start_bankroll_sol_fallback"])


# ---- search -------------------------------------------------------------------------------------------------------
def effective_hi(cur: dict, info: dict) -> dict:
    """Upper limits the data can actually support: ages beyond the recorded watch window and time stops beyond the recorded
    post-candidacy horizon cannot be replayed (no samples there), so they are not searched."""
    hi = {k: b[2] for k, b in learned.BOUNDS.items()}
    if info.get("watch_s"):
        hi["candidate_max_age_s"] = min(hi["candidate_max_age_s"], max(cur["candidate_max_age_s"], info["watch_s"]))
    if info.get("track_s"):
        hi["time_stop_min"] = min(hi["time_stop_min"], max(cur["time_stop_min"], info["track_s"] / 60.0 - 1.0))
    return hi


def _round(k: str, v: float) -> float:
    return {"min_mcap_multiple": round(v, 3), "max_mcap_multiple": round(v, 2), "time_stop_min": round(v * 2) / 2}.get(k, round(v, 1 if "age" in k else 2))


def grids(cur: dict, hi_eff: dict) -> dict:
    out = {}
    for k, (_, lo, hi) in learned.BOUNDS.items():
        vals = []
        for f in (-1.0, -0.5, 0.0, 0.5, 1.0):
            v = clamp_step(cur[k], cur[k] + f * STEP_FRAC * (hi - lo), lo, hi)
            v = _round(k, min(v, max(hi_eff[k], cur[k])))
            if v not in vals:
                vals.append(v)
        if cur[k] not in vals:
            vals.append(cur[k])
        out[k] = vals
    return out


def combos(cur: dict, info: dict, n: int, seed: int) -> list[dict]:
    """Up to n distinct parameter sets (the current one first) drawn from small grids around the current values."""
    g, rng = grids(cur, effective_hi(cur, info)), random.Random(seed)
    seen, out = {tuple(cur[k] for k in learned.KEYS)}, [dict(cur)]
    hi_age = effective_hi(cur, info)["candidate_max_age_s"]
    for _ in range(n * 6):
        if len(out) >= n:
            break
        c = {k: rng.choice(v) for k, v in g.items()}
        if c["candidate_max_age_s"] < c["candidate_min_age_s"] + MIN_AGE_GAP_S:
            c["candidate_max_age_s"] = min(c["candidate_min_age_s"] + MIN_AGE_GAP_S, hi_age)
            if c["candidate_max_age_s"] < c["candidate_min_age_s"] + MIN_AGE_GAP_S:
                continue
        c = clamp_params(cur, c)
        key = tuple(c[k] for k in learned.KEYS)
        if key not in seen:
            seen.add(key)
            out.append(c)
    return out


# ---- run ----------------------------------------------------------------------------------------------------------
def write_json(path: str, d: dict) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f, indent=1)
    os.replace(tmp, path)


def tune(cfg: dict, tracks_dir: str, out_path: str, bankroll: float, max_combos: int = MAX_COMBOS, min_candidates: int = MIN_CANDIDATES,
         seed: int | None = None, log=print) -> dict:
    """One tuning pass. Updates `out_path`. Returns {accepted, status, version, ...}."""
    lr = learned.load(out_path) or learned.empty()
    lr.setdefault("history", [])
    version = int(lr.get("version") or 0)
    now = iso(time.time())
    base_cfg = learned.apply(cfg, lr)
    cur = learned.current_params(base_cfg)
    pts, info = load_sets(tracks_dir)
    tag = f"v{version}" + (" (baseline)" if version == 0 else "")
    res = {"accepted": False, "version": version, "n_candidates": len(pts), "files": info["n_files"]}

    def finish(status: str) -> dict:
        lr.update({"version": res["version"], "updated_at": now, "status": status})
        lr["history"] = lr["history"][-learned.HISTORY_MAX:]
        write_json(out_path, lr)
        res["status"] = status
        return res

    if len(pts) < min_candidates:
        return finish(f"collecting data ({len(pts)}/{min_candidates})")
    auto = bool((cfg.get("learning") or {}).get("auto_promote", False))
    prop = lr.get("proposal") if isinstance(lr.get("proposal"), dict) else None
    if prop:
        # Prospective test: only tokens created after the proposal was made. Selection never saw them, so this is the
        # clean out-of-sample check the in-sample held-out split cannot be once it has been reused.
        fut = [p for p in pts if p.created > float(prop.get("proposed_at") or 0)]
        cur_f, new_f = replay.simulate(fut, cur, base_cfg, bankroll), replay.simulate(fut, prop["params"], base_cfg, bankroll)
        n = min(cur_f["n_trades"], new_f["n_trades"]) if cur_f["n_trades"] else new_f["n_trades"]
        res.update({"proposal": prop.get("changes"), "prospective_trades": new_f["n_trades"],
                    "prospective_cur": cur_f["pnl_sol"], "prospective_new": new_f["pnl_sol"]})
        if new_f["n_trades"] < MIN_PROSPECTIVE_TRADES:
            return finish(f"testing proposal ({prop.get('changes')}) on new sessions: {new_f['n_trades']}/{MIN_PROSPECTIVE_TRADES} trades")
        margin = max(MIN_MARGIN_SOL, MARGIN_FRAC * bankroll)
        if new_f["pnl_sol"] < cur_f["pnl_sol"] + margin - 1e-9:
            lr.pop("proposal", None)
            lr["history"].append({"version": version, "at": now, "rejected_proposal": prop, "prospective_cur": cur_f["pnl_sol"],
                                  "prospective_new": new_f["pnl_sol"]})
            return finish(f"dropped proposal ({prop.get('changes')}): {new_f['pnl_sol']:+.2f} vs {cur_f['pnl_sol']:+.2f} SOL on new sessions")
        why = f"{new_f['pnl_sol']:+.2f} vs {cur_f['pnl_sol']:+.2f} SOL over {new_f['n_trades']} trades on new sessions"
        if not auto:
            return finish(f"proposal ready for approval ({prop.get('changes')}): {why}")
        lr.pop("proposal", None)
        lr["params"] = prop["params"]
        res.update({"accepted": True, "version": version + 1, "changes": prop.get("changes")})
        lr["history"].append({"version": version + 1, "at": now, "params": prop["params"], "changes": prop.get("changes"),
                              "prospective_cur": cur_f["pnl_sol"], "prospective_new": new_f["pnl_sol"], "selected": prop})
        return finish(f"updated to v{version + 1}: {prop.get('changes')} ({why})")
    train, hold = split(pts)
    cur_tr, cur_ho = replay.simulate(train, cur, base_cfg, bankroll), replay.simulate(hold, cur, base_cfg, bankroll)
    cands = combos(cur, info, max_combos, seed if seed is not None else version + 1)
    best, best_tr = None, cur_tr
    for c in cands[1:]:
        r = replay.simulate(train, c, base_cfg, bankroll)
        if r["pnl_sol"] > best_tr["pnl_sol"] + 1e-9:
            best, best_tr = c, r
    res.update({"combos": len(cands), "cur_train": cur_tr["pnl_sol"], "cur_holdout": cur_ho["pnl_sol"], "train_n": len(train),
                "holdout_n": len(hold), "cand_without_metrics": info["n_cand_no_metrics"]})
    if best is None:
        return finish(f"kept {tag}: no candidate beat current on train")
    best = clamp_params(cur, best)
    best_tr = replay.simulate(train, best, base_cfg, bankroll)   # re-score the step-limited set: that is what would ship
    if best_tr["pnl_sol"] <= cur_tr["pnl_sol"]:
        return finish(f"kept {tag}: step-limited candidate no longer beats current on train")
    best_ho = replay.simulate(hold, best, base_cfg, bankroll)
    ok, why = decide(cur_tr["pnl_sol"], cur_ho["pnl_sol"], best_tr["pnl_sol"], best_ho["pnl_sol"], best_ho["n_trades"], bankroll)
    res.update({"best_train": best_tr["pnl_sol"], "best_holdout": best_ho["pnl_sol"], "holdout_trades": best_ho["n_trades"]})
    if not ok:
        return finish(f"kept {tag}: {why}")
    changes = learned.describe_changes(cur, best)
    res.update({"proposed": True, "changes": changes})
    lr["proposal"] = {"params": best, "proposed_at": time.time(), "proposed_at_iso": now, "changes": changes,
                      "train_pnl": best_tr["pnl_sol"], "holdout_pnl": best_ho["pnl_sol"], "holdout_trades": best_ho["n_trades"],
                      "prev_holdout_pnl": cur_ho["pnl_sol"]}
    return finish(f"proposed {changes} ({why}); not applied, now testing on new sessions")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Offline tuner for the PAPER-ONLY pump.fun bot")
    ap.add_argument("--config", default=str(ROOT / "config" / "meme_paper.json"))
    ap.add_argument("--tracks-dir", default=None, help="default data/meme/tracks")
    ap.add_argument("--out", default=str(learned.LEARNED_PATH), help="learned-params file to read/update")
    ap.add_argument("--state", default=None, help="paper account state json (for the starting bankroll)")
    ap.add_argument("--max-combos", type=int, default=MAX_COMBOS)
    ap.add_argument("--min-candidates", type=int, default=MIN_CANDIDATES)
    ap.add_argument("--seed", type=int, default=None)
    a = ap.parse_args(argv)
    with open(a.config) as f:
        cfg = json.load(f)
    tdir = a.tracks_dir or str(ROOT / "data" / "meme" / "tracks")
    state = a.state or str(ROOT / cfg["paths"]["state"])
    t0 = time.time()
    res = tune(cfg, tdir, a.out, start_bankroll(cfg, state), min(a.max_combos, MAX_COMBOS), a.min_candidates, a.seed)
    print(f"tuner: {res['status']}  [files={res['files']} candidates={res['n_candidates']} "
          f"{ {k: res[k] for k in ('combos', 'cur_train', 'cur_holdout', 'best_train', 'best_holdout', 'holdout_trades') if k in res} } "
          f"{time.time() - t0:.1f}s]", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
