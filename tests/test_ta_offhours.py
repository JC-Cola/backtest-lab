"""System C off-hours stop-exit (ta_offhours) and its regular-session hand-off. Fakes only: no network, no orders."""
from datetime import date, datetime, time as dtime, timedelta, timezone
from types import SimpleNamespace

import pytest

import ta_broker as TB
import ta_monitor as M
import ta_offhours as OH
from test_ta_plan import BREACH, FakeBroker, NOW, _pending, bar, mkstate

HOLIDAYS = {date(2026, 11, 26), date(2026, 12, 25), date(2027, 1, 1)}
EARLY = {date(2026, 11, 27), date(2026, 12, 24)}
PRE_NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)        # Tue 07:00 EST
ON_NOW = datetime(2026, 12, 8, 7, 0, tzinfo=timezone.utc)          # Tue 02:00 EST (overnight)


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


class OHBroker(FakeBroker):
    def __init__(self, *a, **k):
        super().__init__(*a, open_=False, **k)
        self.reqs, self.attrs = [], ["overnight_tradable", "shortable"]

    def get_calendar(self, req):
        out, d = [], req.start
        while d <= req.end:
            if d.weekday() < 5 and d not in HOLIDAYS:
                out.append(SimpleNamespace(date=d, open=datetime.combine(d, dtime(9, 30)),
                                           close=datetime.combine(d, dtime(13, 0) if d in EARLY else dtime(16, 0))))
            d += timedelta(days=1)
        return out

    def get_asset(self, sym):
        return SimpleNamespace(attributes=list(self.attrs))

    def get_orders(self, filter=None):
        return [o for o in self.orders.values() if o.status in ("new", "accepted", "held", "partially_filled")]

    def cancel_order_by_id(self, oid):
        if self.orders[oid].status == "partially_filled":
            self.log.append(("cancel", oid))
            self.orders[oid].status = "canceled"
            return
        super().cancel_order_by_id(oid)

    def submit_order(self, req):
        self.reqs.append(req)
        return super().submit_order(req)

    def nx(self):
        return [o for o in self.orders.values() if str(o.client_order_id).startswith("tap-nx-")]


def fresh(now, close, ago=25):
    """A completed bar ending 20 minutes before `now` (the SIP delay), unless `ago` says otherwise."""
    return {"NBIS": ((now - timedelta(minutes=ago)).strftime("%Y-%m-%dT%H:%M:%SZ"), close)}


def go(b, st, now, close, session="pre", ago=25):
    return OH.run(b, st, fresh(now, close, ago), session, now, lambda s: None)


def setup(protect=True, qty=19.0):
    b, st = OHBroker({"NBIS": qty}), mkstate()
    if protect:
        M.protect_all(b, st, now=NOW)           # GTC stop at 110 for the whole position (order o1)
        b.log.clear()
        b.reqs.clear()
    return b, st


