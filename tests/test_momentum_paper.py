"""momentum-1d paper twin: sizing, shorts, closes, flips, cancel-before-send, dry-run, idempotence, paper guard."""
from types import SimpleNamespace as NS

import pytest

import momentum_paper as MP
import ta_broker

DAY = "2026-12-16"


class FakeClient:
    def __init__(self, equity=100_000.0, held=None, open_orders=(), no_short=(), acct="PA123"):
        self.equity, self.held, self.no_short, self.acct = equity, dict(held or {}), set(no_short), acct
        self.open = {f"o{i}": o for i, o in enumerate(open_orders)}
        self.calls, self.sent = [], []

    def get_account(self):
        return NS(equity=str(self.equity), account_number=self.acct)

    def get_all_positions(self):
        return [NS(symbol=s, qty=str(abs(q)), side="short" if q < 0 else "long") for s, q in self.held.items()]

    def get_asset(self, sym):
        return NS(shortable=sym not in self.no_short, easy_to_borrow=sym not in self.no_short)

    def get_orders(self, filter=None):
        return [NS(id=i, symbol=s, client_order_id=f"x-{i}") for i, s in self.open.items()]

    def cancel_order_by_id(self, i):
        self.calls.append(("cancel", i))
        self.open.pop(i, None)

    def get_order_by_id(self, i):
        return NS(status="canceled")

    def submit_order(self, req):
        self.calls.append(("submit", req.symbol))
        assert not self.open, "orders still open while sending"
        self.sent.append((req.symbol, req.side.value, float(req.qty), req.client_order_id))
        return NS(status="accepted")


def tr(sym, side="long", sig=DAY, rule="momentum", hold=1, status="pending"):
    return {"id": f"{sym}|{sig}|{rule}|{hold}d", "symbol": sym, "signal_date": sig, "rule": rule, "hold": hold, "side": side, "status": status}


def closes(px):
    return lambda syms, asof: {s: px.get(s) for s in syms}


def go(c, trades, px, **kw):
    return MP.run(c, trades, DAY, closes_fn=closes(px), sleep=lambda s: None, **kw)


def test_sizing_split_and_cap():
    c = FakeClient()
    r = go(c, [tr("AAA"), tr("BBB"), tr("CCC")], {"AAA": 100.0, "BBB": 33.0, "CCC": 1000.0})
    # 3 trades: 1/3 of equity = 33,333 each > cap 20,000 -> 20,000 each
    assert {s: q for s, _, q, _ in c.sent} == {"AAA": 200, "BBB": 606, "CCC": 20}
    r1 = go(FakeClient(), [tr(f"S{i}") for i in range(10)], {f"S{i}": 10.0 for i in range(10)})
    assert all(o["qty"] == 1000 for o in r1["orders"])   # 10 trades: 10% each, under the cap


def test_only_matching_trades_whole_shares_and_zero_skipped():
    c = FakeClient(equity=1000.0)
    trades = [tr("AAA"), tr("OLD", sig="2026-12-15"), tr("R", rule="reversal"), tr("H5", hold=5), tr("DONE", status="open"), tr("EXP")]
    r = go(c, trades, {"AAA": 30.0, "EXP": 5000.0, "OLD": 1.0, "R": 1.0, "H5": 1.0, "DONE": 1.0})
    assert [s for s, *_ in c.sent] == ["AAA"]
    assert c.sent[0][2] == 6.0   # 2 candidates: 500 each, capped at 20% = 200 -> floor(200/30)
    assert any(s["symbol"] == "EXP" and "0 shares" in s["reason"] for s in r["skips"])


def test_short_and_unshortable_skipped():
    c = FakeClient(no_short={"BAD"})
    r = go(c, [tr("GOOD", "short"), tr("BAD", "short")], {"GOOD": 100.0, "BAD": 100.0})
    assert [(s, side) for s, side, *_ in c.sent] == [("GOOD", "sell")]
    assert any(s["symbol"] == "BAD" and "not shortable" in s["reason"] for s in r["skips"])


def test_closes_stale_and_leftover_positions():
    c = FakeClient(held={"BMY": -21, "NVDA": 17, "AAA": 5}, open_orders=["BMY", "NVDA"])
    r = go(c, [tr("AAA")], {"AAA": 100.0})
    sent = {s: (side, q) for s, side, q, _ in c.sent}
    assert sent["BMY"] == ("buy", 21.0) and sent["NVDA"] == ("sell", 17.0)
    assert sent["AAA"] == ("buy", 195.0)   # resize: target 200 minus 5 held
    assert r["cancelled"] == 2


