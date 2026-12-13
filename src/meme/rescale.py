"""One-time change of the paper account's size: when config start_bankroll_usd differs from the size the saved account was
built with, every SOL amount in the saved state and trade log is multiplied by new/old. Percentages, prices, counts and
times stay as they are. Runs on start, before the account is loaded; does nothing when the sizes already match."""
from __future__ import annotations

import csv
import json
import os

DEFAULT_USD = 500.0      # accounts saved before the size was recorded
INTERNAL = ("gross_win", "gross_loss", "total_pnl", "best_pnl", "worst_pnl", "unverified_pnl")
STATS = ("equity", "spot_equity", "cash", "total_pnl_sol", "avg_win_sol", "avg_loss_sol", "max_drawdown_sol", "equity_peak")
POSITION = ("tokens", "cost_sol", "net_in", "liq_value")
TRADE = {"tokens": 2, "cost_sol": 6, "proceeds_sol": 6, "pnl_sol": 6}


def _mul(d: dict, keys, k: float) -> None:
    for key in keys:
        if isinstance(d.get(key), (int, float)):
            d[key] *= k


def rescale_state(d: dict, k: float, to_usd: float) -> dict:
    _mul(d["account"], ("start_bankroll_sol", "cash"), k)
    d["account"]["start_usd"] = to_usd
    _mul(d.get("internal") or {}, INTERNAL, k)
    _mul(d.get("stats") or {}, STATS, k)
    d["equity_curve"] = [[p[0], round(p[1] * k, 6)] for p in d.get("equity_curve") or []]
    for r in d.get("recent") or []:
        _mul(r, ("pnl_sol",), k)
    for p in (d.get("positions") or {}).values():
        _mul(p, POSITION, k)
    return d


def rescale_account(state_path: str, trades_path: str, to_usd: float | None, log) -> bool:
    if not to_usd or to_usd <= 0 or not os.path.exists(state_path):
        return False
    try:
        with open(state_path) as f:
            d = json.load(f)
        old = float(d["account"].get("start_usd") or DEFAULT_USD)
        if old == to_usd:
            return False
        k = to_usd / old
        d = rescale_state(d, k, to_usd)
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError):
        return False                        # load_state reports an unreadable file and stops the run
    swaps = [(state_path + ".rescale", state_path)]
    with open(swaps[0][0], "w") as f:
        json.dump(d, f, indent=1)
    if os.path.exists(trades_path) and os.path.getsize(trades_path):
        with open(trades_path, newline="") as f:
            rd = csv.DictReader(f)
            cols, rows = rd.fieldnames or [], list(rd)
        for r in rows:
            for key, nd in TRADE.items():
                if r.get(key):
                    r[key] = round(float(r[key]) * k, nd)
        swaps.append((trades_path + ".rescale", trades_path))
        with open(swaps[1][0], "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
    for tmp, dst in swaps:                  # both files are ready before either is replaced
        os.replace(tmp, dst)
    log(f"account resized: ${old:.0f} -> ${to_usd:.0f} (every SOL amount x{k:g}; percentages unchanged)")
    return True
