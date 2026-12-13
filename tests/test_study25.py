"""Study 25 (STUDY25_PLAN.md): look-ahead, R2 costs, R3/R4 timing and windows, drift turnover, delisting, coverage skips, point-in-time membership,
planted edge vs noise, BH gate, held-out guard. Synthetic arrays only; no network."""
import numpy as np
import pandas as pd
import pytest

import study25 as S
import study25_data as DT
from stats import bh_qvalues

K = 20


def panel(dates, k=K, price=100.0):
    n = len(dates)
    f = lambda v: np.full((n, k), float(v))
    P = {x: f(price) for x in ("o0930", "c1100", "c1330", "c1430", "c1500", "o1530", "c1530", "adj_close", "raw_close")}
    P["raw_volume"] = np.full((n, k), 1000.0, np.float32)
    return P, np.ones((n, k), bool), np.zeros(n, bool)


def ranked(P, d, lo=0.001):
    """c1430 on day d = prior close x (1 + (j - k/2) * lo): symbol 0 is the biggest loser by ROD3, symbol k-1 the biggest winner."""
    k = P["c1430"].shape[1]
    P["c1430"][d] = 100 * (1 + (np.arange(k) - k / 2) * lo)


D1 = pd.bdate_range("2021-03-01", periods=30)


# ---------------------------------------------------------------- R2: hand-computed returns and costs
def test_r2_hand_computed_net_at_1x_and_2x():
    P, M, E = panel(D1)
    for d in range(1, len(D1)):
        ranked(P, d)
    P["o1530"][5, :2], P["adj_close"][5, :2] = 100.0, [101.0, 102.0]   # bottom decile of 20 = symbols 0 and 1: +1% and +2%
    res = S.evaluate(P, M, D1, E, (str(D1[0].date()), str(D1[-1].date())), draws=50)
    r2 = res["rules"]["R2"]
    n, traded = len(D1), len(D1) - 1                                   # day 0 has no prior close
    assert r2["traded_days"] == traded
    gross = 0.015 / n * 1e4
    assert r2["stats"]["gross"]["mean_bp"] == pytest.approx(gross)
    assert r2["stats"]["1x"]["mean_bp"] == pytest.approx(gross - traded / n * 2.0)       # 2 sides x 1 bp on each traded day
    assert r2["stats"]["2x"]["mean_bp"] == pytest.approx(gross - traded / n * 4.0)
    assert r2["stats"]["5bp"]["mean_bp"] == pytest.approx(gross - traded / n * 10.0)
    assert r2["break_even_bp_per_side"] == pytest.approx(gross / (2 * traded / n))


def test_ties_broken_by_symbol_order_and_nonmembers_excluded():
    P, M, E = panel(D1)
    M[:, 0] = False                                                    # the biggest loser is not a member
    for d in range(1, len(D1)):
        ranked(P, d)
    dr = S.daily_rules(P, M, E, D1)
    assert list(dr["sel2"][3]) == [1]                                 # 19 members -> decile = floor(19/10) = 1 name
    P2, M2, E2 = panel(D1)                                             # all ROD3 equal: ties -> lowest symbol indexes
    assert list(S.daily_rules(P2, M2, E2, D1)["sel2"][3]) == [0, 1]
    assert list(S.daily_rules(P2, M2, E2, D1)["sel1"][3][0]) == [0, 1, 2, 3]


# ---------------------------------------------------------------- no look-ahead
def test_daily_selection_ignores_everything_after_the_decision_time():
    P, M, E = panel(D1)
    for d in range(1, len(D1)):
        ranked(P, d)
    base = S.daily_rules(P, M, E, D1)
    rng = np.random.default_rng(1)
    Q = {k: v.copy() for k, v in P.items()}
    for f in ("c1500", "o1530", "c1530", "adj_close"):
        Q[f][10:] = rng.uniform(1, 1000, Q[f][10:].shape)              # prices after 15:00 on every day >= 10 (adj_close of day d too)
    Q["raw_close"][10] = 1.0                                           # today's raw close is not a filter; only the prior one
    alt = S.daily_rules(Q, M, E, D1)
    assert list(alt["sel2"][10]) == list(base["sel2"][10]) and list(alt["sel1"][10][0]) == list(base["sel1"][10][0])
    Q2 = {k: v.copy() for k, v in P.items()}
    Q2["c1430"][10, 0] = 1e6                                           # control: the decision input itself does change the pick
    assert list(S.daily_rules(Q2, M, E, D1)["sel2"][10]) != list(base["sel2"][10])


