"""Study 22 on synthetic minute data (no network, no cache): session windowing, coverage, candidates, costs, bootstrap, BH."""
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

import global_data as GD
import study22 as S22
import study22_data as D22
from stats import bh_qvalues

NY = ZoneInfo("America/New_York")
HOL = {date(2026, 11, 26), date(2026, 12, 25)}
W = D22.W


def utc_min(d, h, m=0):
    return pd.Timestamp(datetime(d.year, d.month, d.day, h, m, tzinfo=NY).astimezone(timezone.utc))


def synth_frames(days, price_fn=None, spread=0.02, drop=None, seed=0):
    """UTC minute bid/ask frames covering each day's overnight session and the previous trading day's 15:50-15:59 bars.
    price_fn(ts_utc_minute_int) -> mid; default is a random walk by session. drop(d) -> set of minute offsets with no bar."""
    rng = np.random.default_rng(seed)
    stamps = {}
    for d in days:
        s0 = D22.session_start_utc(d)
        offs = set(range(W)) - set((drop or (lambda d: set()))(d))
        for k in offs:
            stamps[s0 + pd.Timedelta(minutes=k)] = None
        p = D22.prev_trading_day(d, HOL)
        for k in range(10):
            stamps[utc_min(p, 15, 50 + k)] = None
    idx = pd.DatetimeIndex(sorted(stamps))
    n = len(idx)
    mid = price_fn(idx) if price_fn else 100 * np.exp(np.cumsum(rng.normal(0, 1e-4, n)))
    o = mid
    c = np.r_[mid[1:], mid[-1]]
    ts = idx
    def frame(off):
        px = o + off
        cl = c + off
        return pd.DataFrame({"open": px, "high": np.maximum(px, cl) + 0.001, "low": np.minimum(px, cl) - 0.001, "close": cl,
                             "volume": 5.0}, index=ts)
    return frame(-spread / 2), frame(spread / 2)


EPOCH = pd.Timestamp("2026-01-01", tz="UTC")


def code(ts):
    """A price that encodes the UTC minute (so a matrix cell shows which clock minute it came from)."""
    return 100 + (ts - EPOCH) / pd.Timedelta(minutes=1) * 1e-4


def trading(start, end):
    return D22.trading_days(start, end, HOL)


# ---------------------------------------------------------------- session windowing, Sunday -> Monday, DST
def test_session_start_is_dst_aware_and_sunday_belongs_to_monday():
    assert D22.session_start_utc(date(2026, 3, 2)) == pd.Timestamp("2026-03-02 02:00", tz="UTC")     # Monday, EST: Sunday 21:00 = 02:00 UTC Monday
    assert D22.session_start_utc(date(2026, 3, 9)) == pd.Timestamp("2026-03-09 01:00", tz="UTC")     # Monday after spring forward (EDT)
    assert D22.session_start_utc(date(2026, 11, 2)) == pd.Timestamp("2026-11-02 02:00", tz="UTC")    # Monday after fall back (EST)
    assert D22.session_start_utc(date(2026, 11, 3)) == pd.Timestamp("2026-11-03 02:00", tz="UTC")    # Tuesday: Monday 21:00 EST
    assert D22.session_start_utc(date(2026, 10, 27)) == pd.Timestamp("2026-10-27 01:00", tz="UTC")   # EDT
    assert (D22.session_end_utc(date(2026, 3, 9)) - D22.session_start_utc(date(2026, 3, 9))) == pd.Timedelta(minutes=W)
    assert (D22.session_end_utc(date(2026, 11, 2)) - D22.session_start_utc(date(2026, 11, 2))) == pd.Timedelta(minutes=W)
    assert D22.clock_hour(0) == 21 and D22.clock_hour(180) == 0 and D22.clock_hour(419) == 3 and D22.clock_hour(420) == 3


