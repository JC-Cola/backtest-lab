"""Sanity tests for the known-answer audit (src/audit_known.py). Quick: a few synthetic paths, small simulation counts."""
import random

import numpy as np
import pytest

import audit_extra as X
import audit_known as K
import audit_synth as A
from iagent import platform as P
from iagent import spec as S


@pytest.fixture(autouse=True)
def _cfg(monkeypatch):
    K.CFG.update(sims=1500, boot=500)
    monkeypatch.setattr(P, "HOLDOUT_SIMS", 1500)


def test_cost_and_fill_arithmetic():
    rows = X.cost_check()
    bad = [r for r in rows if not r["ok"]]
    assert not bad, bad


def test_synthetic_path_is_valid_and_zero_edge_p_roughly_uniform():
    ps_cf, ps_rd = [], []
    for seed in range(4):
        m = P.Market("QQQ", A.synth_days(300 + seed))
        rng, n = random.Random(seed), 0
        while n < 8:
            s = S.canonical(S.random_spec(rng, None, "QQQ"))
            if any(c["feature"] in A.MORNING_SIGNED for c in s["entry"]) or P.precheck(m, s) is not None:
                continue      # morning-path features are excluded: the coin-flip null is known to be biased for them (see audit)
            r = K.eval_spec(m, s, f"t{seed}{n}")
            ps_cf.append(r["p_cf"]); ps_rd.append(r["p_rd"])
            n += 1
    for ps in (ps_cf, ps_rd):
        assert 0.3 < np.mean(ps) < 0.7
        assert np.mean(np.array(ps) < 0.05) < 0.2


def test_huge_planted_edge_is_detected():
    on, idm = A.qqq_drift()
    spec = A.PLANT_SPEC_PRIOR
    cal = A.calibrate(lambda k: A.synth_days(500 + k, on_mu=on, id_mu=idm), spec, 3)
    a, delta = A.a_for_sharpe(4.0, cal)
    assert delta > 0
    D0 = A.synth_days(77, on_mu=on, id_mu=idm)
    Dp = A.plant(D0, A.feature_mask(D0, spec), a)
    r = K.eval_spec(P.Market("QQQ", Dp), spec, "huge")
    assert r["sh"] > 2.5 and r["sh2"] > 2.5
    assert r["p_rd"] < 0.01 and r["p_boot"] < 0.01


def test_calibration_hits_target_sharpe():
    on, idm = A.qqq_drift()
    spec = A.PLANT_SPEC_PRIOR
    cal = A.calibrate(lambda k: A.synth_days(600 + k, on_mu=on, id_mu=idm), spec, 4)
    a, _ = A.a_for_sharpe(1.0, cal)
    sh = []
    for k in range(4):
        D0 = A.synth_days(650 + k, on_mu=on, id_mu=idm)
        r, _, _ = A.strat_daily(A.plant(D0, A.feature_mask(D0, spec), a), spec)
        sh.append(P.I.sharpe(r))
    assert 0.5 < np.mean(sh) < 1.5


def test_min_detectable_interpolation_and_bh_verdict():
    assert K.mds([(0.5, 0.2), (1.0, 0.6), (1.5, 1.0)]) == 1.25
    assert K.mds([(0.5, 0.2), (1.0, 0.3)]) is None
    v = K.verdict_intraday(1e-6, 1.0, 0.8, 0.44, [0.5] * 47)
    assert v["pass"] and not K.verdict_intraday(0.5, 1.0, 0.8, 0.44, [0.5] * 47)["pass"]
