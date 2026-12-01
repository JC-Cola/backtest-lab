"""Intraday account: strategy registry, order attribution (prefix match, symbol fallback, unattributed) and the report table."""
import datetime
import json
from pathlib import Path

import pytest

import alpaca_paper as ap
import fill_alerts as fa
import intraday_strategies as st
import report as R

ROOT = Path(__file__).resolve().parent.parent
REG = [{"id": "noise_band", "name": "Noise band", "symbols": ["SPY", "QQQ"], "status": "live", "since": "2026-11-04",
        "order_prefix": "noise-", "describe": "x"},
       {"id": "gap", "name": "Gap fade", "symbols": ["IWM"], "status": "paper-test", "since": "", "order_prefix": "gap-", "describe": ""}]


def row(pnl, sym="SPY", oid=None):
    r = {"time": "2026-11-05 10:00:00", "balance_before": 0, "balance_after": 0, "realized_pnl": pnl,
         "action": f"Close long position for symbol {sym} at price 1 for 1 units. Position AVG Price was 1"}
    if oid:
        r["order_id"] = oid
    return r


def test_registry_file_loads_and_is_valid():
    reg = st.load_registry()
    assert reg and reg[0]["id"] == "noise_band" and reg[0]["order_prefix"] == "noise-" and reg[0]["symbols"] == ["SPY", "QQQ"]
    assert all(s["status"] in st.STATUSES for s in reg)
    live = (ROOT / "src" / "live_noise.py").read_text()
    assert 'client_order_id=f"' + reg[0]["order_prefix"] in live      # the prefix the trader really uses


def test_registry_validation(tmp_path):
    one = {"id": "a", "name": "A", "symbols": ["spy"], "status": "live", "order_prefix": "a-"}
    p = tmp_path / "r.json"
    p.write_text(json.dumps([dict(one, status="bogus")]))
    with pytest.raises(ValueError):
        st.load_registry(p)
    p.write_text(json.dumps([one, one]))
    with pytest.raises(ValueError):
        st.load_registry(p)
    p.write_text(json.dumps([one]))
    assert st.load_registry(p)[0]["symbols"] == ["SPY"]
    assert st.load_registry(tmp_path / "missing.json") == []


def test_match_prefix_symbol_and_unmatched():
    assert st.match(REG, "noise-SPY-cls-1", "IWM")["id"] == "noise_band"        # prefix wins over symbol
    assert st.match(REG, "gap-IWM-1", "SPY")["id"] == "gap"
    assert st.match(REG, "manual-123", "SPY") is None                           # known tag, no prefix: not ours
    assert st.match(REG, None, "QQQ")["id"] == "noise_band"                     # no tag: symbol list
    assert st.match(REG, None, "BTC/USD") is None
    shared = REG + [{"id": "b", "name": "B", "symbols": ["SPY"], "status": "live", "order_prefix": "b-"}]
    assert st.match(shared, None, "SPY") is None                                # two owners: ambiguous


def test_attribute_rows_sum_to_total():
    rows = [row(100.0, "SPY", "o1"), row(-40.5, "QQQ", "o2"), row(10.0, "IWM", "o3"), row(7.25, "SPY", "o4"), row(3.0, "TSLA"), row(5.0, "SPY", "o5")]
    cids = {"o1": "noise-SPY-day-1", "o2": "noise-QQQ-cls-2", "o3": "gap-IWM-1", "o4": "hand-1"}   # o5: tag unknown -> symbol fallback
    att = st.attribute(rows, [{"symbol": "SPY", "qty": 3}, {"symbol": "ETH/USD", "qty": 1}, {"symbol": "QQQ", "qty": 0}], REG, cids)
    by = {t["id"]: t for t in att["rows"]}
    assert by["noise_band"]["trades"] == 3 and by["noise_band"]["realized"] == 64.5 and by["noise_band"]["wins"] == 2   # o1, o2, o5
    assert by["gap"]["trades"] == 1 and by["gap"]["realized"] == 10.0
    assert by["unattributed"]["trades"] == 2 and by["unattributed"]["realized"] == 10.25                               # o4 (hand-1) + TSLA
    assert att["row_ids"] == ["noise_band", "noise_band", "gap", "unattributed", "unattributed", "noise_band"]
    assert att["total"]["trades"] == len(rows) and att["total"]["realized"] == round(sum(r["realized_pnl"] for r in rows), 2)
    assert sum(t["realized"] for t in att["rows"]) == pytest.approx(att["total"]["realized"])
    assert by["noise_band"]["open"] == [{"symbol": "SPY", "qty": 3.0}] and by["unattributed"]["open"] == [{"symbol": "ETH/USD", "qty": 1.0}]
    assert by["noise_band"]["win_rate"] == pytest.approx(2 / 3) and by["gap"]["win_rate"] == 1.0
    assert st.open_text(by["gap"]) == "flat" and st.open_text(by["noise_band"]) == "SPY +3"


