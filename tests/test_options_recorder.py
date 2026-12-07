"""options_recorder with fake Alpaca clients (no network, no keys)."""
import gzip
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

import options_recorder as R

NO_SLEEP = lambda s: None
HOL = {date(2026, 12, 25)}
NOW = datetime(2026, 12, 8, 13, 0, tzinfo=timezone.utc)       # 08:00 EST, Tuesday: early_morning


def occ(root, exp, cp, strike):
    return f"{root}{exp:%y%m%d}{cp}{int(round(strike * 1000)):08d}"


def snap(bid=1.00, ask=1.10, now=NOW, age=5, trade=True):
    q = SimpleNamespace(bid_price=bid, ask_price=ask, bid_size=3.0, ask_size=4.0, timestamp=now - timedelta(seconds=age))
    t = SimpleNamespace(price=1.05, timestamp=now - timedelta(seconds=60)) if trade else None
    g = SimpleNamespace(delta=0.5, gamma=0.1, theta=-0.2, vega=0.3, rho=0.01)
    return SimpleNamespace(latest_quote=q, latest_trade=t, implied_volatility=0.2, greeks=g)


def make_chain(root, under, exps, lo=-6, hi=6, **kw):
    ch = {}
    for e in exps:
        for k in range(int(under) + lo, int(under) + hi + 1):
            for cp in "CP":
                ch[occ(root, e, cp, k)] = snap(**kw)
    return ch


class FakeStock:
    def __init__(self, px=100.0, fail=False, no_trade=False):
        self.px, self.fail, self.no_trade = px, fail, no_trade

    def get_stock_latest_trade(self, req):
        if self.fail or self.no_trade:
            raise ConnectionError("boom")
        assert req.feed.value == "iex"
        return {req.symbol_or_symbols: SimpleNamespace(price=self.px)}

    def get_stock_latest_quote(self, req):
        if self.fail:
            raise ConnectionError("boom")
        return {req.symbol_or_symbols: SimpleNamespace(bid_price=self.px - 0.01, ask_price=self.px + 0.01)}


class FakeOpt:
    def __init__(self, chains=None, fail=False, bars=None):
        self.chains, self.fail, self.bars = chains or {}, fail, bars
        self.chain_calls, self.bar_calls = [], []

    def get_option_chain(self, req):
        self.chain_calls.append(req)
        if self.fail:
            raise ConnectionError("boom")
        return self.chains.get(req.underlying_symbol, {})

    def get_option_bars(self, req):
        self.bar_calls.append(req)
        if self.fail:
            raise ConnectionError("boom")
        syms = req.symbol_or_symbols
        idx = pd.MultiIndex.from_product([syms, pd.date_range("2026-12-08 12:30", periods=2, freq="min")], names=["symbol", "timestamp"])
        df = pd.DataFrame({"open": 1.0, "high": 1.2, "low": 0.9, "close": 1.1, "volume": 5.0, "trade_count": 2.0, "vwap": 1.05}, index=idx)
        return SimpleNamespace(df=df)


def clients(opt, px_spy=100.0, px_qqq=100.0):
    class Stock(FakeStock):
        def get_stock_latest_trade(self, req):
            self.px = {"SPY": px_spy, "QQQ": px_qqq}[req.symbol_or_symbols]
            return super().get_stock_latest_trade(req)
    return Stock(), opt


E1, E2, E3 = date(2026, 12, 8), date(2026, 12, 9), date(2026, 12, 11)


def test_chain_filter_band_two_expiries_and_cap():
    chain = make_chain("SPY", 100, [E1, E2, E3], lo=-10, hi=10)
    sel = R.select_contracts(chain, 100.0, date(2026, 12, 8))
    assert {r[2] for r in sel} == {E1, E2}                                   # 2 nearest expiries only
    assert all(abs(r[4] / 100 - 1) <= 0.03 + 1e-9 for r in sel)
    assert {r[3] for r in sel} == {"call", "put"}
    assert len([r for r in sel if r[2] == E1]) == 14                         # strikes 97..103 x call/put, under the cap
    big = make_chain("SPY", 600, [E1], lo=-30, hi=30)                        # 61 strikes x 2 = 122 inside +-3%... cap 40
    sel = R.select_contracts(big, 600.0, E1)
    assert len(sel) == R.CAP == 40
    assert max(abs(r[4] - 600) for r in sel) <= 10                           # closest to the money kept
    assert R.select_contracts({occ("SPY", date(2026, 12, 7), "C", 100): snap()}, 100.0, E1) == []   # expired expiry dropped
    assert R.parse_occ("garbage") is None and R.parse_occ(occ("QQQ", E1, "P", 412.5)) == ("QQQ", E1, "put", 412.5)


