"""Regime shadows (src/regime_core.py, regime_engine.py, regime_shadow.py): classifier on synthetic series, 3-bar confirmation, next-open fills,
stops incl. gaps, brake / day-loss rules, idempotence, quarter Kelly, crisis exits, and that no order endpoint is referenced. No network, no keys."""
import copy
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

import build_lab
import regime_core as RC
import regime_engine as RE
import regime_shadow as RS

SRC = Path(RC.__file__).parent


def bars_from(close, start="2020-01-01", amp=0.002, vol=1000.0, freq="D"):
    idx = pd.date_range(start, periods=len(close), freq=freq)
    c = np.asarray(close, float)
    o = np.r_[c[0], c[:-1]]
    return pd.DataFrame({"open": o, "high": np.maximum(o, c) * (1 + amp), "low": np.minimum(o, c) * (1 - amp), "close": c, "volume": vol},
                        index=[d.strftime("%Y-%m-%d") for d in idx])


def calm_base(n=420, seed=1):
    """A steady uptrend whose noise keeps shrinking: low volatility percentile, high ADX."""
    rng = np.random.default_rng(seed)
    sd = np.linspace(0.010, 0.001, n)
    r = 0.002 + rng.normal(0, 1, n) * sd
    return 100 * np.exp(np.cumsum(r))


def test_labels_calm_trend_and_flat_range():
    f = RC.features(bars_from(calm_base()))
    assert f["regime"].iloc[-1] == "calm" and f["adx"].iloc[-1] >= 25 and f["vol_pct"].iloc[-1] < 0.7
    t = np.arange(420)
    rng = np.random.default_rng(2)
    rg = 100 + 3 * np.sin(2 * np.pi * t / 12) + rng.normal(0, 1, 420) * np.linspace(0.8, 0.05, 420)
    g = RC.features(bars_from(rg))
    assert g["regime"].iloc[-1] == "ranging" and g["adx"].iloc[-1] < 25


def test_labels_vol_spike_and_crash():
    base = calm_base()
    rng = np.random.default_rng(3)
    up = base[-1] * np.exp(np.cumsum(rng.normal(0.012, 0.03, 25)))              # wild but still above SMA50 / SMA200
    s = RC.features(bars_from(np.r_[base, up]))
    assert s["raw"].iloc[-1] == "nervous" and s["vol_pct"].iloc[-1] >= 0.70
    crash = base[-1] * np.exp(np.cumsum(rng.normal(-0.03, 0.03, 25)))           # wild and below both averages
    k = RC.features(bars_from(np.r_[base, crash]))
    assert k["raw"].iloc[-1] == "free_fall" and k["regime"].iloc[-1] == "free_fall"
    assert "free_fall" in k["why"].iloc[-1] and "percentile" in k["why"].iloc[-1]


def test_label_row_thresholds_and_ordinals():
    assert RC.label_row(0.90, 10, 90, 100, 100) == "free_fall"
    assert RC.label_row(0.90, 10, 110, 100, 100) == "nervous"           # high vol but above the averages
    assert RC.label_row(0.69, 30, 100, 100, 100) == "calm" and RC.label_row(0.69, 24.9, 100, 100, 100) == "ranging"
    assert RC.label_row(float("nan"), 30, 1, 1, 1) is None
    assert [RC.ordinal(k) for k in (1, 2, 3, 11, 22, 78)] == ["1st", "2nd", "3rd", "11th", "22nd", "78th"]


def test_three_bar_confirmation():
    raw = ["calm", "calm", "calm", "ranging", "ranging", "calm", "ranging", "ranging", "ranging", None]
    conf, run = RC.confirm(raw)
    assert conf == [None, None, "calm", "calm", "calm", "calm", "calm", "calm", "ranging", "ranging"]
    assert run[:3] == [1, 2, 3] and run[8] == 3


def test_features_are_causal():
    df = bars_from(calm_base(400))
    full = RC.features(df)
    for k in (330, 380):
        cut = RC.features(df.iloc[:k])
        for col in ("vol_pct", "adx", "atr", "sma200", "raw", "regime"):
            a, b = cut[col].iloc[-1], full[col].iloc[k - 1]
            assert (a == b) or (a != a and b != b), col


