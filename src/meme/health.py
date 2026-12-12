"""RPC health (circuit breaker, unobserved exposure) and shutdown task settling for the Ember bot (mixed into Bot)."""
from __future__ import annotations

import asyncio
import json
import time

from .common import log


class HealthMixin:
    async def feed_lag(self, tok) -> float | None:
        """Seconds between the create's block time and our receipt of it (None if the chain could not say)."""
        bt = await self.chain.block_time_of(getattr(tok, "signature", ""))
        if bt is None:
            self.ledger.bump("counters", "age_unverified")
            return None
        lag = max(tok.created_at - bt, 0.0)
        if lag > 10:
            self.ledger.bump("counters", "feed_late")
        return lag

    def rpc_blind(self) -> bool:
        return time.time() - self.last_ok_read > self.cfg["chain"].get("blind_after_s", 10.0)

    def note_blind(self, now: float) -> None:
        for p in self.ledger.positions.values():
            gap = now - (p.last_seen or p.opened_at)
            self.ledger.max_unobserved_s = max(self.ledger.max_unobserved_s, round(gap, 1))
        if self.blind_since is None and self.rpc_blind():
            self.blind_since = self.last_ok_read
            log(f"rpc blind: no curve reads for {now - self.last_ok_read:.0f}s, {len(self.ledger.positions)} open positions "
                "unobserved; new entries paused")

    def read_ok(self, now: float) -> None:
        if self.blind_since is not None:
            log(f"rpc back after {now - self.blind_since:.0f}s blind")
            self.ledger.bump("counters", "rpc_blind_s", int(now - self.blind_since))
            self.blind_since = None
        self.last_ok_read = now


    async def settle_tasks(self, timeout: float) -> None:
        """Wait for spawned entry/exit tasks; cancel and await whatever is still running after `timeout`."""
        if not self.tasks:
            return
        _, pending = await asyncio.wait(list(self.tasks), timeout=timeout)
        for t in pending:
            t.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
            for m, p in self.ledger.positions.items():
                p.closing = False               # a cancelled exit leaves the position open, to be closed explicitly

    def summary(self) -> str:
        s = self.ledger.stats()
        return (f"<b>meme paper</b> session done{' (stopped from dashboard)' if self.stopped else ''}\nequity {s['equity']:.4f} SOL (start {self.ledger.start_bankroll:.2f}) | "
                f"trades {s['trades']} win {s['win_rate']} | pnl {s['total_pnl_sol']:+.4f} SOL | maxDD {s['max_drawdown_pct']}%\n"
                f"tokens seen {s['counters'].get('tokens_seen', 0)}, candidates {s['counters'].get('candidates', 0)}, open {len(self.ledger.positions)}\n"
                f"rejects: {json.dumps(s['rejects'])}"
                + (f"\nBlitz (instant sniper): equity {self.sniper.ledger.liq_equity():.4f} SOL, trades {self.sniper.ledger.n_trades}, "
                   f"session pnl {self.sniper.session_pnl:+.4f} SOL" if getattr(self, "sniper", None) and self.sniper.enabled else ""))

    async def final_push(self) -> None:
        """Dashboard status -> idle with the final snapshot (best effort, 5 s socket timeout)."""
        try:
            await asyncio.wait_for(self.pub.close(), timeout=8)
        except Exception as e:
            log(f"live: final push skipped ({type(e).__name__})")
