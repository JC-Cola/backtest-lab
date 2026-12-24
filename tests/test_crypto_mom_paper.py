"""Crypto momentum paper trader: daily closes, signal and sizing, order planning bands, paper guard, dry run, state."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest

import crypto_mom_paper as C


@pytest.fixture(autouse=True)
def risk_files(tmp_path, monkeypatch):
    """run() reads and writes the shared risk file: never the real one."""
    monkeypatch.setattr(C.L, "RISK", tmp_path / "noise_risk.json")
    monkeypatch.setattr(C.L, "SNAPSHOT", tmp_path / "snap.json")
    monkeypatch.setattr(C.L, "alert", lambda text: None)


def hourly_series(daily, start=datetime(2026, 9, 1, tzinfo=timezone.utc)):
    """One bar per hour; every hour of day i closes at daily[i]."""
    return [(start + timedelta(days=i, hours=h), px) for i, px in enumerate(daily) for h in range(24)]


def test_daily_closes_drops_incomplete_last_day():
    bars = hourly_series([100, 101, 102])[:-5]  # day 3 has no 23:00 bar yet
    assert list(C.daily_closes(bars).values()) == [100, 101]


def test_weight_flat_when_momentum_negative():
    w, note = C.coin_weight([100 - i * 0.1 for i in range(100)])
    assert w == 0 and "flat" in note


def test_weight_long_capped_at_one_over_n():
    w, note = C.coin_weight([100 * (1.0001 ** i) for i in range(100)])  # tiny vol -> capped
    assert w == pytest.approx(C.BUDGET / len(C.COINS)) and "long" in note


def test_weight_scaled_by_vol():
    closes = [100.0]
    for i in range(99):
        closes.append(closes[-1] * (1.05 if i % 2 else 0.96))  # very volatile, net upward
    w, _ = C.coin_weight(closes)
    assert 0 < w < C.BUDGET / len(C.COINS)


def test_not_enough_history():
    assert C.coin_weight([100] * 30)[0] == 0


def test_plan_enter_exit_and_band():
    targets = {"BTC/USD": 0.30, "ETH/USD": 0.0, "SOL/USD": 0.305}
    plan = C.plan_orders(targets, {"ETH/USD": 20_000, "SOL/USD": 30_000}, {"ETH/USD": 5.0, "SOL/USD": 200.0}, 100_000,
                         {"SOL/USD": 150.0})
    by = {o["coin"]: o for o in plan}
    assert by["BTC/USD"] == {"coin": "BTC/USD", "side": "buy", "notional": 30_000.0, "purpose": "enter"}
    assert by["ETH/USD"]["purpose"] == "exit" and by["ETH/USD"]["qty"] == 5.0
    assert "SOL/USD" not in by  # a $500 change is inside the 2% band


def test_plan_trim_sells_quantity():
    plan = C.plan_orders({"BTC/USD": 0.10}, {"BTC/USD": 20_000}, {"BTC/USD": 0.2}, 100_000, {"BTC/USD": 100_000.0})
    assert plan == [{"coin": "BTC/USD", "side": "sell", "qty": 0.1, "purpose": "trim"}]


class FakeClient:
    def __init__(self, acct="PA1", equity=25_000.0, positions=()):
        self.acct, self.eq, self.pos, self.sent, self.closed = acct, equity, list(positions), [], []

    def get_account(self):
        return NS(account_number=self.acct, equity=str(self.eq))

    def get_all_positions(self):
        return self.pos

    def submit_order(self, req):
        self.sent.append(req)
        return NS(status=NS(value="accepted"))

    def close_position(self, sym):
        self.closed.append(sym)
        return NS(status=NS(value="accepted"))


def test_paper_guard():
    with pytest.raises(RuntimeError):
        C.client_from_env({C.KEY: "k", C.SECRET: "s"}, factory=lambda k, s: FakeClient(acct="LIVE9"))
    assert C.client_from_env({}) is None


def rising(n=100):
    return [100 * (1.003 ** i) for i in range(n)]


def test_run_dry_run_sends_nothing():
    cl = FakeClient()
    res = C.run(cl, datetime(2026, 12, 18, tzinfo=timezone.utc),
                hourly_fn=lambda coins, now: {c: hourly_series(rising()) for c in coins}, dry_run=True)
    assert cl.sent == [] and len(res["orders"]) == 3 and all(o["status"] == "planned" for o in res["orders"])


def test_run_sends_and_state_roundtrip():
    cl = FakeClient(positions=[NS(symbol="ETHUSD", market_value="5000", qty="1.5", asset_class="crypto"),
                            NS(symbol="SPY", market_value="9000", qty="15", asset_class="us_equity")])
    falling = [100 * (0.997 ** i) for i in range(100)]
    hf = lambda coins, now: {"BTC/USD": hourly_series(rising()), "ETH/USD": hourly_series(falling), "SOL/USD": hourly_series(rising())}
    now = datetime(2026, 12, 18, tzinfo=timezone.utc)
    res = C.run(cl, now, hourly_fn=hf)
    assert cl.closed == ["ETHUSD"] and len(cl.sent) == 2
    assert all(r.client_order_id.startswith("cmom-") for r in cl.sent)
    st = C.update_state(None, res, now)
    st2 = C.update_state(st, res, now)  # a re-run the same day replaces, not duplicates
    assert len(st2["orders"]) == len(res["orders"]) and st2["start_equity"] == 25_000.0
    assert "crypto momentum paper" in C.message(res)


def test_noise_band_positions_ignored():
    cl = FakeClient(positions=[NS(symbol="SPY", market_value="9000", qty="15", asset_class="us_equity")])
    val, qty, pl = C.positions(cl)
    assert val == {} and qty == {} and pl == {}


def test_slim_crypto_paper():
    import build_lab
    assert build_lab.slim_crypto_paper(None) is None
    d = {"label": "x", "started": "2026-12-16", "start_equity": 26000, "equity": 26100, "equity_history": [["2026-12-16", 26000]] * 200,
         "targets": {"BTC/USD": 0.1}, "notes": {"BTC/USD": "long"}, "held": {"BTC/USD": 2600}, "held_pl": {"BTC/USD": 12.5},
         "last_run": "2026-12-17T00:15:00+00:00", "orders": [{"date": f"2026-12-{i:02d}"} for i in range(1, 29)] * 3}
    s = build_lab.slim_crypto_paper(d)
    assert len(s["orders"]) == 60 and s["orders"][0]["date"] == "2026-12-28" and len(s["equity_history"]) == 120
    assert s["coins"] == [{"coin": "BTC/USD", "target": 0.1, "note": "long", "held": 2600, "pl": 12.5}]
