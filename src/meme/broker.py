"""Broker interface, PaperBroker (pessimistic constant-product fill model) and the paper ledger / stats / persistence.

PAPER ONLY: nothing here signs, holds keys or places orders. A live broker could implement `Broker` later.
"""
from __future__ import annotations

import csv
import json
import os
import time
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field

from .chain import Curve

TRADE_COLS = ["mint", "symbol", "opened_at", "closed_at", "hold_s", "tokens", "entry_price", "exit_price", "cost_sol",
              "proceeds_sol", "pnl_sol", "pnl_pct", "reason", "exit_mode", "entry_mcap_mult",
              "x_posts", "x_authors", "x_posts_10m", "x_status", "fill_verified",   # X buzz shadow columns (see xbuzz.py)
              "exit_source"]      # which prices decided the sell: "slow" (bot price loop) or "helius" (~1 s reads); empty on old rows


@dataclass
class Fill:
    side: str
    tokens: float
    sol: float          # buy: gross SOL spent into the curve; sell: net SOL received after fee+slippage (before priority fee)
    fee_sol: float
    priority_sol: float
    price: float        # effective SOL per token (sol/tokens)
    mode: str = "curve"


def quote_buy(c: Curve, sol_in: float, fill: dict) -> Fill | None:
    """Tokens received for `sol_in` SOL (fee taken off the input, constant-product impact, then extra slippage)."""
    fee = sol_in * fill["fee_pct"] / 100.0
    net = sol_in - fee
    if net <= 0 or c.vsol <= 0 or c.vtok <= 0:
        return None
    tokens = c.vtok * net / (c.vsol + net)
    tokens *= 1.0 - fill["slippage_pct"] / 100.0
    if tokens <= 0 or tokens > c.rtok:
        return None
    return Fill("buy", tokens, sol_in, fee, fill["priority_fee_sol"], sol_in / tokens)


def quote_sell(c: Curve, tokens: float, fill: dict, phantom_sol: float = 0.0) -> Fill | None:
    """SOL received for selling `tokens` (impact, fee off the output, extra slippage).

    The on-chain curve never saw our paper buy, so `phantom_sol` (SOL our buy put into the curve, after fee) is added back
    to the reserves before selling; payout is still capped by the real SOL in the curve."""
    if tokens <= 0 or c.vsol <= 0 or c.vtok - tokens <= 0:
        return None
    vsol, vtok, rsol = c.vsol + phantom_sol, c.vtok - tokens, c.rsol + phantom_sol
    gross = min(vsol * tokens / (vtok + tokens), rsol * 0.999)
    fee = gross * fill["fee_pct"] / 100.0
    net = (gross - fee) * (1.0 - fill["slippage_pct"] / 100.0)
    return Fill("sell", tokens, net, fee, fill["priority_fee_sol"], net / tokens)


def quote_sell_at_price(price: float, tokens: float, fill: dict, mode: str) -> Fill:
    """Graduated / unreadable curve: sell at a reference price with fee + slippage but no curve impact."""
    gross = tokens * price
    fee = gross * fill["fee_pct"] / 100.0
    net = (gross - fee) * (1.0 - fill["slippage_pct"] / 100.0)
    return Fill("sell", tokens, net, fee, fill["priority_fee_sol"], net / tokens if tokens else 0.0, mode)


def quote_sell_pool(base: float, quote: float, tokens: float, fill: dict) -> Fill:
    """Graduated token: constant-product sell into the DEX pool's reserves (price impact included), fee + slippage."""
    gross = quote * tokens / (base + tokens)
    fee = gross * fill["fee_pct"] / 100.0
    net = (gross - fee) * (1.0 - fill["slippage_pct"] / 100.0)
    return Fill("sell", tokens, net, fee, fill["priority_fee_sol"], net / tokens if tokens else 0.0, "dex_pool")


VERIFIED_MODES = {"curve", "dex_pool"}     # fills computed from observed reserves; others are estimates ("marks")


class Broker(ABC):
    """Execution interface. Only PaperBroker exists; a live broker would be a separate, deliberately-added class."""

    @abstractmethod
    def buy(self, curve: Curve, sol_amount: float) -> Fill | None: ...

    @abstractmethod
    def sell(self, curve: Curve | None, tokens: float, fallback_price: float | None = None, mode: str = "curve",
             phantom_sol: float = 0.0) -> Fill | None: ...


