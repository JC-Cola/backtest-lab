"""Study 23 (STUDY23_PLAN.md): overlay simulator on hand-built paths; reproduces ftmo.simulate when no overlay is on."""
import numpy as np
import pytest

import ftmo
import intraday as I
import study23 as S


def toy(mark_rows, low_rows=None, pabs=1.0, exit_cost=1e-4):
    mark = np.array(mark_rows, float)
    low = mark if low_rows is None else np.array(low_rows, float)
    pa = np.full(mark.shape, pabs) if np.isscalar(pabs) else np.array(pabs, float)
    return S.from_arrays(mark, low, pa, exit_cost)


def run(P, L, start=0, **kw):
    res, days = S.simulate(P, [start], L, **kw)
    return int(res[0]), int(days[0])


def test_stop_fill_at_level_and_flat_after():
    # day 0 at 1x: opens flat, bar 2 low -0.03 but the bar opens at -0.01 (so fills at the level), then recovers to +0.02
    P = toy([[0, -0.01, -0.01, 0.0, 0.02]], [[0, -0.01, -0.03, 0.0, 0.02]])
    xf, xl = S.day_outcome(P, np.array([0]), np.array([1.0]), np.array([2.0]), 0.02)   # thr = -0.02/2 = -0.01: at the open of bar 1 (gap-through)
    assert xf[0] == pytest.approx(-0.01 - 1e-4) and xl[0] == xf[0]
    P = toy([[0, -0.005, -0.005, 0.0, 0.02]], [[0, -0.005, -0.03, 0.0, 0.02]])
    xf, xl = S.day_outcome(P, np.array([0]), np.array([1.0]), np.array([2.0]), 0.04)   # thr = -0.02 hit inside bar 2 -> fills at the level
    assert xf[0] == pytest.approx(-0.02 - 1e-4) and xl[0] == xf[0]          # stays flat: the later recovery is not taken
    xf, xl = S.day_outcome(P, np.array([0]), np.array([1.0]), np.array([2.0]), None)
    assert xf[0] == pytest.approx(0.02) and xl[0] == pytest.approx(-0.03)


def test_stop_gap_through_fills_at_open():
    P = toy([[0, 0, -0.05, -0.05, -0.05]], [[0, 0, -0.05, -0.05, -0.05]])
    xf, _ = S.day_outcome(P, np.array([0]), np.array([1.0]), np.array([2.0]), 0.04)     # thr -0.02; bar 2 opens at -0.05
    assert xf[0] == pytest.approx(-0.05 - 1e-4)


def test_stop_threshold_scales_with_day_start_equity_and_size():
    P = toy([[0, -0.01, -0.03, -0.03]], [[0, -0.01, -0.03, -0.03]])
    # lower equity and bigger size make the same price path hit the stop earlier/harder; here size 1: thr = -0.03/(1*1) -> exactly at -0.03
    xf, _ = S.day_outcome(P, np.array([0]), np.array([1.0]), np.array([1.0]), 0.03)
    assert xf[0] == pytest.approx(-0.03 - 1e-4)
    xf, _ = S.day_outcome(P, np.array([0]), np.array([0.5]), np.array([1.0]), 0.03)     # thr = -0.06: never hit
    assert xf[0] == pytest.approx(-0.03)


def test_floor_dip_and_recover_fails_daily_loss():
    # +1x*L=10: day dips -0.6% (x10 = -6% of equity, past the 5% floor) and closes up 1%
    P = toy([[0, -0.006, 0.01]], [[0, -0.006, 0.01]])
    assert run(P, 10) == (S.FAIL_D, 1)
    assert run(P, 4)[0] != S.FAIL_D          # -2.4% is fine
    # a stop at 4% saves it when the bar trades down through the level: filled at -0.4% x 10 = -4% (+ cost), not a daily-loss fail
    P2 = toy([[0, -0.002, 0.01]], [[0, -0.006, 0.01]])
    assert run(P2, 10)[0] == S.FAIL_D and run(P2, 10, stop=0.04)[0] != S.FAIL_D


def test_max_loss_floor_after_losses():
    # 3 days of -3.5% at L=1 within the 5% daily limit: equity .965, .931, .899 <= .90 -> max-loss fail on day 3
    P = toy([[0, -0.035]] * 3)
    assert run(P, 1) == (S.FAIL_M, 3)


def test_size_multipliers():
    tg = (0.10, 0.05)
    f = lambda eq, ph, **kw: float(S.size_for(np.array([eq]), np.array([ph]), 4.0, kw.get("coast", False), kw.get("guard", False), kw.get("p2", 1.0), tg)[0])
    assert f(1.0, 0) == 4.0
    assert f(1.079, 0, coast=True) == 4.0 and f(1.081, 0, coast=True) == 2.0           # within 2% of the +10% target
    assert f(1.029, 1, coast=True) == 4.0 and f(1.031, 1, coast=True) == 2.0           # phase 2 target is +5%
    assert f(0.949, 0, guard=True) == 2.0 and f(0.951, 0, guard=True) == 4.0
    assert f(1.0, 1, p2=0.75) == 3.0 and f(1.0, 0, p2=0.75) == 4.0
    assert f(1.04, 1, coast=True, p2=0.75) == 1.5


