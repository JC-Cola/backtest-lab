"""Study 35: crypto weights match the live coin_weight with no look-ahead, and the day-low combination is conservative."""
import numpy as np
import pandas as pd
import pytest

import crypto_mom_paper as CM
import study35_ftmo_book as S


def closes_frame(n=120, seed=1):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2020-01-01", periods=n, freq="D")
    up = 100 * np.exp(np.cumsum(0.01 + 0.02 * rng.standard_normal(n)))
    down = 100 * np.exp(np.cumsum(-0.01 + 0.02 * rng.standard_normal(n)))
    late = np.full(n, np.nan)
    late[n - 30:] = 50.0 * np.exp(np.cumsum(0.01 * np.ones(30)))     # lists late: never enough history here
    return pd.DataFrame({"BTC": up, "ETH": down, "SOL": late}, index=idx)


def test_weights_equal_live_coin_weight_on_previous_closes():
    c = closes_frame()
    w = S.crypto_weights(c)
    for t in (61, 80, 119):
        for coin in ("BTC", "ETH"):
            want = CM.coin_weight(list(c[coin].to_numpy()[t - S.HIST:t]))[0]
            assert w[coin].iat[t] == pytest.approx(want)
    assert (w["BTC"].iloc[70:] > 0).all() and (w["BTC"].iloc[70:] <= CM.BUDGET / 3 + 1e-12).all()
    assert (w["ETH"].iloc[70:] == 0).all()
    assert (w["SOL"] == 0).all()                       # /3 per coin always: a coin without history is just 0
    assert (w.iloc[:S.HIST] == 0).all().all()          # needs 61 closes before day t


def test_weights_have_no_look_ahead():
    c = closes_frame()
    w = S.crypto_weights(c)
    c2 = c.copy()
    c2.iloc[90:, 0] *= 0.5                             # crash from day 90 on
    w2 = S.crypto_weights(c2)
    pd.testing.assert_frame_equal(w.iloc[:91], w2.iloc[:91])   # day 90's weight uses closes through day 89 only


def test_day_low_adds_and_paths_are_conservative():
    assert np.allclose(S.day_low([-0.01, 0.0], [-0.02, -0.005]), [-0.03, -0.005])
    idx = pd.date_range("2021-01-01", periods=3, freq="D")
    cl = pd.DataFrame({"BTC": [100.0, 110.0, 99.0]}, index=idx)
    lo = pd.DataFrame({"BTC": [95.0, 90.0, 95.0]}, index=idx)
    w = pd.DataFrame({"BTC": [0.0, 0.5, 0.5]}, index=idx)
    fin, low = S.crypto_paths(cl, lo, w, cost=0.002, fin=0.0)
    # day 1: enter 0.5 (cost 0.001), +10% -> +5%; low 90/100-1 = -10% x 0.5 = -5% minus cost
    assert fin[1] == pytest.approx(0.5 * 0.10 - 0.001)
    assert low[1] == pytest.approx(-0.05 - 0.001)
    # day 2: drifted 0.55 -> 0.5 (turnover 0.05), -10%; low 95/110-1
    assert fin[2] == pytest.approx(0.5 * (99 / 110 - 1) - 0.002 * 0.05)
    assert low[2] == pytest.approx(min(0.5 * (95 / 110 - 1) - 0.002 * 0.05, fin[2]))
    fin_f, _ = S.crypto_paths(cl, lo, w, cost=0.002, fin=0.365)
    assert fin_f[1] == pytest.approx(fin[1] - 0.5 * 0.001)     # financing on the held weight, per calendar day
    book = S.combine({"final": np.array([0.01]), "low": np.array([-0.02])}, {"final": np.array([-0.01]), "low": np.array([-0.03])})
    assert book["low"][0] == pytest.approx(-0.05) and book["final"][0] == pytest.approx(0.0)
    assert (book["low"] <= book["final"]).all()


def test_live_daily_stop_flattens_noise_but_not_crypto():
    import study35_stop as ST
    n, K = 30, ST.K
    nz = {"final": np.full(n, 0.001), "low": np.full(n, -0.001), "stop_final": np.full((n, K), 0.001),
          "stop_low": np.full((n, K), -0.001), "frac": np.full((n, K), 0.5), "nyse": np.ones(n, bool)}
    nz["final"][0], nz["low"][0] = -0.05, -0.05            # day 0 would end -5% x L without the stop
    nz["stop_final"][0] = [0.0, -0.011, -0.02, -0.03, -0.04, -0.05, -0.05]
    nz["stop_low"][0] = [0.0, -0.012, -0.021, -0.031, -0.041, -0.05, -0.05]
    cf, cl = np.full(n, 0.002), np.full(n, -0.001)
    ev = {}
    r = ST.simulate_live(nz, cf, cl, 0, 3, events=ev)
    assert ev == {"daily_stop": 1}                         # 3 x (-0.011 + 0.5 x 0.002) = -3.0% at the 11:00 check
    r_off = ST.simulate_live(nz, cf, cl, 0, 3, daily_stop=9, kill_dd=9)
    assert r_off == ("failed (daily loss)", 1) and r[0] != "failed (daily loss)"