def monthly_panel(k=30, start="2021-01-04", periods=330):
    dates = pd.bdate_range(start, periods=periods)
    P, M, E = panel(dates, k)
    return dates, P, M, E


def r3_scores(P, dates, E):
    with np.errstate(invalid="ignore"):
        ret = P["c1530"] / P["c1330"] - 1
    return S.month_scores(ret, dates, "month", E)


def test_r3_fill_is_first_session_after_month_end_and_earns_from_next_day():
    dates, P, M, E = monthly_panel()
    jan = np.flatnonzero(dates.month == 1)
    for j in range(P["c1530"].shape[1]):
        P["c1530"][jan, j] = 100 * (1 + (j - 15) * 0.001)               # afternoon return rises with symbol index: symbol 0-2 lowest
    sig, sc, _ = r3_scores(P, dates, E)
    T = S.monthly_targets(sc, sig, P, M, len(dates), True)
    f = int(T["fills"][0])
    assert dates[f] == pd.Timestamp("2021-02-01") and sig[0] == f - 1
    assert sorted(T["longs"][0]) == [0, 1, 2] and sorted(T["shorts"][0]) == [27, 28, 29]
    adj = P["adj_close"]
    adj[f:, 0] = 110.0                                                 # a jump ON the fill day is not earned (filled at that close)
    adj[f + 1:, 0] = 110.0 * 1.03                                      # +3% on the next day: earned, 1/3 of $1
    r = S.run_book(adj, T, COST := 1e-4, S.BORROW_Y, dates)
    assert not r["net"][:f].any() and r["first"] == f
    assert r["net"][f] == pytest.approx(-2 * COST)                     # only the opening trade: $2 traded x 1 bp
    nav = 1 - 2 * COST                                                 # positions were sized on NAV before the opening cost ($1 per leg)
    pnl = (1.0 / 3) * 0.03
    assert r["net"][f + 1] == pytest.approx((pnl - S.BORROW_Y / 252 * 1.0) / nav)


def test_r3_r4_weights_do_not_use_fill_day_signal_data():
    dates, P, M, E = monthly_panel(periods=400)
    rng = np.random.default_rng(2)
    P["c1530"][:] = 100 * (1 + rng.normal(0, 0.01, P["c1530"].shape))
    P["c1100"][:] = 100 * (1 + rng.normal(0, 0.01, P["c1100"].shape))
    P["o0930"][:] = 100.0
    out = []
    for tweak in (False, True):
        Q = {k: v.copy() for k, v in P.items()}
        sig, _, _ = r3_scores(Q, dates, E)
        f = int(sig[0]) + 1
        if tweak:
            for fld in ("c1330", "c1530", "c1100", "o0930"):
                Q[fld][f:, :5] *= 3                                    # change signal data from the fill day on
        with np.errstate(invalid="ignore"):
            s3 = S.month_scores(Q["c1530"] / Q["c1330"] - 1, dates, "month", E)
            s4 = S.month_scores(Q["c1100"] / Q["o0930"] - 1, dates, "12-1", None)
        out.append((S.monthly_targets(s3[1], s3[0], Q, M, len(dates), True), S.monthly_targets(s4[1], s4[0], Q, M, len(dates), False), s3[0], s4[0]))
    (a3, a4, sa3, sa4), (b3, b4, _, _) = out
    assert list(a3["longs"][0]) == list(b3["longs"][0]) and list(a3["shorts"][0]) == list(b3["shorts"][0])
    assert list(a4["longs"][0]) == list(b4["longs"][0]) and list(a4["shorts"][0]) == list(b4["shorts"][0])
    # control: changing the month's own sessions (before the signal day) does change the R3 score
    Q = {k: v.copy() for k, v in P.items()}
    Q["c1530"][sa3[0], :5] *= 3
    with np.errstate(invalid="ignore"):
        s3c = S.month_scores(Q["c1530"] / Q["c1330"] - 1, dates, "month", E)[1]
        s3o = S.month_scores(P["c1530"] / P["c1330"] - 1, dates, "month", E)[1]
    assert not np.allclose(s3c[0], s3o[0])