def test_matrix_rows_match_the_clock_across_transitions():
    days = trading(date(2026, 3, 2), date(2026, 3, 13)) + trading(date(2026, 10, 26), date(2026, 11, 6))
    bid, ask = synth_frames(days, price_fn=code)
    S, st = D22.build_sessions(bid, ask, min(days), max(days), HOL)
    assert st["valid"] == len(days) == S.n
    for i, d in enumerate(S.dates.date):
        s0 = D22.session_start_utc(d)
        want = code(s0)
        assert S.O[i, 0] == pytest.approx(want, abs=1e-9)                                            # minute 0 = 21:00 ET, DST or not
        assert S.O[i, 300] == pytest.approx(want + 300 * 1e-4, abs=1e-9)                              # 02:00 ET
    monday = list(S.dates.date).index(date(2026, 3, 9))
    assert S.dates[monday].weekday() == 0 and (D22.session_start_utc(date(2026, 3, 9)).tz_convert(NY).weekday() == 6)
    assert np.isfinite(S.PC).all() and S.PC[monday] > 0                                              # PC from Friday 03-06 15:59


def test_previous_close_pc_uses_previous_trading_day_and_falls_back():
    d = date(2026, 12, 7)                                                    # Monday: PC from Friday 12-04
    bid, ask = synth_frames([d, date(2026, 12, 8)], price_fn=lambda ix: np.full(len(ix), 100.0))
    pcday = utc_min(date(2026, 12, 4), 15, 59)
    bid.loc[pcday, ["open", "close"]] = 107.99; ask.loc[pcday, ["open", "close"]] = 108.01           # mid 108 at 15:59
    S, _ = D22.build_sessions(bid, ask, d, date(2026, 12, 8), HOL)
    assert S.PC[0] == pytest.approx(108.0)
    bid2, ask2 = bid.drop(pcday), ask.drop(pcday)                           # no 15:59 bar: last quoted close of the prior 10 minutes
    S2, _ = D22.build_sessions(bid2, ask2, d, date(2026, 12, 8), HOL)
    assert S2.PC[0] == pytest.approx(100.0)
    assert S.PC[1] == pytest.approx(100.0)                                   # Tuesday: Monday's 15:59 (previous trading day)


# ---------------------------------------------------------------- coverage rule
def test_coverage_rule_80_percent_quoted():
    days = trading(date(2026, 12, 7), date(2026, 12, 11))
    drop = lambda d: set(range(85)) if d == days[1] else set(range(84)) if d == days[2] else set()    # 335/420 < 80%, 336/420 = 80%
    bid, ask = synth_frames(days, drop=drop)
    S, st = D22.build_sessions(bid, ask, days[0], days[-1], HOL)
    assert list(S.dates.date) == [days[0], days[2], days[3], days[4]]
    assert st["dropped_coverage"] == 1 and st["valid"] == 4 and st["trading_days"] == 5
    assert S.Q[1].sum() == 336 and S.Q[0].all()
    assert np.isfinite(S.O).all() and np.isfinite(S.C).all()                # missing bars are forward-filled
    S0, st0 = D22.build_sessions(bid.iloc[0:0], ask.iloc[0:0], days[0], days[-1], HOL)
    assert S0 is None and st0["no_data"] == 5


# ---------------------------------------------------------------- helpers: hand-made sessions
def make_sess(mid, pc=None, hs=0.0, start=date(2026, 1, 5)):
    n = len(mid)
    days = trading(start, start + timedelta(days=3 * n))[:n]
    mid = np.asarray(mid, float)
    bid = (mid, mid + 1e-9, mid - 1e-9, mid)
    pc = np.full(n, 100.0) if pc is None else np.asarray(pc, float)
    hs = np.full(mid.shape, hs) if np.isscalar(hs) else hs
    return D22.Sess22(days, (mid, mid + 1e-9, mid - 1e-9, mid, np.ones_like(mid)), bid, np.ones(mid.shape, bool), hs, pc)


def flat(n, level=100.0):
    return np.full((n, W), level)


COST3 = {h: 3e-4 for h in D22.HOURS}