class PaperBroker(Broker):
    def __init__(self, fill_cfg: dict):
        self.fill = fill_cfg

    def buy(self, curve: Curve, sol_amount: float) -> Fill | None:
        return quote_buy(curve, sol_amount, self.fill)

    def sell(self, curve: Curve | None, tokens: float, fallback_price: float | None = None, mode: str = "curve",
             phantom_sol: float = 0.0) -> Fill | None:
        if curve is not None and not curve.complete:
            return quote_sell(curve, tokens, self.fill, phantom_sol)
        if fallback_price and fallback_price > 0:
            return quote_sell_at_price(fallback_price, tokens, self.fill, mode)
        return None


LIQ_FALLBACK = 0.95     # liquidation estimate when no curve read is available yet (~fees + slippage + impact)


@dataclass
class Position:
    mint: str
    symbol: str
    curve_key: str
    tokens: float
    entry_price: float       # effective SOL per token paid (size / tokens)
    cost_sol: float          # size + priority fee
    opened_at: float
    entry_mcap_mult: float
    last_price: float
    closing: bool = False
    peak_price: float = 0.0  # best price seen since entry (for the trailing stop)
    net_in: float = 0.0      # SOL our buy put into the curve (after fee)
    last_seen: float = 0.0   # last time its curve was read; gaps = unobserved exposure (stops cannot fire)
    liq_value: float = 0.0   # SOL a full sell would net right now (curve impact, fees, slippage, priority); 0 = unknown


