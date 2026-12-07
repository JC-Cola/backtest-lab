"""overnight_recorder with a fake Alpaca data client (no network, no keys)."""
import gzip
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pandas as pd
import pytest

import overnight_recorder as R

NO_SLEEP = lambda s: None
HOL = {date(2026, 12, 25)}


class FakeClient:
    def __init__(self, fail_all=False, fail_quotes=False, empty=False):
        self.fail_all, self.fail_quotes, self.empty = fail_all, fail_quotes, empty
        self.bar_calls, self.quote_calls = [], []

    def get_stock_bars(self, req):
        self.bar_calls.append(req)
        if self.fail_all:
            raise ConnectionError("boom")
        if self.empty:
            return SimpleNamespace(df=pd.DataFrame())
        sym = req.symbol_or_symbols
        idx = pd.date_range(pd.Timestamp(req.start, tz="UTC"), pd.Timestamp(req.end, tz="UTC"), freq="min", inclusive="left")   # alpaca stores naive UTC
        df = pd.DataFrame({"open": 100.0, "high": 100.5, "low": 99.5, "close": 100.2, "volume": 10.0, "trade_count": 2.0,
                           "vwap": 100.1}, index=idx)
        df.index = pd.MultiIndex.from_product([[sym], idx], names=["symbol", "timestamp"])
        return SimpleNamespace(df=df)

    def get_stock_quotes(self, req):
        self.quote_calls.append(req)
        if self.fail_all or self.fail_quotes:
            raise ConnectionError("boom")
        n = min(req.limit, 5000)
        good = [SimpleNamespace(bid_price=100.00, ask_price=100.04)] * (n - 3)       # half-spread 2 bp
        bad = [SimpleNamespace(bid_price=100.1, ask_price=100.0),                     # crossed
               SimpleNamespace(bid_price=90.0, ask_price=110.0),                      # 20% wide
               SimpleNamespace(bid_price=0.0, ask_price=100.0)]
        return SimpleNamespace(data={req.symbol_or_symbols: good + bad})


def now_for(d):
    return datetime(d.year, d.month, d.day, 16, 0, tzinfo=timezone.utc)   # 11:00/12:00 ET on d


def test_windows_prev_trading_day_and_sunday():
    s, e = R.window(date(2026, 12, 8), HOL)                         # Tuesday: Monday 16:00 -> 09:30
    assert (s.date(), s.hour, e.date(), e.hour, e.minute) == (date(2026, 12, 7), 16, date(2026, 12, 8), 9, 30)
    s, e = R.window(date(2026, 12, 7), HOL)                         # Monday: Sunday 20:00
    assert (s.date(), s.weekday(), s.hour) == (date(2026, 12, 6), 6, 20)
    s, _ = R.window(date(2026, 12, 28), HOL)                        # Monday after Christmas weekend
    assert s.weekday() == 6
    s, _ = R.window(date(2026, 11, 27))                        # day after Thanksgiving (closed Thursday)
    assert s.date() == date(2026, 11, 25)
    assert R.is_trading_day(date(2026, 12, 7), HOL) and not R.is_trading_day(date(2026, 12, 6), HOL)
    assert not R.is_trading_day(date(2026, 12, 25), HOL)


def test_buckets_and_sessions_across_dst():
    b = R.buckets(date(2026, 12, 8), HOL)
    assert len(b) == 27 and b[0].hour == 20 and (b[-1].hour, b[-1].minute) == (9, 0)
    sess = [R.session_of(x) for x in b]
    assert sess[:2] == ["post"] * 2 and sess[2:16] == ["overnight"] * 14 and sess[16:] == ["pre"] * 11
    # spring-forward Monday 2027-03-15 is fine; the 2027-03-14 Sunday-night-before-Monday grid has 27 distinct buckets too
    b2 = R.buckets(date(2027, 3, 15), HOL)
    assert len({x.astimezone(timezone.utc) for x in b2}) == len(b2) == 27
    b3 = R.buckets(date(2027, 11, 8), HOL)                          # DST ended Sunday 11-07: 20:00 Sunday EST
    assert b3[0].hour == 20 and len(b3) == 27


def test_half_spread_filters():
    med, n = R.half_spread_bp([(100, 100.04), (100, 100.04), (100.1, 100.0), (90, 110), (0, 1), (None, 1), (100, 100.06)])
    assert n == 3 and med == pytest.approx(2.0, rel=1e-3)
    assert R.half_spread_bp([]) == (None, 0)