# ---------- session detection ----------
@pytest.mark.parametrize("when,want", [
    (utc(2026, 12, 8, 8, 59), "overnight"),     # Tue 03:59 EST
    (utc(2026, 12, 8, 9, 0), "pre"),            # 04:00 EST
    (utc(2026, 12, 8, 14, 29), "pre"),          # 09:29
    (utc(2026, 12, 8, 14, 30), None),           # regular session (clock decides, not us)
    (utc(2026, 12, 8, 20, 59), None),
    (utc(2026, 12, 8, 21, 0), "post"),          # 16:00 EST
    (utc(2026, 12, 9, 0, 59), "post"),          # 19:59 EST
    (utc(2026, 12, 9, 1, 0), None),             # 20:00-21:00 break
    (utc(2026, 12, 9, 1, 59), None),
    (utc(2026, 12, 9, 2, 0), "overnight"),      # Tue 21:00 EST, Wed is a trading day
    (utc(2026, 6, 9, 7, 59), "overnight"),      # EDT: 03:59
    (utc(2026, 6, 9, 8, 0), "pre"),             # EDT: 04:00
    (utc(2026, 6, 9, 20, 0), "post"),           # EDT: 16:00
    (utc(2026, 12, 7, 1, 59), None),            # Sunday 20:59 EST
    (utc(2026, 12, 7, 2, 0), "overnight"),      # Sunday 21:00 EST -> Monday's session
    (utc(2026, 12, 7, 6, 0), "overnight"),      # Monday 01:00 EST
    (utc(2026, 12, 11, 22, 0), "post"),         # Friday 17:00 EST
    (utc(2026, 12, 12, 2, 0), None),            # Friday 21:00 EST: Saturday never trades
    (utc(2026, 12, 12, 15, 0), None),           # Saturday
    (utc(2026, 12, 25, 15, 0), None),           # holiday (Fri)
    (utc(2026, 12, 25, 2, 0), None),            # Thursday night before the holiday: no overnight session
    (utc(2026, 12, 25, 12, 0), None),           # holiday pre-market
    (utc(2026, 12, 28, 2, 0), "overnight"),     # Sunday 21:00 EST 12-27 -> Monday 12-28
    (utc(2026, 12, 24, 17, 59), None),          # early close 13:00 EST: 12:59 is still the regular session
    (utc(2026, 12, 24, 18, 0), "post"),         # post starts at the early close, not at 16:00
    (utc(2026, 12, 24, 21, 30), "post"),
])
def test_session_at(when, want):
    assert OH.session_at(OHBroker(), when) == want


# ---------- breach detection ----------
def test_long_breach_places_one_limit_exit_after_cancelling_the_stop():
    b, st = setup()
    ev = go(b, st, PRE_NOW, 109.0)
    assert [x[0] for x in b.log] == ["cancel", "submit"] and b.log[0][1] == "o1"       # stop cancelled first
    req = b.reqs[-1]
    assert (req.symbol, req.qty, req.side.value, req.type.value, req.time_in_force.value) == ("NBIS", 19, "sell", "limit", "day")
    assert req.extended_hours is True and req.limit_price == 107.91                      # 109 * 0.99
    assert req.client_order_id == "tap-nx-NBIS-2026-11-12-202612081200"
    rec = st["plans"]["NBIS"]
    ox = rec["offhours_exit"]
    assert rec["status"] == "active" and rec["placed"] is None
    assert (ox["qty"], ox["side"], ox["limit"], ox["stop"], ox["price"], ox["session"], ox["tries"]) == (19, "sell", 107.91, 110.0, 109.0, "pre", 1)
    assert len(ev) == 2 and all(e.startswith("[pre] NBIS:") for e in ev) and "LIMIT 19 sh @ $107.91" in ev[1]


def test_short_breach_buys_to_cover_one_percent_above():
    b, st = OHBroker({"NBIS": -7.0}), mkstate()
    rec = st["plans"]["NBIS"]
    rec["plan"].update(side="short", stop=120.0)
    go(b, st, PRE_NOW, 121.0)
    req = b.reqs[-1]
    assert (req.side.value, req.qty, req.limit_price, req.extended_hours) == ("buy", 7, 122.21, True)
    assert go(OHBroker({"NBIS": -7.0}), mkstate(), PRE_NOW, 119.0) == [] and len(b.reqs) == 1   # 119 < 120: no breach for a short


def test_no_breach_no_action_and_limit_math():
    b, st = setup()
    assert go(b, st, PRE_NOW, 110.01) == [] and not b.reqs and not b.log
    assert (OH._limit(0.5, "sell"), OH._limit(0.8333, "buy"), OH._limit(120, "buy"), OH._limit(110, "sell")) == (0.495, 0.8416, 121.2, 108.9)


def test_exactly_at_stop_counts_as_breach():
    b, st = setup()
    go(b, st, PRE_NOW, 110.0)
    assert len(b.nx()) == 1


