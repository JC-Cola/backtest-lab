"""Pure strategy rules (no I/O). All thresholds come from the config dicts passed in."""
from __future__ import annotations


def mcap_multiple(price: float, creation_price: float) -> float:
    """Current price relative to the price at token creation (== market-cap multiple, supply is fixed)."""
    return price / creation_price if creation_price > 0 else 0.0


def is_candidate(age_s: float, price: float, creation_price: float, real_sol: float, complete: bool, cfg: dict) -> bool:
    """Candidate rule: age window AND mcap >= multiple x creation AND enough real SOL AND not graduated."""
    if complete:
        return False
    if not (cfg["candidate_min_age_s"] <= age_s <= cfg["candidate_max_age_s"]):
        return False
    if mcap_multiple(price, creation_price) < cfg["min_mcap_multiple"]:
        return False
    return real_sol >= cfg["min_real_sol"]


def pnl_pct(mark_price: float, entry_price: float) -> float:
    """Percent change of the mark price over the effective entry price (cost incl. fees/impact/slippage per token)."""
    return (mark_price / entry_price - 1.0) * 100.0 if entry_price > 0 else 0.0


def exit_reason(pnl: float, held_s: float, complete: bool, cfg: dict) -> str | None:
    """First matching exit reason or None. Graduation wins, then stop loss, take profit, time stop."""
    if complete:
        return "graduated"
    if pnl <= cfg["stop_loss_pct"]:
        return "stop_loss"
    if pnl >= cfg["take_profit_pct"]:
        return "take_profit"
    if held_s >= cfg["time_stop_min"] * 60:
        return "time_stop"
    return None


def can_enter(cash: float, n_open: int, already_open: bool, size: float, priority_fee: float, max_open: int) -> str | None:
    """None if an entry is allowed, else the skip reason."""
    if already_open:
        return "already_open"
    if n_open >= max_open:
        return "max_open"
    if cash < size + priority_fee:
        return "no_cash"
    return None
