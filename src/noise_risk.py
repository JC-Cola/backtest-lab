"""The noise band's emergency loss limits, pure part (live_noise.py imports these names; crypto_mom_paper.py uses them through it)."""
from __future__ import annotations

import json
import math

START_EQUITY = 25000.0
DAILY_STOP = 0.03   # flatten and stop for the day when equity is this far below the previous close's equity
KILL_DD = 0.12      # flatten and stop until --rearm when equity is this far below the account's peak equity


def risk_action(equity, last_equity, peak, state, today):
    """Pure risk decision: "ok" | "daily_stop" | "kill" | "halted" | "killed".
    killed (persisted flag) and kill (equity <= peak x (1 - KILL_DD)) outrank everything; halted = a daily stop already
    fired on `today` (state["date"]); daily_stop = equity <= last_equity x (1 - DAILY_STOP). A missing, zero or negative
    equity / last_equity / peak disables the threshold that needs it (no false stop); persisted flags still apply."""
    state = state or {}
    pos = lambda x: isinstance(x, (int, float)) and math.isfinite(x) and x > 0
    if state.get("killed"):
        return "killed"
    if pos(equity) and pos(peak) and equity <= peak * (1 - KILL_DD) + 1e-9:
        return "kill"
    if state.get("halted_day") and state.get("date") == str(today):
        return "halted"
    if pos(equity) and pos(last_equity) and equity <= last_equity * (1 - DAILY_STOP) + 1e-9:
        return "daily_stop"
    return "ok"


def unreadable(path):
    """True when the risk file exists but is not a JSON object (a missing file is normal)."""
    try:
        return path.exists() and not isinstance(json.loads(path.read_text()), dict)
    except (OSError, ValueError):
        return True


def peak_from(equity, snapshot_path):
    """max(start equity, current equity, highest equity in the account snapshot's calendar/history if present)."""
    vals = [START_EQUITY, equity or 0]
    try:
        d = json.loads(snapshot_path.read_text())
        vals += [c.get("equity") for c in d.get("calendar") or [] if isinstance(c, dict)]
        for series in (d.get("history") or {}).values():
            vals += [pt[1] for pt in series if isinstance(pt, (list, tuple)) and len(pt) > 1]
    except (OSError, ValueError, AttributeError):
        pass
    return max(v for v in vals if isinstance(v, (int, float)) and math.isfinite(v))


def kill_fields(stamp, equity, peak):
    """The persisted kill-switch flag (cleared by live_noise.py --rearm)."""
    return {"killed": True, "kill_time": stamp, "kill_equity": round(equity, 2), "kill_peak": round(peak, 2)}


def kill_text(equity, peak):
    pct = (equity / peak - 1) * 100
    return (f"\U0001F6D1 Intraday KILL SWITCH: \u2212{abs(pct):.1f}% from peak (${equity:,.0f} vs peak ${peak:,.0f}). "
            "Trading stopped until restarted.")