@dataclass
class Ledger:
    """Cash, open positions, closed-trade stats. Serialised to agent_memory/meme_paper.json."""
    start_bankroll: float
    cash: float
    positions: dict = field(default_factory=dict)
    n_trades: int = 0
    max_unobserved_s: float = 0.0                      # longest time any open position went unread (RPC outage)
    n_unverified: int = 0                              # exits priced by estimate (haircut), not observed reserves
    unverified_pnl: float = 0.0
    n_wins: int = 0
    gross_win: float = 0.0
    gross_loss: float = 0.0
    total_pnl: float = 0.0
    equity_peak: float = 0.0
    max_dd_sol: float = 0.0
    max_dd_pct: float = 0.0
    rejects: dict = field(default_factory=dict)
    skips: dict = field(default_factory=dict)
    counters: dict = field(default_factory=dict)
    started_at: str = ""
    sessions: int = 0
    best_pnl: float | None = None
    worst_pnl: float | None = None
    event_seq: int = 0
    equity_curve: list = field(default_factory=list)   # [[epoch_s, equity_sol], ...] spans sessions, <= EQUITY_CAP points
    recent: list = field(default_factory=list)         # dashboard "Done" list (newest first, <= 30), spans sessions
    start_usd: float = 500.0                           # dollar size the account was built with (see rescale.py)
    xbuzz_daily: dict = field(default_factory=dict)    # X Flux searches used per UTC day {"YYYY-MM-DD": n}
    reset_at: str = ""                                 # when the account was last reset to a fresh start (old state archived)
    trades_before_reset: int = 0                       # rows of the trade log that predate that reset (kept as history)

    def bump(self, bucket: str, key: str, n: int = 1) -> None:
        d = getattr(self, bucket)
        d[key] = d.get(key, 0) + n

    def equity(self) -> float:
        """Spot mark: holdings x last curve price (no exit costs). Optimistic; see liq_equity."""
        return self.cash + sum(p.tokens * p.last_price for p in self.positions.values())

    def liq_equity(self) -> float:
        """Estimated liquidation value: what selling every position now would net. Used for drawdown and the dashboard."""
        return self.cash + sum(p.liq_value if p.liq_value > 0 else p.tokens * p.last_price * LIQ_FALLBACK
                               for p in self.positions.values())

    def add_equity_point(self, ts: float, eq: float) -> None:
        add_equity_point(self.equity_curve, ts, eq)

    def update_drawdown(self) -> None:
        eq = self.liq_equity()
        self.equity_peak = max(self.equity_peak, eq)
        dd = self.equity_peak - eq
        if dd > self.max_dd_sol:
            self.max_dd_sol = dd
            self.max_dd_pct = dd / self.equity_peak * 100.0 if self.equity_peak else 0.0

    def can_buy(self, size: float, priority: float) -> bool:
        return self.cash >= size + priority

    def open(self, curve_key: str, mint: str, symbol: str, fill: Fill, price_now: float, mult: float, now: float) -> Position:
        self.cash -= fill.sol + fill.priority_sol
        pos = Position(mint, symbol, curve_key, fill.tokens, fill.price, fill.sol + fill.priority_sol, now, mult, price_now,
                   net_in=fill.sol - fill.fee_sol)
        self.positions[mint] = pos
        self.update_drawdown()
        return pos

    def close(self, mint: str, fill: Fill, reason: str, now: float) -> dict:
        pos = self.positions.pop(mint)
        proceeds = fill.sol - fill.priority_sol
        self.cash += proceeds
        pnl = proceeds - pos.cost_sol
        self.n_trades += 1
        self.total_pnl += pnl
        self.best_pnl = pnl if self.best_pnl is None else max(self.best_pnl, pnl)
        self.worst_pnl = pnl if self.worst_pnl is None else min(self.worst_pnl, pnl)
        if pnl > 0:
            self.n_wins += 1
            self.gross_win += pnl
        else:
            self.gross_loss += -pnl
        self.update_drawdown()
        if fill.mode not in VERIFIED_MODES:
            self.n_unverified += 1
            self.unverified_pnl += pnl
        return {"fill_verified": fill.mode in VERIFIED_MODES, "mint": mint, "symbol": pos.symbol, "opened_at": iso(pos.opened_at), "closed_at": iso(now),
                "hold_s": round(now - pos.opened_at, 1), "tokens": round(pos.tokens, 2),
                "entry_price": f"{pos.entry_price:.12g}", "exit_price": f"{fill.price:.12g}",
                "cost_sol": round(pos.cost_sol, 6), "proceeds_sol": round(proceeds, 6), "pnl_sol": round(pnl, 6),
                "pnl_pct": round(pnl / pos.cost_sol * 100.0, 2) if pos.cost_sol else 0.0, "reason": reason,
                "exit_mode": fill.mode, "entry_mcap_mult": round(pos.entry_mcap_mult, 3)}

    def stats(self) -> dict:
        n_loss = self.n_trades - self.n_wins
        return {"equity": round(self.liq_equity(), 6), "spot_equity": round(self.equity(), 6), "cash": round(self.cash, 6), "trades": self.n_trades, "wins": self.n_wins,
                "win_rate": round(self.n_wins / self.n_trades, 4) if self.n_trades else None,
                "total_pnl_sol": round(self.total_pnl, 6),
                "avg_win_sol": round(self.gross_win / self.n_wins, 6) if self.n_wins else None,
                "avg_loss_sol": round(-self.gross_loss / n_loss, 6) if n_loss else None,
                "max_drawdown_sol": round(self.max_dd_sol, 6), "max_drawdown_pct": round(self.max_dd_pct, 3),
                "equity_peak": round(self.equity_peak, 6), "rejects": dict(sorted(self.rejects.items())),
                "skips": dict(sorted(self.skips.items())), "counters": dict(sorted(self.counters.items()))}

    def to_json(self) -> dict:
        return {"account": {"start_bankroll_sol": self.start_bankroll, "cash": self.cash, "start_usd": self.start_usd}, "stats": self.stats(),
                "internal": {"n_wins": self.n_wins, "gross_win": self.gross_win, "gross_loss": self.gross_loss,
                             "total_pnl": self.total_pnl, "n_trades": self.n_trades, "sessions": self.sessions,
                             "best_pnl": self.best_pnl, "worst_pnl": self.worst_pnl, "event_seq": self.event_seq,
                             "n_unverified": self.n_unverified, "unverified_pnl": self.unverified_pnl,
                             "max_unobserved_s": self.max_unobserved_s, "reset_at": self.reset_at,
                             "trades_before_reset": self.trades_before_reset},
                "equity_curve": self.equity_curve,
                "recent": self.recent[:30],
                "xbuzz_daily": self.xbuzz_daily,
                "positions": {m: asdict(p) for m, p in self.positions.items()},
                "started_at": self.started_at, "updated_at": iso(time.time())}

    @classmethod
    def from_json(cls, d: dict, start_bankroll: float) -> "Ledger":
        a, st, it = d.get("account", {}), d.get("stats", {}), d.get("internal", {})
        led = cls(a.get("start_bankroll_sol", start_bankroll), a.get("cash", start_bankroll))
        led.start_usd = float(a.get("start_usd") or 500.0)
        led.n_trades, led.n_wins = it.get("n_trades", 0), it.get("n_wins", 0)
        led.gross_win, led.gross_loss, led.total_pnl = it.get("gross_win", 0.0), it.get("gross_loss", 0.0), it.get("total_pnl", 0.0)
        led.sessions = it.get("sessions", 0)
        led.n_unverified, led.unverified_pnl = it.get("n_unverified", 0), it.get("unverified_pnl", 0.0)
        led.max_unobserved_s = it.get("max_unobserved_s", 0.0)
        led.reset_at, led.trades_before_reset = it.get("reset_at", ""), int(it.get("trades_before_reset", 0))
        led.best_pnl, led.worst_pnl, led.event_seq = it.get("best_pnl"), it.get("worst_pnl"), it.get("event_seq", 0)
        led.equity_curve = [[int(p[0]), float(p[1])] for p in (d.get("equity_curve") or []) if isinstance(p, (list, tuple)) and len(p) == 2]
        led.equity_peak, led.max_dd_sol, led.max_dd_pct = st.get("equity_peak", 0.0), st.get("max_drawdown_sol", 0.0), st.get("max_drawdown_pct", 0.0)
        led.rejects, led.skips, led.counters = st.get("rejects", {}), st.get("skips", {}), st.get("counters", {})
        led.started_at = d.get("started_at", "")
        led.recent = [r for r in (d.get("recent") or []) if isinstance(r, dict)][:30]
        xd = d.get("xbuzz_daily")
        led.xbuzz_daily = {str(k): int(v) for k, v in xd.items() if isinstance(v, (int, float))} if isinstance(xd, dict) else {}
        for m, p in (d.get("positions") or {}).items():
            led.positions[m] = Position(**{k: v for k, v in p.items() if k in Position.__dataclass_fields__})
            led.positions[m].closing = False
        return led