def test_r4_skips_latest_month_and_uses_exactly_twelve_months():
    dates = pd.bdate_range("2020-01-01", "2022-03-31")
    month = np.asarray(dates.year * 12 + dates.month - 1)
    t = 2021 * 12 + 5                                                  # signal month t = 2021-06
    sig_day = np.flatnonzero(month == t).max()
    for m, expect_in in ((t, False), (t - 1, True), (t - 12, True), (t - 13, False)):
        ret = np.zeros((len(dates), 1))
        ret[month == m] = 0.01
        s, sc, _ = S.month_scores(ret, dates, "12-1")
        got = sc[list(s).index(sig_day), 0]
        n = int((month == m).sum())
        assert got == pytest.approx(1.01 ** n - 1 if expect_in else 0.0), m
    s, _, _ = S.month_scores(np.zeros((len(dates), 1)), dates, "12-1")
    assert dates[s[0]].strftime("%Y-%m") == "2021-01"                  # first R4 signal needs 12 full months: fills in February 2021 here


def test_coverage_90_percent_of_formation_sessions_required():
    dates = pd.bdate_range("2021-01-04", periods=22 * 3)
    ret = np.full((len(dates), 2), 0.001)
    jan = np.flatnonzero(dates.month == 1)
    ret[jan[:2], 0] = np.nan                                           # 2 of 21 missing = 90.5% present -> kept
    ret[jan[:3], 1] = np.nan                                           # 3 of 21 missing = 85.7% -> dropped
    s, sc, cov = S.month_scores(ret, dates, "month")
    assert np.isfinite(sc[0, 0]) and np.isnan(sc[0, 1])


# ---------------------------------------------------------------- turnover with drift, delisting
def book_targets(fills, longs, shorts):
    return {"fills": np.array(fills), "longs": [np.array(a) for a in longs], "shorts": [np.array(a) for a in shorts]}


def test_turnover_with_drift_hand_checked():
    adj = np.full((6, 4), 100.0)
    adj[2:, 0], adj[2:, 1] = 110.0, 90.0                               # long name +10%, short name -10% on day 2
    T = book_targets([1, 3], [[0], [0]], [[1], [1]])
    r = S.run_book(adj, T, 0.0, 0.0)
    assert r["net"][2] == pytest.approx(0.2)                           # 1*0.10 + 1*0.10 on NAV 1
    assert r["turnover"][0] == (1, pytest.approx(2.0))
    # day 3: NAV 1.2 -> targets +1.2 / -1.2; drifted +1.1 / -0.9: traded 0.1 + 0.3 = 0.4 -> 0.4/1.2
    assert r["turnover"][1] == (3, pytest.approx(0.4 / 1.2))
    r1 = S.run_book(adj, T, 1e-4, 0.0)
    assert r1["net"][1] == pytest.approx(-2e-4)
    assert r1["net"][3] == pytest.approx(-(0.4 / 1.2) * 1.2 * 1e-4 / (1.2 - 2e-4 * 1.0 + 0.0), rel=0.05)


def test_delisted_name_is_closed_at_last_price_with_a_cost():
    adj = np.full((7, 4), 100.0)
    adj[4:, 0] = np.nan                                                # long name stops trading on day 4
    adj[2:, 1] = 100.0
    T = book_targets([1], [[0]], [[1]])
    r = S.run_book(adj, T, 1e-4, 0.0)
    nav = 1 - 2e-4
    assert len(r["exits"]) == 1
    assert r["gross"][4] == 0.0 and r["long"][4] == 0.0                # earns 0 from its last price
    assert r["net"][4] == pytest.approx(-1e-4 * 1.0 / nav)             # closing $1 of longs (sized on NAV before the opening cost)
    assert r["net"][5] == 0.0 and r["net"][6] == 0.0                   # no stale price is ever divided by
    T2 = book_targets([5], [[0]], [[1]])                               # selected name already without a price at the fill: dropped, counted
    assert S.run_book(adj, T2, 1e-4, 0.0)["fill_missing"] == 1