def test_session_labels_across_dst():
    z = lambda *a: datetime(*a, tzinfo=timezone.utc)
    assert R.session_label(z(2026, 12, 8, 12, 29)) == "other"               # 07:29 EST
    assert R.session_label(z(2026, 12, 8, 12, 30)) == "early_morning"       # 07:30 EST
    assert R.session_label(z(2026, 12, 8, 14, 24)) == "early_morning"       # 09:24 EST
    assert R.session_label(z(2026, 12, 8, 14, 25)) == "other"               # 09:25
    assert R.session_label(z(2026, 12, 8, 14, 30)) == "regular"             # 09:30 EST
    assert R.session_label(z(2026, 12, 8, 20, 59)) == "regular"             # 15:59 EST
    assert R.session_label(z(2026, 12, 8, 21, 0)) == "other"                # 16:00 EST
    assert R.session_label(z(2027, 7, 13, 11, 30)) == "early_morning"       # 07:30 EDT
    assert R.session_label(z(2027, 7, 13, 11, 29)) == "other"
    assert R.session_label(z(2027, 7, 13, 13, 30)) == "regular"             # 09:30 EDT
    assert R.session_label(datetime(2027, 3, 15, 7, 30, tzinfo=ZoneInfo("America/New_York"))) == "early_morning"


def test_half_spread_math_and_one_sided_excluded():
    mid, bp, usd = R.spread_of(1.00, 1.10)
    assert mid == pytest.approx(1.05) and usd == pytest.approx(0.05) and bp == pytest.approx(0.05 / 1.05 * 1e4)
    for bad in [(0, 1.1), (1.0, 0), (None, 1.0), (1.2, 1.1), (0, 0), ("x", 1)]:
        assert R.spread_of(*bad) is None
    rows = [R.contract_row(NOW, f"c{i}", "SPY", 100.0, snap(b, a), E1, "call", 100.0 + i, "indicative")
            for i, (b, a) in enumerate([(1.0, 1.1), (2.0, 2.2), (0, 0.5), (0.0, 0.0), (1.2, 1.1)])]
    assert rows[2]["half_spread_bp"] == "" and rows[2]["mid"] == "" and rows[2]["bid"] == "0"
    s = R.summarize(rows, NOW)[0]
    assert s["n_contracts"] == 5 and s["n_with_two_sided_quote"] == 2 and s["feed"] == "indicative"
    assert float(s["median_half_spread_usd"]) == pytest.approx(0.075, abs=1e-4)
    assert float(s["median_half_spread_bp"]) == pytest.approx((0.05 / 1.05 * 1e4 + 0.1 / 2.1 * 1e4) / 2, abs=0.01)
    assert float(s["median_quote_age_s"]) == 5 and s["session"] == "early_morning" and s["time_ny"] == "08:00" and s["date"] == "2026-12-08"
    r = rows[0]
    assert r["snapshot_ny"] == "2026-12-08T08:00:00" and r["moneyness_pct"] == "0" and r["trade_price"] == "1.05" and r["delta"] == "0.5"
    assert r["quote_age_s"] == "5" and r["feed"] == "indicative"


def test_run_writes_files_and_dedupes(tmp_path):
    opt = FakeOpt({"SPY": make_chain("SPY", 100, [E1, E2, E3]), "QQQ": make_chain("QQQ", 100, [E1, E2])})
    sp, data = tmp_path / "sp.csv", tmp_path / "opt"
    res = R.run(clients(opt), NOW, spreads=sp, data=data, sleep=NO_SLEEP, holidays=HOL)
    assert res["status"] == "recorded" and res["rows_written"] == 2 * 2 * 14
    req = opt.chain_calls[0]
    assert req.feed.value == "indicative" and req.strike_price_gte == pytest.approx(97.0) and req.strike_price_lte == pytest.approx(103.0)
    df = pd.read_csv(data / "2026-12-08.csv.gz")
    assert list(df.columns) == R.COLS and len(df) == 56 and set(df.feed) == {"indicative"} and set(df.session) == {"early_morning"}
    summ = pd.read_csv(sp)
    assert list(summ.columns) == R.SUMMARY_HEADER and len(summ) == 8           # 2 symbols x 2 expiries x call/put
    again = R.run(clients(opt), NOW + timedelta(seconds=20), spreads=sp, data=data, sleep=NO_SLEEP, holidays=HOL)
    assert again["status"].startswith("duplicate") and len(pd.read_csv(data / "2026-12-08.csv.gz")) == 56 and len(pd.read_csv(sp)) == 8
    R.run(clients(opt), NOW + timedelta(minutes=20), spreads=sp, data=data, sleep=NO_SLEEP, holidays=HOL)      # next snapshot appends
    assert len(pd.read_csv(data / "2026-12-08.csv.gz")) == 112 and len(pd.read_csv(sp)) == 16


