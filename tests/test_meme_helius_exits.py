"""Paper sells decided on ~1 s Helius prices (strategy.exit_prices = "helius"; fastwatch live mode + exits.settle).
HTTP is always mocked; the key is a fake test value."""
import asyncio
import csv
import json
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from meme import bot, broker, chain, fastwatch as fw, rescale, watch  # noqa: E402

CFG = json.loads((ROOT / "config" / "meme_paper.json").read_text())


def at(m, complete=False):
    vs = 30.0 * m ** 0.5
    return chain.Curve(30.0 * 1073000000.0 / vs, vs, 5e8, vs - 30.0, 1e9, complete, False)


def make_bot(tmp_path, monkeypatch, key="test-key-value", exit_prices="helius"):
    monkeypatch.setattr("meme.live.fetch_sol_usd", lambda *a, **k: 50.0)
    for k in ("XFLUX_API_KEY", "BACKTEST_LIVE_URL"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("HELIUS_API_KEY", key) if key else monkeypatch.delenv("HELIUS_API_KEY", raising=False)
    cfg = json.loads(json.dumps(CFG))
    cfg["fill"]["latency_s"] = 0.05
    cfg["fast"]["interval_s"] = 0.02
    if exit_prices is None:
        cfg["strategy"].pop("exit_prices", None)
    else:
        cfg["strategy"]["exit_prices"] = exit_prices
    b = bot.Bot(cfg, {k: str(tmp_path / Path(v).name) for k, v in cfg["paths"].items()}, 30.0, 1.0)
    b.fast.save_usage = lambda: None
    return b


def open_pos(b, mint="M"):
    c = at(2.0)
    return b.ledger.open("C" + mint, mint, "SYM", b.broker.buy(c, 0.4), c.price, 2.0, time.time())


def trades(b):
    with open(b.paths["trades"], newline="") as f:
        return list(csv.DictReader(f))


def no_slow_reads(b):
    asked = []

    async def get(keys):
        asked.append(keys)
        return {k: at(0.95) for k in keys}
    b.chain.get_curves = get
    return asked


async def run_fast(b, seconds):
    t = asyncio.create_task(b.fast.run(lambda: b.ledger.positions, b.helius_exit))
    await asyncio.sleep(seconds)
    t.cancel()
    await asyncio.gather(t, return_exceptions=True)
    await asyncio.gather(*list(b.tasks), return_exceptions=True)


def test_helius_stop_loss_sells_once_through_the_normal_fill_path(tmp_path, monkeypatch):
    b = make_bot(tmp_path, monkeypatch)
    assert b.fast.live
    p = open_pos(b)
    seq = iter([at(2.0), at(1.0), at(0.9)])          # the stop fires on the 2nd read, the fill uses the read after latency
    asked = []
    b.fast.fetch = lambda keys: (asked.append(list(keys)), [next(seq, at(0.9)) for _ in keys])[1]
    slow_asked = no_slow_reads(b)

    async def go():
        t = asyncio.create_task(b.fast.run(lambda: b.ledger.positions, b.helius_exit))
        while not b.fast.pending:
            await asyncio.sleep(0.005)
        assert p.closing and b.fast.owns("M", time.time())
        b.scan_position(p, at(0.5), time.time())     # the slow loop sees the stop too: must not start a second sell
        await b.close_position("M", "stop_loss")     # even called directly it cannot get past the lock
        await asyncio.sleep(0.3)
        t.cancel()
        await asyncio.gather(t, *list(b.tasks), return_exceptions=True)
    asyncio.run(go())
    rows = trades(b)
    q = broker.quote_sell(at(0.9), p.tokens, b.fcfg, p.net_in)
    assert len(rows) == 1 and b.ledger.n_trades == 1 and not b.ledger.positions and not slow_asked
    assert rows[0]["reason"] == "stop_loss" and rows[0]["exit_source"] == "helius" and rows[0]["exit_mode"] == "curve"
    assert float(rows[0]["proceeds_sol"]) == pytest.approx(q.sol - q.priority_sol, abs=1e-6)
    assert all(k == ["CM"] for k in asked)           # one batched read per tick


def test_reads_for_all_open_positions_are_one_batched_request(tmp_path, monkeypatch):
    b = make_bot(tmp_path, monkeypatch)
    for m in "ABCDE":
        open_pos(b, m)
    asked = []
    b.fast.fetch = lambda keys: (asked.append(list(keys)), [at(2.0) for _ in keys])[1]
    asyncio.run(run_fast(b, 0.2))
    assert asked and all(k == ["CA", "CB", "CC", "CD", "CE"] for k in asked)
    assert len(asked) <= 0.2 / 0.02 + 2 and sum(b.fast.usage.values()) == len(asked)


def test_slow_loop_sell_in_flight_blocks_helius(tmp_path, monkeypatch):
    b = make_bot(tmp_path, monkeypatch)
    b.fcfg["latency_s"] = 0.15
    p = open_pos(b)
    no_slow_reads(b)
    b.fast.fetch = lambda keys: [at(1.0) for _ in keys]       # stop-loss level on every Helius read

    async def go():
        slow = asyncio.create_task(b.close_position("M", "stop_loss"))   # slow loop got there first
        await run_fast(b, 0.3)
        await slow
    asyncio.run(go())
    rows = trades(b)
    assert len(rows) == 1 and rows[0]["exit_source"] == "slow" and b.ledger.n_trades == 1 and not b.ledger.positions
    assert not b.fast.pending


def test_stale_helius_hands_the_exit_back_to_the_slow_loop(tmp_path, monkeypatch):
    monkeypatch.setattr(fw, "MAX_GAP_S", 0.1)
    b = make_bot(tmp_path, monkeypatch)
    b.fast.fill["latency_s"] = 0.5                    # fill never comes: Helius goes dark first
    p = open_pos(b)
    no_slow_reads(b)
    reads = iter([at(1.0)])

    def fetch(keys):
        v = next(reads, None)
        if v is None:
            raise fw.FastError(503)
        return [v for _ in keys]
    b.fast.fetch = fetch

    async def go():
        t = asyncio.create_task(b.fast.run(lambda: b.ledger.positions, b.helius_exit))
        while not b.fast.pending:
            await asyncio.sleep(0.005)
        assert p.closing
        await asyncio.sleep(1.2)                       # error backoff 1 s, then the lock is released
        assert not b.fast.pending and not p.closing and not b.fast.owns("M", time.time())
        b.fcfg["latency_s"] = 0.0
        b.scan_position(p, at(1.0), time.time())      # slow loop: stop is still hit, it sells now
        await asyncio.gather(*list(b.tasks), return_exceptions=True)
        t.cancel()
        await asyncio.gather(t, return_exceptions=True)
    asyncio.run(go())
    rows = trades(b)
    assert len(rows) == 1 and rows[0]["exit_source"] == "slow" and rows[0]["reason"] == "stop_loss"


def test_helius_stopping_releases_everything(tmp_path, monkeypatch):
    b = make_bot(tmp_path, monkeypatch)
    b.fast.fill["latency_s"] = 5.0
    p = open_pos(b)
    b.fast.fetch = lambda keys: [at(1.0) for _ in keys]
    asyncio.run(run_fast(b, 0.1))                     # cancelled (session end) with an exit pending
    assert not p.closing and not b.fast.pending and not b.fast.live_on and not b.fast.owns("M", time.time())


def test_no_key_is_exactly_the_old_behaviour(tmp_path, monkeypatch):
    for key, ep in (("", "helius"), ("test-key-value", None)):
        d = tmp_path / (ep or "watch")
        d.mkdir()
        b = make_bot(d, monkeypatch, key=key, exit_prices=ep)
        assert not b.fast.live
        p = open_pos(b)
        b.fast.fetch = lambda keys: [at(1.0) for _ in keys]
        asyncio.run(run_fast(b, 0.15))
        assert not b.fast.owns("M", time.time()) and b.ledger.positions and not p.closing     # Helius never sells
        b.fast.feed_slow({"CM": at(1.0)}, time.time())
        assert not b.fast.pending and not b.fast.fresh

        async def slow():
            no_slow_reads(b)
            b.fcfg["latency_s"] = 0.0
            b.scan_position(p, at(1.0), time.time())
            await asyncio.gather(*list(b.tasks), return_exceptions=True)
        asyncio.run(slow())
        rows = trades(b)
        assert len(rows) == 1 and rows[0]["exit_source"] == "slow"


def test_slow_would_be_rows_and_live_scoring(tmp_path, monkeypatch):
    b = make_bot(tmp_path, monkeypatch)
    b.fast.source = "slow"                            # as set by run() in live mode
    p = open_pos(b)
    b.fast.pick_up(b.ledger.positions, p.opened_at)
    for dt, m in ((2, 1.6), (4, 1.0), (6, 0.8)):      # slow reads: stop at 4 s, fill at the next read after latency
        b.fast.feed_slow({"CM": at(m)}, p.opened_at + dt)
    with open(b.paths["fast"], newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 1 and rows[0]["source"] == "slow" and rows[0]["fast_reason"] == "stop_loss" and rows[0]["status"] == "ok"
    tr = lambda m, pnl, src="helius": {"mint": m, "opened_at": "T", "pnl_pct": str(pnl), "reason": "stop_loss", "fill_verified": "True", "exit_source": src}
    fr = lambda m, pnl, src="slow": {"mint": m, "opened_at": "T", "status": "ok", "fast_pnl_pct": str(pnl), "fast_reason": "stop_loss", "source": src}
    d = fw.score([tr("a", -45), tr("b", -50, "slow"), tr("c", -40)], [fr("a", -60), fr("b", -55), fr("c", -50), fr("c", 1, "")], "live")
    assert d["mode"] == "live" and d["unscored"] == 1
    assert d["stops"] == {"n": 2, "live": -55.0, "fast": -42.5, "diff": 12.5, "se": 2.5}      # live = slow checks, fast = Helius
    w = fw.score([tr("c", -40)], [fr("c", -50), fr("c", -30, "")])
    assert w["mode"] == "watch" and w["all"]["n"] == 1 and w["all"]["fast"] == -30.0       # old rows (no source) = Helius


def test_old_trade_csv_without_exit_source_still_loads_everywhere(tmp_path, monkeypatch):
    old_cols = broker.TRADE_COLS[:-1]
    path = tmp_path / "meme_trades.csv"
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=old_cols)
        w.writeheader()
        w.writerow({"mint": "OLD", "symbol": "O", "opened_at": "2026-12-14T00:00:00Z", "pnl_pct": "-40", "pnl_sol": "-0.1",
                    "cost_sol": "0.4", "proceeds_sol": "0.3", "tokens": "1000", "reason": "stop_loss", "fill_verified": "True"})
    rows = list(csv.DictReader(open(path)))
    assert fw.score(rows, [{"mint": "OLD", "opened_at": "2026-12-14T00:00:00Z", "status": "ok", "fast_pnl_pct": "-30"}])["all"]["n"] == 1
    assert fw.score(rows, [], "live")["all"]["n"] == 0
    assert watch.score(rows, [], 1.0)["no_track"] == 1 and watch.score2(rows, [], [], 1.0)["trades"] == 1
    led = broker.Ledger(8.0, 8.0)
    led.n_trades = 1
    broker.reconcile_trades(str(path), led, lambda m: None)
    assert len(list(csv.DictReader(open(path)))) == 1
    state = tmp_path / "s.json"
    broker.save_state(str(state), led)
    assert rescale.rescale_account(str(state), str(path), 1000.0, lambda m: None)
    broker.append_csv(str(path), broker.TRADE_COLS, {"mint": "NEW", "exit_source": "helius"})       # header migrates
    rows = list(csv.DictReader(open(path)))
    assert list(rows[0]) == broker.TRADE_COLS and rows[0]["exit_source"] == "" and rows[1]["exit_source"] == "helius"
    assert float(rows[0]["pnl_sol"]) == pytest.approx(-0.2)
