"""Orders are sized from the account's settled position (not the orders sent), and the kill switch covers the crypto book.
Fake clients and a fake clock: no network, no sleeping, nothing written outside tmp_path."""
import csv
import json
from datetime import date, datetime, timezone
from types import SimpleNamespace as NS

import numpy as np
import pandas as pd
import pytest

import crypto_mom_paper as C
import live_noise as ln
import noise_orders

NY = ln.NY
DAY = date(2026, 11, 3)
PTS = ln.schedule(datetime(2026, 11, 3, 9, 0, tzinfo=NY))
NIGHT = datetime(2026, 11, 3, 0, 15, tzinfo=timezone.utc)


def at(h, m):
    return datetime(2026, 11, 3, h, m, 30, tzinfo=NY)


class Clock:
    def __init__(self):
        self.t, self.hooks = 0.0, []

    def monotonic(self):
        return self.t

    time = monotonic

    def sleep(self, s):
        self.t += s
        for h in list(self.hooks):
            h()


class Broker:
    """mode per submitted order: "fill" | "none" (stays open) | "partial" (half fills, rest open)."""
    def __init__(self, held=None, equity=25000.0, last=25000.0):
        self.held, self.open, self.sent, self.cancelled, self.closed = dict(held or {}), [], [], [], []
        self.eq, self.last, self.mode, self.stuck, self.crypto = equity, last, [], False, {}

    def get_account(self):
        return NS(equity=str(self.eq), last_equity=str(self.last), account_number="PA1")

    def submit(self, _tr, qty, tif, sym):
        self.sent.append((sym, qty))
        mode = self.mode.pop(0) if self.mode else "fill"
        got = {"fill": qty, "none": 0, "partial": int(qty / 2)}[mode]
        self.held[sym] = self.held.get(sym, 0) + got
        if got != qty:
            self.open.append(NS(id=f"o{len(self.sent)}", symbol=sym, left=qty - got, asset_class="us_equity"))
        return f"o{len(self.sent)}"

    def fill_open(self):
        for o in self.open:
            self.held[o.symbol] = self.held.get(o.symbol, 0) + o.left
        self.open = []

    def get_orders(self, req):
        return [o for o in self.open if req.symbols is None or o.symbol in req.symbols]

    def cancel_order_by_id(self, oid):
        if self.stuck:
            raise RuntimeError("order is filling")
        self.cancelled.append(oid)
        self.open = [o for o in self.open if o.id != oid]

    def get_all_positions(self):
        eq = [NS(symbol=s, qty=str(q), asset_class="us_equity") for s, q in self.held.items() if q]
        cr = [NS(symbol=s, qty=str(q), market_value=str(q * 1000), asset_class="crypto", unrealized_pl="0")
              for s, q in self.crypto.items() if q]
        return eq + cr

    def close_position(self, sym):
        self.closed.append(sym)
        self.crypto[sym] = 0
        return NS(status=NS(value="accepted"))

    def submit_order(self, req):
        self.sent.append((req.symbol, req.side.value))
        return NS(status=NS(value="accepted"))


@pytest.fixture
def env(tmp_path, monkeypatch):
    alerts, clock, side = [], Clock(), {"px": 90.0}
    monkeypatch.setattr(ln, "state_path", lambda sym: tmp_path / f"s_{sym}.json")
    monkeypatch.setattr(ln, "LOG", tmp_path / "noise_live.csv")
    monkeypatch.setattr(ln, "RISK", tmp_path / "noise_risk.json")
    monkeypatch.setattr(ln, "SNAPSHOT", tmp_path / "snap.json")
    monkeypatch.setattr(ln, "alert", alerts.append)
    monkeypatch.setattr(noise_orders, "time", clock)

    def bars(dc, now, sym):
        idx = pd.date_range("2026-11-03 09:30", periods=30, freq="min", tz=NY)
        c = np.r_[np.full(29, 100.0), side["px"]]  # 90 = short, 110 = long, 100 = flat
        return pd.DataFrame({"open": np.r_[100.0, c[:-1]], "high": c, "low": c, "close": c, "volume": 1000.0}, index=idx)

    monkeypatch.setattr(ln, "history_bands", lambda dc, today, sym: (np.full(390, 0.01), 100.0, date(2026, 11, 2)))
    monkeypatch.setattr(ln, "today_bars", bars)

    def make(**k):
        tr = Broker(**k)
        monkeypatch.setattr(ln, "submit", tr.submit)
        return tr

    return NS(make=make, alerts=alerts, clock=clock, side=side, tmp=tmp_path)


def state(qty=0, moc=False, done=("10:00",)):
    ln.save_state("SPY", {"date": str(DAY), "qty": qty, "moc": moc, "done": list(done)})


