"""Buy-time rules (live bot and replay): v6 at least min_sol_at_buy SOL in the coin, v7 price under max_mult_at_buy x launch,
v8 hot market only."""
import asyncio
import json
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from meme import bot, chain, learned, recorder, replay, strategy, watch  # noqa: E402
from meme.common import Shadow, Tok  # noqa: E402

LIVE_CFG = json.loads((ROOT / "config" / "meme_paper.json").read_text())
CFG = json.loads((ROOT / "config" / "meme_paper.json").read_text())
CFG["strategy"].update({"min_sol_at_buy": 22.0, "max_mult_at_buy": 2.5, "hot_market_only": True})   # the v8 filters these tests exercise


def curve(sol):
    vs = 30.0 + sol
    vt = 30.0 * 1073000000.0 / vs
    return chain.Curve(vt, vs, vt - 279900000.0, sol, 1e9, False, False)


def hot_coins(now, mult, n=8):
    """n coins whose ten minutes ended 5 min before `now`, each at `mult` x launch at its best (5 = hot, 2.5 = cold)."""
    return [(now - 900.0 - i, mult) for i in range(n)]


def live_entry(tmp_path, sol_seen, launch_mult=None, coins="hot"):
    cfg = json.loads(json.dumps(CFG))
    cfg["fill"]["latency_s"] = 0.0

    async def go():
        paths = {k: str(tmp_path / k) for k in cfg["paths"]}
        b = bot.Bot(cfg, paths, 30.0, 1.0)
        b.rec.settled = hot_coins(time.time(), 5.0) if coins == "hot" else list(coins)    # coins the recorder finished this session
        launch = curve(sol_seen).price / (launch_mult or 2.2)
        tok = Tok("M", "SYM", "K", "C", launch, time.time() - 40)
        b.shadows["M"] = Shadow(tok, time.time(), curve(13).price, {}, last_price=1.0, last_sol=13.0)
        b.scan_shadow(b.shadows["M"], curve(sol_seen), time.time())          # the newest read decides
        asked = []

        async def get(keys):
            asked.append(keys)
            return {"K": curve(sol_seen)}
        b.chain.get_curves = get
        await b.try_enter(tok)
        return b, asked
    return asyncio.run(go())


def test_live_bot_skips_below_and_buys_at_the_minimum(tmp_path, monkeypatch):
    monkeypatch.setattr("meme.live.fetch_sol_usd", lambda *a, **k: 50.0)
    for k in ("HELIUS_API_KEY", "XFLUX_API_KEY", "BACKTEST_LIVE_URL"):
        monkeypatch.delenv(k, raising=False)
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    b, asked = live_entry(tmp_path / "a", 21.9)
    assert not b.ledger.positions and b.ledger.skips == {"skip_low_sol": 1} and not asked
    b, _ = live_entry(tmp_path / "b", 22.0)
    assert list(b.ledger.positions) == ["M"]
    (tmp_path / "c").mkdir()
    (tmp_path / "d").mkdir()
    b, asked = live_entry(tmp_path / "c", 30.0, 2.51)
    assert not b.ledger.positions and b.ledger.skips == {"skip_too_late": 1} and not asked
    b, _ = live_entry(tmp_path / "d", 30.0, 2.49)
    assert list(b.ledger.positions) == ["M"]


def test_replay_uses_the_same_rule():
    samples = [[k * 2.0, 30.0 + 0.45 * k * 2.0, 30.0 * 1073000000.0 / (30.0 + 0.9 * k), 0.9 * k, 0] for k in range(60)]
    cand = {"t": 30.0, "verdict_t": 31.0, "creator_pct": 0.0, "top10_pct": 12.0, "fatal_risks": []}
    tr = {"mint": "M", "created_at": 1e6, "creation_price": 30.0 / 1073000000.0, "samples": samples, "cand": cand}
    params = {**learned.current_params(CFG), "min_mcap_multiple": 1.5}
    run = lambda m, late=1e9: replay.simulate(replay.prepare([tr], {}), params, {**CFG, "strategy": {**CFG["strategy"], "min_sol_at_buy": m, "max_mult_at_buy": late, "hot_market_only": False}}, 8.0)
    assert run(0)["n_trades"] == 1 and run(10)["n_trades"] == 1 and run(22)["n_trades"] == 0
    assert run(0, 1.6)["skips"] == {"too_late": 1} and run(0, 3.0)["n_trades"] == 1
    assert strategy.early_enough(2.499, 1.0, CFG["strategy"]) and not strategy.early_enough(2.5, 1.0, CFG["strategy"])
    assert strategy.enough_sol(1.0, {})                    # no setting = no rule


def test_live_bot_buys_only_in_a_hot_market(tmp_path, monkeypatch):
    monkeypatch.setattr("meme.live.fetch_sol_usd", lambda *a, **k: 50.0)
    for k in ("HELIUS_API_KEY", "XFLUX_API_KEY", "BACKTEST_LIVE_URL"):
        monkeypatch.delenv(k, raising=False)
    for name, coins, entered in (("hot", "hot", True), ("cold", hot_coins(time.time(), 2.5), False), ("none", [], False),
                                 ("seven", hot_coins(time.time(), 5.0, 7), False)):
        (tmp_path / name).mkdir()
        b, asked = live_entry(tmp_path / name, 30.0, 2.2, coins)
        if entered:
            assert list(b.ledger.positions) == ["M"] and not b.ledger.rejects
        else:                                   # cold, or not enough finished coins yet (None): no buy, nothing asked of the chain
            assert not b.ledger.positions and not asked
            assert b.ledger.skips == {"skip_cold_market": 1} and b.ledger.rejects == {"cold_market": 1}


