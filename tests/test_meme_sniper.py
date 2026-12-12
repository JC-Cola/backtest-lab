"""Blitz instant-sniper paper account (src/meme/sniper.py): entry gates, fills, exits, RPC failure, snapshot."""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from meme import chain, sniper  # noqa: E402
from meme.chain import RpcError  # noqa: E402

CFG = json.loads((Path(__file__).resolve().parent.parent / "config" / "meme_paper.json").read_text())
CFG = {**CFG, "fill": {**CFG["fill"], "latency_s": 0.0}}
CP = 30.0 / 1073000000.0


def curve(m=1.0, complete=False):
    vs = 30.0 * m ** 0.5
    vt = 30.0 * 1073000000.0 / vs
    rt = max(vt - (1073000000.0 - 793100000.0), 0.0)
    return chain.Curve(vt, vs, rt, vs - 30.0, 1e9, complete, False)


class FakeChain:
    def __init__(self):
        self.m, self.fail = 1.0, False

    async def get_curves(self, keys):
        if self.fail:
            raise RpcError("down")
        return {k: curve(self.m) for k in keys}


def make(tmp_path, **over):
    cfg = {**CFG, "sniper": {**CFG["sniper"], "close_retry_s": 0.0, "tx_fail_rate": 0.0, **over}}
    paths = {"sniper_state": str(tmp_path / "s.json"), "sniper_trades": str(tmp_path / "t.csv")}
    ch = FakeChain()
    return sniper.Sniper(cfg, paths, ch, 8.0), ch


def launch(i=0, dev=1.0, creator=None):
    return {"mint": f"M{i}", "symbol": f"T{i}", "curve_key": f"K{i}", "creator": creator or f"C{i}", "creation_price": CP,
            "created_at": __import__("time").time(), "initial_sol": dev}


def run(coro):
    return asyncio.run(coro)


def test_gates_and_entry(tmp_path):
    async def go():
        s, ch = make(tmp_path, max_open=2)
        s.on_create(launch(0, dev=5.0), True)            # dev bought too much
        s.on_create(launch(1), False)                    # entries closed (cutoff / stop)
        for i in range(2, 6):
            s.on_create(launch(i), True)
        await asyncio.gather(*list(s.tasks))
        return s
    s = run(go())
    assert len(s.ledger.positions) == 2 and s.ledger.skips["dev_buy_too_big"] == 1 and s.ledger.skips["max_open"] == 2
    assert s.ledger.cash < 8.0 and Path(s.paths["state"]).exists()


def test_exits_take_profit_stop_and_time(tmp_path):
    async def go(m, held):
        s, ch = make(tmp_path / str(m), time_stop_s=90)
        (tmp_path / str(m)).mkdir(exist_ok=True)
        s.on_create(launch(0), True)
        await asyncio.gather(*list(s.tasks))
        pos = s.ledger.positions["M0"]
        pos.opened_at -= held
        ch.m = m
        s.scan({"K0": curve(m)}, __import__("time").time())
        await asyncio.gather(*list(s.tasks))
        return s
    tp, sl, ts = run(go(1.8, 5)), run(go(0.6, 5)), run(go(1.0, 100))
    assert [s.ledger.recent[0]["reason"] for s in (tp, sl, ts)] == ["take_profit", "stop_loss", "time_stop"]
    assert tp.ledger.recent[0]["pnl_sol"] > 0 > sl.ledger.recent[0]["pnl_sol"] and not tp.ledger.positions
    assert tp.ledger.recent[0]["verified"] is True


def test_rpc_failure_delays_exit_instead_of_inventing_a_fill(tmp_path):
    async def go():
        s, ch = make(tmp_path)
        s.on_create(launch(0), True)
        await asyncio.gather(*list(s.tasks))
        ch.fail = True
        await s.close("M0", "stop_loss")
        delayed = "M0" in s.ledger.positions and not s.ledger.positions["M0"].closing
        await s.close_all("session_end")                 # still down: unverified mark at the end
        return s, delayed
    s, delayed = run(go())
    assert delayed and s.ledger.skips["exit_delayed_rpc"] >= 1
    assert not s.ledger.positions and s.ledger.n_unverified == 1 and s.ledger.recent[0]["reason"] == "session_end_unverified"


def test_snapshot_shape(tmp_path):
    s, _ = make(tmp_path)
    snap = s.snapshot(0.0)
    assert snap["name"] == "Blitz" and set(snap) >= {"account", "stats", "positions", "recent", "equity_curve", "rule"}
    off, _ = make(tmp_path / "x", enabled=False)
    assert off.snapshot(0.0) is None


def test_serial_creator_lost_race_and_failed_tx(tmp_path):
    async def go(**over):
        s, ch = make(tmp_path / str(len(over)) / str(sorted(over.items())), **over)
        return s, ch
    async def serial():
        s, _ = make(tmp_path / "a")
        for i in range(4):
            s.on_create(launch(i, creator="FARM"), True)
        await asyncio.gather(*list(s.tasks))
        return s
    s = run(serial())
    assert len(s.ledger.positions) == 2 and s.ledger.skips["serial_creator"] == 2      # 3rd+ launch from one wallet

    async def raced():
        s, ch = make(tmp_path / "b", max_entry_slippage_pct=25.0)
        ch.m = 1.6                                     # bots pushed the price +60% before our order landed
        s.on_create(launch(0), True)
        await asyncio.gather(*list(s.tasks))
        return s
    s = run(raced())
    assert not s.ledger.positions and s.ledger.skips["lost_race_slippage"] == 1
    assert s.ledger.cash == 8.0 - CFG["fill"]["priority_fee_sol"]                     # the rejected tx still paid its fee

    async def failing():
        s, _ = make(tmp_path / "c", tx_fail_rate=1.0)
        s.on_create(launch(0), True)
        await asyncio.gather(*list(s.tasks))
        return s
    s = run(failing())
    assert not s.ledger.positions and s.ledger.skips["tx_failed"] == 1 and s.snapshot(0.0)["stats"]["tx_failed"] == 1
    assert 0.05 < sum(sniper.tx_fails(f"m{i}", 0.1) for i in range(2000)) / 2000 < 0.15
