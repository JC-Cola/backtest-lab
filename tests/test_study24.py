"""Study 24 (STUDY24_PLAN.md): R2 signal and timing, no look-ahead at 15:30, search-window-only vol scaling, cost accounting, gates."""
import numpy as np
import pandas as pd
import pytest

import intraday as I
import study24 as S
import study24_data as D


def toy(paths, last=None):
    """Days from per-day price paths (n x 390; every bar open=high=low=close=path value)."""
    P = np.asarray(paths, float)
    n = len(P)
    dates = pd.bdate_range("2021-03-01", periods=n)
    return I.Days.from_arrays(dates, P.copy(), P.copy(), P.copy(), P.copy(), np.ones_like(P), last if last is not None else np.full(n, 389))


def flat(v):
    return np.full(390, float(v))


def day_up(prev, at1530, end):   # path: drifts to `at1530` by bar 359, holds it at the 15:30 open (bar 360), then `end` from bar 361 on
    p = np.full(390, float(at1530))
    p[:360] = np.linspace(prev, at1530, 360)
    p[361:] = end
    return p


def test_r2_long_after_up_morning_holds_1530_to_1559():
    D1 = toy([flat(100), day_up(100, 101, 102)])
    t = D.r2_trades(D1)
    assert list(t["day"]) == [1] and t["dir"][0] == 1 and t["entry_m"][0] == 360 and t["exit_m"][0] == 389
    assert t["ret"][0] == pytest.approx(102 / 101 - 1 - 2 * I.COST)


def test_r2_short_after_down_morning():
    D1 = toy([flat(100), day_up(100, 99, 98)])
    t = D.r2_trades(D1)
    assert t["dir"][0] == -1 and t["ret"][0] == pytest.approx(-(98 / 99 - 1) - 2 * I.COST)


def test_r2_skips_tiny_move_halfday_and_stale_prev_close():
    tiny = toy([flat(100), day_up(100, 100 * (1 + 0.5e-5), 101)])          # 0.05 bp < 0.1 bp
    assert len(D.r2_trades(tiny)["ret"]) == 0
    at = toy([flat(100), day_up(100, 100 * (1 + 2e-5), 101)])              # 0.2 bp -> trades
    assert len(D.r2_trades(at)["ret"]) == 1
    half = toy([flat(100), day_up(100, 101, 102)], last=np.array([389, 209]))
    assert len(D.r2_trades(half)["ret"]) == 0
    gap = toy([flat(100), day_up(100, 101, 102)])
    gap.dates = pd.DatetimeIndex([pd.Timestamp("2021-03-01"), pd.Timestamp("2021-03-12")])
    assert len(D.r2_trades(gap)["ret"]) == 0


def test_r2_no_lookahead_signal_uses_bars_up_to_1530_only():
    base = day_up(100, 101, 102)
    for end in (50.0, 150.0, 102.0):                                         # whatever happens from 15:30 on cannot change the side
        p = base.copy()
        p[361:] = end
        assert D.r2_trades(toy([flat(100), p]))["dir"][0] == 1
    p = base.copy()
    p[359] = 99.0                                                            # the last bar that counts flips the side
    assert D.r2_trades(toy([flat(100), p]))["dir"][0] == -1


def test_r1_is_the_live_noise_breakout():
    rng = np.random.default_rng(1)
    P = 100 * np.exp(np.cumsum(rng.normal(0, 3e-4, (40, 390)), axis=1))
    D1 = toy(P)
    a, b = D.r1_trades(D1), I.noise_breakout(D1, 14, 60)
    for k in a:
        np.testing.assert_array_equal(a[k], b[k])