EQUITY_CAP = 300


def add_equity_point(curve: list, ts: float, eq: float, cap: int = EQUITY_CAP) -> None:
    """Append [epoch_s, equity]; a point in the same second replaces the last one. Past `cap` points, every other OLD point
    is dropped (the newest point is kept), so the curve keeps spanning all sessions at a coarser resolution."""
    pt = [int(ts), round(eq, 6)]
    if curve and curve[-1][0] == pt[0]:
        curve[-1] = pt
    else:
        curve.append(pt)
    if len(curve) > cap:
        curve[:] = curve[:-1][::2] + [curve[-1]]


def iso(ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def save_state(path: str, ledger: Ledger) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(ledger.to_json(), f, indent=1)
    os.replace(tmp, path)


class CorruptState(Exception):
    pass


def load_state(path: str, start_bankroll: float) -> Ledger:
    """Missing file -> new account. An unreadable/corrupt file is NOT silently replaced by a fresh account: it is
    copied aside (<path>.corrupt-<epoch>) and CorruptState is raised so the run stops and a person can look."""
    if not os.path.exists(path):
        led = Ledger(start_bankroll, start_bankroll)
    else:
        try:
            with open(path) as f:
                led = Ledger.from_json(json.load(f), start_bankroll)
        except (OSError, ValueError, TypeError, KeyError) as e:
            bak = f"{path}.corrupt-{int(time.time())}"
            try:
                import shutil
                shutil.copy2(path, bak)
            except OSError:
                bak = "(copy failed)"
            raise CorruptState(f"state file {path} unreadable ({type(e).__name__}); copy kept at {bak}") from None
    if not led.started_at:
        led.started_at = iso(time.time())
    if not led.equity_peak:
        led.equity_peak = led.liq_equity()
    return led


def reconcile_trades(path: str, ledger: Ledger, log) -> None:
    """The ledger is the source of truth. A trade row written just before a crash (ledger not yet saved) would make
    the CSV show a trade the account never booked: trim such extra rows on start and say so. Rows from before an account
    reset (trades_before_reset) are history and always kept."""
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        return
    with open(path, newline="") as f:
        rows = list(csv.DictReader(f))
    booked = ledger.trades_before_reset + ledger.n_trades
    if len(rows) <= booked:
        return
    with open(path, newline="") as f:
        cols = next(csv.reader(f), [])
    extra = rows[booked:]
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows[:booked])
    log(f"reconcile: dropped {len(extra)} trade row(s) the saved ledger never booked: "
        + ", ".join(r.get("symbol", "?") for r in extra))


def append_csv(path: str, cols: list[str], row: dict) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    new = not os.path.exists(path) or os.path.getsize(path) == 0
    if not new:
        with open(path, newline="") as f:
            old_cols = next(csv.reader(f), [])
        if old_cols != cols:                     # columns changed (e.g. new fields appended): rewrite under the new header
            with open(path, newline="") as f:
                rows = list(csv.DictReader(f))
            with open(path, "w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
                w.writeheader()
                w.writerows(rows)
    with open(path, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        if new:
            w.writeheader()
        w.writerow(row)