def test_big_moves_are_listed_not_clipped():
    adj = np.full((5, 4), 100.0)
    adj[3:, 0] = 200.0                                                 # +100% in one day on a held name
    r = S.run_book(adj, book_targets([1], [[0]], [[1]]), 0.0, 0.0)
    assert len(r["big_moves"]) == 1 and r["big_moves"][0][2] == pytest.approx(1.0)
    assert r["net"][3] == pytest.approx(1.0)                           # full move earned


# ---------------------------------------------------------------- coverage and early closes
def test_90_percent_coverage_skip_and_early_close_skip():
    P, M, E = panel(D1)
    for d in range(1, len(D1)):
        ranked(P, d)
        P["o1530"][d, :2], P["adj_close"][d, :2] = 100.0, 101.0
    P["c1430"][4, :3] = np.nan                                         # 17/20 = 85% usable -> skipped
    P["c1430"][6, :2] = np.nan                                         # 18/20 = 90% usable -> traded
    E[8] = True                                                        # early close
    dr = S.daily_rules(P, M, E, D1)
    assert not dr["t2"][4] and dr["r2"][4] == 0.0 and dr["skip_cov2"] >= 1
    assert dr["t2"][6] and not dr["t2"][8] and dr["r2"][8] == 0.0 and not dr["t1"][8]
    assert len(dr["r2"]) == len(D1)                                    # skipped days stay in the series


def test_filters_price_overnight_and_prior_close():
    P, M, E = panel(D1)
    P["raw_close"][2, 0] = 4.0                                         # prior raw close < $5 on day 3
    P["o0930"][3, 1] = 150.0                                           # +50% overnight on day 3
    dr = S.daily_rules(P, M, E, D1)
    assert 0 not in dr["sel1"][3][0] and 1 not in dr["sel1"][3][0]
    assert list(dr["sel2"][3]) == [2]                                  # 18 usable -> 1 name


# ---------------------------------------------------------------- membership, data reduction
def test_membership_is_point_in_time():
    rows = pd.DataFrame({"date": pd.to_datetime(["2020-01-02", "2020-01-10"]), "tickers": ["A,B", "A,C"]})
    sess = pd.bdate_range("2020-01-01", "2020-01-15")
    syms, Mx = DT.membership_matrix(rows, sess)
    m = lambda s, d: bool(Mx[list(sess).index(pd.Timestamp(d)), syms.index(s)])
    assert not m("A", "2020-01-01") and m("A", "2020-01-02") and m("B", "2020-01-09")
    assert not m("B", "2020-01-10") and m("C", "2020-01-10") and not m("C", "2020-01-09")


def test_reduce_intraday_maps_bars_and_masks_early_close_afternoon():
    ts = pd.date_range("2021-11-26 09:30", periods=26, freq="30min", tz=DT.NY)         # 09:30 .. 22:00 (post-market prints on a 13:00 close)
    df = pd.DataFrame({"open": np.arange(26) + 100.0, "close": np.arange(26) + 200.0}, index=ts)
    df.index = pd.MultiIndex.from_product([["X"], df.index.tz_convert("UTC")], names=["symbol", "timestamp"])
    dates = pd.DatetimeIndex(["2021-11-26"])
    out = DT.reduce_intraday(df.drop(index=df.index[6]), dates, ["X"])                  # bar 6 = 12:30 is missing, bar 3 = 11:00 present
    assert out["o0930"][0, 0] == 100 and out["c1100"][0, 0] == 203 and out["o1530"][0, 0] == 112 and out["c1530"][0, 0] == 212
    assert out["c1330"][0, 0] == 208 and out["c1430"][0, 0] == 210 and out["c1500"][0, 0] == 211
    P = {f: out.get(f, np.full((1, 1), np.nan)) for f in DT.FIELDS}
    DT.mask_early(P, np.array([True]))
    assert np.isnan(P["c1530"][0, 0]) and np.isnan(P["o1530"][0, 0]) and P["o0930"][0, 0] == 100