# ---------- stale data ----------
def test_stale_bar_no_action_and_noted_once_in_state():
    b, st = setup()
    assert go(b, st, PRE_NOW, 100.0, ago=60) == [] and not b.reqs                       # bar ended 55 min ago > 45
    assert st["plans"]["NBIS"]["offhours_note"] == "stale"
    snap = repr(st)
    assert go(b, st, PRE_NOW, 100.0, ago=60) == [] and repr(st) == snap and not b.log
    assert OH.run(b, st, {}, "pre", PRE_NOW, lambda s: None) == []                      # no bar at all
    assert go(b, st, PRE_NOW, 100.0, ago=26)                                            # fresh again -> acts, note cleared
    assert "offhours_note" not in st["plans"]["NBIS"]


def test_bar_age_boundary():
    assert OH._close(fresh(PRE_NOW, 5.0, ago=50)["NBIS"], PRE_NOW) == 5.0               # ended 45 min ago: not older than 45
    assert OH._close(fresh(PRE_NOW, 5.0, ago=51)["NBIS"], PRE_NOW) is None


def test_fetch_uses_sip_end_minus_16_and_last_completed_bar():
    seen = []

    class R:
        def __enter__(s):
            return s

        def __exit__(s, *a):
            return False

        def read(s, *a):
            import json
            return json.dumps({"bars": {"NBIS": [{"t": "2026-12-08T11:30:00Z", "c": 111.0}, {"t": "2026-12-08T11:35:00Z", "c": 109.5},
                                                  {"t": "2026-12-08T11:40:00Z", "c": 99.0}]}}).encode()

    def fake_open(req, timeout=0):
        seen.append(req.full_url)
        return R()
    import os
    os.environ["ALPACA_API_KEY"], os.environ["ALPACA_SECRET_KEY"] = "k", "s"
    try:
        out = OH.fetch_5min_delayed(["NBIS"], PRE_NOW, urlopen=fake_open)
    finally:
        os.environ.pop("ALPACA_API_KEY"), os.environ.pop("ALPACA_SECRET_KEY")
    assert "feed=sip" in seen[0] and "end=2026-12-08T11%3A44%3A00Z" in seen[0]
    assert out == {"NBIS": ("2026-12-08T11:35:00Z", 109.5)}                             # 11:40 bar ends 11:45 > end 11:44


# ---------- overnight tradability ----------
def test_not_overnight_tradable_waits_for_premarket():
    b, st = setup()
    b.attrs = ["shortable"]
    assert go(b, st, ON_NOW, 100.0, session="overnight") == [] and not b.reqs and not b.log
    assert st["plans"]["NBIS"]["offhours_note"] == "not_overnight_tradable"
    assert go(b, st, PRE_NOW, 100.0, session="pre")                                     # pre-market does not need the attribute
    assert b.reqs[-1].limit_price == 99.0


def test_overnight_tradable_trades_overnight_and_asset_is_cached_per_run():
    b, st = setup()
    calls = []
    b.get_asset = lambda sym: (calls.append(sym), SimpleNamespace(attributes=["overnight_tradable"]))[1]
    ev = go(b, st, ON_NOW, 100.0, session="overnight")
    assert ev[0].startswith("[overnight]") and b.reqs[-1].extended_hours and calls == ["NBIS"]


# ---------- pending order guard ----------
def test_pending_order_skips_with_one_note():
    b, st = setup()
    _pending(b, "NBIS", "sell")
    assert go(b, st, PRE_NOW, 100.0) == [] and not b.reqs and not b.log
    assert st["plans"]["NBIS"]["offhours_note"] == "pending"
    assert go(b, st, PRE_NOW + timedelta(minutes=15), 100.0) == [] and not b.log


