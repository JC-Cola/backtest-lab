"""Buy-time rules (live bot and replay): v6 at least min_sol_at_buy SOL in the coin, v7 price under max_mult_at_buy x launch."""
import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from meme import bot, chain, learned, replay, strategy  # noqa: E402
from meme.common import Shadow, Tok  # noqa: E402

CFG = json.loads((ROOT / "config" / "meme_paper.json").read_text())


def curve(sol):
    vs = 30.0 + sol
    vt = 30.0 * 1073000000.0 / vs
    return chain.Curve(vt, vs, vt - 279900000.0, sol, 1e9, False, False)


def live_entry(tmp_path, sol_seen, launch_mult=None):
    cfg = json.loads(json.dumps(CFG))
    cfg["fill"]["latency_s"] = 0.0

    async def go():
        paths = {k: str(tmp_path / k) for k in cfg["paths"]}
        b = bot.Bot(cfg, paths, 30.0, 1.0)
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
    run = lambda m, late=1e9: replay.simulate(replay.prepare([tr], {}), params, {**CFG, "strategy": {**CFG["strategy"], "min_sol_at_buy": m, "max_mult_at_buy": late}}, 8.0)
    assert run(0)["n_trades"] == 1 and run(10)["n_trades"] == 1 and run(22)["n_trades"] == 0
    assert run(0, 1.6)["skips"] == {"too_late": 1} and run(0, 3.0)["n_trades"] == 1
    assert strategy.early_enough(2.499, 1.0, CFG["strategy"]) and not strategy.early_enough(2.5, 1.0, CFG["strategy"])
    assert strategy.enough_sol(1.0, {})                    # no setting = no rule


def test_config_is_v7():
    assert (CFG["strategy"]["min_sol_at_buy"], CFG["strategy"]["max_mult_at_buy"]) == (22.0, 2.5)