# ------------------------------------------------------------------ engine
def F(**kw):
    d = {"close": 110.0, "volume": 10.0, "sma20": 105.0, "sma50": 100.0, "sma200": 90.0, "bb_up": 120.0, "bb_lo": 95.0, "atr": 2.0, "adx": 30.0,
         "ret20": 0.05, "vavg20": 5.0, "regime": "calm"}
    return d | kw


def B(o, h=None, l=None, c=None, v=10.0):
    c = o if c is None else c
    return {"open": o, "high": h or max(o, c), "low": l or min(o, c), "close": c, "volume": v}


def test_next_open_fill_never_same_bar():
    eng = RE.new_engine()
    RE.step_date(eng, "etf", "2026-12-17", {"SPY": B(110)}, {"SPY": F()})
    assert not eng["pos"] and eng["pending"]["SPY"]["kind"] == "entry"               # decided at the close, nothing filled yet
    RE.step_date(eng, "etf", "2026-12-18", {"SPY": B(112, h=113, l=111, c=112.5)}, {"SPY": F(close=112.5)})
    p = eng["pos"]["SPY"]
    assert p["entry_date"] == "2026-12-18" and abs(p["entry_px"] - 112 * 1.0001) < 1e-9 and p["qty"] > 0
    assert abs(p["stop"] - (112.5 - 3 * 2.0)) < 1e-9                                  # 3 x ATR, trailed to the entry bar's close
    assert p["qty"] * 112 <= 12500 + 1e-6 and abs(p["qty"] - 0.01 * 25000 / 6.0) < 1e-6


def test_sizing_risk_and_sleeve_cap():
    eng = RE.new_engine()
    RE.step_date(eng, "etf", "d1", {"SPY": B(110)}, {"SPY": F(atr=2.0)})
    RE.step_date(eng, "etf", "d2", {"SPY": B(110, c=110)}, {"SPY": F()})
    assert abs(eng["pos"]["SPY"]["qty"] - 250 / 6.0) < 1e-9                          # 1% of 25k / (3 x ATR)
    eng = RE.new_engine()
    RE.step_date(eng, "etf", "d1", {"SPY": B(110)}, {"SPY": F(atr=0.05)})
    RE.step_date(eng, "etf", "d2", {"SPY": B(110, c=110)}, {"SPY": F()})
    assert abs(eng["pos"]["SPY"]["qty"] * 110 - 12500) < 1e-6                         # tiny ATR: the 50% sleeve caps it


def test_nervous_half_risk_wider_stop_and_free_fall_blocks_entries():
    eng = RE.new_engine()
    RE.step_date(eng, "etf", "d1", {"SPY": B(110)}, {"SPY": F(regime="nervous", adx=30)})
    RE.step_date(eng, "etf", "d2", {"SPY": B(110)}, {"SPY": F()})
    p = eng["pos"]["SPY"]
    assert abs(p["dist"] - 9.0) < 1e-9 and abs(p["qty"] - 125 / 9.0) < 1e-9
    eng = RE.new_engine()
    RE.step_date(eng, "etf", "d1", {"SPY": B(110)}, {"SPY": F(regime="free_fall")})
    assert not eng["pending"]


def test_stop_fills_at_stop_or_gap_open():
    def held():
        eng = RE.new_engine()
        RE.step_date(eng, "etf", "d1", {"SPY": B(110)}, {"SPY": F()})
        RE.step_date(eng, "etf", "d2", {"SPY": B(110, c=110)}, {"SPY": F(regime="free_fall")})
        return eng, eng["pos"]["SPY"]["stop"]
    eng, stop = held()
    RE.step_date(eng, "etf", "d3", {"SPY": B(109, h=110, l=stop - 1, c=stop)}, {"SPY": F(regime="free_fall")})
    t = eng["closed"][-1]
    assert t["reason"] == "stop" and abs(t["exit_px"] - stop * (1 - 0.0001)) < 1e-3 and "SPY" not in eng["pos"]
    eng, stop = held()
    RE.step_date(eng, "etf", "d3", {"SPY": B(stop - 5, h=stop - 4, l=stop - 7, c=stop - 6)}, {"SPY": F(regime="free_fall")})
    t = eng["closed"][-1]
    assert t["reason"] == "stop (gap)" and abs(t["exit_px"] - (stop - 5) * (1 - 0.0001)) < 1e-3


