"""Small shared helpers split out of bot.py (logging, token/shadow records, bankroll + path helpers). PAPER ONLY."""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

from .chain import Curve

ROOT = Path(__file__).resolve().parents[2]


def effective_cutoff_min(cfg_min: float, minutes: float) -> float:
    """Entries stop this many minutes before the end: the config value, but never more than 25% of the session."""
    return min(cfg_min, 0.25 * minutes)


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S', time.gmtime())}] {msg}", flush=True)


@dataclass
class Tok:
    mint: str
    symbol: str
    curve_key: str
    creator: str
    creation_price: float
    created_at: float
    candidate: bool = False
    last_curve: Curve | None = None
    signature: str = ""                 # create tx signature (for the chain block time)


@dataclass
class Shadow:
    tok: Tok
    t0: float
    price0: float
    row: dict
    prices: dict = field(default_factory=dict)
    last_price: float = 0.0
    last_sol: float = 0.0        # real SOL in the curve at the newest read
    verdict_set: bool = False
    note: str = ""


def start_bankroll_sol(acfg: dict, state_path: str) -> float:
    """A new paper account starts at start_bankroll_usd, converted to SOL once at the live price (fallback if unknown).
    An existing account (state file present) keeps its own bankroll; this value is then ignored by load_state."""
    if os.path.exists(state_path):
        return acfg["start_bankroll_sol_fallback"]
    from .live import fetch_sol_usd
    px = fetch_sol_usd()
    sol = acfg["start_bankroll_usd"] / px if px else acfg["start_bankroll_sol_fallback"]
    log(f"new paper account: ${acfg['start_bankroll_usd']:.0f} = {sol:.4f} SOL at ${px or 0:.2f}/SOL")
    return round(sol, 6)


def position_size_sol(start_bankroll: float, acfg: dict) -> float:
    """Each entry is a fixed share of the account's starting bankroll."""
    return round(start_bankroll * acfg["position_pct_of_start"] / 100.0, 6)


def read_lab(path: str | None) -> dict | None:
    """Latest strategy-lab summary for the dashboard (scripts/meme_strategy_lab.py --summary), or None."""
    try:
        with open(path or "") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def resolve_paths(cfg: dict, state_dir: str | None) -> dict:
    out = {}
    for k, rel in cfg["paths"].items():
        out[k] = str(Path(state_dir) / Path(rel).name) if state_dir else str(ROOT / rel)
    return out
