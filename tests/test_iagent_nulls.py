"""Random-days held-out null: calibration, power on a planted day-selection edge, verdict wiring, sidecar fallback."""
import json
import random

import numpy as np
import pytest

import audit_synth as A
from iagent import nulls
from iagent import platform as P
from iagent import spec as S
from iagent.memory import IMemory, RESCORE_FILE
from test_iagent_shots import mem_with, rec, spec

CLOSE_SHORT = {"market": "QQQ", "time": 210, "side": "short", "entry": [{"feature": "rv_5d", "op": ">", "q": 60}],
               "exit": {"type": "close"}, "stop_bp": None}


def test_no_edge_short_hold_to_close_p_not_concentrated_at_ends():
    ps = []
    for seed in range(10):
        m = P.Market("QQQ", A.synth_days(900 + seed))
        t = S.trades(CLOSE_SHORT, m.D, m.cube, m.th, m.holdout)
        assert len(t["ret"]) > 20
        ps.append(nulls.random_days_p(m, CLOSE_SHORT, t, 1000, 7 + seed))
    ps = np.array(ps)
    assert np.mean(ps < 0.05) <= 0.2 and np.mean(ps > 0.95) <= 0.3 and 0.2 < ps.mean() < 0.8


def test_planted_day_selection_edge_is_detected():
    on, idm = A.qqq_drift()
    sp = A.PLANT_SPEC_PRIOR
    cal = A.calibrate(lambda k: A.synth_days(500 + k, on_mu=on, id_mu=idm), sp, 3)
    a, _ = A.a_for_sharpe(2.0, cal)
    D0 = A.synth_days(78, on_mu=on, id_mu=idm)
    m = P.Market("QQQ", A.plant(D0, A.feature_mask(D0, sp), a))
    t = S.trades(sp, m.D, m.cube, m.th, m.holdout)
    assert nulls.random_days_p(m, sp, t, 2000, 3) < 0.01


def test_holdout_test_records_null_and_both_p(monkeypatch):
    monkeypatch.setattr(P, "HOLDOUT_SIMS", 500)
    m = P.Market("QQQ", A.synth_days(321))
    ho = P.holdout_test(m, A.PLANT_SPEC_PRIOR, "abc")
    assert ho["null"] == "random_days_v1" and 0 < ho["p_value"] <= 1 and 0 < ho["p_coin_flip"] <= 1
    t = S.trades(A.PLANT_SPEC_PRIOR, m.D, m.cube, m.th, m.holdout)
    assert ho["p_value"] == nulls.random_days_p(m, A.PLANT_SPEC_PRIOR, t, 500, nulls.seed_for("abc"))


def _mem(tmp_path, monkeypatch, ho_extra):
    monkeypatch.setattr(IMemory, "prior_window_pvalues", lambda self: [0.5] * 5)
    base = {"sharpe": 1.0, "sharpe_2x_cost": 0.9, "lockbox": {"ok": True}}
    m = mem_with(tmp_path, [rec(spec(time=30 * (i + 1)), holdout=base | e) for i, e in enumerate(ho_extra)])
    m.band = 0.1
    return m


def test_verdict_uses_random_days_p_not_coin_flip(tmp_path, monkeypatch):
    m = _mem(tmp_path, monkeypatch, [
        {"p_value": 0.0001, "null": "random_days_v1", "p_coin_flip": 0.9},      # new record: p_value is the random-days p
        {"p_value": 0.9, "null": "random_days_v1", "p_coin_flip": 0.0001}])
    v = {x["n"]: x for x in m.holdout_verdicts()}
    assert v[1]["stat_pass"] and v[1]["pass"] and v[1]["null"] == "random_days_v1"
    assert not v[2]["stat_pass"]                                                # tiny coin-flip p does not help


def test_sidecar_fallback(tmp_path, monkeypatch):
    m = _mem(tmp_path, monkeypatch, [{"p_value": 0.0001}, {"p_value": 0.0001}, {"p_value": 0.0001}, {"p_value": 0.0001}])
    assert m.holdout_verdicts()[0]["null"] == "coin_flip_legacy" and m.holdout_verdicts()[0]["stat_pass"]
    h = [t["hash"] for t in m.trials]
    (tmp_path / RESCORE_FILE).write_text(json.dumps({
        h[0]: {"p_random_days": 0.8, "null": "random_days_v1"}, h[1]: {"p_random_days": None, "null": "random_days_v1"},
        h[2]: {"p_random_days": 0.0001, "null": "random_days_v1"}}))
    v = {x["n"]: x for x in m.holdout_verdicts()}
    assert not v[1]["stat_pass"] and v[1]["p"] == 0.8                           # old coin-flip p was tiny, sidecar p is not
    assert not v[2]["stat_pass"] and v[2]["p"] == 1.0                           # no local data -> fail closed
    assert v[3]["stat_pass"] and v[3]["null"] == "random_days_v1"
    m.trials[3]["holdout"]["p_random_days"] = 0.7                               # a record's own field beats the sidecar
    assert {x["n"]: x for x in m.holdout_verdicts()}[4]["p"] == 0.7