# ---------- fill / adverse / retries ----------
def test_fill_marks_exited_once():
    b, st = setup()
    go(b, st, PRE_NOW, 109.0)
    o = b.nx()[0]
    o.status, o.filled_qty, b.pos["NBIS"] = "filled", "19", 0
    ev = go(b, st, PRE_NOW + timedelta(minutes=15), 108.0)
    rec = st["plans"]["NBIS"]
    assert rec["status"] == "exited" and len(ev) == 1 and "FILLED" in ev[0] and "SELL 19 sh" in ev[0] and rec["offhours_exit"]["filled_at"]
    assert "off-hours exit filled" in rec["log"][-1]
    assert go(b, st, PRE_NOW + timedelta(minutes=30), 108.0) == [] and len(b.reqs) == 1


def test_open_order_left_alone_unless_adverse_then_replaced_up_to_six_tries():
    b, st = setup()
    go(b, st, PRE_NOW, 109.0)                                                           # limit 107.91
    t = PRE_NOW
    assert go(b, st, t + timedelta(minutes=15), 107.5) == [] and len(b.nx()) == 1       # within 0.5% beyond the limit (107.37)
    close = 107.0
    for k in range(2, 7):
        t += timedelta(minutes=15)
        ev = go(b, st, t, close)
        assert len(ev) == 2 and "cancelled" in ev[0] and "try %d" % k in ev[1]
        assert b.reqs[-1].limit_price == round(close * 0.99, 2) and st["plans"]["NBIS"]["offhours_exit"]["tries"] == k
        live = [o for o in b.get_orders() if o.symbol == "NBIS"]
        assert len(live) == 1                                                           # always exactly one live order
        close = round(close * 0.98, 2)
    t += timedelta(minutes=15)
    ev = go(b, st, t, close)                                                            # 6 tries used: leave it and alert once
    assert len(ev) == 1 and "after 6 tries" in ev[0] and len(b.reqs) == 6
    assert go(b, st, t + timedelta(minutes=15), close) == [] and len(b.reqs) == 6


def test_partial_fill_replace_uses_remaining_shares():
    b, st = setup()
    go(b, st, PRE_NOW, 109.0)
    o = b.nx()[0]
    o.status, o.filled_qty, b.pos["NBIS"] = "partially_filled", "7", 12.0
    assert go(b, st, PRE_NOW + timedelta(minutes=15), 108.0) == []                      # not adverse: leave the working order
    ev = go(b, st, PRE_NOW + timedelta(minutes=30), 105.0)
    assert b.reqs[-1].qty == 12 and len(ev) == 2 and st["plans"]["NBIS"]["offhours_exit"]["qty"] == 12


def test_dead_order_replaced_next_run_if_still_breached_for_remaining_shares():
    b, st = setup()
    go(b, st, PRE_NOW, 109.0)
    o = b.nx()[0]
    o.status, o.filled_qty, b.pos["NBIS"] = "canceled", "5", 14.0                       # expired/cancelled after a partial fill
    ev = go(b, st, PRE_NOW + timedelta(minutes=15), 109.0)
    assert b.reqs[-1].qty == 14 and st["plans"]["NBIS"]["offhours_exit"]["tries"] == 2 and "try 2" in ev[-1]


def test_dead_order_dropped_when_price_is_back_inside_the_stop():
    b, st = setup()
    go(b, st, PRE_NOW, 109.0)
    b.nx()[0].status = "rejected"
    ev = go(b, st, PRE_NOW + timedelta(minutes=15), 118.0)
    assert len(ev) == 1 and "back inside" in ev[0] and "offhours_exit" not in st["plans"]["NBIS"] and len(b.reqs) == 1


# ---------- idempotency ----------
def test_two_runs_one_order_and_adopts_a_live_order_when_state_was_lost():
    b, st = setup()
    go(b, st, PRE_NOW, 109.0)
    assert go(b, st, PRE_NOW, 109.0) == [] and len(b.reqs) == 1                         # same minute, same state
    assert go(b, st, PRE_NOW + timedelta(minutes=15), 109.0) == [] and len(b.reqs) == 1
    st["plans"]["NBIS"].pop("offhours_exit")                                            # state commit lost
    assert go(b, st, PRE_NOW + timedelta(minutes=30), 109.0) == [] and len(b.reqs) == 1
    assert st["plans"]["NBIS"]["offhours_exit"]["adopted"] is True