def test_cost_accounting_2x_is_one_more_round_trip_per_trade():
    D1 = toy([flat(100), day_up(100, 101, 102), day_up(102, 101, 100)])
    t = D.r2_trades(D1)
    r1, r2 = D.daily(D1, t, 1), D.daily(D1, t, 2)
    np.testing.assert_allclose(r1 - r2, 2 * I.COST * np.bincount(t["day"], minlength=D1.n))
    gross = 102 / 101 - 1
    assert r1[1] == pytest.approx(gross - 2 * I.COST) and r2[1] == pytest.approx(gross - 4 * I.COST)
    fin, low = S.paths2(D1, t, D1.dates)
    f1, _ = S.ftmo.day_paths(D1, t)
    np.testing.assert_allclose(f1 - fin, 2 * I.COST * np.bincount(t["day"], minlength=D1.n))
    assert (low <= fin + 1e-15).all()


def test_vol_scaling_uses_search_window_only():
    rng = np.random.default_rng(2)
    noise, sl = rng.normal(0, 0.01, 600), slice(0, 300)
    sleeve = rng.normal(0, 0.02, 600)
    k = S.scale_to(noise, sleeve, sl)
    assert k == pytest.approx(noise[:300].std(ddof=1) / sleeve[:300].std(ddof=1))
    n2, s2 = noise.copy(), sleeve.copy()
    n2[300:] *= 50
    s2[300:] *= 0.01                                                         # wild held-out changes must not move the scale
    assert S.scale_to(n2, s2, sl) == pytest.approx(k)
    book = S.build_book({"final": noise, "low": noise * 0, "r1": noise}, {"x": {"final": sleeve, "low": sleeve * 0, "r1": sleeve}}, sl)
    assert book["scales"]["x"] == pytest.approx(k) and book["scales"]["noise"] == 1.0
    np.testing.assert_allclose(book["final"], 0.5 * noise + 0.5 * k * sleeve)


def test_member_gate_needs_sharpe_q_and_1x():
    mk = lambda p, s1, s2: {"p": p, "held_sharpe_1x": s1, "held_sharpe_2x": s2}
    t = S.apply_gate({"a": mk(0.001, 1.0, 0.5), "b": mk(0.001, -0.1, 0.5), "c": mk(0.9, 1, 1), "d": mk(0.001, 1.0, -0.2), "e": mk(0.5, 1, 1), "f": mk(0.5, 1, 1)})
    assert [k for k, v in t.items() if v["pass"]] == ["a"]
    assert t["a"]["q"] == pytest.approx(0.002)


def test_block_bootstrap_deterministic_and_directional():
    x = np.r_[np.ones(200), np.zeros(200), np.ones(200)] * 0.0
    assert S.block_boot_p(x)[0] == 1.0
    d = np.random.default_rng(3).normal(0.5, 1, 400)
    assert S.block_boot_p(d) == S.block_boot_p(d) and S.block_boot_p(d)[0] < 0.01
    assert S.block_boot_p(-d)[0] > 0.99


def test_summarize_counts_p60_within_60_days():
    res = [("passed", 40), ("passed", 61), ("failed (daily loss)", 3), ("unfinished", 90)]
    s = S.summarize(res)
    assert s["P60"] == 0.25 and s["P250"] == 0.5 and s["fail_daily"] == 0.25 and s["unfinished"] == 0.25


def test_book_test_runs_end_to_end_on_synthetic_calendar():
    cal = pd.bdate_range("2016-01-04", "2026-11-30")
    rng = np.random.default_rng(5)
    mk = lambda mu: {"final": rng.normal(mu, 0.004, len(cal)), "low": -np.abs(rng.normal(0.003, 0.002, len(cal))), "r1": None}
    noise, sl = mk(0.0004), mk(0.0008)
    noise["r1"], sl["r1"] = noise["final"], sl["final"]
    book = S.build_book(noise, {"m": sl}, D.window(cal, D.SEARCH))
    out = S.book_test(noise, book, cal)
    assert set(out) == {"noise", "book", "paired"} and out["paired"]["n_starts"] > 1000
    assert out["noise"]["best_size"] in S.SIZES and 0 <= out["book"]["held"]["P60"] <= 1
    assert out["paired"]["mean_diff_P60"] == pytest.approx(out["book"]["held"]["P60"] - out["noise"]["held"]["P60"])