def check(tr, point="11:00"):
    ln.act_check(tr, None, at(11, 1), 0.2, "SPY", point)  # 25000 x 0.2 / 90 = 55 shares short, / 110 = 45 long


def events():
    return [r["event"] for r in csv.DictReader(ln.LOG.open())]


# ---------- sizing from the real position ----------
def test_unfilled_order_is_not_counted_as_held(env):
    """The reproduced case: state +18, account 0, target short 18 used to send -36."""
    env.side["px"] = 90.0
    tr = env.make()
    state(qty=18)
    ln.act_check(tr, None, at(11, 1), 18 * 90 / 25000 + 1e-9, "SPY", "11:00")
    assert tr.sent == [("SPY", -18)] and tr.held["SPY"] == -18
    assert ln.load_state(DAY, "SPY")["qty"] == -18 and "position mismatch" in events()
    assert "real position was used" in ln.LOG.read_text() and env.alerts == []


@pytest.mark.parametrize("mode,real", [("none", 0), ("partial", 22)])
def test_order_not_fully_filled_saves_real_qty_and_alerts_once(env, mode, real):
    env.side["px"] = 110.0
    tr = env.make()
    tr.mode = [mode]
    check(tr)
    s = ln.load_state(DAY, "SPY")
    assert s["qty"] == real and "11:00" in s["done"] and tr.cancelled == ["o1"] and tr.open == []
    assert events().count("order not filled") == 1 and len(env.alerts) == 1
    check(tr, "12:00")  # the next check sends only the missing shares
    assert tr.sent[-1] == ("SPY", 45 - real) and tr.held["SPY"] == 45


def test_late_fill_is_waited_for(env):
    env.side["px"] = 110.0
    tr = env.make()
    tr.mode = ["none"]
    env.clock.hooks.append(lambda: env.clock.t >= 6 and tr.fill_open())
    check(tr)
    assert ln.load_state(DAY, "SPY")["qty"] == 45 and tr.cancelled == [] and env.alerts == []


def test_uncancellable_order_raises_and_point_stays_open(env):
    tr = env.make()
    tr.open, tr.stuck = [NS(id="x", symbol="SPY", left=18)], True
    state(qty=18)
    with pytest.raises(RuntimeError):
        check(tr)
    assert tr.sent == [] and ln.load_state(DAY, "SPY")["done"] == ["10:00"]
    with pytest.raises(RuntimeError):
        ln.settled_qty(tr, "SPY", timeout=0)
    assert [a["kind"] for a in ln.plan_once(at(11, 31), PTS, {"SPY": ln.load_state(DAY, "SPY")}, {}) if a["kind"] == "check"] == ["check"]


def test_confirmation_error_still_saves_done(env):
    env.side["px"] = 110.0
    tr = env.make()
    tr.mode, tr.stuck = ["none"], True
    check(tr)
    s = ln.load_state(DAY, "SPY")
    assert "11:00" in s["done"] and s["qty"] == 45 and len(env.alerts) == 1 and "order not filled" in events()


def test_safety_then_check_does_not_count_the_pending_close_twice(env):
    env.side["px"] = 110.0
    tr = env.make(held={"SPY": 12})
    tr.mode = ["none"]  # the safety close is still open when the check runs
    ln.act_safety(tr, at(11, 1), "SPY", 12)
    env.clock.hooks.append(lambda: tr.fill_open())
    check(tr)
    assert tr.sent == [("SPY", -12), ("SPY", 45)] and tr.held["SPY"] == 45


# ---------- close-out ----------
def test_flatten_not_filled_keeps_moc_false_and_rerun_closes_once(env):
    tr = env.make(held={"SPY": -16})
    tr.mode = ["none"]
    state(qty=-16, done=("15:00",))
    ln.act_flatten(tr, at(15, 56), "SPY")
    s = ln.load_state(DAY, "SPY")
    assert s["qty"] == -16 and s["moc"] is False and len(env.alerts) == 1 and tr.cancelled == []
    assert env.clock.t <= 60
    acts = ln.plan_once(at(15, 57), PTS, {"SPY": s}, ln.held_qty(tr))
    assert [a["kind"] for a in acts] == ["flatten_market"]
    ln.act_flatten(tr, at(15, 57), "SPY")  # the pending close is cancelled, then one new close
    assert tr.sent == [("SPY", 16), ("SPY", 16)] and tr.cancelled == ["o1"] and tr.held["SPY"] == 0
    assert ln.load_state(DAY, "SPY")["moc"] is True
    ln.act_flatten(tr, at(15, 58), "SPY")
    assert len(tr.sent) == 2


def test_flatten_rerun_after_the_pending_close_filled_sends_nothing(env):
    tr = env.make(held={"SPY": 16})
    tr.mode = ["none"]
    state(qty=16, done=("15:00",))
    ln.act_flatten(tr, at(15, 56), "SPY")
    tr.fill_open()
    ln.act_flatten(tr, at(15, 57), "SPY")
    assert tr.sent == [("SPY", -16)] and tr.held["SPY"] == 0 and ln.load_state(DAY, "SPY")["moc"] is True