def test_flip_sends_only_the_close():
    c = FakeClient(held={"AAA": 10})
    r = go(c, [tr("AAA", "short")], {"AAA": 100.0})
    assert [(s, side, q) for s, side, q, _ in c.sent] == [("AAA", "sell", 10.0)]
    assert any("flip" in s["reason"] for s in r["skips"])


def test_cancel_before_send_and_unique_ids():
    c = FakeClient(open_orders=["AAA", "ZZZ"])
    go(c, [tr("AAA"), tr("BBB")], {"AAA": 100.0, "BBB": 50.0})
    kinds = [k for k, _ in c.calls]
    assert kinds.index("submit") > max(i for i, k in enumerate(kinds) if k == "cancel")
    cids = [x[3] for x in c.sent]
    assert len(set(cids)) == len(cids) and all(x.startswith("mom1d-2026-12-16-") for x in cids)


def test_stuck_orders_abort_without_sending():
    c = FakeClient(open_orders=["AAA"])
    c.cancel_order_by_id = lambda i: None   # never leaves the book
    with pytest.raises(RuntimeError):
        go(c, [tr("AAA")], {"AAA": 100.0})
    assert not c.sent


def test_dry_run_sends_and_cancels_nothing():
    c = FakeClient(held={"NVDA": 17}, open_orders=["NVDA"])
    r = go(c, [tr("AAA")], {"AAA": 100.0}, dry_run=True)
    assert c.calls == [] and c.sent == [] and len(c.open) == 1
    assert {o["symbol"] for o in r["plan"]} == {"AAA", "NVDA"} and r["cancelled"] == 1


def test_rerun_is_idempotent():
    c = FakeClient(held={"NVDA": 17})
    a = go(c, [tr("AAA")], {"AAA": 100.0})
    first = list(c.sent)
    c.open = {"o1": "x", "o2": "y"}   # the first night's orders are still queued
    b = go(c, [tr("AAA")], {"AAA": 100.0})
    assert [(s, side, q) for s, side, q, _ in c.sent[len(first):]] == [(s, side, q) for s, side, q, _ in first]
    assert a["plan"] == b["plan"]


def test_refuses_non_paper_account():
    with pytest.raises(RuntimeError):
        ta_broker.client_from_env({ta_broker.KEY: "k", ta_broker.SECRET: "s"}, factory=lambda k, s: FakeClient(acct="12345"))


def test_main_never_raises_and_scrubs(monkeypatch, capsys):
    monkeypatch.setenv(ta_broker.KEY, "SECRETVALUE0123456789abcdef0123")
    def boom(*a, **k):
        raise RuntimeError("bad SECRETVALUE0123456789abcdef0123 key")
    monkeypatch.setattr(ta_broker, "client_from_env", boom)
    assert MP.main(["--asof", DAY, "--dry-run"]) == 0
    assert "SECRETVALUE" not in capsys.readouterr().err


def test_state_keeps_start_equity_and_replaces_rerun_rows():
    res = {"asof": DAY, "equity": 101.0, "orders": [{"date": DAY, "symbol": "A", "side": "buy", "qty": 1, "purpose": "open", "status": "accepted"}],
           "skips": [], "cancelled": 0}
    s1 = MP.update_state(None, res)
    s2 = MP.update_state(s1, dict(res, equity=105.0))
    assert s2["start_equity"] == 101.0 and s2["equity"] == 105.0 and len(s2["orders"]) == 1 and s2["started"] == "2026-12-17"