# ---------------------------------------------------------------- candidates: timing, sign, costs 1x / 2x
def test_euro_windows_timing_and_costs():
    mid = flat(20)
    mid[:, 300:] = 101.0                          # +1% from 02:00 on
    mid[:, 360:] = 101.0 * 1.001                 # +0.1% more from 03:00
    S = make_sess(mid)
    t = S22.make_trades("euro_2_3", S, COST3)
    assert len(t["day"]) == 20 and np.allclose(t["gross"], 101.101 / 101.0 - 1)
    assert np.allclose(S.P[:, 300], 101.0) and np.allclose(S.P[:, 360], 101.101)                      # 02:00 -> 03:00
    t2 = S22.make_trades("euro_2330_0330", S, COST3)
    assert np.allclose(t2["gross"], S.P[:, 390] / S.P[:, 150] - 1) and np.allclose(S.P[:, 150], 100.0)    # 23:30 -> 03:30
    r1, r2 = S22.daily(S.n, t, 1.0, slice(0, 20)), S22.daily(S.n, t, 2.0, slice(0, 20))
    assert np.allclose(r1, t["gross"] - 6e-4) and np.allclose(r2, t["gross"] - 12e-4)                    # 3 bp per leg, two legs; 2x doubles it
    nb = S22.hold_trades(S, COST3, 0, W)
    assert np.allclose(nb["gross"], S.P[:, 420] / S.P[:, 0] - 1) and np.allclose(nb["cost"], 6e-4)       # buy-and-hold every night


def test_per_hour_costs_floor_and_search_median():
    hs = np.full((30, W), 1e-4)                    # 1 bp half-spread everywhere ...
    hs[:, 60 * 5:60 * 6] = 5e-4                    # ... but 5 bp in the 02:00 hour
    S = make_sess(flat(30), hs=hs)
    cost = D22.cost_table(S, slice(0, 30))
    assert cost[21] == pytest.approx(3e-4) and cost[2] == pytest.approx(5e-4) and cost[3] == pytest.approx(3e-4)
    t = S22.make_trades("euro_2_3", S, cost)       # entry in hour 02 (5 bp), exit in hour 03 (3 bp floor)
    assert np.allclose(t["cost"], 8e-4)
    # costs come from the window given (search), never from later sessions
    hs2 = hs.copy(); hs2[20:] = 9e-4
    cost2 = D22.cost_table(make_sess(flat(30), hs=hs2), slice(0, 20))
    assert cost2 == cost


def fake_etf(dates, open_, close, prev_close=None):
    open_, close = np.asarray(open_, float), np.asarray(close, float)
    return SimpleNamespace(dates=pd.DatetimeIndex(dates), O=np.c_[open_, open_], close=close, n=len(open_))


def test_tug_day_and_tug_night_sign_and_timing():
    n = 6
    mid = flat(n)
    mid[:, 100:] = 100.5                           # the night rises 0.5%
    S = make_sess(mid)
    dates = list(S.dates)
    prev = [d - pd.Timedelta(days=1 if d.weekday() else 3) for d in dates]
    # ETF: previous days' closes and each day's open/close; build Days-like rows for prev + session days
    all_dates = sorted(set(prev) | set(dates))
    o = {d: 100.0 for d in all_dates}; c = {d: 100.0 for d in all_dates}
    # day i: close(prev) = 100, open(day) = 100.2 (+0.2% gap up) -> fade: SHORT 09:30 -> close; the day then falls 1%: gain
    for d in dates:
        o[d], c[d] = 100.2, 99.2
    for d in prev:
        if d not in dates:
            o[d], c[d] = 100.0, 100.0
    E = fake_etf(all_dates, [o[d] for d in all_dates], [c[d] for d in all_dates])
    F = S22.etf_features(S, E)
    assert F["ok"][1:].all()
    t = S22.make_trades("tug_day", S, COST3, F=F)
    sel = np.flatnonzero(F["ok"] & (np.abs(F["gap"]) >= S22.THRESH))
    assert len(t["day"]) == len(sel) and (t["dir"] == -1).all()
    assert np.allclose(t["gross"], -1 * (99.2 / 100.2 - 1)) and np.allclose(t["cost"], 2e-4)           # 1 bp regular legs, both sides
    # tug_night: the PREVIOUS regular session fell 1% (prev day return: close/open - 1 = -0.99%) -> LONG 21:00 -> 04:00 (opposite sign)
    tn = S22.make_trades("tug_night", S, COST3, F=F)
    ok = np.flatnonzero(F["ok"] & (np.abs(F["prev_day"]) >= S22.THRESH))
    assert len(tn["day"]) == len(ok)
    d_i = ok[-1]
    assert tn["dir"][-1] == -np.sign(F["prev_day"][d_i])
    assert tn["gross"][-1] == pytest.approx(tn["dir"][-1] * (100.5 / 100.0 - 1)) and tn["cost"][-1] == pytest.approx(6e-4)   # overnight costs
    # below 0.05%: no trade
    for d in dates:
        o[d], c[d] = 100.04, 100.0                  # open 0.04% above the previous close: under the 0.05% threshold
    E2 = fake_etf(all_dates, [o[d] for d in all_dates], [c[d] for d in all_dates])
    assert len(S22.make_trades("tug_day", S, COST3, F=S22.etf_features(S, E2))["day"]) == 0
    assert S22.make_trades("tug_day", S, COST3, F=None) is None                                      # no regular-session data: no test