def test_flatten_with_uncancellable_order_sends_nothing(env):
    tr = env.make(held={"SPY": 16})
    tr.open, tr.stuck = [NS(id="x", symbol="SPY", left=-16)], True
    state(qty=16)
    with pytest.raises(RuntimeError):
        ln.act_flatten(tr, at(15, 56), "SPY")
    assert tr.sent == [] and ln.load_state(DAY, "SPY")["moc"] is False and len(env.alerts) == 1 and env.clock.t <= 60


def test_risk_flatten_not_filled_is_not_marked_closed(env):
    tr = env.make(held={"SPY": 16})
    tr.mode = ["none"]
    state(qty=16)
    assert ln.risk_flatten(tr, at(11, 1), "daily loss stop") == ["SPY"]
    s = ln.load_state(DAY, "SPY")
    assert s["qty"] == 16 and s["moc"] is False


# ---------- kill switch and the crypto book ----------
def crypto_broker(env, equity, **k):
    tr = env.make(equity=equity, last=equity, **k)
    tr.crypto = {"BTCUSD": 0.1, "ETHUSD": 2.0}
    return tr


def test_kill_closes_crypto_too_and_keeps_doing_so(env):
    tr = crypto_broker(env, 21000.0, held={"SPY": 10})
    tr.open = [NS(id="c1", symbol="BTC/USD", left=0, asset_class="crypto")]
    ln.save_risk({"peak": 25000.0})
    assert ln.risk_step(tr, at(11, 1), PTS) == (False, [])
    assert tr.held["SPY"] == 0 and tr.closed == ["BTCUSD", "ETHUSD"] and tr.cancelled == ["c1"] and len(env.alerts) == 1
    tr.crypto["SOLUSD"] = 3.0
    assert ln.risk_step(tr, at(11, 31), PTS) == (False, [])
    assert tr.closed[-1] == "SOLUSD" and len(env.alerts) == 1


def test_crypto_failure_does_not_stop_the_stock_flatten(env):
    tr = crypto_broker(env, 21000.0, held={"SPY": 10, "QQQ": -4})
    def boom(sym): raise RuntimeError("down")
    tr.close_position = boom
    ln.save_risk({"peak": 25000.0})
    assert ln.risk_step(tr, at(11, 1), PTS) == (False, ["BTCUSD", "ETHUSD"])
    assert tr.held == {"SPY": 0, "QQQ": 0} and ln.load_risk()["killed"]


def test_daily_stop_leaves_crypto(env):
    tr = crypto_broker(env, 24000.0, held={"SPY": 10})
    tr.last = 25000.0
    assert ln.risk_step(tr, at(11, 1), PTS) == (False, [])
    assert ln.risk_step(tr, at(11, 31), PTS) == (False, [])
    assert tr.held["SPY"] == 0 and tr.closed == [] and tr.crypto["BTCUSD"] == 0.1