def test_trailing_stop_only_tightens():
    eng = RE.new_engine()
    RE.step_date(eng, "etf", "d1", {"SPY": B(110)}, {"SPY": F()})
    RE.step_date(eng, "etf", "d2", {"SPY": B(110, c=115, h=116)}, {"SPY": F(close=115, regime="free_fall")})
    s1 = eng["pos"]["SPY"]["stop"]
    assert abs(s1 - (115 - 6.0)) < 1e-9
    RE.step_date(eng, "etf", "d3", {"SPY": B(114, c=112, h=115, l=111)}, {"SPY": F(close=112, regime="free_fall")})
    assert eng["pos"]["SPY"]["stop"] == s1


def seeded(cash=0.0, qty=250.0, entry=100.0):
    eng = RE.new_engine()
    eng["cash"] = cash
    eng["pos"]["SPY"] = {"qty": qty, "entry_px": entry, "entry_date": "d0", "stop": 0.0, "dist": 6.0, "best": entry, "mode": "range", "regime": "ranging",
                         "bars": 0, "trail": False}
    eng["last_px"]["SPY"] = entry
    return eng


def test_brake_halts_at_15pct_and_closes_next_open():
    eng = seeded()
    RE.step_date(eng, "etf", "d1", {"SPY": B(100, c=80, l=79)}, {"SPY": F(close=80, regime="calm", sma50=70)})          # 25,000 -> 20,000 = -20%
    assert eng["halted"] and eng["pending"]["SPY"] == {"kind": "exit", "reason": "drawdown brake"} and "SPY" in eng["pos"]
    RE.step_date(eng, "etf", "d2", {"SPY": B(79, c=95)}, {"SPY": F(close=95, regime="calm", sma50=70)})
    assert "SPY" not in eng["pos"] and eng["closed"][-1]["reason"] == "drawdown brake" and abs(eng["closed"][-1]["exit_px"] - 79 * 0.9999) < 1e-6
    RE.step_date(eng, "etf", "d3", {"SPY": B(95, c=96)}, {"SPY": F(close=96, regime="calm", sma50=70)})
    assert not eng["pending"] and not eng["pos"] and eng["halted"]                    # stays halted until the manual reset
    RE.reset_halt(eng)
    assert not eng["halted"] and eng["peak"] == RE.equity_of(eng)
    RE.step_date(eng, "etf", "d4", {"SPY": B(96, c=97)}, {"SPY": F(close=97, sma50=70)})
    assert eng["pending"]["SPY"]["kind"] == "entry"


def test_day_loss_rule_blocks_next_bar_entries():
    for close, expect in ((96.0, False), (99.0, True)):                              # -4% on the day vs -1%
        eng = seeded()
        RE.step_date(eng, "etf", "d1", {"SPY": B(100, c=close), "QQQ": B(100, c=100)},
                     {"SPY": F(close=close, regime="free_fall"), "QQQ": F(close=100.0, sma50=90)})
        assert ("QQQ" in eng["pending"]) is expect and not eng["halted"]


def test_range_strategy_and_middle_band_exit():
    eng = RE.new_engine()
    f = F(regime="ranging", close=94.0, bb_lo=95.0, bb_up=110.0, sma20=100.0, atr=1.0)
    RE.step_date(eng, "etf", "d1", {"SPY": B(94)}, {"SPY": f})
    RE.step_date(eng, "etf", "d2", {"SPY": B(94)}, {"SPY": f | {"close": 96.0}})
    p = eng["pos"]["SPY"]
    assert p["qty"] > 0 and p["mode"] == "range" and abs(p["dist"] - 2.0) < 1e-9
    RE.step_date(eng, "etf", "d3", {"SPY": B(97, c=101)}, {"SPY": f | {"close": 101.0, "regime": "calm"}})   # the regime changed; the position keeps its exit
    assert eng["pending"]["SPY"] == {"kind": "exit", "reason": "middle band"}