def test_ovn_noise_long_breakout_flat_at_0355_and_short():
    n = 16
    mid = flat(n)
    PC = np.full(n, 100.0)
    ramp = 100 + np.arange(W) * 0.01
    mid[14] = ramp                                  # session 14: keeps rising -> above the band and VWAP at every check -> long to 03:55
    mid[15] = 100 - np.arange(W) * 0.01             # session 15: falling -> short
    S = make_sess(mid, PC)
    t = S22.noise_trades(S, COST3, 60)
    assert list(t["day"]) == [14, 15] and list(t["dir"]) == [1.0, -1.0]
    assert t["gross"][0] == pytest.approx(S.P[14, 415] / S.P[14, 60] - 1)                            # in at the 22:00 open, out at 03:55
    assert t["gross"][1] == pytest.approx(-(S.P[15, 415] / S.P[15, 60] - 1)) and t["gross"][1] > 0
    assert np.allclose(t["cost"], 6e-4)
    assert S22.noise_checks(60) == [59, 119, 179, 239, 299, 359] and S22.noise_checks(30)[-1] == 389 and S22.noise_checks(30)[0] == 59
    # missing PC: the session does not trade; first 14 sessions never trade
    PC2 = PC.copy(); PC2[14] = np.nan
    assert list(S22.noise_trades(make_sess(mid, PC2), COST3, 60)["day"]) == [15]


def test_ovn_noise_flip_makes_two_trades_with_costed_legs():
    n = 15
    mid = flat(n)
    path = np.r_[100 + np.arange(200) * 0.01, 102 - np.arange(220) * 0.02]      # up until 00:20, then down through the lower band
    mid[14] = path
    S = make_sess(mid)
    t = S22.noise_trades(S, COST3, 30)
    assert set(t["dir"]) == {1.0, -1.0} and len(t["day"]) >= 2 and (t["cost"] == 6e-4).all()
    last = t["dir"][-1]
    assert last == -1.0 and t["gross"][-1] > 0                                                         # ends short and profitable


# ---------------------------------------------------------------- grid selection uses the search window only
def test_grid_selected_from_search_only():
    rng = np.random.default_rng(3)
    n, split = 80, 50
    steps = rng.normal(0, 1e-3, (n, W)).cumsum(axis=1)
    mid = 100 * np.exp(steps)
    S = make_sess(mid, np.full(n, 100.0))
    sS = slice(S22.LOOKBACK, split)
    c1, sh1 = S22.select_check(S, COST3, sS)
    mid2 = mid.copy()
    mid2[split:] = 100 * np.exp(np.cumsum(rng.normal(0, 5e-3, (n - split, W)), axis=1) + np.arange(W) * 3e-4)   # wildly different held-out
    c2, sh2 = S22.select_check(make_sess(mid2, np.full(n, 100.0)), COST3, sS)
    assert (c1, sh1) == (c2, sh2) and c1 in S22.GRID
    # tie -> 60: no trades at all (flat prices) gives equal Sharpes of 0
    cflat, shf = S22.select_check(make_sess(flat(40)), COST3, slice(S22.LOOKBACK, 30))
    assert cflat == 60 and shf[30] == shf[60] == 0.0


