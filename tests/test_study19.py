"""Study 19 (STUDY19_PLAN.md): session windows incl. DST, opening range, cost model, Noise equivalence, bi5 parsing."""
import lzma
from datetime import date

import numpy as np
import pandas as pd
import pytest

import global_data as G
import intraday
import study19 as S19


def test_session_bounds_dst():
    # London: GMT in winter, BST in summer
    s, e = S19.session_bounds_utc(date(2024, 1, 15), "Europe/London", (8, 0), (16, 30))
    assert (s.hour, e.hour, e.minute) == (8, 16, 30)
    s, e = S19.session_bounds_utc(date(2024, 7, 15), "Europe/London", (8, 0), (16, 30))
    assert (s.hour, e.hour) == (7, 15)
    # Berlin: CET / CEST
    assert S19.session_bounds_utc(date(2024, 1, 15), "Europe/Berlin", (9, 0), (17, 30))[0].hour == 8
    assert S19.session_bounds_utc(date(2024, 7, 15), "Europe/Berlin", (9, 0), (17, 30))[0].hour == 7
    # Tokyo: no DST, 09:00 JST = 00:00 UTC; 510 vs 390 minute windows
    s, e = S19.session_bounds_utc(date(2024, 7, 15), "Asia/Tokyo", (9, 0), (15, 30))
    assert s.hour == 0 and (e - s) == pd.Timedelta(minutes=390)
    # transition week: US/EU DST dates differ, session stays anchored to local time
    assert S19.session_bounds_utc(date(2024, 3, 29), "Europe/London", (8, 0), (16, 30))[0].hour == 8   # before BST (31 Mar)
    assert S19.session_bounds_utc(date(2024, 4, 1), "Europe/London", (8, 0), (16, 30))[0].hour == 7
    # pre-window
    s, _ = S19.session_bounds_utc(date(2024, 1, 15), "Europe/London", (8, 0), (16, 30), 480)
    assert s.hour == 0


def _synthetic(n=40, W=390, seed=1):
    rng = np.random.default_rng(seed)
    C = 100 * np.exp(np.cumsum(rng.normal(0, 3e-4, (n, W)), axis=1)) * np.cumprod(1 + rng.normal(0, 3e-3, n))[:, None]
    O = np.concatenate([C[:, :1], C[:, :-1]], axis=1)
    H, L = np.maximum(O, C) * 1.0002, np.minimum(O, C) * 0.9998
    V = rng.integers(1, 100, (n, W)).astype(float)
    return pd.date_range("2024-01-01", periods=n, freq="B"), O, H, L, C, V


def test_noise_matches_intraday_noise_decisions():
    dates, O, H, L, C, V = _synthetic()
    D = intraday.Days.from_arrays(dates, O, H, L, C, V, np.full(len(dates), 389))
    S = S19.Sess.from_arrays(dates, O, H, L, C, V)
    assert S19.noise_checks(390) == intraday.noise_checks(60)
    for d in (15, 25, 39):
        a = S19.noise_decisions(S, d, 14, 60)
        b = intraday.noise_decisions(D, d, 14, 60)
        assert [x[0] for x in a] == [x[0] for x in b]
        for x, y in zip(a, b):
            assert x[1] == y[1] and x[2:] == pytest.approx(y[2:])
    # trades equal the repo's (day, entry, exit, dir)
    t = S19.noise_trades(S)
    u = intraday.noise_breakout(D, 14, 60)
    keep = u["day"] >= 15                    # the repo starts at lookback + 1; study 19 starts at lookback (14 prior sessions exist)
    t = {k: v[t["day"] >= 15] for k, v in t.items()}
    assert list(t["day"]) == list(u["day"][keep].astype(int))
    assert list(t["entry_m"]) == list(u["entry_m"][keep].astype(int)) and list(t["exit_m"]) == list(u["exit_m"][keep].astype(int))


def test_checks_for_510_minute_session():
    assert S19.noise_checks(510) == [29, 89, 149, 209, 269, 329, 389, 449]