def test_monitor_end_to_end_message_session_and_quiet_rerun(tmp_path):
    path, sent = tmp_path / "plans.json", []
    b, st = setup()
    M.save(st, path)
    kw = dict(off_bars_fn=lambda syms, now: fresh(now, 109.0), send=sent.append, sleep=lambda s: None)
    assert M.monitor(b, path, now=PRE_NOW, **kw) == 0
    assert len(sent) == 1 and "[pre]" in sent[0] and "paper" in sent[0] and len(b.reqs) == 1
    before = path.read_text()
    assert M.monitor(b, path, now=PRE_NOW + timedelta(minutes=15), **kw) == 0
    assert len(sent) == 1 and path.read_text() == before and len(b.reqs) == 1
    assert M.monitor(b, path, now=utc(2026, 12, 8, 17, 0), **kw) == 0                   # 12:00 EST, clock closed (halt): no session
    assert len(sent) == 1 and len(b.reqs) == 1


def test_no_session_does_not_fetch_bars(tmp_path, capsys):
    M.save(mkstate(), tmp_path / "p.json")
    b = OHBroker({"NBIS": 19.0})
    boom = lambda *a: (_ for _ in ()).throw(AssertionError("fetched"))
    assert M.monitor(b, tmp_path / "p.json", off_bars_fn=boom, now=utc(2026, 12, 9, 1, 30)) == 0
    assert "no session" in capsys.readouterr().out


# ---------- regular-session hand-off ----------
def _with_open_exit():
    b, st = setup()
    go(b, st, PRE_NOW, 109.0)
    b.open_ = True
    return b, st


def test_open_cancels_tap_nx_and_breach_path_market_exits(monkeypatch):
    b, st = _with_open_exit()
    nx = b.nx()[0]
    monkeypatch.setattr(TB, "place_protection", lambda *a, **k: (_ for _ in ()).throw(RuntimeError(BREACH)))
    ev = M.run_once(b, st, {"NBIS": bar(0, 105.0)}, NOW, lambda s: None)
    rec = st["plans"]["NBIS"]
    assert nx.status == "canceled" and ("cancel", nx.id) in b.log
    assert any("market open, cancelled the off-hours exit order" in e for e in ev)
    assert any("SOLD 19 sh at market" in e and "regular market exit" in e for e in ev)
    assert rec["status"] == "exited" and rec["stop_exit"]["cid"].startswith("tap-bx-") and "offhours_exit" not in rec


def test_open_with_recovered_price_replaces_the_gtc_stop():
    b, st = _with_open_exit()
    nx = b.nx()[0]
    ev = M.run_once(b, st, {"NBIS": bar(0, 118.0)}, NOW, lambda s: None)
    rec = st["plans"]["NBIS"]
    assert nx.status == "canceled" and rec["status"] == "active" and "offhours_exit" not in rec
    assert rec["placed"]["stop"] == 110.0 and rec["placed"]["qty"] == 19
    assert any("recovered before the open" in e for e in ev) and "recovered before the open" in rec["log"][-1]
    stop = [o for o in b.orders.values() if o.order_type == "stop" and o.status == "new"]
    assert len(stop) == 1 and stop[0].tif == "gtc"
    assert M.run_once(b, st, {"NBIS": bar(5, 118.0)}, NOW, lambda s: None) == []        # steady afterwards


def test_tap_nx_is_ours_not_a_pending_entry():
    b, st = _with_open_exit()
    rec = st["plans"]["NBIS"]
    ev = M.sync_protection(b, "NBIS", rec, 19.0, b.get_orders(), NOW, lambda s: None)
    assert "waiting for the pending" not in (ev or "") and "waiting_on" not in rec
    assert b.nx()[0].status == "canceled"                                              # treated as a stale protective order, replaced