def test_slim_mom_account():
    """momentum_paper.json -> the live "News momentum-1d" account snapshot the lab page expects (like alpaca_intraday / system_qlib)."""
    import build_lab
    assert build_lab.slim_mom_account(None) is None and build_lab.slim_mom_account({"started": "2026-12-17"}) is None
    cal = [{"date": "2026-12-15", "pl": 5.0, "pct": 0.02, "equity": 23300.0}, {"date": "2026-12-16", "pl": -54.18, "pct": -0.23, "equity": 23245.82},
           {"date": "2026-12-17", "pl": 0.0, "pct": 0.0, "equity": 23245.82}, {"date": "2026-12-18", "pl": 100.0, "pct": 0.43, "equity": 23345.82}]
    d = {"label": "momentum-1d · real paper orders", "started": "2026-12-17", "start_equity": 23245.82, "equity": 23345.82,
         "last_run": {"asof": "2026-12-18", "at": "2026-12-18T21:51:48+00:00", "n_orders": 2},
         "orders": [{"date": "2026-12-17", "symbol": "APO", "side": "buy", "qty": 13.0, "purpose": "open", "status": "accepted"}] * 70
                   + [{"date": "2026-12-18", "symbol": "APO", "side": "sell", "qty": 13.0, "purpose": "close", "status": "accepted"}],
         "skips": [{"date": "2026-12-17", "symbol": "OLD"}, {"date": "2026-12-18", "symbol": "XYZ", "reason": "0 shares"}],
         "calendar": cal, "positions": [{"symbol": "APO", "qty": 13.0, "avg_price": 100.0, "price": 102.0, "value": 1326.0, "pl": 26.0, "pl_pct": 0.02},
                                        {"symbol": "TSLA", "qty": -2.0, "avg_price": 400.0, "price": 405.0, "value": -810.0, "pl": -10.0, "pl_pct": -0.0125}]}
    s = build_lab.slim_mom_account(d)
    for k in ("generated", "start_equity", "equity", "cash", "last_equity", "positions", "orders", "calendar", "history", "balance_history"):
        assert k in s                                                                     # the live-account shape the page reads
    assert s["generated"] == "2026-12-18T21:51:48+00:00" and s["since"] == "2026-12-17" and s["mode"] == "paper"
    assert [c["date"] for c in s["calendar"]] == ["2026-12-17", "2026-12-18"]               # the TradingAgents-era days are dropped
    k = 25000.0 / 23245.82                                                                   # rebased to a $25,000 start
    assert s["start_equity"] == 25000.0 and s["equity"] == pytest.approx(23345.82 * k)
    assert s["last_equity"] == pytest.approx(25000.0) and s["cash"] == round((23345.82 - 516.0) * k, 2)   # previous close; equity - market value
    assert [p[1] for p in s["history"]["ALL"]] == pytest.approx([25000.0, 23345.82 * k]) and s["history"]["1D"] == s["history"]["ALL"][-2:]
    assert len(s["orders"]) == 60 and s["orders"][0] == {"date": "2026-12-18", "symbol": "APO", "side": "sell", "qty": 13.0, "status": "accepted",
                                                         "price": None, "purpose": "close"}   # newest first
    assert s["skips"] == [{"date": "2026-12-18", "symbol": "XYZ", "reason": "0 shares"}]      # the last run's skips only
    bh = s["balance_history"]
    assert bh["rows"] == [] and bh["start_balance"] == 25000.0 and bh["unrealized"] == round(16.0 * k, 2) and bh["available"] == s["cash"]
    assert bh["realized"] == pytest.approx(84.0 * k, abs=0.01)
    first = build_lab.slim_mom_account({**d, "equity": 23245.82, "last_run": {"asof": "2026-12-17", "at": "x"}, "calendar": cal[:3], "positions": []})
    assert first["last_equity"] == 25000.0 and first["balance_history"]["realized"] == 0.0   # the first night: nothing gained yet


def test_slim_mom_account_rebased_to_25k():
    """Dollar figures as if the account had started from $25,000 (k = 25000 / start_equity); % unchanged, share qty / prices real."""
    import build_lab
    d = {"started": "2026-12-17", "start_equity": 20000.0, "equity": 21000.0, "last_run": {"asof": "2026-12-18", "at": "2026-12-18T21:00:00+00:00"},
         "calendar": [{"date": "2026-12-17", "pl": 0.0, "pct": 0.0, "equity": 20000.0}, {"date": "2026-12-18", "pl": 1000.0, "pct": 5.0, "equity": 21000.0}],
         "positions": [{"symbol": "APO", "qty": 10.0, "avg_price": 100.0, "price": 104.0, "value": 1040.0, "pl": 40.0, "pl_pct": 0.04}],
         "orders": [{"date": "2026-12-18", "symbol": "APO", "side": "buy", "qty": 10.0, "status": "filled"}]}
    s = build_lab.slim_mom_account(d)
    assert s["rebase"] == {"k": 1.25, "real_start": 20000.0}
    assert s["start_equity"] == 25000.0 and s["equity"] == 26250.0 and s["last_equity"] == 25000.0
    assert s["cash"] == round(26250.0 - 1300.0, 2)
    assert [c["equity"] for c in s["calendar"]] == [25000.0, 26250.0] and s["calendar"][1]["pl"] == 1250.0 and s["calendar"][1]["pct"] == 5.0
    assert [p[1] for p in s["history"]["ALL"]] == [25000.0, 26250.0]
    p = s["positions"][0]
    assert p["value"] == 1300.0 and p["pl"] == 50.0 and p["qty"] == 10.0 and p["price"] == 104.0 and p["avg_price"] == 100.0 and p["pl_pct"] == 0.04
    assert s["orders"][0]["qty"] == 10.0
    bh = s["balance_history"]
    assert bh["start_balance"] == 25000.0 and bh["equity"] == 26250.0 and bh["unrealized"] == 50.0 and bh["realized"] == 1200.0
    assert (s["equity"] / s["start_equity"] - 1) == pytest.approx(21000.0 / 20000.0 - 1)
