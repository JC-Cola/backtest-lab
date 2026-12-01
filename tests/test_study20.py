import numpy as np
import pandas as pd
import pytest

import study20 as S
import study20_data as SD

HS = {str(h): 2e-4 for h in list(range(4, 10)) + list(range(16, 20))} | {"925": 1.5e-4}


def synth(n=60, seed=0, sparse=True):
    """Random-walk ExtDays: dense regular hours, sparse (~40% of minutes) extended hours."""
    rng = np.random.default_rng(seed)
    C = 100 * np.exp(np.cumsum(rng.normal(0, 0.0003, (n, SD.NCOL)), axis=1) + np.cumsum(rng.normal(0, 0.004, n))[:, None])
    O = np.c_[C[:, :1], C[:, :-1]]
    H, L = np.maximum(O, C) * 1.0001, np.minimum(O, C) * 0.9999
    V = rng.integers(100, 900, (n, SD.NCOL)).astype(float)
    if sparse:
        miss = rng.random((n, SD.NCOL)) > 0.4
        miss[:, SD.RTH0:SD.RTH1] = False
        for a in (O, H, L, C, V):
            a[miss] = np.nan
    return SD.ExtDays(pd.bdate_range("2020-01-02", periods=n), O, H, L, C, V)


def bars(o, h, l, n=20):
    O, H, L = (np.full(n, np.nan) for _ in range(3))
    for k, (a, b, c) in enumerate(zip(o, h, l)):
        O[k], H[k], L[k] = a, b, c
    return O, H, L, np.full(n, 100.0)


# ------------------------------------------------------------ fill rule
def test_buy_fills_at_open_when_open_inside_limit():
    O, H, L, F = bars([100.02], [100.1], [99.9])
    assert S.fill_leg(O, H, L, F, 0, 1, 100.0, 5) == (0, 100.02)       # limit 100.05


def test_buy_fills_at_limit_when_bar_trades_through():
    O, H, L, F = bars([100.2], [100.3], [100.0])                        # opens above the 100.05 limit, low goes below
    assert S.fill_leg(O, H, L, F, 0, 1, 100.0, 5) == (0, pytest.approx(100.05))


def test_buy_not_filled_if_low_only_touches_the_limit():
    O, H, L, F = bars([100.2], [100.3], [100.05])                       # low == limit: not through
    assert S.fill_leg(O, H, L, F, 0, 1, 100.0, 5) is None


def test_sell_mirror():
    O, H, L, F = bars([99.98], [100.1], [99.9])
    assert S.fill_leg(O, H, L, F, 0, -1, 100.0, 5) == (0, 99.98)        # limit 99.95
    O, H, L, F = bars([99.8], [100.0], [99.7])                          # opens below, high 100.0 > 99.95
    assert S.fill_leg(O, H, L, F, 0, -1, 100.0, 5) == (0, pytest.approx(99.95))


def test_missing_bars_never_fill_and_window_is_respected():
    O, H, L, F = bars([np.nan, np.nan, np.nan, np.nan, np.nan, 100.0], [np.nan] * 5 + [100.1], [np.nan] * 5 + [99.9])
    assert S.fill_leg(O, H, L, F, 0, 1, 100.0, 20) is None             # bar 5 is outside the 5-bar window
    assert S.fill_leg(O, H, L, F, 0, 1, 100.0, 20, window=6) == (5, 100.0)


def test_retry_reprices_from_last_price():
    n = 20
    O, H, L = (np.full(n, np.nan) for _ in range(3))
    O[7], H[7], L[7] = 101.0, 101.1, 100.9                              # a sell, original limit 99.95: never reached by 101? it is: open 101 >= limit
    F = np.full(n, 100.0)
    assert S.fill_leg(O, H, L, F, 0, -1, 100.0, 20, retry=False) is None   # nothing in the first 5 bars
    assert S.fill_leg(O, H, L, F, 0, -1, 100.0, 20, retry=True) == (7, 101.0)