def test_phase2_resets_equity_and_min_days():
    # +6% per day at 1x: phase 1 needs 4 traded days (eq 1.26 >= 1.10 on day 2 but the minimum is 4), phase 2 starts fresh at 1.0 and also needs 4
    P = toy([[0, 0.06]] * 12)
    assert run(P, 1) == (S.PASS, 8)
    # without the minimum phase 2 would not be reset: day 2 would already carry >1.15; the reset shows in the 8 days above (4 + 4)
    P = toy([[0, 0.0]] * 4 + [[0, 0.12]] + [[0, 0.0]] * 8)
    assert run(P, 1) == (S.UNF, 13)         # +12% on day 5 passes phase 1 only; phase 2 then runs out of data


def test_unfinished_when_data_ends_and_250_day_cap():
    P = toy([[0, 0.001]] * 5)
    assert run(P, 1) == (S.UNF, 5)
    P = toy([[0, 0.0001]] * 300)
    assert run(P, 1) == (S.UNF, 250)


def test_no_overlay_reproduces_ftmo_simulate():
    rng = np.random.default_rng(3)
    n = 600
    final = rng.normal(0.0004, 0.006, n)
    final[rng.random(n) < 0.2] = 0.0
    low = np.minimum(final, 0) - np.abs(rng.normal(0, 0.004, n))
    mark = np.stack([np.zeros(n), final], 1)
    lowb = np.stack([np.zeros(n), low], 1)
    P = S.from_arrays(mark, lowb, np.ones((n, 2)), 1e-4)
    assert np.allclose(P.final, final) and np.allclose(P.low, np.minimum(low, 0))
    starts = np.arange(0, n - 20, 7)
    for L in (1, 2, 4, 6, 10, 15):
        res, days = S.simulate(P, starts, L)
        for s, r, d in zip(starts, res, days):
            ref = ftmo.simulate(P.final, P.low, int(s), L)
            code = {"passed": S.PASS, "failed (daily loss)": S.FAIL_D, "failed (max loss)": S.FAIL_M, "unfinished": S.UNF}[ref[0]]
            assert (code, d) == (code, ref[1]) and r == code


def test_symbol_paths_costs_and_low():
    class FakeD:
        n = 1
        P = np.full((1, 391), 100.0)
        L = np.full((1, 390), 100.0)
        H = np.full((1, 390), 100.0)
    D = FakeD()
    D.P[0, 5:] = 101.0
    D.L[0, 3:5] = 99.0                                   # a dip inside the held bars
    t = {"day": np.array([0]), "entry_m": np.array([2]), "exit_m": np.array([10]), "dir": np.array([1.0]),
         "ret": np.array([0.01 - 2 * I.COST])}
    m1, lo1, pa1 = S.symbol_paths(D, t, 1)
    m2, lo2, _ = S.symbol_paths(D, t, 2)
    assert m1[0, 390] == pytest.approx(0.01 - 2 * I.COST) and m2[0, 390] == pytest.approx(0.01 - 4 * I.COST)
    assert lo1[0, 3] == pytest.approx(-0.01 - I.COST) and m1[0, 6] == pytest.approx(0.01 - I.COST)
    assert pa1[0, 2:10].sum() == 8 and pa1[0, 10:].sum() == 0
    P = S.build_paths([(D, t)], 2)
    assert P.low[0] == pytest.approx(-0.01 - 2 * I.COST) and P.exit_cost == pytest.approx(2 * I.COST)


def test_bootstrap_is_deterministic_and_detects_gain():
    d = np.r_[np.ones(60), np.zeros(240)]
    p1, obs, ci = S.block_bootstrap_p(d, draws=2000)
    p2, *_ = S.block_bootstrap_p(d, draws=2000)
    assert p1 == p2 and obs == pytest.approx(0.2) and ci[0] < 0.2 < ci[1]
    assert S.block_bootstrap_p(d, draws=2000)[0] < 0.05
    assert S.block_bootstrap_p(np.zeros(100), draws=500)[0] > 0.9


def test_choice_tiebreak():
    rows = [dict(L=4, P60=.3, P250=.5), dict(L=3, P60=.3, P250=.5), dict(L=2, P60=.2, P250=.9), dict(L=5, P60=.3, P250=.4)]
    assert S.choose(rows)["L"] == 3
    assert len(S.overlays()) == 192