def test_record_writes_files_and_is_idempotent(tmp_path):
    d = date(2026, 12, 8)
    sp, data = tmp_path / "sp.csv", tmp_path / "ovn"
    c = FakeClient()
    res = R.run(d, c, now_for(d), spreads=sp, data=data, sleep=NO_SLEEP, holidays=HOL)
    assert res["status"] == "recorded" and res["SPY"]["bars"] > 800
    df = pd.read_csv(sp)
    assert list(df.columns) == R.HEADER and len(df) == 2 * 27
    r = df[(df.symbol == "SPY") & (df.bucket_start_et == "2026-12-07T21:00")].iloc[0]
    assert r.session == "overnight" and r.n_quotes == 1997 and r.median_half_spread_bp == pytest.approx(2.0, abs=0.01)
    assert r.bars_in_bucket == 30 and r.volume_in_bucket == 300
    assert max(q.limit for q in c.quote_calls) == R.QUOTE_CAP
    q = c.quote_calls[0]
    assert q.end - q.start == timedelta(minutes=2) and q.feed.value == "sip"
    with gzip.open(data / "SPY" / f"{d}.csv.gz", "rt") as f:
        head = f.readline().strip()
    assert head == "timestamp,o,h,l,c,v,trade_count,vwap"
    b = c.bar_calls[0]
    assert b.end.replace(tzinfo=timezone.utc) <= now_for(d) - timedelta(minutes=20) and b.feed.value == "sip"
    calls = len(c.quote_calls)
    assert R.run(d, c, now_for(d), spreads=sp, data=data, sleep=NO_SLEEP, holidays=HOL)["status"] == "already recorded"
    assert len(c.quote_calls) == calls and len(pd.read_csv(sp)) == 54


def test_missing_data_records_n0_rows_never_crashes(tmp_path):
    d = date(2026, 12, 8)
    sp = tmp_path / "sp.csv"
    res = R.run(d, FakeClient(empty=True), now_for(d), symbols=["SPY"],
                spreads=sp, data=tmp_path / "o", sleep=NO_SLEEP, holidays=HOL)
    assert res["status"] == "recorded"
    df = pd.read_csv(sp)
    assert len(df) == 27 and (df.bars_in_bucket == 0).all()
    # quotes failing but bars answering: rows with n = 0 are recorded, no exception
    sp2 = tmp_path / "sp2.csv"
    R.run(d, FakeClient(fail_quotes=True), now_for(d), symbols=["QQQ"], spreads=sp2, data=tmp_path / "o2", sleep=NO_SLEEP, holidays=HOL)
    df2 = pd.read_csv(sp2)
    assert len(df2) == 27 and (df2.n_quotes == 0).all() and df2.median_half_spread_bp.isna().all() and (df2.bars_in_bucket > 0).any()


def test_total_failure_raises_and_records_nothing(tmp_path, monkeypatch):
    d = date(2026, 12, 8)
    sp = tmp_path / "sp.csv"
    with pytest.raises(R.RecorderError, match="every request failed"):
        R.run(d, FakeClient(fail_all=True), now_for(d), spreads=sp, data=tmp_path / "o", sleep=NO_SLEEP, holidays=HOL)
    assert not sp.exists()
    def no_keys():
        raise R.RecorderError("no Alpaca data keys")
    monkeypatch.setattr(R, "make_client", no_keys)
    monkeypatch.setattr(R, "SPREADS", sp)
    assert R.main(["--once", "--date", "2026-12-03"]) == 1      # top-level failure: non-zero exit, clear message


def test_not_trading_day_and_too_early(tmp_path):
    sp = tmp_path / "sp.csv"
    assert R.run(date(2026, 12, 6), FakeClient(), now_for(date(2026, 12, 6)), spreads=sp, holidays=HOL)["status"] == "not a trading day"
    d = date(2026, 12, 8)
    early = datetime(2026, 12, 8, 14, 40, tzinfo=timezone.utc)        # 09:40 ET: window ends 09:30 but now - 20 min < 09:30
    assert R.run(d, FakeClient(), early, spreads=sp, holidays=HOL)["status"].startswith("too early")
    assert not sp.exists()