# ---------------------------------------------------------------- bootstrap and BH
def test_bootstrap_deterministic_and_sensible():
    rng = np.random.default_rng(1)
    x = rng.normal(0.0, 0.01, 400)
    assert S22.boot_p(x) == S22.boot_p(x)
    assert abs(S22.boot_p(x, seed=1, n_boot=1000) - S22.boot_p(x, seed=2, n_boot=1000)) < 0.15       # seed changes the draw, not the answer
    assert S22.boot_p(x + 0.01, n_boot=1000) < 0.01                                                   # strong positive mean
    assert 0.05 < S22.boot_p(x - x.mean(), n_boot=1000) <= 1.0
    assert S22.boot_p(np.zeros(50), n_boot=200) == 1.0 and S22.boot_p(np.array([0.1])) == 1.0
    p = S22.boot_p(x + 0.003, n_boot=500)
    assert 1 / 501 <= p <= 1.0
    # block bootstrap keeps autocorrelation: a trending series is less significant than white noise of equal mean/sd
    ar = np.zeros(400); e = rng.normal(0, 0.01, 400)
    for i in range(1, 400):
        ar[i] = 0.9 * ar[i - 1] + e[i]
    ar = ar - ar.mean() + 0.002
    white = rng.permutation(ar)
    assert S22.boot_p(ar, n_boot=1000) > S22.boot_p(white, n_boot=1000)


def test_bh_and_verdict_counts_all_ten_tests():
    q = bh_qvalues([0.001, 0.01, 0.04, 0.5])
    assert q == pytest.approx([0.004, 0.02, 4 * 0.04 / 3, 0.5])
    good = {"search": {"sharpe_1x": 1, "sharpe_2x": 1}, "bh_night_sharpe_1x": {"held": 0.0}, "noise_corr_held": None,
            "held": {"p": 0.0002, "sharpe_1x": 2.0, "sharpe_2x": 1.0, "trades": 100, "hit_rate": 0.5}}
    weak = {"search": good["search"], "bh_night_sharpe_1x": {"held": 5.0}, "noise_corr_held": None,
            "held": {"p": 0.9, "sharpe_1x": 0.1, "sharpe_2x": -0.5, "trades": 100, "hit_rate": 0.5}}
    mk = {"market": "US500", "status": "ok", "rows": {k: weak for k in S22.CANDIDATES} | {"euro_2_3": good, "tug_day": good}}
    nd = {"market": "USTECH", "status": "no data", "rows": {}}
    v = S22.verdicts([mk, nd])
    assert len(v) == 10 and sum(x["verdict"] == "no data" for x in v) == 5
    byt = {(x["market"], x["test"]): x for x in v}
    assert byt[("US500", "euro_2_3")]["pass"] and byt[("US500", "tug_day")]["pass"]
    assert byt[("US500", "euro_2_3")]["q"] == pytest.approx(0.0002 * 10 / 2)                          # BH over all ten (two tied smallest p)
    bad_bh = dict(good, bh_night_sharpe_1x={"held": 9.0})                                             # rule 3: must beat buy-and-hold every night
    mk2 = {"market": "US500", "status": "ok", "rows": {k: weak for k in S22.CANDIDATES} | {"euro_2_3": bad_bh, "tug_day": bad_bh}}
    v2 = {(x["market"], x["test"]): x for x in S22.verdicts([mk2, nd])}
    assert not v2[("US500", "euro_2_3")]["pass"] and v2[("US500", "tug_day")]["pass"]                 # rule 3 applies to families 1-2 only
    low2x = dict(good, held=dict(good["held"], sharpe_2x=-0.1))
    mk3 = {"market": "US500", "status": "ok", "rows": {k: weak for k in S22.CANDIDATES} | {"euro_2_3": low2x}}
    assert not {(x["market"], x["test"]): x for x in S22.verdicts([mk3, nd])}[("US500", "euro_2_3")]["pass"]


# ---------------------------------------------------------------- end to end on synthetic frames
def test_run_end_to_end_synthetic(tmp_path, monkeypatch):
    days = trading(date(2020, 11, 2), date(2021, 3, 31))
    bid, ask = synth_frames(days, seed=5)
    monkeypatch.setattr(S22, "OUT", tmp_path / "s.json"); monkeypatch.setattr(S22, "OUT_MD", tmp_path / "s.md")
    monkeypatch.setattr(S22, "SEARCH", ("2016-01-01", "2020-12-31"))
    import study22_data
    monkeypatch.setattr(study22_data, "nyse_holidays", lambda: HOL)
    res = S22.run({"US500": (bid, ask), "USTECH": None}, {}, holidays=HOL)
    us = [m for m in res["markets"] if m["market"] == "US500"][0]
    assert us["status"] == "ok" and us["check_minutes"] in S22.GRID
    assert [m["status"] for m in res["markets"]] == ["ok", "no data"]
    assert len(res["verdict_table"]) == 10 and (tmp_path / "s.md").read_text().startswith("# Study 22")
    assert not any(v["pass"] for v in res["verdict_table"])
    t = {v["test"]: v for v in res["verdict_table"] if v["market"] == "US500"}
    assert t["tug_day"]["verdict"] == "no data" and "euro_2_3" in t                                 # no ETF cache: tug has no data


