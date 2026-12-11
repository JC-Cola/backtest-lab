"""Global session markets (study 19's six) in the intraday self-learning search: frozen files, windows, costs, rotation, gate."""
import numpy as np
import pandas as pd
import pytest

import intraday as I
from iagent import bars5
from iagent import global_sessions as G
from iagent import platform as P
from iagent import shots as H
from iagent import spec as S
from iagent import universe as U
from iagent.loop import run
from iagent.memory import IMemory
from test_intraday import synth

SPEC = {"market": "SPY", "time": 60, "side": "long", "stop_bp": 25, "exit": {"type": "hold", "n": 30},
        "entry": [{"feature": "gap", "op": ">", "q": 20}]}


def long_days(n=1700, seed=5, start="2021-01-04"):
    dates, O, H_, L, C, V, last = synth(n, seed=seed)
    return I.Days.from_arrays(pd.bdate_range(start, periods=n), O, H_, L, C, V, last)


def test_constants_agree():
    assert U.GLOBAL == G.IDS == G.IDS19 + G.OVERNIGHT
    assert G.IDS19 == ["FTSE", "DAX", "N225", "EURUSD-L", "GBPUSD-L", "USDJPY-T"] and G.OVERNIGHT == ["US500-N", "USTECH-N"]
    assert H.K_PER_MONTH == 5


def test_cost_per_side_is_max_one_bp_or_half_the_search_spread():
    got = {k: round(G.cost_for(k) * 1e4, 3) for k in G.IDS}
    assert got == {"FTSE": 1.0, "DAX": 1.0, "N225": 1.245, "EURUSD-L": 1.0, "GBPUSD-L": 1.0, "USDJPY-T": 1.0,
                   "US500-N": 3.0, "USTECH-N": 3.0}                          # overnight: max(3 bp, 6 bp placeholder spread / 2)
    assert G.cost_for("SPY") == I.COST == G.cost_for("AAPL")


def test_global_market_windows_and_cost():
    m = P.Market("N225", long_days())
    d = m.D.dates
    assert d[m.search.stop - 1] <= pd.Timestamp("2023-07-27") < d[m.search.stop]
    assert d[m.holdout.start] >= pd.Timestamp("2023-07-28") and m.holdout.start == m.search.stop
    assert m.cost == pytest.approx(1.245e-4)
    us = P.Market("SPY", long_days())                                         # US names keep I.IS_END / I.OOS_START
    assert us.cost == I.COST and us.search.stop == 0 and us.holdout.start == 0 and us.holdout.stop == us.D.n


def test_held_out_window_stops_at_the_freeze_date():
    days = long_days(1900)                                                     # runs past 2026-11-30
    m = P.Market("FTSE", days)
    assert days.dates[m.holdout.stop - 1] <= pd.Timestamp(G.HELD_END) < days.dates[m.holdout.stop]
    ho = P.holdout_test(m, S_global("FTSE"), "x")
    assert ho["window"][1] <= G.HELD_END


def S_global(mk):
    return {**SPEC, "market": mk, "entry": [{"feature": "gap", "op": ">", "q": 20}]}


def test_trades_use_the_markets_cost_and_us_is_unchanged():
    D = long_days(300, start="2016-01-04")
    m = P.Market("SPY", D)
    plain = {**SPEC, "stop_bp": None}
    t_us = S.trades(plain, D, m.cube, m.th)
    t_g = S.trades({**plain, "market": "N225"}, D, m.cube, m.th)
    assert len(t_us["ret"]) == len(t_g["ret"]) > 0
    # same trades, only the cost differs: N225 pays 2 * (1.245 - 1) bp more per trade
    assert np.allclose(t_us["ret"] - t_g["ret"], 2 * (G.cost_for("N225") - I.COST), rtol=0, atol=1e-12)
    # US: bit-for-bit the engine's own net return (intraday._ret, 2 * I.COST)
    d, j = t_us["day"], t_us["exit_m"]
    assert np.array_equal(t_us["ret"], I._ret(1.0, D.P[d, 60], D.P[d, j]))