def test_no_fill_when_ref_is_nan():
    O, H, L, F = bars([100.0], [100.1], [99.9])
    assert S.fill_leg(O, H, L, F, 0, 1, np.nan, 5) is None


# ------------------------------------------------------------ costs
def test_bucket_and_leg_cost():
    assert S.bucket(0) == "4" and S.bucket(60) == "5" and S.bucket(324) == "9" and S.bucket(325) == "925" and S.bucket(329) == "925"
    assert S.bucket(750) == "16" and S.bucket(959) == "19"
    assert S.leg_cost(330, HS) == S.COST and S.leg_cost(719, HS) == S.COST
    assert S.leg_cost(60, HS) == 2e-4 and S.leg_cost(325, HS) == 1.5e-4 and S.leg_cost(750, HS) == 2e-4
    assert S.leg_cost(60, {}) == SD.SPREAD_FALLBACK_EXT


def test_median_half_spread_filters_bad_quotes():
    hs, n = SD.median_half_spread([100, 100, 100, 0, 101, 100], [100.02, 100.04, 99.0, 1, 100.0, 100.06])
    assert n == 3 and hs == pytest.approx(0.04 / 200.04)    # median of 1, 2, 3 bp; crossed, zero-bid and locked quotes dropped
    assert SD.median_half_spread([], []) == (None, 0)


def test_cost_table_floor_and_fallback(tmp_path):
    p = tmp_path / "s.json"
    p.write_text('{"spreads": {"SPY": {"pooled": {"5": {"median": 0.00002, "quotes": 500}, "6": {"median": 0.0004, "quotes": 500}, "7": {"median": 0.0001, "quotes": 50}}}}}')
    t = SD.cost_table(p)["SPY"]
    assert t["5"] == SD.SPREAD_FLOOR and t["6"] == 0.0004 and t["7"] == SD.SPREAD_FALLBACK_EXT and t["16"] == SD.SPREAD_FALLBACK_EXT
    assert SD.cost_table(tmp_path / "none.json") == {}


# ------------------------------------------------------------ matrices
def test_extdays_session_flags():
    E = synth(30, sparse=False)
    assert E.n == 30 and E.full.all() and (E.rth_last == SD.RTH1 - 1).all()
    assert np.allclose(E.rth_close, E.C[:, SD.RTH1 - 1])
    E2 = synth(30, sparse=False)
    E2.C[3, 600:] = np.nan
    E3 = SD.ExtDays(E2.dates, E2.O, E2.H, E2.L, E2.C, E2.V)
    assert not E3.full[3] and E3.rth_last[3] == 599


def test_early_close_days_end_the_regular_session_at_13():
    E = synth(30, sparse=False)
    early = np.zeros(30, bool)
    early[5] = True
    E2 = SD.ExtDays(E.dates, E.O, E.H, E.L, E.C, E.V, early=early)
    assert E2.rth_last[5] == 539 and E2.rth_close[5] == E.C[5, 539] and not E2.full[5] and E2.full[4]
    assert S.postmom(E2, HS, 0.0, "20").arrays()["eday"].tolist().count(5) == 0


def test_in_progress_session_is_dropped():
    idx = pd.DatetimeIndex(["2020-03-02 04:00", "2020-03-02 09:30", "2020-03-02 19:59", "2020-03-03 04:00", "2020-03-03 09:30", "2020-03-03 11:00"], tz=SD.NY)
    df = pd.DataFrame({"open": 1.0, "high": 1.1, "low": 0.9, "close": 1.0, "volume": 10.0}, index=idx)
    assert SD.ExtDays.from_frame(df).n == 1