def test_opening_range_and_orb():
    n, W = 2, 60
    O = np.full((n, W), 100.0); C = O.copy(); H = O + 1; L = O - 1; V = np.ones((n, W))
    C[0, 40] = 103; H[0, 40] = 103     # day 0 breaks up at bar 40
    C[1, 35] = 95; L[1, 35] = 95       # day 1 breaks down at bar 35
    S = S19.Sess.from_arrays(pd.date_range("2024-01-01", periods=n, freq="B"), O, H, L, C, V)
    assert S19.opening_range(S, 0, 30) == (101.0, 99.0)
    t = S19.orb_trades(S, 30, 10)
    assert list(t["day"]) == [0, 1] and list(t["entry_m"]) == [41, 36] and list(t["exit_m"]) == [60, 60] and list(t["dir"]) == [1, -1]
    # a break inside the last `tail` minutes is ignored
    C2 = O.copy(); C2[0, 55] = 110
    S2 = S19.Sess.from_arrays(S.dates, O, H, L, C2, V)
    assert len(S19.orb_trades(S2, 30, 10)["day"]) == 0


def test_asian_range_trades():
    n, W = 1, 510
    O = np.full((n, W), 1.0); C = O.copy(); H = O + 0.001; L = O - 0.001; V = np.ones((n, W))
    C[0, 100] = 1.01
    S = S19.Sess.from_arrays(pd.date_range("2024-01-01", periods=1), O, H, L, C, V, np.array([1.002]), np.array([0.998]))
    t = S19.asian_trades(S)
    assert list(t["entry_m"]) == [101] and list(t["exit_m"]) == [480] and list(t["dir"]) == [1]
    C[0, 100] = 1.0; C[0, 300] = 1.01      # break after 11:59 is not taken
    S = S19.Sess.from_arrays(pd.date_range("2024-01-01", periods=1), O, H, L, C, V, np.array([1.002]), np.array([0.998]))
    assert len(S19.asian_trades(S)["day"]) == 0


def test_cost_model_one_spread_per_round_trip():
    n, W = 1, 20
    O = np.full((n, W), 100.0); C = O.copy(); V = np.ones((n, W))
    S = S19.Sess.from_arrays(pd.date_range("2024-01-01", periods=1), O, O, O, C, V)
    t = {"day": np.array([0, 0]), "entry_m": np.array([2, 5]), "exit_m": np.array([4, 7]), "dir": np.array([1.0, -1.0])}
    spread = 2e-4                                   # 2 bp quoted spread -> 1 bp per side
    r1 = S19.trade_returns(S, t, np.array([spread / 2]), 1)
    r2 = S19.trade_returns(S, t, np.array([spread / 2]), 2)
    assert r1 == pytest.approx([-spread, -spread]) and r2 == pytest.approx([-2 * spread, -2 * spread])


def test_median_spread_and_minutes():
    ms = S19.spread_minutes(390)
    assert ms[0] == 0 and ms[-1] == 389 and 30 in ms and 90 in ms
    assert 480 in S19.spread_minutes(510, asian=True)


def test_sharpe_maxdd_and_bh():
    r = np.array([0.01, -0.02, 0.03, 0.0])
    assert S19.sharpe(r) == pytest.approx(r.mean() / r.std(ddof=1) * np.sqrt(252))
    assert S19.max_dd(r) == pytest.approx(-0.02)
    assert S19.sharpe(np.zeros(4)) == 0.0


def test_coin_p_is_small_for_a_perfect_strategy_and_large_for_a_bad_one():
    rng = np.random.default_rng(0)
    n, W = 200, 60
    C = 100 * np.exp(np.cumsum(rng.normal(0, 1e-3, (n, W)), axis=1))
    O = np.concatenate([C[:, :1], C[:, :-1]], axis=1)
    S = S19.Sess.from_arrays(pd.date_range("2024-01-01", periods=n, freq="B"), O, O, O, C, np.ones((n, W)))
    up = (S.P[:, W] > S.P[:, 1]).astype(float) * 2 - 1       # clairvoyant direction, entry at bar 1, exit at close
    good = {"day": np.arange(n), "entry_m": np.ones(n, int), "exit_m": np.full(n, W), "dir": up}
    bad = {**good, "dir": -up}
    c = np.zeros(n)
    assert S19.coin_p(S, good, c, 2, n_sims=300)[0] < 0.01
    assert S19.coin_p(S, bad, c, 2, n_sims=300)[0] > 0.9