def test_shared_symbol_open_position_follows_latest_order():
    reg = REG + [{"id": "b", "name": "B", "symbols": ["SPY"], "status": "live", "order_prefix": "b-"}]
    att = st.attribute([], [{"symbol": "SPY", "qty": 2}], reg, {}, [{"symbol": "SPY", "client_order_id": "b-SPY-1"}])
    assert [t["id"] for t in att["rows"] if t["open"]] == ["b"]


def test_empty_account_has_zero_rows():
    att = st.attribute([], [], REG)
    assert att["total"]["trades"] == 0 and att["total"]["win_rate"] is None and att["total"]["realized"] == 0
    assert [t["id"] for t in st.visible(att)] == ["noise_band", "gap"]          # Unattributed hidden while empty


def test_table_md_and_report_section():
    state = {"balance_history": {"rows": [row(50.0, "SPY", "o1"), row(-20.0, "QQQ", "o2")], "realized": 30.0}, "order_cids": {"o1": "noise-SPY-1", "o2": "noise-QQQ-1"}}
    md = st.table_md(st.attribute(state["balance_history"]["rows"], [], REG, state["order_cids"]))
    assert "| Noise band | live | SPY+QQQ | 2026-11-04 | 2 | +$30.00 | 50% | flat |" in md and "| **All strategies** | | | | 2 | +$30.00 | 50% | flat |" in md
    sec = R.strategy_section(state, {"positions": [], "orders": []})
    assert sec.startswith("\n### Strategies") and "Noise band" in sec and "adds up to the account's +$30.00" in sec
    bad = R.strategy_section(dict(state, balance_history={"rows": state["balance_history"]["rows"], "realized": 99.0}), {})
    assert "do not match" in bad


def test_report_titles_the_account_intraday():
    assert R.SYSTEMS[0][1] == "Intraday"
    states = {"intraday": {"balance_history": {"rows": [row(5.0, "SPY")], "realized": 5.0}}}
    text = R.build(datetime.date(2026, 11, 4), {}, [], "", {}, {"states": states})
    assert "## 1. Intraday" in text and "### Strategies" in text and "Noise band" in text and "| Intraday | no data" in text


def test_fill_alert_names_the_strategy():
    fills = [{"id": "1", "time": "2026-11-05T15:00:00Z", "symbol": "SPY", "side": "buy", "qty": "2", "price": "100", "order_id": "o1"}]
    assert "Intraday · Noise band · OPEN LONG SPY" in fa.build_messages("Intraday", fills, {"1"}, cids={"o1": "noise-SPY-day-1"})[0][1]
    assert "Intraday · Noise band · OPEN LONG SPY" in fa.build_messages("Intraday", fills, {"1"}, cids={})[0][1]   # tags unavailable: symbol list
    assert fa.build_messages("Intraday", fills, {"1"}, cids={"o1": "manual-1"})[0][1].startswith("🟢 Intraday · OPEN LONG SPY")
    assert fa.build_messages("qlib", fills, {"1"})[0][1].startswith("🟢 qlib · OPEN")


def test_ledger_rows_carry_the_closing_order_id():
    fills = [{"id": "1", "time": "2026-11-05T15:00:00Z", "symbol": "SPY", "side": "buy", "qty": "2", "price": "100", "order_id": "o1"},
             {"id": "2", "time": "2026-11-05T16:00:00Z", "symbol": "SPY", "side": "sell", "qty": "2", "price": "101", "order_id": "o2"}]
    r = ap.ledger_from_fills(fills)["rows"][0]
    assert r["order_id"] == "o2" and r["realized_pnl"] == 2.0
    assert "order_id" not in ap.ledger_from_fills([{k: v for k, v in f.items() if k != "order_id"} for f in fills])["rows"][0]


# ---------------------------------------------------------------- the Lab page (JS) must agree with Python
import shutil
import subprocess

TPL = ROOT / "report" / "lab_template.html"