def test_us_score_identical_before_and_after_cost_threading():
    """Legacy path = what score/holdout_test computed before the change (I.COST everywhere); a US market must match it exactly."""
    D = long_days(1700, start="2016-01-04")
    m = P.Market("SPY", D)
    assert m.cost == I.COST
    sp = {**SPEC, "stop_bp": None}
    new = P.score(m, sp, [0.0, 0.01, -0.01])
    t = S.trades(sp, D, m.cube, m.th, m.search)
    ex = t["ret"] - t["dir"] * m.mu_min * (t["exit_m"] - t["entry_m"]).astype(float)
    r2 = P._daily(m.search.stop, t, ex - 2 * I.COST)
    assert new["status"] == "scored"
    assert new["fold_sharpes_2x"] == [round(I.sharpe(r2[f]), 3) for f in m.folds]
    assert P.robust_eval(m, sp)["fold_sharpes_2x"] == new["fold_sharpes_2x"]
    ho = P.holdout_test(m, sp, "x")
    th = S.trades(sp, D, m.cube, m.th, m.holdout)
    assert ho["sharpe_2x_cost"] == I.sharpe(P._daily(D.n, th, th["ret"] - 2 * I.COST)[m.holdout])
    old_n, I.N_SIMS = I.N_SIMS, P.HOLDOUT_SIMS
    try:
        legacy_p = I.coin_flip(D, th, I.SEED + __import__("zlib").crc32(b"iagentx") % 100000)["p_value"]   # default cost = I.COST
    finally:
        I.N_SIMS = old_n
    assert ho["p_coin_flip"] == legacy_p      # coin-flip p kept for information (p_value is the random-days p)


def test_global_2x_cost_sharpe_is_lower_with_higher_cost():
    D = long_days(start="2016-01-04")
    a, b = P.Market("SPY", D), P.Market("N225", D)
    ra, rb = P.robust_eval(a, S_global("SPY")), P.robust_eval(b, S_global("N225"))
    assert all(x >= y for x, y in zip(ra["fold_sharpes_2x"], rb["fold_sharpes_2x"])) and ra["fold_sharpes_2x"] != rb["fold_sharpes_2x"]


def test_score_never_touches_the_held_out_window():
    D = long_days()
    m = P.Market("DAX", D)
    sp = S_global("DAX")
    base = P.score(m, sp, [0.0, 0.01])
    D2 = long_days()
    D2.O[m.holdout], D2.H[m.holdout], D2.L[m.holdout], D2.C[m.holdout] = [x[m.holdout] * 3 for x in (D2.O, D2.H, D2.L, D2.C)]
    D2.P[m.holdout] *= 3
    m2 = P.Market("DAX", D2)
    assert P.score(m2, sp, [0.0, 0.01]) == base


def test_run_names_include_two_global_ids_and_rotate():
    uni = {"search": ["SPY", "QQQ"] + [f"S{i}" for i in range(10)], "lockbox": [], "ever_lockbox": [], "ranked": []}
    seen = set()
    for seed in range(40):
        n = U.run_names(uni, 6, seed)
        g = [x for x in n if x in U.GLOBAL]
        assert n[:2] == ["SPY", "QQQ"] and len(g) == 2 and len(set(n)) == len(n) == 10
        seen |= set(g)
    assert seen == set(U.active_global()) and not seen & set(G.OVERNIGHT) - set(U.active_global())   # every ACTIVE global market gets its turn
    assert U.run_names(uni, 6, 3) == U.run_names(uni, 6, 3)                  # seeded
    assert U.run_names(U.default(), 6, 1)[:2] == ["SPY", "QQQ"]              # default universe still works


def test_universe_refresh_keeps_global_out_of_the_stored_lists_but_run_names_adds_them():
    u = U.select({f"S{i:02d}": {"price": 50.0, "median_dollar_volume": 1e9 - i, "sessions": 250} for i in range(60)},
                 __import__("datetime").date(2026, 12, 1))
    assert not set(U.GLOBAL) & (set(u["search"]) | set(u["lockbox"]))        # never from the Yahoo scan, never prefetched
    assert sum(x in U.GLOBAL for x in U.run_names(u, 6, 0)) == 2


def test_load_days_reads_the_frozen_global_file(tmp_path, monkeypatch):
    idx = pd.DatetimeIndex([pd.Timestamp(d) + pd.Timedelta(minutes=570 + k) for d in ("2024-01-02", "2024-01-03") for k in range(390)]
                           ).tz_localize("America/New_York")
    px = np.linspace(100, 101, len(idx)).astype("float32")
    df = pd.DataFrame({"open": px, "high": px + 1, "low": px - 1, "close": px, "volume": np.zeros(len(idx), "float32")}, index=idx)
    monkeypatch.setattr(G, "DIR", tmp_path)
    df.to_pickle(G.path("FTSE"), compression="gzip")
    D = bars5.load_days("FTSE")
    assert D.n == 2 and D.last[0] == 389 and D.P.shape == (2, 391)
    with pytest.raises(FileNotFoundError):
        bars5.load_days("DAX")                                               # missing file: the loop skips it


