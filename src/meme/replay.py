"""Offline replay of the paper strategy on recorded tracks (see recorder.py). PAPER ONLY, pure computation.

Mirrors the live bot: candidate = first sample inside the age window with mult >= min_mcap_multiple and real SOL >= min
(strategy.is_candidate), rug filter on the RECORDED metrics, entry at the first sample >= latency after the rug verdict through
PaperBroker.buy (fees, slippage), exits judged on each later sample (graduated, stop, take profit, time stop) and filled at the
first sample >= latency later through PaperBroker.sell (phantom SOL of our own buy added back), max_open / cash / cutoff as live.

Only tokens that were live candidates carry rug metrics. A token that would be a candidate under looser params but has no metrics
is "unknown" and is SKIPPED, never assumed to pass.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right

from . import strategy
from .broker import PaperBroker, quote_sell_at_price
from .chain import Curve
from .common import position_size_sol

DEFAULT_RUG_DELAY_S = 2.0       # used when a recorded verdict time is missing
REPORT_MAX_AGE_S = 60.0         # a recorded RugCheck report may be at most this much older than a replayed decision...
REPORT_FUTURE_TOL_S = 5.0       # ...and never meaningfully newer: holders/authorities change, so a later report is look-ahead
SESSION_END_TOL_S = 15.0        # a track that ends within this of the session end was liquidated at session end


class PTrack:
    """A track prepared for fast replay (columns instead of sample rows)."""
    __slots__ = ("mint", "symbol", "created", "cp", "ts", "px", "vs", "vt", "rs", "cmp", "cand", "cutoff", "end", "maxmult",
                 "rug_delay", "has_metrics", "verdict_t", "truncated", "creator", "hot")

    def __init__(self, t: dict, session: dict):
        s = t["samples"]
        self.mint, self.symbol, self.created, self.cp = t["mint"], t.get("symbol", ""), float(t["created_at"]), float(t["creation_price"])
        self.ts = [float(r[0]) for r in s]
        self.vs = [float(r[1]) for r in s]
        self.vt = [float(r[2]) for r in s]
        self.rs = [float(r[3]) for r in s]
        self.cmp = [bool(r[4]) for r in s]
        self.px = [a / b if b > 0 else 0.0 for a, b in zip(self.vs, self.vt)]
        self.cand = t.get("cand")
        self.cutoff = float(session.get("cutoff") or 1e18)
        self.end = float(session.get("end") or 1e18)
        self.maxmult = max((p / self.cp for p, c in zip(self.px, self.cmp) if not c), default=0.0) if self.cp > 0 else 0.0
        c = self.cand or {}
        self.has_metrics = c.get("creator_pct") is not None and c.get("top10_pct") is not None
        vt, t0 = c.get("verdict_t"), c.get("t")
        self.verdict_t = float(vt) if vt is not None else None
        self.truncated = bool(t.get("truncated"))
        self.creator = t.get("creator") or ""
        self.rug_delay = max(vt - t0, 0.0) if vt is not None and t0 is not None else DEFAULT_RUG_DELAY_S
        self.hot = None                 # strategy.HotMarket of this track's session (set by prepare)


def prepare(tracks: list[dict], session: dict, context: list[dict] | None = None) -> list[PTrack]:
    """`tracks` from ONE session file. `context` = all of that session's tracks when `tracks` is only a subset (e.g. candidates):
    the hot-market rule looks at every coin the live bot recorded in the session, as the live bot does (Recorder.coins)."""
    keep = lambda t: len(t.get("samples") or []) >= 2 and float(t.get("creation_price") or 0) > 0
    hot = strategy.HotMarket((float(t["created_at"]), strategy.settled_max_mult(t["samples"], float(t["creation_price"])))
                             for t in (tracks if context is None else context) if keep(t))
    out = [PTrack(t, session) for t in tracks if keep(t)]
    for p in out:
        p.hot = hot
    return out


def curve_at(p: PTrack, i: int, ccfg: dict) -> Curve:
    """Curve for sample i. Real token reserves follow from the normal-curve invariant (vTok - rTok is constant)."""
    rtok = max(p.vt[i] - (ccfg["initial_virtual_tokens"] - ccfg["initial_real_tokens"]), 0.0)
    return Curve(p.vt[i], p.vs[i], rtok, p.rs[i], 1e9, p.cmp[i], False)


def rug_ok(c: dict, params: dict) -> bool:
    """Same verdict as rugcheck.evaluate, from recorded metrics and the given thresholds."""
    if c.get("rugged") or c.get("fatal_risks") or c.get("mint_auth") or c.get("freeze_auth"):
        return False
    return c["creator_pct"] <= params["max_creator_pct"] and c["top10_pct"] <= params["max_top10_pct_ex_curve"]


def find_candidate(p: PTrack, params: dict) -> int | None:
    """Index of the first sample the live scan would have flagged as a candidate, or None."""
    if p.maxmult < params["min_mcap_multiple"]:
        return None
    lo, hi, mult, rsol, cp = params["candidate_min_age_s"], params["candidate_max_age_s"], params["min_mcap_multiple"], params["min_real_sol"], p.cp
    ts, px, rs, cmp = p.ts, p.px, p.rs, p.cmp
    for i in range(bisect_left(ts, lo), len(ts)):
        t = ts[i]
        if t > hi or p.created + t > p.cutoff:
            return None
        if not cmp[i] and px[i] / cp >= mult and rs[i] >= rsol:
            return i if px[i] / cp <= params.get("max_mcap_multiple", 1e9) else None
    return None


def _exit(p: PTrack, k: int, entry_price: float, tokens: float, net_in: float, params: dict, fill_cfg: dict, broker: PaperBroker,
          ccfg: dict, haircut: float, trail: float = 0.0) -> tuple[int, str, object]:
    """Walk samples after entry sample k. Returns (sell sample index, reason, Fill)."""
    ts, px, cmp = p.ts, p.px, p.cmp
    n, last, t_in = len(ts), px[k], ts[k]
    sl, tp, hold = params["stop_loss_pct"], params["take_profit_pct"], params["time_stop_min"] * 60.0
    lat = fill_cfg["latency_s"]
    why, j, peak = "data_end", n - 1, 0.0
    for j in range(k + 1, n):
        if cmp[j]:
            why = "graduated"
            break
        last = px[j]
        pnl = (last / entry_price - 1.0) * 100.0
        peak = max(peak, pnl)
        if pnl <= sl:
            why = "stop_loss"
            break
        if pnl >= tp:
            why = "take_profit"
            break
        if strategy.trail_hit(pnl, peak, trail):
            why = "trailing_stop"
            break
        if ts[j] - t_in >= hold:
            why = "time_stop"
            break
    else:
        j = n - 1
    # sell at the first sample >= latency after the decision (last sample if none)
    s = min(bisect_left(ts, ts[j] + lat), n - 1) if why != "data_end" else n - 1
    fill = None
    if not cmp[s]:
        fill = broker.sell(curve_at(p, s, ccfg), tokens, phantom_sol=net_in)
    if fill is None:
        fill = quote_sell_at_price(last * (1.0 - haircut / 100.0), tokens, fill_cfg, "haircut")
    return s, why, fill


def simulate(ptracks: list[PTrack], params: dict, cfg: dict, bankroll_sol: float, count_unknown: bool = False) -> dict:
    """Replay `params` over prepared tracks (chronologically, one shared account). Returns trades + stats."""
    fcfg, ccfg, acfg, scfg = cfg["fill"], cfg["chain"], cfg["account"], cfg["strategy"]
    broker = PaperBroker(fcfg)
    size, prio = position_size_sol(bankroll_sol, acfg), fcfg["priority_fee_sol"]
    lat, haircut = fcfg["latency_s"], scfg["graduate_haircut_pct"]
    plans, unknown, skips = [], 0, {}
    for p in ptracks:
        if not p.has_metrics:
            if count_unknown and find_candidate(p, params) is not None:
                unknown += 1
            continue
        if not rug_ok(p.cand, params):
            continue
        i = find_candidate(p, params)
        if i is None:
            continue
        d_rel = p.ts[i] + p.rug_delay                       # decision time (relative to creation)
        if p.created + d_rel > p.cutoff:
            continue                                        # entry_cutoff
        if p.verdict_t is None or not (d_rel - REPORT_MAX_AGE_S <= p.verdict_t <= d_rel + REPORT_FUTURE_TOL_S):
            skips["no_contemporaneous_report"] = skips.get("no_contemporaneous_report", 0) + 1
            continue                                        # the only report we have was taken at another time
        k = bisect_right(p.ts, d_rel) - 1                   # newest read when the order would go out
        if not strategy.enough_sol(p.rs[k], scfg):
            skips["low_sol"] = skips.get("low_sol", 0) + 1
            continue
        if not strategy.early_enough(p.px[k], p.cp, scfg):
            skips["too_late"] = skips.get("too_late", 0) + 1
            continue
        if not strategy.market_ok(p.hot.hot(p.created + d_rel) if p.hot else None, scfg):
            skips["cold_market"] = skips.get("cold_market", 0) + 1
            continue
        plans.append((p.created + d_rel, d_rel, i, p))
    plans.sort(key=lambda x: x[0])

    trades: list = []
    open_: list = []                                      # (exit_abs, pnl)
    cash, n_cand = bankroll_sol, len(plans)
    for d_abs, d_rel, i, p in plans:
        for ex in [o for o in open_ if o[0] <= d_abs]:
            open_.remove(ex)
            cash += ex[1] + size + prio                     # back: cost returned + pnl
        if len(open_) >= acfg["max_open"] or cash < size + prio:
            k = "max_open" if len(open_) >= acfg["max_open"] else "no_cash"
            skips[k] = skips.get(k, 0) + 1
            continue
        e = bisect_left(p.ts, d_rel + lat)
        if e >= len(p.ts):
            skips["cancel_gone"] = skips.get("cancel_gone", 0) + 1
            continue
        if p.cmp[e] or abs((p.vs[e] - p.rs[e]) - ccfg["initial_virtual_sol"]) > ccfg["reserve_tolerance_sol"]:
            skips["cancel_complete_or_anomaly"] = skips.get("cancel_complete_or_anomaly", 0) + 1
            continue
        buy = broker.buy(curve_at(p, e, ccfg), size)
        if buy is None:
            skips["cancel_nofill"] = skips.get("cancel_nofill", 0) + 1
            continue
        cost = buy.sol + buy.priority_sol
        s, why, sell = _exit(p, e, buy.price, buy.tokens, buy.sol - buy.fee_sol, params, fcfg, broker, ccfg, haircut,
                             scfg.get("trailing_stop_pct", 0.0))
        if why == "data_end":
            if p.truncated or p.created + p.ts[-1] < p.end - SESSION_END_TOL_S:
                skips["censored"] = skips.get("censored", 0) + 1     # recording stopped mid-trade: outcome unknown
                continue
            why = "session_end"                             # the live bot liquidates at session end too
        proceeds = sell.sol - sell.priority_sol
        pnl = proceeds - cost
        exit_abs = p.created + p.ts[s]
        cash -= cost
        open_.append((exit_abs, pnl))
        trades.append({"mint": p.mint, "symbol": p.symbol, "entry_abs": p.created + p.ts[e], "exit_abs": exit_abs,
                       "hold_s": round(p.ts[s] - p.ts[e], 1), "cost_sol": round(cost, 6), "proceeds_sol": round(proceeds, 6),
                       "pnl_sol": round(pnl, 6), "pnl_pct": round(pnl / cost * 100.0, 2), "reason": why, "exit_mode": sell.mode,
                       "entry_mcap_mult": round(p.px[e] / p.cp, 3)})
    return summarize(trades, bankroll_sol, n_cand, unknown, skips)


def summarize(trades: list[dict], bankroll: float, n_cand: int = 0, unknown: int = 0, skips: dict | None = None) -> dict:
    """Total PnL (after all costs), win rate and max drawdown of realised equity (trades ordered by exit time)."""
    pnl = sum(t["pnl_sol"] for t in trades)
    eq, peak, dd = bankroll, bankroll, 0.0
    for t in sorted(trades, key=lambda t: t["exit_abs"]):
        eq += t["pnl_sol"]
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
    wins = sum(1 for t in trades if t["pnl_sol"] > 0)
    return {"trades": trades, "n_trades": len(trades), "pnl_sol": round(pnl, 6),
            "win_rate": round(wins / len(trades), 4) if trades else None, "max_dd_sol": round(dd, 6),
            "max_dd_pct": round(dd / peak * 100.0, 3) if peak else 0.0, "n_candidates": n_cand, "n_unknown_skipped": unknown,
            "skips": skips or {}}