def rising(coins, now):
    start = pd.Timestamp("2026-07-01", tz="UTC")
    bars = [(start + pd.Timedelta(hours=h), 100 * 1.003 ** (h // 24)) for h in range(24 * 100)]
    return {c: [(t.to_pydatetime(), p) for t, p in bars] for c in coins}


def test_killed_crypto_run_exits_all_and_buys_nothing(env):
    tr = crypto_broker(env, 25000.0)
    ln.save_risk({"peak": 25000.0, "killed": True})
    res = C.run(tr, NIGHT, hourly_fn=rising)
    assert tr.closed == ["BTCUSD", "ETHUSD"] and tr.sent == [] and set(res["targets"].values()) == {0.0}
    assert set(res["notes"].values()) == {"kill switch"} and "KILL SWITCH" in C.message(res) and env.alerts == []


def test_killed_exit_survives_a_data_outage(env):
    tr = crypto_broker(env, 25000.0)
    ln.save_risk({"killed": True, "peak": 25000.0})
    def down(coins, now): raise OSError("no data")
    assert C.run(tr, NIGHT, hourly_fn=down)["day"] == "2026-11-02" and tr.closed == ["BTCUSD", "ETHUSD"]


def test_new_kill_from_the_crypto_run_persists_and_alerts_once(env):
    tr = crypto_broker(env, 22000.0)
    ln.save_risk({"peak": 25000.0})
    C.run(tr, NIGHT, hourly_fn=rising)
    r = ln.load_risk()
    assert r["killed"] and r["kill_equity"] == 22000.0 and r["kill_peak"] == 25000.0 and r["kill_time"] == "2026-11-02 19:15:00"
    assert tr.closed == ["BTCUSD", "ETHUSD"] and tr.sent == []
    C.run(tr, NIGHT, hourly_fn=rising)
    assert len(env.alerts) == 1 and "KILL SWITCH" in env.alerts[0]
    ln.rearm(tr, at(9, 0))  # the existing re-arm clears it for the crypto book too
    C.run(tr, NIGHT, hourly_fn=rising)
    assert len(tr.sent) == 3


def test_crypto_run_updates_the_peak(env):
    ln.save_risk({"peak": 25000.0})
    C.run(env.make(equity=26000.0), NIGHT, hourly_fn=rising)
    assert ln.load_risk() == {"peak": 26000.0}


def test_dry_run_writes_nothing(env):
    tr = crypto_broker(env, 20000.0)
    res = C.run(tr, NIGHT, hourly_fn=rising, dry_run=True)
    assert res["risk"] == "killed" and not ln.RISK.exists() and env.alerts == [] and tr.sent == [] and tr.closed == []


@pytest.mark.parametrize("text", ["{not json", "[1]"])
def test_unreadable_risk_file_means_no_buys(env, text):
    tr = env.make()
    ln.RISK.write_text(text)
    res = C.run(tr, NIGHT, hourly_fn=rising)
    assert tr.sent == [] and res["orders"] == [] and "no buys" in res["notes"]["BTC/USD"] and "unreadable" in C.message(res)
    assert ln.RISK.read_text() == text


def test_halted_day_leaves_crypto_run_normal(env):
    tr = env.make(equity=24000.0)
    ln.save_risk({"peak": 25000.0, "halted_day": True, "date": "2026-11-03"})
    res = C.run(tr, NIGHT, hourly_fn=rising)
    assert res["risk"] == "ok" and [s for s, _ in tr.sent] == ["BTC/USD", "ETH/USD", "SOL/USD"]
    assert "killed" not in ln.load_risk()


def test_crypto_workflow_commits_the_risk_file():
    text = (ln.ROOT / ".github" / "workflows" / "crypto_mom_paper.yml").read_text()
    assert "agent_memory/noise_risk.json" in text.split("Commit the state")[1]


@pytest.mark.parametrize("text", ["{broken", "[]"])
def test_unreadable_risk_file_stops_the_noise_band_and_is_left_alone(env, text):
    tr = env.make(held={"SPY": 18})
    ln.RISK.write_text(text)
    proceed, failed = ln.risk_step(tr, at(11, 1), PTS)
    assert proceed is False and "unreadable" in failed[0]      # the failed run sends the Telegram alert
    assert tr.sent == [("SPY", -18)] and ln.RISK.read_text() == text
    ln.rearm(tr, at(11, 2))                                    # re-arming writes a fresh file
    assert not ln.risk_unreadable()


# ---------- half days ----------
def test_half_day_flattens_before_the_early_close(env):
    day = datetime(2026, 12, 24, 9, 0, tzinfo=NY)
    pts = ln.early_close_points(ln.schedule(day), datetime(2026, 12, 24, 13, 0, tzinfo=NY))
    assert [f"{p:%H:%M}" for p in pts] == ["10:00", "11:00", "12:00", "12:30"]
    st = {"SPY": {"date": "2026-12-24", "qty": 18, "done": ["12:00"], "moc": False}}
    acts = ln.plan_once(datetime(2026, 12, 24, 12, 31, 30, tzinfo=NY), pts, st, {"SPY": 18})
    assert [a["kind"] for a in acts] == ["flatten_market"]
    st["SPY"].update(qty=0, moc=True)                          # the 12:56 retry does nothing once flat
    assert ln.plan_once(datetime(2026, 12, 24, 12, 56, 30, tzinfo=NY), pts, st, {}) == []


def test_normal_day_schedule_is_unchanged(env):
    assert ln.early_close_points(PTS, datetime(2026, 11, 3, 16, 0, tzinfo=NY)) == PTS
    assert ln.early_close_points(PTS, None) == PTS
    assert ln.early_close_points(PTS, datetime(2026, 11, 4, 13, 0, tzinfo=NY)) == PTS   # another day's close


def test_main_uses_the_exchange_close(env, monkeypatch):
    seen = []
    clock = NS(is_open=True, next_close=datetime.now(NY).replace(hour=13, minute=0, second=0, microsecond=0))
    monkeypatch.setattr(ln, "clients", lambda: (NS(get_clock=lambda: clock), None))
    monkeypatch.setattr(ln, "risk_step", lambda tr, now, pts: seen.append(pts) or (False, []))
    monkeypatch.setattr(ln, "snapshot", lambda tr: None)
    monkeypatch.setattr("sys.argv", ["live_noise.py", "--once"])
    ln.main()
    assert f"{seen[0][-1]:%H:%M}" == "12:30"
