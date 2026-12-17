"""PAPER-ONLY pump.fun sniper simulation. Run from src/:  python -m meme.bot --minutes N

No keys, no signing, no real orders: every fill is simulated by PaperBroker against on-chain curve reserves.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import signal
import sys
import time
from pathlib import Path

from . import holders, learned, live, rugcheck, strategy
from .broker import (PaperBroker, Ledger, TRADE_COLS, append_csv, iso, load_state, quote_sell_pool, reconcile_trades,
                     save_state)
from .chain import ChainClient, Curve, RpcError, dex_pool, is_sane
from .common import (ROOT, Shadow, Tok, effective_cutoff_min, log, position_size_sol, read_lab, resolve_paths,  # noqa: F401 (re-exported)
                     start_bankroll_sol)
from .feed import run_feed
from .health import HealthMixin
from .fastwatch import FastWatch
from .rescale import rescale_account
from .xbuzz import XBuzz, trade_fields
from .recorder import Recorder
from .snapshot import LiveState, build_snapshot

MISSING_EXIT_CYCLES = 3
AFTER_S = 300      # shadow price offset shown on rejected candidates (after_5m_pct)


class Bot(HealthMixin):
    def __init__(self, cfg: dict, paths: dict, minutes: float, cutoff_min: float, stop_after_s: float | None = None,
                 learned_file: dict | None = None):
        self.cfg, self.paths = cfg, paths
        self.scfg, self.fcfg, self.acfg = cfg["strategy"], cfg["fill"], cfg["account"]
        self.chain = ChainClient(cfg["chain"])
        self.rc = rugcheck.RugCheckClient(cfg["rugcheck"])
        self.holders = holders.HolderClient(cfg.get("holders", {}), log)     # read-only; fills holders RugCheck lacks
        self.broker = PaperBroker(self.fcfg)
        rescale_account(paths["state"], paths["trades"], self.acfg.get("start_bankroll_usd"), log)
        self.ledger: Ledger = load_state(paths["state"], start_bankroll_sol(self.acfg, paths["state"]))
        self.ledger.start_usd = self.acfg.get("start_bankroll_usd") or self.ledger.start_usd
        self.ledger.sessions += 1
        reconcile_trades(paths["trades"], self.ledger, log)
        self.tokens: dict[str, Tok] = {}
        self.seen: dict[str, None] = {}      # every mint seen this session (insertion-ordered, capped): the feed can repeat a create
        self.shadows: dict[str, Shadow] = {}
        self.missing: dict[str, int] = {}
        self.rug_q: asyncio.Queue = asyncio.Queue()
        self.tasks: set = set()
        self.pending_entries = 0
        self.stop = asyncio.Event()      # feed / candidate detection stop
        self.interrupted = False
        self.start = time.time()
        self.end = self.start + minutes * 60.0
        self.cutoff = self.end - cutoff_min * 60.0
        self.offsets = sorted(cfg["session"]["shadow_offsets_s"])
        self.last_rpc_err = 0.0
        self.last_ok_read = time.time()  # circuit breaker: no new entries while curve reads are failing
        self.blind_since: float | None = None
        self.stopped = False             # Stop pressed on the dashboard (or simulated by --stop-after-s)
        self.live = LiveState(self.ledger, cfg, minutes, self.start, self.end)
        self.live.learning = learned.snapshot_info(learned_file)
        self.rec = Recorder(cfg.get("recorder", {}), self.scfg, paths.get("tracks") or str(ROOT / "data" / "meme" / "tracks"),
                            self.start, self.end, self.cutoff,
                            {"learned_version": self.live.learning["version"], "params": learned.current_params(cfg)}, log)
        self.pub = live.Publisher(self.snapshot, lambda: "stopping" if self.stopped else "running", self.live, iso(self.start),
                                  iso(self.end), log, self.on_stop_request, stop_after_s,
                                  str(Path(paths["state"]).with_name("last_snapshot.json")))
        self.xb = XBuzz(cfg.get("xbuzz", {}), self.ledger.xbuzz_daily, self.on_xbuzz, log)    # shadow only
        self.fast = FastWatch(cfg.get("fast", {}), self.scfg, self.fcfg, paths.get("fast", ""), paths.get("fast_usage", ""), log)   # watch-only

    def on_xbuzz(self, mint: str, res: dict) -> None:
        self.live.x_result(mint, res)
        if res.get("status") != "pending":
            self.rec.xbuzz(mint, res)

    def on_stop_request(self) -> None:
        self.stopped = True

    def snapshot(self) -> dict:
        toks = [{"symbol": t.symbol, "mint": t.mint, "created_at": t.created_at,
                 "mult": strategy.mcap_multiple(t.last_curve.price, t.creation_price) if t.last_curve else 1.0}
                for t in self.tokens.values()]
        snap = build_snapshot(self.live, toks, time.time())
        snap["lab"] = read_lab(self.paths.get("lab"))     # strategy replays running next to the bot (display only)
        return snap

    # ---- feed -----------------------------------------------------------------------------------------------
    def on_create(self, t: dict) -> None:
        if t["mint"] in self.seen:           # duplicate create message: never re-watch, re-check or re-buy a token
            self.ledger.bump("skips", "duplicate_create")
            return
        self.seen[t["mint"]] = None
        if len(self.seen) > 50000:
            self.seen.pop(next(iter(self.seen)))
        self.ledger.bump("counters", "tokens_seen")
        if t["mayhem"] and self.cfg["chain"]["skip_mayhem"]:
            self.ledger.bump("skips", "mayhem_mode")
            return
        if len(self.tokens) >= self.scfg["watchlist_max"]:
            self.tokens.pop(next(iter(self.tokens)))
        self.tokens[t["mint"]] = Tok(t["mint"], t["symbol"], t["curve_key"], t["creator"], t["creation_price"], t["created_at"],
                                     signature=t.get("signature", ""))
        self.rec.start(t["mint"], t["symbol"], t["creator"], t["created_at"], t["creation_price"], t["curve_key"])

    # ---- polling --------------------------------------------------------------------------------------------
    async def poll_loop(self) -> None:
        while not self.stop.is_set():
            t0 = time.monotonic()
            try:
                await self.poll_once()
            except Exception as e:  # keep the loop alive no matter what
                log(f"poll error {type(e).__name__}: {e}")
            try:
                await asyncio.wait_for(self.stop.wait(), timeout=max(self.cfg["chain"]["poll_interval_s"] - (time.monotonic() - t0), 0.05))
            except asyncio.TimeoutError:
                pass

    async def poll_once(self) -> None:
        now = time.time()
        for m in [m for m, t in self.tokens.items() if now - t.created_at > self.scfg["watch_seconds"] + 5]:
            del self.tokens[m]
        keys = {t.curve_key for t in self.tokens.values()}
        keys |= {p.curve_key for p in self.ledger.positions.values()}
        keys |= {s.tok.curve_key for s in self.shadows.values()}
        keys |= self.rec.keys(now)         # candidates stay tracked for track_seconds so exits can be replayed
        if not keys:
            return
        try:
            curves = await self.chain.get_curves(sorted(keys))
        except RpcError as e:
            if time.time() - self.last_rpc_err > 30:
                log(f"rpc error: {e}")
                self.last_rpc_err = time.time()
            pkeys = sorted({p.curve_key for p in self.ledger.positions.values()})
            curves = None
            if pkeys:                       # positions first: retry a small positions-only read so stops still fire
                try:
                    curves = await self.chain.get_curves(pkeys)
                except RpcError:
                    pass
            if curves is None:
                self.note_blind(time.time())
                return
            self.read_ok(time.time())
            for pos in list(self.ledger.positions.values()):
                self.scan_position(pos, curves.get(pos.curve_key), time.time())
            return
        self.read_ok(time.time())
        now = time.time()
        for tok in list(self.tokens.values()):
            self.scan_token(tok, curves.get(tok.curve_key), now)
        for pos in list(self.ledger.positions.values()):
            self.scan_position(pos, curves.get(pos.curve_key), now)
        for sh in list(self.shadows.values()):
            self.scan_shadow(sh, curves.get(sh.tok.curve_key), now)
        self.rec.sample_all(curves, now)

    def scan_token(self, tok: Tok, c: Curve | None, now: float) -> None:
        if c is None:
            return
        if not c.complete:
            tok.last_curve = c
        if tok.candidate:
            return
        age = now - tok.created_at
        if not c.complete and not is_sane(c, self.cfg["chain"]):
            self.ledger.bump("skips", "curve_anomaly")
            self.tokens.pop(tok.mint, None)
            self.rec.drop(tok.mint)
            return
        if now > self.cutoff or self.stop.is_set():
            return
        if strategy.is_candidate(age, c.price, tok.creation_price, c.rsol, c.complete, self.scfg):
            tok.candidate = True
            mult = strategy.mcap_multiple(c.price, tok.creation_price)
            row = {"mint": tok.mint, "symbol": tok.symbol, "created_at": iso(tok.created_at), "candidate_at": iso(now),
                   "age_s": round(age, 1), "creation_price": f"{tok.creation_price:.12g}", "price_cand": f"{c.price:.12g}",
                   "mcap_mult": round(mult, 3), "real_sol": round(c.rsol, 3)}
            self.shadows[tok.mint] = Shadow(tok, now, c.price, row, last_price=c.price, last_sol=c.rsol)
            self.ledger.bump("counters", "candidates")
            self.rec.candidate(tok, now, age, mult, c.rsol)
            self.live.candidate_found(tok.mint, tok.symbol, age, c.mcap_sol, mult, c.rsol)
            if mult > self.scfg.get("max_mcap_multiple", 1e9):     # already ran too far: buying the top of the spike
                self.finish_verdict(tok.mint, False, "overextended", {})
            elif self.rug_q.qsize() >= self.cfg["rugcheck"]["max_queue"]:
                self.finish_verdict(tok.mint, False, "rugcheck_queue_full", {})
            else:
                self.rug_q.put_nowait(tok.mint)
            log(f"candidate {tok.symbol} {tok.mint[:6]} age={age:.0f}s mult={mult:.2f} realSol={c.rsol:.2f}")

    def scan_shadow(self, sh: Shadow, c: Curve | None, now: float) -> None:
        el = now - sh.t0
        if c is not None and not c.complete:
            sh.last_price, sh.last_sol = c.price, c.rsol
        elif c is not None and c.complete:
            sh.note = "graduated"
        for off in self.offsets:
            if off not in sh.prices and el >= off:
                if c is None:
                    sh.prices[off], sh.note = None, "curve_gone"
                else:
                    sh.prices[off] = sh.last_price
                    if off == AFTER_S and sh.price0 > 0 and sh.last_price > 0:
                        self.live.after_5m(sh.tok.mint, (sh.last_price / sh.price0 - 1.0) * 100.0)
        self.flush_shadow(sh)

    def flush_shadow(self, sh: Shadow, force: bool = False) -> None:
        if not force and not (sh.verdict_set and len(sh.prices) == len(self.offsets)):
            return
        row = dict(sh.row)
        for off in self.offsets:
            p = sh.prices.get(off)
            row[f"price_{off // 60}m"] = f"{p:.12g}" if p else ""
            row[f"ret_{off // 60}m_pct"] = round((p / sh.price0 - 1) * 100, 2) if p and sh.price0 else ""
        row["shadow_note"] = sh.note
        row.setdefault("verdict", "unchecked")
        append_csv(self.paths["candidates"], self.cand_cols(), row)
        self.shadows.pop(sh.tok.mint, None)

    def cand_cols(self) -> list[str]:
        cols = ["mint", "symbol", "created_at", "candidate_at", "age_s", "creation_price", "price_cand", "mcap_mult", "real_sol",
                "verdict", "reason", "creator_pct", "top10_pct", "rc_score", "entry_outcome"]
        for off in self.offsets:
            cols += [f"price_{off // 60}m", f"ret_{off // 60}m_pct"]
        return cols + ["shadow_note"]

    # ---- rug check + entry ----------------------------------------------------------------------------------
    def finish_verdict(self, mint: str, ok: bool, reason: str, metrics: dict) -> None:
        sh = self.shadows.get(mint)
        if sh is None:
            return
        sh.row.update({"verdict": "pass" if ok else "reject", "reason": reason, "creator_pct": metrics.get("creator_pct", ""),
                       "top10_pct": metrics.get("top10_pct", ""), "rc_score": metrics.get("rc_score", "")})
        sh.verdict_set = True
        self.rec.verdict(mint, time.time(), ok, reason, metrics)
        self.live.rug_result(mint, sh.tok.symbol, ok, reason, metrics, time.time())
        if not ok:
            self.ledger.bump("rejects", reason)
            sh.row["entry_outcome"] = "rejected"
            log(f"reject {sh.tok.symbol} {mint[:6]}: {reason}")
        else:
            self.ledger.bump("counters", "rug_passed")

    async def rug_worker(self) -> None:
        while True:
            mint = await self.rug_q.get()
            tok = self.tokens.get(mint) or (self.shadows[mint].tok if mint in self.shadows else None)
            if tok is None:
                continue
            self.live.rug_active(mint)
            lag = await self.feed_lag(tok)
            if lag is not None and time.time() - (tok.created_at - lag) > self.scfg["candidate_max_age_s"] + 5:
                self.finish_verdict(mint, False, "stale_feed", {"feed_lag_s": round(lag, 1)})   # older than it looked
                continue
            report = await self.holders.fill(await self.rc.report(mint), tok)
            ok, reason, metrics = rugcheck.evaluate(report, {tok.creator}, tok.curve_key, self.cfg["rugcheck"])
            metrics["feed_lag_s"] = round(lag, 1) if lag is not None else None
            self.finish_verdict(mint, ok, reason, metrics)
            if ok:
                self.spawn(self.try_enter(tok))

    def spawn(self, coro) -> None:
        t = asyncio.create_task(coro)
        self.tasks.add(t)
        t.add_done_callback(self.tasks.discard)

    def set_outcome(self, mint: str, outcome: str) -> None:
        sh = self.shadows.get(mint)
        if sh:
            sh.row["entry_outcome"] = outcome
        self.rec.outcome(mint, outcome)
        if outcome != "entered":
            self.ledger.bump("skips", outcome)
            self.live.entry_skipped(mint, sh.tok.symbol if sh else mint[:6], outcome, time.time())

    async def try_enter(self, tok: Tok) -> None:
        size, prio = position_size_sol(self.ledger.start_bankroll, self.acfg), self.fcfg["priority_fee_sol"]
        if time.time() > self.cutoff or self.stop.is_set():
            return self.set_outcome(tok.mint, "entry_cutoff")
        sh = self.shadows.get(tok.mint)
        if not strategy.enough_sol(sh.last_sol if sh else 0.0, self.scfg):
            return self.set_outcome(tok.mint, "skip_low_sol")
        if not strategy.early_enough(sh.last_price if sh else 1e9, tok.creation_price, self.scfg):
            return self.set_outcome(tok.mint, "skip_too_late")
        if not strategy.market_ok(strategy.HotMarket(self.rec.coins()).hot(time.time()), self.scfg):
            self.ledger.bump("rejects", "cold_market")             # shown on the dashboard's "Why tokens were skipped"
            return self.set_outcome(tok.mint, "skip_cold_market")
        n_open = len(self.ledger.positions) + self.pending_entries
        cash = self.ledger.cash - self.pending_entries * (size + prio)
        why = strategy.can_enter(cash, n_open, tok.mint in self.ledger.positions, size, prio, self.acfg["max_open"])
        if not why and self.rpc_blind():
            why = "rpc_down"
        if why:
            return self.set_outcome(tok.mint, f"skip_{why}")
        self.pending_entries += 1
        try:
            await asyncio.sleep(self.fcfg["latency_s"])
            if self.stop.is_set() or time.time() > self.cutoff or self.rpc_blind():
                return self.set_outcome(tok.mint, "entry_cutoff" if not self.rpc_blind() else "skip_rpc_down")
            c = (await self.chain.get_curves([tok.curve_key])).get(tok.curve_key)
            if c is None or c.complete or not is_sane(c, self.cfg["chain"]):
                return self.set_outcome(tok.mint, "cancel_" + ("gone" if c is None else "complete" if c.complete else "anomaly"))
            fill = self.broker.buy(c, size)
            if fill is None:
                return self.set_outcome(tok.mint, "cancel_nofill")
            mult = strategy.mcap_multiple(c.price, tok.creation_price)
            self.ledger.open(tok.curve_key, tok.mint, tok.symbol, fill, c.price, mult, time.time())
            self.save()
            self.set_outcome(tok.mint, "entered")
            self.ledger.bump("counters", "entries")
            self.live.entered(tok.mint, tok.symbol, size, c.mcap_sol, time.time())
            self.xb.submit(tok.mint, tok.symbol)
            log(f"BUY  {tok.symbol} {tok.mint[:6]} {size} SOL -> {fill.tokens:,.0f} tok @ {fill.price:.3e} (spot {c.price:.3e}, mult {mult:.2f}) cash={self.ledger.cash:.4f}")
        except RpcError:
            self.set_outcome(tok.mint, "cancel_rpc")
        finally:
            self.pending_entries -= 1

    # ---- positions / exits ----------------------------------------------------------------------------------
    def scan_position(self, pos, c: Curve | None, now: float) -> None:
        if c is not None:
            pos.last_seen = now
            if not c.complete:
                q = self.broker.sell(c, pos.tokens, phantom_sol=pos.net_in)
                pos.liq_value = (q.sol - q.priority_sol) if q else 0.0
        if pos.closing:
            return
        held = now - pos.opened_at
        if c is None:
            self.missing[pos.mint] = self.missing.get(pos.mint, 0) + 1
            if self.missing[pos.mint] >= MISSING_EXIT_CYCLES:
                self.spawn(self.close_position(pos.mint, "account_gone"))
            return
        self.missing[pos.mint] = 0
        if not c.complete:
            pos.last_price = c.price
        pos.peak_price = max(pos.peak_price, pos.entry_price, pos.last_price)
        pnl = strategy.pnl_pct(pos.last_price, pos.entry_price)
        why = strategy.exit_reason(pnl, held, c.complete, self.scfg, strategy.pnl_pct(pos.peak_price, pos.entry_price))
        if why:
            self.spawn(self.close_position(pos.mint, why))

    async def close_position(self, mint: str, reason: str, latency: bool = True, force_mark: bool = False) -> None:
        pos = self.ledger.positions.get(mint)
        if pos is None or pos.closing:
            return
        pos.closing = True
        if latency:
            await asyncio.sleep(self.fcfg["latency_s"])
        c, fill = None, None
        for _ in range(3):
            try:
                c = (await self.chain.get_curves([pos.curve_key])).get(pos.curve_key)
                break
            except RpcError:
                await asyncio.sleep(1.0)
        if c is None and reason != "account_gone" and not force_mark:
            # could not observe the curve: the exit is delayed, not filled at an invented price; retried next cycle
            pos.closing = False
            self.ledger.bump("skips", "exit_delayed_rpc")
            return
        if c is not None and not c.complete:
            fill = self.broker.sell(c, pos.tokens, phantom_sol=pos.net_in)
        if fill is None and c is not None and c.complete:
            pool = await dex_pool(self.cfg["dexscreener"], mint)
            if pool:
                fill = quote_sell_pool(pool[0], pool[1], pos.tokens, self.fcfg)
        if fill is None:      # unverified mark: account gone / graduated with no pool data / forced at shutdown
            ref = pos.last_price * (1.0 - self.scfg["graduate_haircut_pct"] / 100.0)
            fill = self.broker.sell(None, pos.tokens, ref, "haircut")
        trade = self.ledger.close(mint, fill, reason, time.time())
        trade.update(trade_fields(self.xb.results.get(mint)))
        self.save()
        append_csv(self.paths["trades"], TRADE_COLS, trade)
        self.live.sold(trade, time.time())
        self.ledger.add_equity_point(time.time(), self.ledger.liq_equity())
        self.ledger.bump("counters", "exits")
        log(f"SELL {trade['symbol']} {mint[:6]} {reason} [{fill.mode}] pnl={trade['pnl_sol']:+.4f} SOL ({trade['pnl_pct']:+.1f}%) held={trade['hold_s']:.0f}s cash={self.ledger.cash:.4f}")

    # ---- housekeeping ---------------------------------------------------------------------------------------
    def save(self) -> None:
        self.ledger.update_drawdown()
        save_state(self.paths["state"], self.ledger)

    async def housekeeping(self) -> None:
        last_save = last_hb = time.time()
        while True:
            await asyncio.sleep(1.0)
            now = time.time()
            if now - last_save >= self.cfg["session"]["save_interval_s"]:
                self.save()
                last_save = now
            if self.rec.due(now):
                try:
                    await asyncio.to_thread(self.rec.write, self.rec.prepare())     # partial file: a cancelled run keeps its tracks
                except OSError as e:
                    log(f"recorder: partial write failed ({type(e).__name__})")
            if now - last_hb >= 60:
                c = self.ledger.counters
                self.ledger.add_equity_point(now, self.ledger.liq_equity())
                log(f"hb seen={c.get('tokens_seen', 0)} watch={len(self.tokens)} cand={c.get('candidates', 0)} open={len(self.ledger.positions)} "
                    f"closed={self.ledger.n_trades} equity={self.ledger.liq_equity():.4f} rpc_err={self.chain.errors}")
                last_hb = now

    async def run(self) -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, self.on_signal)
            except (NotImplementedError, RuntimeError):
                pass
        log(f"start: paper bankroll {self.ledger.cash:.4f} SOL, {len(self.ledger.positions)} carried positions, "
            f"{(self.end - self.start) / 60:.1f} min, entry cutoff in {(self.cutoff - self.start) / 60:.1f} min")
        feed_t = asyncio.create_task(run_feed(self.cfg["feed"], self.on_create, self.stop, log))
        bg = [asyncio.create_task(c) for c in (self.poll_loop(), self.rug_worker(), self.housekeeping(), self.xb.run(),
                                                self.fast.run(lambda: self.ledger.positions))]
        log("xbuzz: " + (f"on ({self.xb.used_today(time.time())}/{self.xb.cfg['max_per_day']} searches used today)"
                         if self.xb.enabled else "off (no XFLUX_API_KEY)"))
        self.pub.t0 = time.monotonic()
        pub_t = asyncio.create_task(self.pub.run())
        self.ledger.add_equity_point(time.time(), self.ledger.liq_equity())
        try:
            while time.time() < self.end and not self.interrupted and not self.stopped:
                await asyncio.sleep(0.5)
        finally:
            self.stop.set()
            if self.interrupted:        # cancelled run: save and tell the dashboard first, the kill may follow within seconds
                self.save()
                self.rec.flush()
                await self.final_push()
                for t in list(self.tasks):
                    t.cancel()
            if self.stopped:
                await self.pub.push_now()           # status "stopping" before the force-close
            await asyncio.gather(feed_t, return_exceptions=True)
            await self.settle_tasks(15)          # pending entries see stop and bail out; anything stuck is cancelled
            if not self.interrupted:
                why = "stopped" if self.stopped else "session_end"
                for attempt in range(3):         # observed exits first; an RPC-failed exit stays open and is retried
                    for m in list(self.ledger.positions):
                        self.spawn(self.close_position(m, why))
                    await self.settle_tasks(30)
                    if not self.ledger.positions:
                        break
                    await asyncio.sleep(2.0)
                for m in list(self.ledger.positions):   # still unobservable: close at a mark, counted as unverified
                    log(f"unresolved position {m[:6]}: closing at an unverified mark")
                    self.spawn(self.close_position(m, why + "_unverified", latency=False, force_mark=True))
                await self.settle_tasks(10)
            for t in bg:
                t.cancel()
            await asyncio.gather(*bg, return_exceptions=True)
            for sh in list(self.shadows.values()):
                if not sh.verdict_set:
                    sh.row.update({"verdict": "unchecked", "reason": "session_end_before_rugcheck"})
                self.flush_shadow(sh, force=True)
            self.save()
            try:
                log(f"recorder: wrote {self.rec.flush(final=True)} ({self.rec.stats()})")
            except OSError as e:
                log(f"recorder: write failed ({type(e).__name__}: {e})")
            log("done: " + json.dumps(self.ledger.stats()))
            await self.final_push()
            pub_t.cancel()
            await asyncio.gather(pub_t, return_exceptions=True)
            if not self.interrupted:
                try:
                    import telegram  # src/telegram.py (no-op without env vars)
                    telegram.send(self.summary())
                except Exception as e:
                    log(f"telegram skipped: {type(e).__name__}")

    def on_signal(self) -> None:
        log("signal received: saving state and exiting (open positions are kept)")
        self.interrupted = True


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="PAPER-ONLY pump.fun sniper simulation")
    ap.add_argument("--minutes", type=float, required=True)
    ap.add_argument("--config", default=str(ROOT / "config" / "meme_paper.json"))
    ap.add_argument("--state-dir", default=None, help="write state/CSVs/tracks here instead of agent_memory/ + data/ (for tests)")
    ap.add_argument("--learned", default=None, help="learned-params file (default config/meme_learned.json)")
    ap.add_argument("--entry-cutoff-min", type=float, default=None, help="override session.entry_cutoff_min")
    ap.add_argument("--stop-after-s", type=float, default=None, help=argparse.SUPPRESS)   # simulates the dashboard Stop button
    a = ap.parse_args(argv)
    with open(a.config) as f:
        cfg = json.load(f)
    cfg, lr = learned.load_and_apply(cfg, a.learned)
    li = learned.snapshot_info(lr)
    log(f"learned params: v{li['version']} ({li['status']})" + (f" {li['changes']}" if li["changes"] else ""))
    cutoff = effective_cutoff_min(cfg["session"]["entry_cutoff_min"], a.minutes) if a.entry_cutoff_min is None else a.entry_cutoff_min
    bot = Bot(cfg, resolve_paths(cfg, a.state_dir), a.minutes, cutoff, a.stop_after_s, lr)
    try:
        asyncio.run(bot.run())
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