def test_bi5_parse_roundtrip():
    rec = np.array([(0, 132343, 132379, 132326, 132380, 600.0), (60, 132379, 132370, 132360, 132390, 0.0)], dtype=G.REC_DT)
    df = G.parse_bi5(lzma.compress(rec.tobytes()), date(2023, 2, 14), 1000)
    assert df.index[1] == pd.Timestamp("2023-02-14 00:01", tz="UTC")
    assert df.iloc[0].tolist() == pytest.approx([132.343, 132.380, 132.326, 132.379, 600.0])
    assert G.parse_bi5(b"", date(2023, 2, 14), 1000).empty


def test_ask_sample_is_sparse_and_sunday_fx():
    ds = list(G.weekdays(date(2023, 1, 2), date(2023, 12, 29)))
    frac = sum(G.want_ask(d) for d in ds) / len(ds)
    assert 0.03 < frac < 0.07
    assert any(d.weekday() == 6 for d in G.weekdays(date(2023, 1, 1), date(2023, 1, 8), True))
    assert G.url("EURUSD", date(2023, 2, 14), "BID").endswith("EURUSD/2023/01/14/BID_candles_min_1.bi5")


def test_build_session_matrix_validity_and_dst():
    # two days of full-day synthetic minute bars (UTC), London session; day 2 has no volume -> invalid
    idx = pd.date_range("2024-01-15", "2024-01-17 23:59", freq="min", tz="UTC")
    rng = np.random.default_rng(3)
    px = 100 + np.cumsum(rng.normal(0, 0.01, len(idx)))
    vol = np.ones(len(idx))
    vol[(idx >= "2024-01-16") & (idx < "2024-01-17")] = 0
    df = pd.DataFrame({"open": px, "high": px + 0.01, "low": px - 0.01, "close": px, "volume": vol}, index=idx)
    S, ndays, nvalid = S19.Sess.build(df, "Europe/London", (8, 0), (16, 30), 0, 0.6)
    assert (ndays, nvalid) == (3, 2) and S.W == 510
    assert S.O[0, 0] == pytest.approx(df.loc["2024-01-15 08:00", "open"])


# ------------------------------------------------------------------ cloud orchestration pieces
import study19_cloud as C


def test_replace_section_and_filled():
    t = "a\n<!-- FREEZE -->\n*(to be filled in)*\n<!-- /FREEZE -->\nb\n<!-- RESULTS -->\nx\n<!-- /RESULTS -->"
    assert not C.section_filled(t, "FREEZE") and C.section_filled(t, "RESULTS")
    u = C.replace_section(t, "FREEZE", "hello")
    assert "hello" in u and C.section_filled(u, "FREEZE") and u.count("<!-- FREEZE -->") == 1 and u.endswith("<!-- /RESULTS -->")
    with pytest.raises(ValueError):
        C.replace_section("none", "FREEZE", "x")


def test_decide_full_wait_amend():
    assert C.decide(True, 0, None) == ("full", date(2023, 1, 1))
    assert C.decide(False, 23.9, date(2024, 1, 1)) == ("wait", None)           # before 24 h: keep downloading
    assert C.decide(False, 25, date(2024, 12, 1)) == ("amend", date(2024, 12, 1))
    assert C.decide(False, 25, date(2025, 3, 1)) == ("wait", None)             # span too short to be useful
    assert C.decide(False, 25, None) == ("wait", None)


def test_missing_and_complete_span(tmp_path, monkeypatch):
    monkeypatch.setattr(G, "RAW", tmp_path)
    insts = ["EURUSD", "DEUIDXEUR"]
    start, end = date(2024, 1, 1), date(2024, 1, 31)
    jobs = G.job_list(start, end, insts)
    assert any(j[0] == "EURUSD" and j[1].weekday() == 6 for j in jobs)         # Sunday FX files wanted
    assert not any(j[0] == "DEUIDXEUR" and j[1].weekday() == 6 for j in jobs)
    assert G.complete_span(end, insts, start) is None                          # nothing cached
    for j in jobs:                                                             # cache everything from 2024-01-15 on
        if j[1] >= date(2024, 1, 15):
            p = G.raw_path(*j)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"")                                                 # 0 bytes = "no data that day" still counts as present
    assert G.complete_span(end, insts, start) == date(2024, 1, 15)
    assert len(G.missing(date(2024, 1, 15), end, insts)) == 0
    assert len(G.missing(start, end, insts)) > 0