def test_global_data_scale_check_and_study19_unchanged():
    import lzma
    import struct

    def blob(close_raw):
        rec = struct.pack(">IIIIIf", 0, close_raw, close_raw, close_raw, close_raw, 1.0)
        return lzma.compress(rec * 3)
    assert GD.detect_scale("USA500IDXUSD", blob(5_200_000)) == 1000                                   # SPX 5200
    assert GD.detect_scale("USA500IDXUSD", blob(520_000), blob(520_100)) == 100
    assert GD.detect_scale("USATECHIDXUSD", blob(18_000_000)) == 1000
    with pytest.raises(GD.ScaleError):
        GD.detect_scale("USA500IDXUSD", blob(77))                                                     # nothing fits
    with pytest.raises(GD.ScaleError):
        GD.detect_scale("USA500IDXUSD", b"")                                                          # no data that day
    assert "USA500IDXUSD" not in GD.INSTRUMENTS and GD.INSTRUMENTS == list(GD.SCALE) and len(GD.INSTRUMENTS) == 6
    jobs = GD.job_list22(date(2026, 12, 7), date(2026, 12, 8))
    assert len(jobs) == 2 * 2 * 2 and {j[2] for j in jobs} == {"BID", "ASK"}                          # every weekday, both sides, no sampling
    assert all(j[0] in GD.INSTRUMENTS22 for j in jobs)


# ---------------------------------------------------------------- cloud runner pieces (no network)
def test_cloud_probe_scale_unavailable_and_retry(tmp_path, monkeypatch):
    import lzma
    import struct
    import study22_cloud as C
    monkeypatch.setattr(GD, "DIR", tmp_path); monkeypatch.setattr(GD, "RAW", tmp_path / "raw")
    blob = lambda raw: lzma.compress(struct.pack(">IIIIIf", 0, raw, raw, raw, raw, 1.0) * 4)

    def fake(prices, empty_days=(), fail=False):
        def f(inst, d, side):
            p = GD.raw_path(inst, d, side)
            p.parent.mkdir(parents=True, exist_ok=True)
            if fail:
                return -1, 5, 5
            b = b"" if d in empty_days else blob(prices[inst])
            p.write_bytes(b)
            return len(b), 1, 0
        return f
    end = date(2026, 12, 4)                                                       # a Friday
    st, val, day = C.probe("USA500IDXUSD", end, fake({"USA500IDXUSD": 6_000_000}))
    assert (st, val, day) == ("ok", 1000, end)
    st, val, _ = C.probe("USA500IDXUSD", end, fake({"USA500IDXUSD": 12}))
    assert st == "unavailable" and "plausible" in val                                # nothing fits: never guessed
    st, val, day = C.probe("USA500IDXUSD", end, fake({"USA500IDXUSD": 600_000}, empty_days={end}))
    assert (st, val) == ("ok", 100) and day == date(2026, 12, 3)                     # skips a day with no file
    assert C.probe("USA500IDXUSD", end, fake({"USA500IDXUSD": 1}, empty_days={end - timedelta(days=k) for k in range(30)}))[0] == "unavailable"
    assert C.probe("USA500IDXUSD", end, fake({}, fail=True))[0] == "retry"
    state = {}
    ok = C.decide_probes(state, end, fake({"USA500IDXUSD": 6_000_000, "USATECHIDXUSD": 7}))
    assert ok and state["scales"] == {"USA500IDXUSD": 1000} and list(state["unavailable"]) == ["USATECHIDXUSD"]
    assert GD.scale_of("USA500IDXUSD") == 1000 and C.active(state) == ["USA500IDXUSD"]
    with pytest.raises(GD.ScaleError):
        GD.scale_of("USATECHIDXUSD")                                                 # no substitute scale
    assert not C.is_complete(state, end)                                              # nothing downloaded yet (resumable)
    assert C.last_complete_day(date(2026, 12, 7)) == date(2026, 12, 6)
