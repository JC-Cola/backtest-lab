"""Study 21 (STUDY21_PLAN.md): sigma variants, unchanged default path, bootstrap determinism."""
import numpy as np
import pytest

import intraday as I
import study21_bands as S


def mv(n=80, seed=0):
    return np.abs(np.random.default_rng(seed).normal(0, 0.01, (n, 390)))


def test_live_is_14_day_mean():
    m = mv()
    np.testing.assert_allclose(S.sigma(m, 70, "live"), m[56:70].mean(0))


def test_plain_means():
    m = mv()
    for k, n in (("mean5", 5), ("mean7", 7), ("mean10", 10)):
        np.testing.assert_allclose(S.sigma(m, 70, k), m[70 - n:70].mean(0))


def test_ewm_weights_normalised_and_recent_heavier():
    const = np.full((80, 390), 0.02)
    for h in (2, 3, 5, 7, 10):
        np.testing.assert_allclose(S.sigma(const, 70, f"ewm_h{h}"), 0.02)          # weights sum to 1
    m = np.zeros((80, 390)); m[69] = 1.0                                           # only the newest session moves
    m2 = np.zeros((80, 390)); m2[10] = 1.0                                         # only an old one (age 59)
    assert S.sigma(m, 70, "ewm_h5")[0] > S.sigma(m2, 70, "ewm_h5")[0]
    w = 0.5 ** (np.arange(60)[::-1] / 2.0); w /= w.sum()
    np.testing.assert_allclose(S.sigma(m, 70, "ewm_h2")[0], w[-1])
    assert S.sigma(m, 70, "ewm_h2")[0] > S.sigma(m, 70, "ewm_h10")[0]              # shorter half-life weights newest more


def test_uses_only_prior_sessions():
    m = mv(); m2 = m.copy(); m2[70:] = 99.0
    for k in S.VARIANTS:
        np.testing.assert_array_equal(S.sigma(m, 70, k), S.sigma(m2, 70, k))


def test_median_ignores_single_shock_and_trim_drops_it():
    m = np.full((80, 390), 0.01); m[65] = 0.50                                     # one shock session in the 14-day window
    np.testing.assert_allclose(S.sigma(m, 70, "median14"), 0.01)
    np.testing.assert_allclose(S.sigma(m, 70, "trim14"), 0.01)
    assert S.sigma(m, 70, "live")[0] > 0.04
    m3 = np.full((80, 390), 0.01); m3[60:70, :] += np.arange(10)[:, None] * 0.001  # trim drops the session with the biggest mean only
    exp = np.delete(m3[56:70], 13, axis=0).mean(0)
    np.testing.assert_allclose(S.sigma(m3, 70, "trim14"), exp)


def test_unknown_key():
    with pytest.raises(KeyError):
        S.sigma(mv(), 70, "nope")


def synth_days(n=90, seed=3):
    rng = np.random.default_rng(seed)
    C = 100 * np.exp(np.cumsum(rng.normal(0, 0.0006, (n, 390)), axis=1) + np.cumsum(rng.normal(0, 0.004, n))[:, None])
    O = np.c_[C[:, :1], C[:, :-1]]
    H, L = np.maximum(O, C) * 1.0001, np.minimum(O, C) * 0.9999
    import pandas as pd
    return I.Days.from_arrays(pd.bdate_range("2020-01-02", periods=n), O, H, L, C, np.full((n, 390), 500.0), np.full(n, 389))


def test_default_path_unchanged():
    D = synth_days()
    live = lambda move, d: move[d - 14:d].mean(axis=0)
    for d in range(15, D.n, 7):
        a = I.noise_decisions(D, d, 14, 60)
        b = I.noise_decisions(D, d, 14, 60, sig_fn=live)
        assert a == b and a
    ref = I.noise_breakout(D, 14, 60)
    mine = S.breakout(D, "live", 15, D.n)
    for k in ref:
        np.testing.assert_array_equal(ref[k], mine[k])


def test_bootstrap_deterministic_and_sensible():
    x = np.random.default_rng(1).normal(0.0005, 0.005, 300)
    a, b = S.stationary_bootstrap_p(x, draws=500), S.stationary_bootstrap_p(x, draws=500)
    assert a == b
    assert 0 <= a[0] <= 1
    assert S.stationary_bootstrap_p(x + 0.01, draws=500)[0] < 0.05
    assert S.stationary_bootstrap_p(np.zeros(100) - 0.001 + np.random.default_rng(2).normal(0, 0.005, 100), draws=500)[0] > 0.5
