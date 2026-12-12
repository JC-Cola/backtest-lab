"""Learned strategy parameters (config/meme_learned.json): hard bounds, load/apply onto the baseline config, change text.

The file is written only by meme.tuner; the bot just reads it at start. Baseline config/meme_paper.json is never edited.
PAPER ONLY: these are simulation thresholds, nothing here touches keys, signing or orders.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

from .common import ROOT

LEARNED_PATH = ROOT / "config" / "meme_learned.json"
HISTORY_MAX = 20

# name -> (config section, hard lo, hard hi)
BOUNDS: dict[str, tuple[str, float, float]] = {
    "min_mcap_multiple": ("strategy", 1.1, 3.0),
    "max_mcap_multiple": ("strategy", 3.0, 20.0),     # skip tokens that already ran past this (top of the spike)
    "min_real_sol": ("strategy", 0.5, 10.0),
    "candidate_min_age_s": ("strategy", 10.0, 300.0),
    "candidate_max_age_s": ("strategy", 10.0, 300.0),
    "max_creator_pct": ("rugcheck", 2.0, 30.0),
    "max_top10_pct_ex_curve": ("rugcheck", 10.0, 60.0),
    "take_profit_pct": ("strategy", 10.0, 200.0),
    "stop_loss_pct": ("strategy", -50.0, -5.0),      # never off: always a negative stop between -5 and -50
    "time_stop_min": ("strategy", 1.0, 30.0),
}
KEYS = tuple(BOUNDS)
LABELS = {"min_mcap_multiple": "mult", "max_mcap_multiple": "maxMult", "min_real_sol": "realSOL", "candidate_min_age_s": "minAge", "candidate_max_age_s": "maxAge",
          "max_creator_pct": "dev", "max_top10_pct_ex_curve": "top10", "take_profit_pct": "TP", "stop_loss_pct": "SL",
          "time_stop_min": "time"}
UNITS = {"candidate_min_age_s": "s", "candidate_max_age_s": "s", "max_creator_pct": "%", "max_top10_pct_ex_curve": "%",
         "take_profit_pct": "%", "stop_loss_pct": "%", "time_stop_min": "m", "min_mcap_multiple": "x", "max_mcap_multiple": "x"}


def clamp(name: str, v: float) -> float:
    _, lo, hi = BOUNDS[name]
    return min(max(float(v), lo), hi)


def current_params(cfg: dict) -> dict:
    """The tunable values as the given config (baseline or already overridden) has them."""
    return {k: cfg[sec][k] for k, (sec, _, _) in BOUNDS.items()}


def empty(now_iso: str | None = None) -> dict:
    return {"version": 0, "updated_at": now_iso, "params": {}, "status": "baseline (no learned params yet)", "history": []}


def load(path=None) -> dict | None:
    """The learned file as a dict, or None if absent / unreadable / not an object."""
    try:
        with open(path or LEARNED_PATH) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def sanitize(params) -> dict:
    """Known keys only, numeric, clamped to the hard bounds (a hand-edited file can never switch the stop off)."""
    out = {}
    for k, v in (params or {}).items():
        if k in BOUNDS and isinstance(v, (int, float)) and not isinstance(v, bool) and v == v:
            out[k] = clamp(k, v)
    return out


def apply(cfg: dict, learned: dict | None) -> dict:
    """Deep copy of cfg with the learned params overriding strategy / rugcheck values. Watch window always covers max age."""
    out = copy.deepcopy(cfg)
    if learned:
        for k, v in sanitize(learned.get("params")).items():
            out[BOUNDS[k][0]][k] = v
        s = out["strategy"]
        if s["candidate_max_age_s"] < s["candidate_min_age_s"]:
            s["candidate_max_age_s"] = s["candidate_min_age_s"]
        s["watch_seconds"] = max(s["watch_seconds"], s["candidate_max_age_s"])
    return out


def load_and_apply(cfg: dict, path=None) -> tuple[dict, dict | None]:
    lr = load(path)
    return apply(cfg, lr), lr


def _fmt(k: str, v: float) -> str:
    s = f"{v:.2f}".rstrip("0").rstrip(".") if abs(v) < 20 else f"{v:.0f}"
    return s.replace("-", "−")


def describe_changes(prev: dict, new: dict) -> str:
    """Short 'TP 30→25%, SL −15→−12%' text for the params that differ."""
    parts = []
    for k in KEYS:
        if k in prev and k in new and abs(prev[k] - new[k]) > 1e-9:
            u = UNITS.get(k, "")
            parts.append(f"{LABELS[k]} {_fmt(k, prev[k])}→{_fmt(k, new[k])}{u}")
    return ", ".join(parts)[:120]


def snapshot_info(learned: dict | None) -> dict:
    """The `learning` block of the live snapshot."""
    if not learned:
        return {"version": 0, "status": "baseline (no learned params yet)", "updated_at": None, "changes": ""}
    hist = learned.get("history") or []
    changes = ""
    if hist and isinstance(hist[-1], dict) and hist[-1].get("version") == learned.get("version"):
        changes = str(hist[-1].get("changes") or "")
    prop = learned.get("proposal")
    if not changes and isinstance(prop, dict):
        changes = "proposed: " + str(prop.get("changes") or "")
    return {"version": int(learned.get("version") or 0), "status": str(learned.get("status") or ""),
            "updated_at": learned.get("updated_at"), "changes": changes}