def test_quarter_kelly_and_threshold():
    mk = lambda pcts, reg="trending": [{"pct": x, "regime": reg} for x in pcts]
    assert RE.kelly_fraction(mk([2.0] * 12 + [-1.0] * 7), "trending") is None                   # 19 trades: not enough
    t = mk([2.0] * 12 + [-1.0] * 8)                                                             # p 0.6, b 2: 0.25 (0.6 - 0.4 / 2) = 0.1
    assert abs(RE.kelly_fraction(t, "trending") - 0.10) < 1e-12
    assert RE.kelly_fraction(t, "mean_reverting") is None                                        # only that regime's own trades count
    assert RE.kelly_fraction(mk([1.0] * 5 + [-3.0] * 15), "trending") == 0.0                      # negative edge floors at 0
    assert RE.kelly_fraction(mk([1.0] * 20), "trending") == 0.25
    f = F(regime="calm")
    kind, plan = RE.decide_crypto(f, None, [])
    assert kind == "entry" and plan["frac"] == 0.10 and plan["quality"] == 3 and not plan["kelly"]
    kind, plan = RE.decide_crypto(f, None, t)
    assert abs(plan["frac"] - 0.10) < 1e-12 and plan["kelly"]
    eng = RE.new_engine()
    RE.step_date(eng, "crypto", "d1", {"BTC/USD": B(110)}, {"BTC/USD": f})
    RE.step_date(eng, "crypto", "d2", {"BTC/USD": B(110)}, {"BTC/USD": f})
    assert abs(eng["pos"]["BTC/USD"]["qty"] * 110 - 0.10 * 12500) < 1e-6                           # 10% of the 50% sleeve


def test_crypto_setup_quality_gate_and_regime_map():
    assert RE.decide_crypto(F(close=110, sma200=120, ret20=-0.01, vavg20=50), None, []) is None   # long direction, only 0 of 3 agree
    assert RE.decide_crypto(F(sma200=120, ret20=0.05, vavg20=50), None, []) is None                # 1 of 3
    assert RE.decide_crypto(F(sma200=120, ret20=0.05), None, [])[1]["quality"] == 2               # 2 of 3 is enough
    assert RE.decide_crypto(F(regime="nervous"), None, []) is None                               # high_vol: neutral
    assert RE.decide_crypto(F(regime="free_fall"), None, []) is None
    assert RE.decide_crypto(F(regime="ranging", close=100.0), None, []) is None                  # inside the bands: neutral
    assert RE.decide_crypto(F(regime="ranging", close=94.0, ret20=-0.05, sma200=100.0), None, []) is None      # long below the band, quality 1
    k, plan = RE.decide_crypto(F(regime="ranging", close=94.0, ret20=0.01, sma200=90.0), None, [])
    assert plan["side"] == 1 and plan["mode"] == "mean_reverting" and plan["quality"] == 3


def test_crisis_closes_crypto_positions_at_next_open():
    eng = RE.new_engine()
    f = F()
    RE.step_date(eng, "crypto", "d1", {"BTC/USD": B(110)}, {"BTC/USD": f})
    RE.step_date(eng, "crypto", "d2", {"BTC/USD": B(110)}, {"BTC/USD": f})
    assert "BTC/USD" in eng["pos"]
    RE.step_date(eng, "crypto", "d3", {"BTC/USD": B(110)}, {"BTC/USD": f | {"regime": "free_fall"}})
    assert "BTC/USD" in eng["pos"] and eng["pending"]["BTC/USD"]["reason"] == "crisis"             # not closed on the deciding bar
    RE.step_date(eng, "crypto", "d4", {"BTC/USD": B(108)}, {"BTC/USD": f | {"regime": "free_fall"}})
    assert "BTC/USD" not in eng["pos"] and eng["closed"][-1]["reason"] == "crisis" and abs(eng["closed"][-1]["exit_px"] - 108 * 0.999) < 1e-9


def test_crypto_20_bar_limit():
    eng = seeded()
    eng["pos"]["SPY"]["mode"], eng["pos"]["SPY"]["bars"] = "trending", RE.MAX_HOLD - 1
    RE.step_date(eng, "crypto", "d1", {"SPY": B(100)}, {"SPY": F(close=100.0)})
    assert eng["pending"]["SPY"]["reason"] == "20 bars"


