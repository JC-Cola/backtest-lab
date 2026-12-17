"""Watch-only faster price checks (src/meme/fastwatch.py). HTTP is always mocked."""
import asyncio
import copy
import csv
import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from meme import broker, chain, fastwatch as fw  # noqa: E402

S = {"stop_loss_pct": -40.0, "take_profit_pct": 100.0, "time_stop_min": 1, "trailing_stop_pct": 25.0}
F = {"latency_s": 1.0, "fee_pct": 1.25, "priority_fee_sol": 0.0002, "slippage_pct": 1.0}
KEY = "test-key-value"


def at(m, complete=False):
    vs = 30.0 * m ** 0.5
    return chain.Curve(30.0 * 1073000000.0 / vs, vs, 5e8, vs - 30.0, 1e9, complete, False)


def pos(opened=0.0, mint="M"):
    f = broker.quote_buy(at(2.0), 0.4, F)
    return broker.Position(mint, "SYM", "C" + mint, f.tokens, f.price, f.sol + f.priority_sol, opened, 2.0, at(2.0).price, net_in=f.sol - f.fee_sol)


def run_of(p):
    return fw.Run(p.mint, p.symbol, p.curve_key, p.tokens, p.entry_price, p.cost_sol, p.net_in, p.opened_at, p.entry_price, p.opened_at)


def make(tmp_path, monkeypatch, cfg=None, key=KEY):
    monkeypatch.setenv("HELIUS_API_KEY", key) if key else monkeypatch.delenv("HELIUS_API_KEY", raising=False)
    logs = []
    w = fw.FastWatch({"enabled": True, "base_url": "https://x.test", "interval_s": 0.02, **(cfg or {})}, S, {**F, "latency_s": 0.03},
                     str(tmp_path / "f.csv"), str(tmp_path / "u.json"), logs.append)
    return w, logs


def test_stop_fills_after_latency_at_the_later_price():
    p = pos()
    r = run_of(p)
    assert fw.step(r, at(2.0), 1.0, S, F) is None and fw.step(r, at(1.1), 2.0, S, F) is None
    assert r.reason == "stop_loss" and r.trigger == 2.0
    assert fw.step(r, at(1.0), 2.5, S, F) is None                       # latency not over
    d = fw.step(r, at(0.9), 3.0, S, F)
    q = broker.quote_sell(at(0.9), p.tokens, F, p.net_in)
    assert d["status"] == "ok" and d["fast_pnl_pct"] == pytest.approx(((q.sol - q.priority_sol) / p.cost_sol - 1) * 100, abs=0.01)
    assert d["fast_trigger_s"] == 2.0 and d["fast_hold_s"] == 3.0 and d["reads"] == 4


def test_gaps_graduation_and_missing_accounts_are_not_scored():
    r = run_of(pos())
    fw.step(r, at(1.0), 8.0, S, F)
    assert fw.step(r, at(1.0), 9.0, S, F)["status"] == "gap"
    assert fw.step(run_of(pos()), at(9.0, True), 1.0, S, F)["status"] == "graduated"
    r = run_of(pos())
    assert [fw.step(r, None, t, S, F) for t in (1.0, 2.0)] == [None, None] and fw.step(r, None, 3.0, S, F)["status"] == "gone"


def test_run_never_changes_positions_and_writes_a_row(tmp_path, monkeypatch):
    w, logs = make(tmp_path, monkeypatch)
    led = {"M": pos(time.time()), "OLD": pos(time.time() - 60, "OLD")}
    before = copy.deepcopy(led)
    seq = iter([at(2.0), at(1.0)])
    asked = []
    w.fetch = lambda keys: (asked.append(list(keys)), [next(seq, at(0.9)) for _ in keys])[1]

    async def go():
        t = asyncio.create_task(w.run(lambda: led))
        await asyncio.sleep(0.5)
        t.cancel()
        await asyncio.gather(t, return_exceptions=True)
    asyncio.run(go())
    assert led == before
    rows = list(csv.DictReader(open(tmp_path / "f.csv")))
    assert len(rows) == 1 and rows[0]["mint"] == "M" and rows[0]["status"] == "ok" and rows[0]["fast_reason"] == "stop_loss"
    assert all(k == ["CM"] for k in asked) and sum(w._load_usage().values()) == len(asked)      # idle = no requests


def test_errors_and_bad_key_stay_contained_and_key_is_never_logged(tmp_path, monkeypatch):
    for err, off in ((fw.FastError(401), True), (RuntimeError("https://x.test/?api-key=" + KEY), False)):
        w, logs = make(tmp_path, monkeypatch)

        def bad(keys, e=err):
            raise e
        w.fetch = bad

        async def go():
            t = asyncio.create_task(w.run(lambda: {"M": pos(time.time())}))
            await asyncio.sleep(0.15)
            d = t.done()
            t.cancel()
            await asyncio.gather(t, return_exceptions=True)
            return d
        assert asyncio.run(go()) is off
        assert w.errors and not any(KEY in x for x in logs)


def test_http_failure_hides_the_url(tmp_path, monkeypatch):
    w, _ = make(tmp_path, monkeypatch, {"base_url": "http://127.0.0.1:1"})
    with pytest.raises(fw.FastError) as e:
        w.fetch(["C"])
    assert KEY not in str(e.value) and e.value.__cause__ is None


def test_no_key_and_budget_make_no_requests(tmp_path, monkeypatch):
    w, logs = make(tmp_path, monkeypatch, key="")
    asyncio.run(w.run(lambda: 1 / 0))
    assert not w.enabled and "off" in logs[0]
    w, logs = make(tmp_path, monkeypatch, {"max_requests_per_month": 0})
    w.fetch = lambda k: 1 / 0
    asyncio.run(w.run(lambda: {"M": pos(time.time())}))
    assert w.errors == 0 and "budget" in logs[-1]


def test_score_pairs_the_same_trades():
    t = lambda m, pnl, why="stop_loss": {"mint": m, "opened_at": "T", "pnl_pct": str(pnl), "reason": why, "fill_verified": "True"}
    f = lambda m, pnl, st="ok": {"mint": m, "opened_at": "T", "status": st, "fast_pnl_pct": str(pnl)}
    d = fw.score([t("a", -60), t("b", -50), t("c", 90, "take_profit"), t("d", 5, "session_end"), t("e", -70)],
                 [f("a", -40), f("b", -50), f("c", 80), f("d", 9), f("e", "", "gap"), f("zz", 1)])
    assert d["stops"] == {"n": 2, "live": -55.0, "fast": -45.0, "diff": 10.0, "se": 10.0}
    assert d["all"]["n"] == 3 and d["unscored"] == 2


def test_bot_wiring_is_small():
    src = (Path(__file__).resolve().parent.parent / "src" / "meme" / "bot.py").read_text()
    assert src.count("self.fast") == 4 and "self.fast.run(lambda: self.ledger.positions, self.helius_exit)" in src
    assert "self.fast.owns(pos.mint, now)" in src and "self.fast.feed_slow(curves, now)" in src