def test_from_frame_roundtrip():
    idx = pd.DatetimeIndex(["2020-03-02 04:00", "2020-03-02 09:30", "2020-03-02 16:05", "2020-03-02 19:59", "2020-03-03 04:10"], tz=SD.NY)
    df = pd.DataFrame({"open": 1.0, "high": 1.1, "low": 0.9, "close": [1, 2, 3, 4, 5.0], "volume": 10.0}, index=idx)
    E = SD.ExtDays.from_frame(df)
    assert E.n == 1 and E.C[0, 0] == 1 and E.C[0, SD.RTH0] == 2 and E.C[0, 725] == 3 and E.C[0, 959] == 4 and np.isnan(E.C[0]).sum() == SD.NCOL - 4   # the next day (no 09:30 bar) is dropped


# ------------------------------------------------------------ strategies
def test_overnight_returns_and_booking_day():
    E = synth(30, sparse=False)
    t = S.overnight(E, HS, 1).arrays()
    assert len(t["u"]) == 29 and (t["day"] == np.arange(1, 30)).all()
    assert t["u"][4] == pytest.approx(E.O[5, SD.RTH0] / E.rth_close[4] - 1)
    assert net(t) .tolist() == pytest.approx((t["u"] - 2 * S.COST).tolist())
    ts = S.overnight(E, HS, -1).arrays()
    assert net(ts)[4] == pytest.approx(-t["u"][4] - 2 * S.COST)


def net(t, m=1):
    return S.net(t, m)


def test_overnight_to_0925_uses_extended_exit_cost():
    E = synth(30, sparse=False)
    t = S.overnight(E, HS, 1, True).arrays()
    assert (t["xcol"] <= SD.RTH0).all()
    filled = t["xcol"] < SD.RTH0
    assert filled.any() and np.allclose(t["cost"][filled & (t["xcol"] >= 325)], S.COST + S.leg_cost(325, HS))   # exit leg priced by its bucket
    assert (t["cost"] >= S.COST).all()


def test_overnight_skips_gaps():
    E = synth(30, sparse=False)
    dates = list(E.dates)
    dates[10:] = [x + pd.Timedelta(days=20) for x in dates[10:]]
    E2 = SD.ExtDays(pd.DatetimeIndex(dates), E.O, E.H, E.L, E.C, E.V)
    assert len(S.overnight(E2, HS, 1).arrays()["u"]) == 28


def test_pregap_direction_and_exit():
    E = synth(40, sparse=False)
    t_c = S.pregap(E, HS, "continue", "1030", 0.0).arrays()
    t_f = S.pregap(E, HS, "fade", "1030", 0.0).arrays()
    assert len(t_c["u"]) == len(t_f["u"]) and (t_c["dir"] == -t_f["dir"]).all()
    d = 7
    r = E.F[d, 324] / E.O[d, 0] - 1
    row = np.flatnonzero(t_c["day"] == d)[0]
    assert t_c["dir"][row] == np.sign(r)
    assert t_c["u"][row] == pytest.approx(E.O[d, 390] / E.O[d, SD.RTH0] - 1)
    assert len(S.pregap(E, HS, "continue", "close", 0.5).arrays()["u"]) == 0       # threshold filters everything


def test_pregap_does_not_peek():
    E = synth(40, sparse=False)
    base = S.pregap(E, HS, "continue", "close", 0.0).arrays()
    O2, H2, L2, C2, V2 = (x.copy() for x in (E.O, E.H, E.L, E.C, E.V))
    for a in (O2, H2, L2, C2):
        a[20, SD.RTH0:] *= 1.05                    # everything from 09:30 on day 20 changes
    E2 = SD.ExtDays(E.dates, O2, H2, L2, C2, V2)
    new = S.pregap(E2, HS, "continue", "close", 0.0).arrays()
    assert np.array_equal(base["dir"][base["day"] <= 19], new["dir"][new["day"] <= 19])
    assert base["dir"][base["day"] == 20] == pytest.approx(new["dir"][new["day"] == 20])     # the signal on day 20 is pre-09:25 only


