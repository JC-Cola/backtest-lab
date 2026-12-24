"""Study 38: the vectorized simulator equals ftmo.simulate, the no-edge series has zero mean, size choice and pay gate."""
import numpy as np
import pytest

import ftmo
import study38_ftmo_size as S

CODES = {"passed": S.PASSED, "failed (daily loss)": S.DAILY, "failed (max loss)": S.MAXLOSS, "unfinished": S.UNFINISHED}


@pytest.mark.parametrize("drift,vol", [(0.002, 0.008), (0.0, 0.015), (0.001, 0.002), (-0.001, 0.01)])
def test_vectorized_matches_ftmo_simulate(monkeypatch, drift, vol):
    monkeypatch.setattr(ftmo, "MAX_DAYS", 10_000)
    rng = np.random.default_rng(7)
    n, h = 300, 400
    final = drift + vol * rng.standard_normal((n, h))
    final[rng.random((n, h)) < 0.6] = 0.0                       # many idle days, so the 4-day minimum matters
    low = np.minimum(final, 0) - vol * np.abs(rng.standard_normal((n, h))) * (final != 0)
    seen = set()
    for lev in (1, 2.5, 6, 30):
        status, days = S.simulate_paths(final, low, final != 0, lev)
        for i in range(n):
            res, d = ftmo.simulate(final[i], low[i], 0, lev)
            assert (status[i], days[i]) == (CODES[res], d)
            seen.add(res)
    assert len(seen) >= 3


def test_four_trading_days_per_phase():
    final = np.zeros((1, 20))
    final[0, :8] = 0.2
    status, days = S.simulate_paths(final, np.zeros((1, 20)), final != 0, 1)
    assert status[0] == S.PASSED and days[0] == 8


def test_no_edge_mean_is_zero_and_low_not_above_close():
    rng = np.random.default_rng(3)
    final = 0.001 + 0.01 * rng.standard_normal(500)
    low = np.minimum(final, 0) - 0.002
    f, lo = S.no_edge(final, low)
    assert f.mean() == pytest.approx(0, abs=1e-15)
    assert lo == pytest.approx(low - final.mean()) and (lo <= f + 1e-15).all()


def test_block_indices_circular_blocks_and_reproducible():
    idx = S.block_indices(50, attempts=10, horizon=45, block=20, seed=1)
    assert idx.shape == (10, 45) and idx.min() >= 0 and idx.max() < 50
    assert (np.diff(idx[:, :20], axis=1) % 50 == 1).all()
    assert (idx == S.block_indices(50, attempts=10, horizon=45, block=20, seed=1)).all()


def test_size_choice_tie_goes_to_smaller():
    assert S.choose_size({1: 0.40, 1.5: 0.595, 2: 0.60, 3: 0.55}) == 1.5
    assert S.choose_size({1: 0.59, 2: 0.60}) == 1                   # exactly 1 point is a tie
    assert S.choose_size({1: 0.589, 2: 0.60}) == 2


def test_pay_gate():
    assert S.pay_gate(0.50, 0.35)["met"]
    assert S.pay_gate(0.499, 0.20) == {"pass_at_least_50": False, "beats_no_edge_by_15": True, "met": False}
    assert S.pay_gate(0.70, 0.56) == {"pass_at_least_50": True, "beats_no_edge_by_15": False, "met": False}