def test_download_deadline_stops_without_fetching(tmp_path, monkeypatch):
    import time
    monkeypatch.setattr(G, "RAW", tmp_path)
    called = []
    monkeypatch.setattr(G, "fetch", lambda *a, **k: called.append(a) or (0, 1, 0))
    G.download(end=date(2024, 1, 10), insts=["USDJPY"], start=date(2024, 1, 1), deadline=time.time() - 1)
    assert called == []


def test_fetch_gives_up_after_retries(tmp_path, monkeypatch):
    monkeypatch.setattr(G, "RAW", tmp_path)
    monkeypatch.setattr(G.time, "sleep", lambda s: None)
    n = []

    def boom(*a, **k):
        n.append(1)
        raise OSError("refused")
    monkeypatch.setattr(G.urllib.request, "urlopen", boom)
    assert G.fetch("USDJPY", date(2024, 1, 2), "BID", tries=5) == (-1, 5, 5) and len(n) == 5
    assert not G.raw_path("USDJPY", date(2024, 1, 2), "BID").exists()


def test_configure_windows():
    old = (S19.SEARCH, S19.HELD)
    try:
        S19.configure("2024-12-01", "2026-11-30")
        assert S19.SEARCH == ("2021-01-01", "2024-11-30") and S19.HELD == ("2024-12-01", "2026-11-30")
    finally:
        S19.SEARCH, S19.HELD = old


def test_freeze_and_results_text_render():
    cov = {"first": "2023-01-02", "last": "2026-11-30", "weekdays_in_range": 1000, "valid_sessions": 990, "dropped": 10,
           "held_sessions": 990, "search_sessions": 0}
    sp = {"search": 1.0, "held": 1.2, "observations": {"search": 0, "held": 400}, "fallback_used": ["search"]}
    t = C.freeze_text("amend", date(2024, 12, 1), {"DAX": {"coverage": cov, "spread_bp": sp}}, 1234)
    assert "Amendment" in t and "lower" in t and "DAX" in t and "fallback" in t
    assert "Amendment" not in C.freeze_text("full", date(2023, 1, 1), {"DAX": {"coverage": cov, "spread_bp": sp}}, 1)


def test_pipeline_smoke_on_synthetic_minutes(monkeypatch):
    """End-to-end on random-walk minute bars (no real data): prepare -> every rule -> finish; shapes, keys and invariants only."""
    rng = np.random.default_rng(7)
    idx = pd.date_range("2024-01-01", "2024-04-30 23:59", freq="min", tz="UTC")
    px = 100 * np.exp(np.cumsum(rng.normal(0, 2e-4, len(idx))))
    bid = pd.DataFrame({"open": px, "high": px * 1.0001, "low": px * 0.9999, "close": px, "volume": rng.integers(1, 50, len(idx)).astype(float)}, index=idx)
    ask = bid[bid.index.normalize().isin(bid.index.normalize().unique()[::5])].copy()
    for k in ("open", "high", "low", "close"):
        ask[k] = ask[k] * 1.0002                                   # 2 bp spread
    monkeypatch.setattr(S19.global_data, "load", lambda inst, side="bid": bid if side == "bid" else ask)
    old = (S19.SEARCH, S19.HELD)
    try:
        S19.configure("2024-03-01", "2024-04-30")
        S19.SEARCH = ("2024-01-01", "2024-02-29")
        cfg = dict(S19.MARKETS["EURUSD-L"])
        S, c_day, cost, cov = S19.prepare("EURUSD-L", cfg)
        assert cost["held"] == pytest.approx(2.0, abs=0.01) and c_day[0] == pytest.approx(1e-4, rel=0.02)
        rows = [S19.evaluate("EURUSD-L", r, S, c_day, cost) for r in cfg["rules"]]
        S19.finish(rows)
        assert {r["rule"] for r in rows} == {"noise", "orb", "asian"}
        for r in rows:
            assert r["held"]["sessions"] > 30 and 0 < r["held"]["coin_flip_q"] <= 1 and r["verdict"] in ("not shown", "PASS", "PASS (inconsistent across windows)")
            assert r["held"]["sharpe_2x"] <= r["held"]["sharpe_1x"] + 1e-9 or r["held"]["trades"] == 0
    finally:
        S19.SEARCH, S19.HELD = old