def test_noise_pre_does_not_peek():
    E = synth(60, seed=3)
    base = S.noise_ext(E, HS, "pre", 30).arrays()
    d0, K = 40, 200                                     # change everything after column K of day d0
    O2, H2, L2, C2 = (x.copy() for x in (E.O, E.H, E.L, E.C))
    for a in (O2, H2, L2, C2):
        a[d0, K:] *= 1.01
        a[d0 + 1:] *= 1.02
    E2 = SD.ExtDays(E.dates, O2, H2, L2, C2, E.V)
    new = S.noise_ext(E2, HS, "pre", 30).arrays()
    ent = lambda t: sorted(zip(t["eday"][t["eday"] <= d0], t["ecol"][t["eday"] <= d0], t["dir"][t["eday"] <= d0]))
    old_e = [x for x in ent(base) if x[0] < d0 or x[1] < K]
    new_e = [x for x in ent(new) if x[0] < d0 or x[1] < K]
    assert old_e == new_e


def test_noise_post_trades_stay_in_after_hours():
    E = synth(60, seed=5)
    t = S.noise_ext(E, HS, "post", 30).arrays()
    assert len(t["u"]) > 0
    assert (t["ecol"] >= 750).all() and (t["cost"] > 0).all()


def test_postmom_signal_and_booking():
    E = synth(60, seed=2, sparse=False)
    t = S.postmom(E, HS, 0.0, "ovn").arrays()
    assert len(t["u"]) > 0 and (t["day"] == t["eday"] + 1).all()
    d = int(t["eday"][0])
    assert t["dir"][0] == np.sign(E.F[d, 749] / E.rth_close[d] - 1)
    t2 = S.postmom(E, HS, 0.0, "20").arrays()
    assert (t2["xcol"] >= 955).all() or (t2["xcol"] == SD.RTH0).any()
    assert len(S.postmom(E, HS, 0.5, "20").arrays()["u"]) == 0


def test_postmom_skips_half_days():
    E = synth(30, sparse=False)
    E.C[5, 600:SD.RTH1] = np.nan
    E2 = SD.ExtDays(E.dates, E.O, E.H, E.L, E.C, E.V)
    t = S.postmom(E2, HS, 0.0, "20").arrays()
    assert 5 not in set(t["eday"].tolist())


def test_entry_fill_rate_is_logged():
    E = synth(60, seed=2, sparse=True)
    bk = S.postmom(E, HS, 0.0, "20")
    assert len(bk.entries) > 0 and all(isinstance(f, (bool, np.bool_)) for _, f in bk.entries)
    st = S.fill_stats(bk, slice(0, E.n))
    assert 0 <= st["entry_fill_rate"] <= 1 and st["exits_first_order"] + st["exits_fell_to_open"] <= st["ext_exits"]


# ------------------------------------------------------------ bands / vwap
def test_band_sigma_needs_min_history():
    rel = np.full((10, 3), np.nan)
    rel[:, 0] = 0.01
    rel[:3, 1] = 0.02
    s = S.band_sigma(rel, 9, list(range(9)))
    assert s[0] == pytest.approx(0.01) and np.isnan(s[1]) and np.isnan(s[2])


def test_session_vwap():
    E = synth(5, sparse=False)
    v = S.session_vwap(E, 2, 0, 10)
    tp = (E.H[2, :10] + E.L[2, :10] + E.C[2, :10]) / 3
    assert v[-1] == pytest.approx(np.sum(tp * E.V[2, :10]) / E.V[2, :10].sum())
    E.V[2, :3] = np.nan
    assert np.isnan(S.session_vwap(E, 2, 0, 3)).all()


# ------------------------------------------------------------ coin flips
def _trades(k=300, edge=0.0, seed=0):
    rng = np.random.default_rng(seed)
    d = rng.choice([-1.0, 1.0], k)
    u = rng.normal(0, 0.003, k) + edge * d
    return {"day": np.arange(k), "eday": np.arange(k), "dir": d, "u": u, "cost": np.full(k, 3e-4), "ecol": np.full(k, 100), "xcol": np.full(k, 200)}


