"""Noise-band shadows (src/noise_shadow.py): study-21 sigma + the live band rule on synthetic minute bars, live_sim == live_noise,
idempotency, flatten, state round trip, and that no order endpoint is ever referenced. No network, no keys."""
import ast
import csv
import json
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

import live_noise as L
import noise_shadow as NS
import study21_bands as S21

NY = NS.NY
TODAY = pd.Timestamp("2026-12-04")
NOW = datetime(2026, 12, 4, 10, 0, 20, tzinfo=NY)
FLAT = datetime(2026, 12, 4, 15, 56, 0, tzinfo=NY)


def session(day, o, amps_fn, n=390):
    idx = pd.date_range(f"{day} 09:30", periods=n, freq="min", tz=NY)
    c = np.array([o * (1 + amps_fn(m)) for m in range(n)])
    return pd.DataFrame({"open": np.r_[o, c[:-1]], "high": c * 1.0001, "low": c * 0.9999, "close": c, "volume": 1000.0}, index=idx)


def history(amps, o=100.0):
    """One session per amp: closes ramp from the open to open x (1 + amp) by minute 300 and stay (prev close = o x (1 + amp))."""
    days = pd.bdate_range(end=TODAY - pd.Timedelta(days=1), periods=len(amps))
    return pd.concat([session(d.date(), o, lambda m, a=a: a * min(m, 300) / 300) for d, a in zip(days, amps)])


def today_df(prices, o):
    """Completed bars 09:30..09:59 flat at `o` except the last bar at price p (so VWAP ~ o)."""
    idx = pd.date_range("2026-12-04 09:30", periods=30, freq="min", tz=NY)
    c = np.r_[np.full(29, o), prices]
    return pd.DataFrame({"open": np.r_[o, c[:-1]], "high": c, "low": c, "close": c, "volume": 1000.0}, index=idx)


def ctx(amps, p_of, o=None):
    hist = history(amps)
    mv, prev_close, last = NS.moves_from_bars(hist)
    o = prev_close if o is None else o
    return hist, today_df(p_of(mv, prev_close), o), (mv, prev_close, last)


class Feed:
    def __init__(self, bars, moves):
        self.bars, self.moves, self.nb, self.nm = bars, moves, {}, {}

    def get_bars(self, sym):
        self.nb[sym] = self.nb.get(sym, 0) + 1
        return self.bars

    def get_moves(self, sym):
        self.nm[sym] = self.nm.get(sym, 0) + 1
        return self.moves


AMPS = [0.004] * 46 + [0.004] * 9 + [0.0002] * 5      # recent calm: ewm_h3 sigma < the 14-day mean


def between(mv, prev_close):
    s3, s14 = NS.sigma_for("ewm_h3", mv)[29], NS.sigma_for("live_sim", mv)[29]
    assert s3 < s14
    return prev_close * (1 + (s3 + s14) / 2)


# ---------------------------------------------------------------- sigma / decisions
def test_sigma_is_study21_definition():
    mv = np.abs(np.random.default_rng(1).normal(0, 0.003, (75, 390)))
    for k in NS.SHADOWS:
        assert np.allclose(NS.sigma_for(k, mv), S21.sigma(mv, 75, k))
    assert np.allclose(NS.sigma_for("live_sim", mv), mv[-14:].mean(axis=0))
    assert not np.allclose(NS.sigma_for("ewm_h10", mv), NS.sigma_for("ewm_h3", mv))
    assert NS.sigma_for("ewm_h10", mv[:59]) is None and NS.sigma_for("live_sim", mv[:13]) is None