# ---------------------------------------------------------------- planted edge vs noise
def noise_panel(seed, planted, n=780, k=40):
    dates = pd.bdate_range("2019-01-02", periods=n)
    P, M, E = panel(dates, k)
    rng = np.random.default_rng(seed)
    P["adj_close"] = 100 * np.exp(np.cumsum(rng.normal(0, 0.002, (n, k)), axis=0))
    P["raw_close"] = P["adj_close"].copy()
    prev = np.vstack([np.full((1, k), np.nan), P["adj_close"][:-1]])
    rod = rng.normal(0, 0.01, (n, k))
    P["o0930"], P["c1100"], P["c1330"], P["c1500"], P["c1530"] = (prev.copy() for _ in range(5))
    P["c1430"] = prev * (1 + rod)
    P["o1530"] = P["adj_close"] / (1 + rng.normal(0, 0.002, (n, k)) + (-0.5 * rod if planted else 0))
    return dates, P, M, E


def test_planted_edge_is_found_and_noise_is_not():
    d, P, M, E = noise_panel(3, True)
    res = S.evaluate(P, M, d, E, (str(d[0].date()), str(d[-1].date())), draws=200)
    r = res["rules"]["R2"]
    assert r["p_2x"] < 0.02 and r["pass"] and r["vs_universe"]["pass"] and "R2" in res["passed"]
    d, P, M, E = noise_panel(4, False)
    res0 = S.evaluate(P, M, d, E, (str(d[0].date()), str(d[-1].date())), draws=200)
    assert res0["rules"]["R2"]["p_2x"] > 0.05 and res0["passed"] == []


def test_bh_over_three_tests_and_gate_logic():
    q = bh_qvalues([0.01, 0.02, 0.2])
    np.testing.assert_allclose(q, [0.03, 0.03, 0.2])
    assert S.gate(1.0, 0.5, 0.03)
    assert not S.gate(1.0, -0.1, 0.03) and not S.gate(-0.1, 0.5, 0.03) and not S.gate(1.0, 0.5, 0.10) and not S.gate(1.0, 0.5, 0.5)


def test_book_gate_is_a_stub():
    with pytest.raises(NotImplementedError):
        S.book_gate(["R2"], {})


# ---------------------------------------------------------------- data check slicing and held-out guard
def test_data_check_cuts_before_2020_and_ignores_later_data():
    dates = pd.bdate_range("2016-01-04", "2021-03-31")
    n = len(dates)
    rng = np.random.default_rng(7)
    P, M, E = panel(dates, 30)
    P["adj_close"] = 100 * np.exp(np.cumsum(rng.normal(0, 0.003, (n, 30)), axis=0))
    P["raw_close"] = P["adj_close"].copy()
    prev = np.vstack([np.full((1, 30), np.nan), P["adj_close"][:-1]])
    for f in ("o0930", "c1100", "c1330"):
        P[f] = prev.copy()
    P["c1430"], P["c1500"] = prev * (1 + rng.normal(0, 0.01, (n, 30))), prev * 1.0
    P["c1530"] = prev * (1 + rng.normal(0, 0.003, (n, 30)))
    a = S.data_check(P, M, dates, E)
    Q = {k: v.copy() for k, v in P.items()}
    cut = int(dates.searchsorted(pd.Timestamp("2020-01-01")))
    for k in Q:
        Q[k][cut:] = rng.uniform(1, 1e6, Q[k][cut:].shape)               # destroy everything dated 2020-01-01 or later
    b = S.data_check(Q, M, dates, E)
    assert a["bp_per_day"] == b["bp_per_day"] and a["pass"] in (True, False) and set(a["by_year_bp"]) == {2016, 2017, 2018, 2019}
    Pc, Mc, dc, ec = S.cut(P, M, dates, E, S.CHECK_END)
    assert dc[-1] <= pd.Timestamp("2019-12-31") and Pc["adj_close"].shape[0] == len(dc)


def test_held_out_refuses_without_a_recorded_passing_data_check(tmp_path, monkeypatch):
    with pytest.raises(SystemExit):
        S.require_data_check({})
    with pytest.raises(SystemExit):
        S.require_data_check({"data_check": {"pass": False}})
    S.require_data_check({"data_check": {"pass": True}})
    monkeypatch.setattr(DT, "DIR", tmp_path)                             # empty meta.json location: main must stop before loading any data
    with pytest.raises(SystemExit):
        S.main(["--held-out"])
    DT.meta_update(data_check={"pass": False})
    with pytest.raises(SystemExit):
        S.main(["--held-out"])