def test_signal_coin_flip_detects_edge_and_noise():
    vals, sv = S.coin_vals(None, _trades(edge=0.002), "signal", None, 1)
    assert S.coin_p(vals, sv) < 0.01
    vals, sv = S.coin_vals(None, _trades(edge=0.0, seed=4), "signal", None, 1)
    assert S.coin_p(vals, sv) > 0.05


def test_fixed_coin_flip_tests_the_drift():
    t = _trades(edge=0.0)
    t["dir"][:] = 1.0
    t["u"] = np.random.default_rng(9).normal(0.0015, 0.003, len(t["u"]))
    vals, sv = S.coin_vals(None, t, "fixed", None, 1)
    assert S.coin_p(vals, sv) < 0.01
    t["u"] = np.random.default_rng(9).normal(-0.0015, 0.003, len(t["u"]))
    vals, sv = S.coin_vals(None, t, "fixed", None, 1)
    assert S.coin_p(vals, sv) > 0.5


def test_timing_coin_flip_runs_on_matrices():
    E = synth(60, seed=3)
    t = S.noise_ext(E, HS, "pre", 30).arrays()
    vals, sv = S.coin_vals(E, t, "timing", (60, 325), 7, n_sims=400)
    assert len(vals) == 400 and np.isfinite(sv)
    assert 0 < S.coin_p(vals, sv, 400) <= 1


def test_coin_empty_trades():
    t = {k: np.array([]) for k in ("day", "eday", "dir", "u", "cost", "ecol", "xcol")}
    vals, sv = S.coin_vals(None, t, "signal", None, 1)
    assert sv == 0.0 and (vals == 0).all()


# ------------------------------------------------------------ candidate rule
def test_mark_applies_bh_and_candidate_rule():
    def row(p, sh2, noise):
        return {"coin_flip_2x": {"p_value": p}, "cost2x": {"sharpe": sh2}, "noise_live": {"cost2x": {"sharpe": noise}}}
    rows = [row(0.001, 0.8, -0.1), row(0.001, 0.8, 1.0), row(0.001, -0.2, -0.5), row(0.4, 0.9, 0.0)]
    S.mark(rows)
    assert [r["candidate"] for r in rows] == [True, False, False, False]
    assert rows[0]["coin_flip_2x"]["q_value"] < 0.05 and rows[3]["coin_flip_2x"]["q_value"] >= 0.05


def test_family_registry_matches_plan():
    assert [f["id"] for f in S.FAMILIES] == ["noise_pre", "noise_post", "ovn_long", "ovn_short", "ovn_long_0925", "pregap", "postmom_20", "postmom_ovn"]
    assert [len(f["grid"]) for f in S.FAMILIES] == [2, 2, 1, 1, 1, 8, 2, 2]


def test_evaluate_family_smoke(monkeypatch):
    E = synth(80, seed=1, sparse=False)
    E = SD.ExtDays(pd.bdate_range("2020-11-02", periods=80), E.O, E.H, E.L, E.C, E.V)     # spans the 2021-01-01 split
    is_, xs = S.window_slices(E)
    assert is_.stop > 0 and xs.start > 0 and xs.start == is_.stop
    bench = {1: np.zeros(xs.stop - xs.start), 2: np.zeros(xs.stop - xs.start)}
    import intraday11 as I11
    idx = I11.block_index(xs.stop - xs.start, np.random.default_rng(1), 200, 10)
    monkeypatch.setattr(S, "MIN_IS_TRADES", 5)
    fam = next(f for f in S.FAMILIES if f["id"] == "ovn_long")
    r = S.evaluate_family(fam, "TST", E, HS, bench, idx)
    assert r["held_out"]["trades"] > 0 and 0 < r["coin_flip_2x"]["p_value"] <= 1
    assert r["cost2x"]["sharpe"] <= r["cost1x"]["sharpe"] + 1e-9