def test_real_frozen_files_load_and_features_survive_zero_volume():
    for mid in G.IDS:
        p = G.path(mid)
        if not p.exists():
            pytest.skip("frozen files not present")
        df = G.load_frame(mid)
        assert str(df.index.tz) == "America/New_York" and df.dtypes.eq("float32").all()
        assert (df.index.hour * 60 + df.index.minute).min() == 570 and df.index.is_monotonic_increasing
    m = P.Market("USDJPY-T")                                                   # real data, FX tick volume
    assert m.search.stop > 400 and m.holdout.stop - m.holdout.start > 500
    assert np.isfinite(m.cube).any() and not np.isinf(m.cube).any()


def test_verdict_benchmark_of_a_global_idea_is_its_own_buy_hold(tmp_path, monkeypatch):
    monkeypatch.setattr(IMemory, "prior_window_pvalues", lambda self: [])
    nolock = {"ok": True, "n_names": 0, "note": "global market: no lockbox"}
    ho = lambda **k: {"p_value": 0.001, "sharpe": 1.0, "sharpe_2x_cost": 0.8, "trades": 90, "lockbox": nolock, **k}
    base = {"market": "DAX", "time": 60, "side": "long", "stop_bp": None, "exit": {"type": "hold", "n": 60},
            "entry": [{"feature": "gap", "op": ">", "q": 50}]}
    S.register_markets(U.GLOBAL)
    try:
        # spy_bh_sharpe is set high on purpose: a global idea must ignore it and use its own benchmark
        recs = [(base, ho(own_bh_sharpe=0.5, spy_bh_sharpe=9.0)), (base | {"time": 90}, ho(own_bh_sharpe=0.9, spy_bh_sharpe=0.0)),
                (base | {"time": 120}, ho(spy_bh_sharpe=0.0))]
        m = IMemory(tmp_path)
        for sp, h in recs:
            m.add({"hash": S.spec_hash(sp), "spec": sp, "status": "scored", "reward": 0.0, "holdout": h})
        m.band = 99.0                                                        # the SPY/QQQ noise band must not apply either
        v = {x["n"]: x for x in m.holdout_verdicts()}
        assert v[1]["pass"] and v[1]["bench"] == 0.5 and v[1]["lockbox_ok"]
        assert not v[2]["pass"] and v[2]["bench"] == 0.9                     # 0.8 does not beat its own buy-and-hold
        assert not v[3]["pass"] and v[3]["bench"] is None                    # no own benchmark recorded: fail closed
    finally:
        S.register_markets([])


def test_global_extra_records_own_benchmark_and_no_lockbox():
    m = P.Market("GBPUSD-L", long_days())
    x = P.global_extra(m)
    assert x["own_bh_sharpe"] == P.spy_buy_hold_sharpe(m)
    assert x["lockbox"] == {"ok": True, "n_names": 0, "note": "global market: no lockbox"}


def test_loop_scores_global_specs_without_touching_held_out(tmp_path, monkeypatch):
    uni = {"search": ["SPY", "QQQ"], "lockbox": [], "ever_lockbox": [], "ranked": []}
    days = {"SPY": long_days(seed=1, start="2016-01-04"), "FTSE": long_days(seed=2)}
    monkeypatch.setattr(IMemory, "prior_window_pvalues", lambda self: [])
    try:
        mem = run(rounds=2, per_round=30, quiet=True, mem_root=tmp_path, days=days, universe=uni, markets=["SPY", "FTSE"],
                  spend=False)
        assert {t["spec"]["market"] for t in mem.trials} == {"SPY", "FTSE"}
        assert all("holdout" not in t for t in mem.trials)                   # spend=False: held-out never touched
        assert any(t["spec"]["market"] == "FTSE" and t.get("status") == "scored" for t in mem.trials)
    finally:
        S.register_markets([])


# ---------------------------------------------------------------- overnight markets (study 22): skipped until their files are frozen
def test_overnight_markets_are_registered_with_window_cost_and_no_lockbox():
    assert G.is_global("US500-N") and G.is_global("USTECH-N") and not G.is_global("SPY")
    assert G.cost_for("US500-N") == pytest.approx(3e-4) and G.cost_for("USTECH-N") == pytest.approx(3e-4)
    m = P.Market("USTECH-N", long_days())
    d = m.D.dates
    assert d[m.search.stop - 1] <= pd.Timestamp("2023-07-27") < d[m.search.stop] and m.cost == pytest.approx(3e-4)
    assert d[m.holdout.start] >= pd.Timestamp("2023-07-28")
    assert P.global_extra(m)["lockbox"]["n_names"] == 0                          # own buy-and-hold benchmark, no lockbox
    from iagent import shots as H
    assert H.K_PER_MONTH == 5                                                    # shared budget unchanged