def test_partial_failure_records_what_worked_and_total_failure_raises(tmp_path):
    opt = FakeOpt({"QQQ": make_chain("QQQ", 100, [E1])})

    class Stock(FakeStock):
        def get_stock_latest_trade(self, req):
            if req.symbol_or_symbols == "SPY":
                raise ConnectionError("boom")
            return super().get_stock_latest_trade(req)

        def get_stock_latest_quote(self, req):
            if req.symbol_or_symbols == "SPY":
                raise ConnectionError("boom")
            return super().get_stock_latest_quote(req)
    sp, data = tmp_path / "sp.csv", tmp_path / "opt"
    res = R.run((Stock(), opt), NOW, spreads=sp, data=data, sleep=NO_SLEEP, holidays=HOL)
    assert res["status"] == "recorded" and set(pd.read_csv(data / "2026-12-08.csv.gz").underlying) == {"QQQ"}
    with pytest.raises(R.RecorderError, match="every symbol failed"):
        R.run((FakeStock(fail=True), FakeOpt()), NOW, spreads=tmp_path / "x.csv", data=tmp_path / "y", sleep=NO_SLEEP, holidays=HOL)
    with pytest.raises(R.RecorderError):
        R.run(clients(FakeOpt(fail=True)), NOW, spreads=tmp_path / "x.csv", data=tmp_path / "y", sleep=NO_SLEEP, holidays=HOL)
    assert not (tmp_path / "x.csv").exists() and not (tmp_path / "y").exists()


def test_stock_price_falls_back_to_quote_mid():
    assert R.underlying_price(FakeStock(px=50.0, no_trade=True), "SPY", NO_SLEEP) == pytest.approx(50.0)


def test_closed_market_exits_zero_without_writing(tmp_path, monkeypatch):
    sp, data = tmp_path / "sp.csv", tmp_path / "opt"
    sat = datetime(2026, 12, 12, 13, 0, tzinfo=timezone.utc)
    assert R.run(clients(FakeOpt()), sat, spreads=sp, data=data, holidays=HOL)["status"].startswith("market closed")
    xmas = datetime(2026, 12, 25, 13, 0, tzinfo=timezone.utc)
    assert R.run(clients(FakeOpt()), xmas, spreads=sp, data=data, holidays=HOL)["status"].startswith("market closed")
    assert not sp.exists() and not data.exists()
    monkeypatch.setattr(R, "run", lambda: {"status": "market closed (weekend/holiday): nothing recorded"})
    assert R.main(["--once"]) == 0
    monkeypatch.setattr(R, "run", lambda: (_ for _ in ()).throw(R.RecorderError("no keys")))
    assert R.main(["--once"]) == 1


def test_bars_mode_idempotent_and_uses_early_contracts_only(tmp_path):
    data = tmp_path / "opt"
    opt = FakeOpt({"SPY": make_chain("SPY", 100, [E1], lo=-1, hi=1)})
    R.run(clients(opt), NOW, spreads=tmp_path / "sp.csv", data=data, sleep=NO_SLEEP, holidays=HOL)                       # early_morning
    R.run(clients(opt), datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc), spreads=tmp_path / "sp.csv", data=data,
          sleep=NO_SLEEP, holidays=HOL)                                                                                   # regular: not in bars
    assert len(R.early_contracts(E1, data)) == 6
    later = datetime(2026, 12, 8, 20, 5, tzinfo=timezone.utc)
    assert R.run_bars(E1, opt, datetime(2026, 12, 8, 14, 0, tzinfo=timezone.utc), data)["status"].startswith("too early")
    res = R.run_bars(E1, opt, later, data, sleep=NO_SLEEP)
    assert res["status"] == "recorded" and res["contracts"] == 6 and res["bars"] == 12
    req = opt.bar_calls[0]
    assert req.timeframe.value == "1Min" and (req.start.hour, req.end.hour) == (12, 14)   # alpaca stores naive UTC
    out = data / "bars_2026-12-08.csv.gz"
    with gzip.open(out, "rt") as f:
        first, body = f.readline().strip(), f.read()
    assert first == "timestamp,symbol,o,h,l,c,v,trade_count,vwap"
    n_calls = len(opt.bar_calls)
    assert R.run_bars(E1, opt, later, data)["status"] == "already recorded" and len(opt.bar_calls) == n_calls
    with gzip.open(out, "rt") as f:
        f.readline()
        assert f.read() == body
    assert R.run_bars(date(2026, 12, 3), opt, later, data)["status"].startswith("no early_morning")
    with pytest.raises(R.RecorderError, match="every bars request failed"):
        out.unlink()
        R.run_bars(E1, FakeOpt(fail=True), later, data, sleep=NO_SLEEP)
    assert not out.exists()