def _js(expr_prog, payload):
    t = TPL.read_text()
    pure = t.split("// ATTR-PURE-BEGIN")[1].split("// ATTR-PURE-END")[0]
    prog = pure + "\nconst IN = JSON.parse(require('fs').readFileSync(0, 'utf8'));\n" + expr_prog
    r = subprocess.run(["node", "-e", prog], input=json.dumps(payload), capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_js_attribution_matches_python():
    rows = [row(100.0, "SPY", "o1"), row(-40.5, "QQQ", "o2"), row(10.0, "IWM", "o3"), row(7.25, "SPY", "o4"), row(3.0, "TSLA"), row(5.0, "SPY", "o5")]
    cids = {"o1": "noise-SPY-day-1", "o2": "noise-QQQ-cls-2", "o3": "gap-IWM-1", "o4": "hand-1"}
    pos = [{"symbol": "SPY", "qty": 3}, {"symbol": "ETH/USD", "qty": 1}, {"symbol": "QQQ", "qty": 0}]
    py = st.attribute(rows, pos, REG, cids)
    js = _js("console.log(JSON.stringify(attributeIn(IN.reg, IN.A)));",
             {"reg": REG, "A": {"balance_history": {"rows": rows}, "order_cids": cids, "positions": pos}})
    assert js["ids"] == py["row_ids"]
    for a, b in zip(js["rows"], py["rows"]):
        assert (a["id"], a["trades"], a["realized"], a["wins"], a["open"]) == (b["id"], b["trades"], b["realized"], b["wins"], b["open"])
    assert (js["total"]["trades"], js["total"]["realized"], js["total"]["wins"]) == (py["total"]["trades"], py["total"]["realized"], py["total"]["wins"])


def test_template_has_strategies_panel_and_filter():
    t = TPL.read_text()
    for needle in ('id="strat"', 'id="sfilter"', 'id="sfilter2"', "Strategies in this account", "All strategies", "Unattributed",
                   "whole account (not split by strategy)", "intraday_strategies", "renderStrategies"):
        assert needle in t
    assert "Noise band</b>" not in t and 'nm: "Noise band"' not in t


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_js_ledger_keeps_order_id():
    t = TPL.read_text()
    pure = t.split("// LIVE-PURE-BEGIN")[1].split("\n", 1)[1].split("// LIVE-PURE-END")[0]
    fills = [{"id": "1", "time": "2026-11-05T15:00:00Z", "symbol": "SPY", "side": "buy", "qty": "2", "price": "100", "order_id": "o1"},
             {"id": "2", "time": "2026-11-05T16:00:00Z", "symbol": "SPY", "side": "sell", "qty": "2", "price": "101", "order_id": "o2"}]
    prog = pure + "\nconst IN = JSON.parse(require('fs').readFileSync(0, 'utf8'));\nconsole.log(JSON.stringify(ledgerFromFills(IN.fills, 25000)));"
    r = subprocess.run(["node", "-e", prog], input=json.dumps({"fills": fills}), capture_output=True, text=True, check=True)
    assert json.loads(r.stdout) == ap.ledger_from_fills(fills, 25000.0)


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_live_path_tags_fills_and_orders():
    """alpaca_live rows (orders with client_order_id, fills with order_id) -> mapLive -> attribution, on top of a snapshot without tags."""
    t = TPL.read_text()
    live = t.split("// LIVE-PURE-BEGIN")[1].split("\n", 1)[1].split("// LIVE-PURE-END")[0]
    attr = t.split("// ATTR-PURE-BEGIN")[1].split("// ATTR-PURE-END")[0]
    d = {"at": "2026-12-01T15:00:00Z", "account": {"equity": "25100", "cash": "25100", "last_equity": "25000"}, "positions": [],
         "orders": [{"id": "A", "client_order_id": "noise-SPY-day-1", "symbol": "SPY", "side": "buy", "qty": "2", "status": "filled", "submitted_at": "2026-12-01T14:00:00Z", "filled_avg_price": "100"},
                    {"id": "B", "client_order_id": "hand-9", "symbol": "SPY", "side": "sell", "qty": "2", "status": "filled", "submitted_at": "2026-12-01T15:00:00Z", "filled_avg_price": "101"},
                    {"id": "C", "client_order_id": "noise-QQQ-cls-1", "symbol": "QQQ", "side": "sell", "qty": "1", "status": "filled", "submitted_at": "2026-12-01T15:00:00Z", "filled_avg_price": "50"}],
         "fills": [{"id": "1", "order_id": "A", "symbol": "SPY", "side": "buy", "qty": "2", "price": "100", "transaction_time": "2026-12-01T14:00:01Z"},
                   {"id": "2", "order_id": "B", "symbol": "SPY", "side": "sell", "qty": "2", "price": "101", "transaction_time": "2026-12-01T15:00:01Z"},
                   {"id": "3", "order_id": "X", "symbol": "QQQ", "side": "buy", "qty": "1", "price": "40", "transaction_time": "2026-12-01T13:00:01Z"},
                   {"id": "4", "order_id": "C", "symbol": "QQQ", "side": "sell", "qty": "1", "price": "50", "transaction_time": "2026-12-01T15:00:02Z"}]}
    base = {"generated": "2026-11-30T00:00:00Z", "start_equity": 25000, "equity": 25000, "cash": 25000, "last_equity": 25000, "positions": [], "orders": [],
            "balance_history": {"rows": [], "realized": 0, "start_balance": 25000}, "order_cids": {"X": "noise-QQQ-day-0"}}
    prog = (live + "\n" + attr + "\nconst IN = JSON.parse(require('fs').readFileSync(0, 'utf8'));\nconst out = mapLive(IN.base, IN.d, Date.now());\n"
            "console.log(JSON.stringify({ids: attributeIn(IN.reg, out.A).ids, cids: out.A.order_cids, rows: out.A.balance_history.rows.map(r => r.order_id)}));")
    r = subprocess.run(["node", "-e", prog], input=json.dumps({"base": base, "d": d, "reg": REG}), capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-600:]
    o = json.loads(r.stdout)
    assert o["rows"] == ["C", "B"] or o["rows"] == ["B", "C"]
    assert o["cids"] == {"X": "noise-QQQ-day-0", "A": "noise-SPY-day-1", "B": "hand-9", "C": "noise-QQQ-cls-1"}
    by_order = dict(zip(o["rows"], o["ids"]))
    assert by_order == {"C": "noise_band", "B": "unattributed"}                     # B closed with a tag outside the registry