def test_decisions_follow_live_band_rule_per_track():
    _, bars, moves = ctx(AMPS, lambda mv, pc: between(mv, pc))
    state, feed = {"tracks": {}}, Feed(bars, moves)
    rows, _ = NS.run_once(state, NOW, feed.get_bars, feed.get_moves, log=lambda *_: None)
    got = {(r["track"], r["symbol"]): r for r in rows}
    assert len(rows) == 6
    for sym in NS.SYMBOLS:
        assert got["live_sim", sym]["decision"] == "flat"      # price is inside the wide 14-day band
        assert got["ewm_h3", sym]["decision"] == "long"        # but above the narrow ewm band
        up = max(float(bars.open.iloc[0]), moves[1]) * (1 + NS.sigma_for("ewm_h3", moves[0])[29])
        assert got["ewm_h3", sym]["upper"] == round(up, 2)
        r = got["ewm_h3", sym]
        assert r["qty_after"] == int(25000 * 0.5 // r["price"]) and r["sim_fill_price"] == pytest.approx(r["price"] * 1.0001, abs=0.006)


def test_live_sim_reproduces_live_noise(tmp_path, monkeypatch):
    """Same inputs through live_noise.act_check (fake clients, no orders) and the live_sim track give the same bands and decision."""
    from alpaca.data.enums import DataFeed
    hist = history(AMPS)
    mv, pc, _ = NS.moves_from_bars(hist)
    tdf = today_df([between(mv, pc)], pc)
    for p_override in (between(mv, pc), pc * 1.5, pc * 0.5):
        tdf = today_df([p_override], pc)

        class Client:
            def get_stock_bars(self, req):
                d = hist if req.feed == DataFeed.SIP else tdf
                return SimpleNamespace(df=d.set_index(pd.MultiIndex.from_arrays([["SPY"] * len(d), d.index])).droplevel(0).pipe(
                    lambda x: x.set_axis(pd.MultiIndex.from_arrays([["SPY"] * len(x), x.index]))))

        monkeypatch.setattr(L, "LOG", tmp_path / f"live_{p_override}.csv")
        monkeypatch.setattr(L, "state_path", lambda sym: tmp_path / f"st_{sym}.json")
        monkeypatch.setattr(L, "submit", lambda *a, **k: "oid")
        trading = SimpleNamespace(get_account=lambda: SimpleNamespace(equity="25000"), get_orders=lambda req: [],
                                  get_all_positions=lambda: [])
        monkeypatch.setattr(L, "alert", lambda text: None)   # the no-op submit above never fills
        (tmp_path / "st_SPY.json").unlink(missing_ok=True)
        L.act_check(trading, Client(), NOW, 0.5, "SPY", "10:00")
        live = list(csv.DictReader((tmp_path / f"live_{p_override}.csv").open()))[0]
        feed = Feed(tdf, (mv, pc, None))
        rows, _ = NS.run_once({"tracks": {}}, NOW, feed.get_bars, feed.get_moves, log=lambda *_: None)
        mine = next(r for r in rows if r["track"] == "live_sim" and r["symbol"] == "SPY")
        for k in ("upper", "lower", "decision", "price", "vwap"):
            assert str(mine[k]) == live[k], k
        assert mine["qty_after"] == int(live["qty_after"])


# ---------------------------------------------------------------- mechanics
def test_idempotent_and_history_once_per_symbol():
    _, bars, moves = ctx(AMPS, lambda mv, pc: pc * 1.05)
    state, feed = {"tracks": {}}, Feed(bars, moves)
    quiet = lambda *_: None
    rows1, _ = NS.run_once(state, NOW, feed.get_bars, feed.get_moves, log=quiet)
    assert len(rows1) == 6 and feed.nm == {"SPY": 1, "QQQ": 1}           # one history fetch per symbol for all three tracks
    snap = json.dumps(state, sort_keys=True)
    rows2, _ = NS.run_once(state, NOW.replace(minute=7), feed.get_bars, feed.get_moves, log=quiet)   # a late second run, same point
    assert rows2 == [] and json.dumps(state, sort_keys=True) == snap and feed.nm == {"SPY": 1, "QQQ": 1}
    rows3, _ = NS.run_once(state, NOW.replace(hour=11), feed.get_bars, feed.get_moves, log=quiet)   # the next point is acted on
    assert len(rows3) == 6


def test_quiet_when_nothing_is_due():
    feed = Feed(None, None)
    rows, seen = NS.run_once({"tracks": {}}, datetime(2026, 12, 4, 9, 0, tzinfo=NY), feed.get_bars, feed.get_moves)
    assert rows == [] and not seen and feed.nb == {} and feed.nm == {}


def test_flatten_at_close_and_costs():
    _, bars, moves = ctx(AMPS, lambda mv, pc: pc * 1.05)
    state, feed = {"tracks": {}}, Feed(bars, moves)
    NS.run_once(state, NOW, feed.get_bars, feed.get_moves, log=lambda *_: None)
    tr = state["tracks"]["ewm_h10"]
    assert tr["syms"]["SPY"]["qty"] > 0
    late = today_df([105.0], 100.0)
    late.index = late.index + pd.Timedelta(hours=6, minutes=25)           # last bar 15:54
    rows, _ = NS.run_once(state, FLAT, lambda s: late, feed.get_moves, log=lambda *_: None)
    assert {r["decision"] for r in rows} == {"flatten"} and len(rows) == 6
    for t in NS.TRACKS:
        tr = state["tracks"][t]
        assert all(v["qty"] == 0 for v in tr["syms"].values()) and tr["daily"][-1][0] == "2026-12-04"
        assert tr["equity"] == pytest.approx(tr["cash"]) and tr["equity"] < 25000.0 + 1e4   # all cash, costs paid on both sides
    assert NS.run_once(state, FLAT.replace(minute=58), lambda s: late, feed.get_moves, log=lambda *_: None)[0] == []


def test_stale_data_closes_position_early_close_day():
    _, bars, moves = ctx(AMPS, lambda mv, pc: pc * 1.05)
    state, feed = {"tracks": {}}, Feed(bars, moves)
    NS.run_once(state, NOW, feed.get_bars, feed.get_moves, log=lambda *_: None)
    rows, _ = NS.run_once(state, NOW.replace(hour=14), feed.get_bars, feed.get_moves, log=lambda *_: None)   # last bar 09:59: market closed
    assert rows and all(r["decision"] == "flatten" and "closed" in r["note"] for r in rows)


def test_leftover_position_closed_next_day():
    _, bars, moves = ctx(AMPS, lambda mv, pc: pc * 1.05)
    state, feed = {"tracks": {}}, Feed(bars, moves)
    NS.run_once(state, NOW, feed.get_bars, feed.get_moves, log=lambda *_: None)
    empty = Feed(pd.DataFrame(), None)
    rows, _ = NS.run_once(state, datetime(2026, 12, 7, 9, 45, tzinfo=NY), empty.get_bars, empty.get_moves, log=lambda *_: None)
    assert rows and all("left over" in r["note"] for r in rows)
    assert all(v["qty"] == 0 for t in state["tracks"].values() for v in t["syms"].values())


def test_state_round_trip(tmp_path):
    _, bars, moves = ctx(AMPS, lambda mv, pc: pc * 1.05)
    state, feed = {"tracks": {}}, Feed(bars, moves)
    NS.run_once(state, NOW, feed.get_bars, feed.get_moves, log=lambda *_: None)
    NS.summarize(state, NOW)
    p = tmp_path / "s.json"
    NS.save_state(state, p)
    assert NS.load_state(p) == json.loads(json.dumps(state, sort_keys=True))
    assert NS.load_state(tmp_path / "missing.json") == {"tracks": {}}
    assert state["tracks"]["live_sim"]["start_equity"] == 25000.0 and state["tracks"]["ewm_h3"]["started"] == "2026-12-04"
    NS.append_csv([{"time_ny": "x", "track": "t", "symbol": "SPY"}], tmp_path / "l.csv")
    assert next(csv.reader((tmp_path / "l.csv").open())) == NS.FIELDS


def test_no_order_endpoints_referenced():
    tree = ast.parse(Path(NS.__file__).read_text())
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert not names & {"submit", "submit_order", "TradingClient", "cancel_order_by_id", "close_position", "close_all_positions", "MarketOrderRequest"}
    mods = [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)] + [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
    assert not [m for m in mods if "alpaca.trading" in m]
    assert not [n for n in ast.walk(tree) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "L" and n.attr in {"submit", "clients", "act_check", "act_flatten"}]


def test_wait_for_fills_waits_until_closing_orders_are_done():
    """The 15:56 snapshot waits for the SPY/QQQ closes to fill; other symbols' open orders (crypto) do not hold it up."""
    seq = [[SimpleNamespace(symbol="SPY"), SimpleNamespace(symbol="BTCUSD")], [SimpleNamespace(symbol="BTCUSD")]]
    calls = []

    class T:
        def get_orders(self, req):
            calls.append(1)
            return seq[min(len(calls) - 1, len(seq) - 1)]
    assert L.wait_for_fills(T(), timeout=5, every=0) is True
    assert len(calls) == 2


def test_wait_for_fills_gives_up_after_timeout():
    class T:
        def get_orders(self, req):
            return [SimpleNamespace(symbol="QQQ")]
    assert L.wait_for_fills(T(), timeout=0, every=0) is False