# ------------------------------------------------------------------ live step
def synth_fetch(n=420):
    def fetch(sym, start):
        base = calm_base(n, seed=len(sym)) * (1 + 0.1 * len(sym))
        return bars_from(base, start="2025-01-01")
    return fetch


def _last_day(n):
    return str(pd.Timestamp("2025-01-01") + pd.Timedelta(days=n - 1))[:10]


def test_live_step_is_idempotent_and_honours_go_live():
    fetch = synth_fetch()
    now = datetime(2027, 3, 1, 23, 0, tzinfo=timezone.utc)
    s = RS.run_live({}, now, fetch, go_live="2026-02-01")
    first = copy.deepcopy(s)
    assert s["accounts"]["regime-etf"]["started"] == "2026-02-01" and s["accounts"]["regime-etf"]["calendar"][0]["date"] >= "2026-02-01"
    s2 = RS.run_live(copy.deepcopy(first), now, fetch)
    assert json.dumps(s2, sort_keys=True, default=str) == json.dumps(first, sort_keys=True, default=str)       # nothing changes, built included
    # catching up late gives the same book as stepping day by day
    a = RS.run_live({}, datetime(2026, 2, 20, 23, 0, tzinfo=timezone.utc), fetch, go_live="2026-02-01")
    a = RS.run_live(a, now, fetch)
    for k in ("regime-etf", "regime-crypto"):
        assert a["accounts"][k]["calendar"] == first["accounts"][k]["calendar"] and a["accounts"][k]["trades"] == first["accounts"][k]["trades"]


def test_before_go_live_nothing_counts():
    fetch = synth_fetch()
    s = RS.run_live({}, datetime(2025, 12, 1, tzinfo=timezone.utc), fetch, go_live="2030-01-01")
    for a in s["accounts"].values():
        assert a["equity"] == 25000.0 and a["n_trades"] == 0 and a["calendar"] == [] and a["regime"] and a["regime_line"]


def test_bar_complete():
    ny = datetime(2026, 12, 16, 22, 0, tzinfo=timezone.utc)
    assert RC.bar_complete("2026-12-16", False, ny) and not RC.bar_complete("2026-12-16", False, datetime(2026, 12, 16, 20, 0, tzinfo=timezone.utc))
    assert not RC.bar_complete("2026-12-16", True, ny) and RC.bar_complete("2026-12-15", True, ny)


def test_perf_and_replay_block_shape():
    h = [["2020-01-01", 100.0], ["2020-01-02", 110.0], ["2020-01-03", 99.0]]
    m = RE.perf(h, 252)
    assert abs(m["total_return"] + 0.01) < 1e-12 and abs(m["max_drawdown"] + 0.10) < 1e-12
    r = RS.replay_one("regime-crypto", datetime(2027, 3, 1, tzinfo=timezone.utc), synth_fetch(500))
    assert set(r) >= {"costs_1x", "costs_2x", "regime_contribution_1x", "halted", "time_in_regime", "label"} and "full" in r["costs_1x"]["strategy"]
    assert r["costs_1x"]["buy_and_hold"]["full"]["total_return"] is not None and "share_of_days" in r["halted"]


def test_slim_for_the_lab_and_no_order_endpoint():
    st = RS.run_live({}, datetime(2027, 3, 1, 23, 0, tzinfo=timezone.utc), synth_fetch(), go_live="2026-02-01")
    out = build_lab.slim_regime_shadow(st)
    assert out and "_engine" not in json.dumps(out) and set(out["accounts"]) == {"regime-etf", "regime-crypto"}
    assert build_lab.slim_regime_shadow(None) is None and build_lab.slim_regime_shadow({"accounts": {}}) is None
    for f in ("regime_core.py", "regime_engine.py", "regime_shadow.py"):
        t = (SRC / f).read_text().lower()
        for bad in ("tradingclient", "submit_order", "orderrequest", "paper-api", "agentkit.xyz", "typesafe.ai", "/v2/orders"):
            assert bad not in t, (f, bad)