def _coin(mint, created, best, late=None):
    """A recorded non-candidate coin: launch price, then `best` x launch at 300 s (and `late` x at 700 s, after its ten minutes)."""
    cp = 30.0 / 1073000000.0
    s = [[10.0, 30.0, 1073000000.0, 0.0, 0], [300.0, 30.0 * best, 1073000000.0, 5.0, 0]]
    if late:
        s.append([700.0, 30.0 * late, 1073000000.0, 5.0, 0])
    return {"mint": mint, "symbol": mint, "creator": "", "created_at": created, "creation_price": cp, "samples": s, "cand": None}


def test_replay_buys_only_in_a_hot_market():
    samples = [[k * 2.0, 30.0 + 0.45 * k * 2.0, 30.0 * 1073000000.0 / (30.0 + 0.9 * k), 0.9 * k, 0] for k in range(60)]
    cand = {"t": 30.0, "verdict_t": 31.0, "creator_pct": 0.0, "top10_pct": 12.0, "fatal_risks": []}
    tr = {"mint": "M", "created_at": 1e6, "creation_price": 30.0 / 1073000000.0, "samples": samples, "cand": cand}
    params = {**learned.current_params(CFG), "min_mcap_multiple": 1.5}
    cfg = {**CFG, "strategy": {**CFG["strategy"], "min_sol_at_buy": 0.0, "max_mult_at_buy": 1e9}}
    assert cfg["strategy"]["hot_market_only"] is True
    hot = [_coin(f"h{i}", 1e6 - 700 - i, 5.0) for i in range(8)]
    cold = [_coin(f"c{i}", 1e6 - 700 - i, 2.5) for i in range(8)]
    late = [_coin(f"l{i}", 1e6 - 1100 - i, 2.5, late=5.0) for i in range(8)]      # 4x only after their ten minutes: cold
    run = lambda pts: replay.simulate(pts, params, cfg, 8.0)
    assert run(replay.prepare([tr] + hot, {}))["n_trades"] == 1
    assert run(replay.prepare([tr], {}, context=[tr] + hot))["n_trades"] == 1             # the tuner passes candidates + context
    assert run(replay.prepare([tr] + cold, {}))["skips"] == {"cold_market": 1}
    assert run(replay.prepare([tr] + late, {}))["skips"] == {"cold_market": 1}
    assert run(replay.prepare([tr] + hot[:7], {}))["skips"] == {"cold_market": 1}       # None: too few coins yet
    assert run(replay.prepare([tr], {}))["skips"] == {"cold_market": 1}
    future = [_coin(f"f{i}", 1e6 - 500 - i, 5.0) for i in range(8)]                     # ten minutes not over at the decision
    assert run(replay.prepare([tr] + future, {}))["skips"] == {"cold_market": 1}
    assert strategy.market_ok(None, {}) and strategy.market_ok(False, {"hot_market_only": False})


def test_live_hot_market_agrees_with_watch():
    """Recorder.coins() + strategy.HotMarket (live), replay's per-session index and watch.hot_market give the same answer."""
    assert (strategy.HOT_SHARE, strategy.HOT_WINDOW_S, strategy.HOT_MIN_COINS, strategy.SETTLE_S) == \
        (watch.HOT_SHARE, watch.HOT_WINDOW_S, watch.HOT_MIN_COINS, watch.SETTLE_S)
    rnd, t0 = random.Random(7), 2e6
    rec = recorder.Recorder({"max_tracked": 1000}, {"watch_seconds": 600}, "/nonexistent", t0, t0 + 7200, t0 + 6000)
    dicts = []
    for i in range(400):
        created = t0 + rnd.uniform(0, 5400)
        pick = (1.0, 1.5, 2.2, 3.0, 4.5, 6.0) if created < t0 + 2700 else (1.0, 2.2, 2.5, 3.0, 3.5, 4.5)    # hotter, then colder
        mults = [1.0] + [rnd.choice(pick)] + [rnd.choice((1.0, 1.2, 1.8)) for _ in range(rnd.randint(0, 4))]
        tr = rec.start(f"m{i}", "S", "C", created, 30.0 / 1073000000.0, f"k{i}")
        tr.samples = [[round(10.0 + 590.0 * j / len(mults), 1), round(30.0 * m, 5), 1073000000, 5.0, 0] for j, m in enumerate(mults)]
        dicts.append(tr.to_dict())
    for m in [m for m, tr in rec.active.items() if tr.created_at < t0 + 3000]:
        rec._finish(m)                                     # some finished (summarised), the rest still in progress
    assert rec.settled and rec.active
    pts = replay.prepare(dicts, {})
    seen = set()
    for k in range(300):
        now = t0 + k * 25.0
        live = strategy.HotMarket(rec.coins()).hot(now)
        assert live == watch.hot_market(pts, now) == pts[0].hot.hot(now)
        seen.add(live)
    assert seen == {True, False, None}


def test_config_is_v5_buy_rules():
    s = LIVE_CFG["strategy"]
    assert (s["min_sol_at_buy"], s["max_mult_at_buy"], s["hot_market_only"]) == (0.0, 100.0, False)
    assert s["exit_prices"] == "helius" and "Back to v5" in LIVE_CFG["_note"]
