"""Pure strategy rules (no I/O). All thresholds come from the config dicts passed in."""
from __future__ import annotations

from bisect import bisect_left, bisect_right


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


TRAIL_ARM_PCT = 5.0      # the trailing stop only counts once the position has been at least this far up


def trail_hit(pnl: float, peak_pnl: float, trail_pct: float) -> bool:
    """Price has fallen trail_pct % from its best level since entry (0 = trailing stop off)."""
    return trail_pct > 0 and peak_pnl > TRAIL_ARM_PCT and (100.0 + pnl) <= (100.0 + peak_pnl) * (1.0 - trail_pct / 100.0)


def exit_reason(pnl: float, held_s: float, complete: bool, cfg: dict, peak_pnl: float = 0.0) -> str | None:
    """First matching exit reason or None. Graduation wins, then stop loss, take profit, trailing stop, time stop."""
    if complete:
        return "graduated"
    if pnl <= cfg["stop_loss_pct"]:
        return "stop_loss"
    if pnl >= cfg["take_profit_pct"]:
        return "take_profit"
    if trail_hit(pnl, peak_pnl, cfg.get("trailing_stop_pct", 0.0)):
        return "trailing_stop"
    if held_s >= cfg["time_stop_min"] * 60:
        return "time_stop"
    return None


def enough_sol(real_sol: float, cfg: dict) -> bool:
    """Checked once, when the buy would go out: a coin below the minimum is skipped for good, not waited for."""
    return real_sol >= cfg.get("min_sol_at_buy", 0.0)


def early_enough(price: float, creation_price: float, cfg: dict) -> bool:
    """Checked once, when the buy would go out: the price must still be under this multiple of the launch price."""
    return mcap_multiple(price, creation_price) < cfg.get("max_mult_at_buy", 1e9)


# v8 "only buy in a hot market". Same definition and fixed thresholds as the watch-only meme.watch.hot_market (picked 2026-12-13,
# scored on v7 live trades before it became a rule); a test keeps the two in step. Do not tune them on live results.
HOT_SHARE, HOT_WINDOW_S, HOT_MIN_COINS, SETTLE_S = 0.41, 1800.0, 8, 600.0


def settled_max_mult(samples: list, creation_price: float, settle_s: float = SETTLE_S) -> float:
    """Highest price / launch price over a coin's first settle_s seconds, from recorder sample rows [t_rel, vsol, vtok, rsol,
    complete] (graduated samples skipped, as in replay). Later samples never count, so the value is final once settle_s has passed."""
    if creation_price <= 0:
        return 0.0
    return max((s[1] / s[2] / creation_price for s in samples if s[0] <= settle_s and not s[4] and s[2] > 0), default=0.0)


class HotMarket:
    """coins: (created_at, settled_max_mult). hot(now): of the coins that reached 2x and whose first ten minutes ended in the last
    half hour (now - HOT_WINDOW_S <= created + SETTLE_S <= now), did more than HOT_SHARE reach 4x? None with fewer than
    HOT_MIN_COINS such coins. Only coins whose ten minutes are over by `now` count, so there is no look-ahead."""

    def __init__(self, coins):
        rows = sorted((c + SETTLE_S, m >= 4) for c, m in coins if m >= 2)
        self.t = [r[0] for r in rows]
        self.cum = [0]
        for _, x in rows:
            self.cum.append(self.cum[-1] + x)

    def hot(self, now: float) -> bool | None:
        lo, hi = bisect_left(self.t, now - HOT_WINDOW_S), bisect_right(self.t, now)
        if hi - lo < HOT_MIN_COINS:
            return None
        return (self.cum[hi] - self.cum[lo]) / (hi - lo) > HOT_SHARE


def market_ok(hot: bool | None, cfg: dict) -> bool:
    """Checked once, when the buy would go out: with hot_market_only, buy only when hot() is True (None = not enough data = skip)."""
    return hot is True or not cfg.get("hot_market_only", False)


def can_enter(cash: float, n_open: int, already_open: bool, size: float, priority_fee: float, max_open: int) -> str | None:
    """None if an entry is allowed, else the skip reason."""
    if already_open:
        return "already_open"
    if n_open >= max_open:
        return "max_open"
    if cash < size + priority_fee:
        return "no_cash"
    return None