def test_measured_spread_sidecar_sets_the_overnight_cost(tmp_path, monkeypatch):
    monkeypatch.setattr(G, "DIR", tmp_path)
    (tmp_path / "US500-N.json").write_text('{"search_median_spread_bp": 9.0, "sessions": 10}')
    (tmp_path / "USTECH-N.json").write_text('{"search_median_spread_bp": 2.0, "sessions": 10}')
    assert G.cost_for("US500-N") == pytest.approx(4.5e-4) and G.cost_for("USTECH-N") == pytest.approx(3e-4)   # floor 3 bp
    assert G.cost_for("FTSE") == pytest.approx(1e-4)                                                          # untouched


def test_missing_frozen_overnight_files_are_skipped_not_counted(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(G, "DIR", tmp_path)                                      # no frozen file anywhere
    assert G.available_ids() == [] and U.active_global() == []
    uni = {"search": ["SPY", "QQQ"], "lockbox": [], "ever_lockbox": [], "ranked": []}
    assert U.run_names(uni, 6, 1) == ["SPY", "QQQ"]                              # nothing to draw: no crash, no global names
    days = {"SPY": long_days(260, seed=1, start="2022-01-03"), "QQQ": long_days(260, seed=2, start="2022-01-03")}
    # days=None path with explicit markets: the overnight ones are skipped with a log line and never become trials
    monkeypatch.setattr(bars5, "load_days", lambda sym, download=False: days[sym] if sym in days else G.load_frame(sym))
    mem = run(rounds=1, per_round=3, markets=["SPY", "QQQ", "US500-N", "USTECH-N"], mem_root=tmp_path / "mem", universe=uni, spend=False,
              proposer="evolution")
    out = capsys.readouterr().out
    assert "skipping US500-N this run: no frozen session file yet" in out and "skipping USTECH-N this run" in out
    assert all(t["spec"]["market"] in ("SPY", "QQQ") for t in mem.trials if t.get("spec"))
    with pytest.raises(FileNotFoundError):
        bars5.load_days("US500-N")


def test_overnight_files_join_the_rotation_once_frozen(tmp_path, monkeypatch):
    monkeypatch.setattr(G, "DIR", tmp_path)
    for k in ("FTSE", "US500-N"):
        G.path(k).write_bytes(b"x")
    assert U.active_global() == ["FTSE", "US500-N"]
    uni = {"search": ["SPY", "QQQ"], "lockbox": [], "ever_lockbox": [], "ranked": []}
    assert set(U.run_names(uni, 6, 2)) == {"SPY", "QQQ", "FTSE", "US500-N"}


def test_freeze_overnight_file_has_the_format_the_loader_reads(tmp_path):
    import study22_data as D22
    from datetime import date
    from test_study22 import synth_frames, trading, HOL
    days = trading(date(2022, 11, 1), date(2022, 11, 14))   # inside the agent's search window
    bid, ask = synth_frames(days, seed=2, spread=0.04)
    out = tmp_path / "US500-N.pkl.gz"
    r = G.build_overnight("US500-N", bid, ask, out=out, holidays=HOL)
    assert r["sessions"] == len(days) and (tmp_path / "US500-N.json").exists()
    df = pd.read_pickle(out)
    assert str(df.index.tz) == "America/New_York" and df.dtypes.eq("float32").all() and df.index.is_monotonic_increasing
    assert (df.index.hour * 60 + df.index.minute).min() == 570 and len(df) == len(days) * 390          # 390 minutes on the 09:30 grid
    D = I.Days.from_frame(df)
    assert D.n == len(days) and D.last[0] == 389 and D.P.shape == (len(days), 391)
    first = D22.build_sessions(bid, ask, days[0], days[-1], HOL)[0]
    assert D.O[0, 0] == pytest.approx(first.bO[0, 0], rel=1e-6) and D.O[0, 300] == pytest.approx(first.bO[0, 300], rel=1e-6)   # BID bars
    assert r["search_median_spread_bp"] == pytest.approx(4.0, abs=0.2)                                  # 0.04 / 100 = 4 bp full spread
