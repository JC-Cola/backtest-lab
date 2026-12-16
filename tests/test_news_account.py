"""News trader $25k shadow accounts: sizing, costs, shorts, mark-to-market, calendar reconciliation, trades vs realized P&L."""
import pytest

import news_account as NA

D = ["2026-11-12", "2026-11-13", "2026-11-16", "2026-11-17", "2026-11-18"]


def bars(**px):   # px: sym -> {date: (open, close)}
    out = {NA.MARKET: [(d, 100.0, 100.0, 1) for d in D]}
    for s, m in px.items():
        out[s] = [(d, o, c, 1) for d, (o, c) in sorted(m.items())]
    return out


def tr(sym, side="long", hold=1, rule="momentum", entry="2026-11-13", ex=None, epx=100.0, xpx=None, sig="2026-11-12"):
    closed = ex is not None
    pct = None
    if closed:
        mv = xpx / epx - 1
        pct = ((mv if side == "long" else -mv) - 2 * NA.COST) * 100
    return {"id": f"{sym}|{sig}|{rule}|{hold}d", "symbol": sym, "signal_date": sig, "rule": rule, "hold": hold, "side": side,
            "status": "closed" if closed else "open", "entry_date": entry, "entry_px": epx, "exit_date": ex, "exit_px": xpx, "pnl_pct": pct}


def acct(trades, b, hold=1, rule="momentum", asof="2026-11-18"):
    return NA.build_account(rule, hold, trades, b, D, asof)


def test_empty_state():
    r = NA.build({}, {}, "2026-11-18")
    assert set(r["accounts"]) == {"momentum-1d", "llm-5d", "llm_mem-5d"} and r["asof"] is None
    a = r["accounts"]["momentum-1d"]
    assert a["equity"] == 25000 and a["calendar"] == [] and a["trades"] == [] and a["win_rate"] is None
    r = NA.build({"started": "2026-11-12", "shocks": [], "trades": []}, bars(), "2026-11-18")
    a = r["accounts"]["llm-5d"]
    assert a["equity"] == 25000 and [c["pl"] for c in a["calendar"]] == [0] * 5 and a["n_trades"] == 0


def test_sizing_budget_split_and_cap():
    assert NA.size_day(25000, 1, 2) == 5000           # 50% each -> capped at 20%
    assert NA.size_day(25000, 1, 5) == 5000           # exactly 20% each
    assert NA.size_day(25000, 1, 10) == 2500
    assert NA.size_day(25000, 1, 3) == 5000           # 33% each -> capped at 20%
    assert NA.size_day(25000, 1, 1) == 5000           # lone trade capped at 20%
    assert NA.size_day(25000, 5, 1) == 5000           # 20% budget, 20% cap
    assert NA.size_day(25000, 5, 4) == 1250           # 20% / 4
    assert NA.size_day(0, 1, 2) == 0 and NA.size_day(25000, 1, 0) == 0


def test_costs_and_long_pl():
    b = bars(AAA={"2026-11-13": (100, 100), "2026-11-16": (110, 110)})
    a = acct([tr("AAA", ex="2026-11-16", xpx=110.0)], b)
    t = a["trades"][0]
    assert t["notional"] == 5000                       # capped at 20% of 25,000
    assert t["pl"] == pytest.approx(5000 * 0.10 - 2 * 5000 * 0.0005)   # 500 - 5 bp each side
    assert t["pct"] == pytest.approx(9.9)
    assert a["equity"] == pytest.approx(25000 + t["pl"]) and a["realized"] == t["pl"] and a["unrealized"] == 0


def test_short_pl_sign():
    b = bars(AAA={"2026-11-13": (100, 100), "2026-11-16": (90, 90)}, BBB={"2026-11-13": (100, 100), "2026-11-16": (110, 110)})
    a = acct([tr("AAA", "short", ex="2026-11-16", xpx=90.0), tr("BBB", "short", ex="2026-11-16", xpx=110.0)], b)
    by = {t["symbol"]: t for t in a["trades"]}
    assert by["AAA"]["pl"] > 0 and by["BBB"]["pl"] < 0
    n = by["AAA"]["notional"]
    assert by["AAA"]["pl"] == pytest.approx(n * 0.10 - 2 * n * 0.0005)
    assert by["BBB"]["pl"] == pytest.approx(-n * 0.10 - 2 * n * 0.0005)


def test_mark_to_market_open_trade():
    b = bars(AAA={"2026-11-13": (100, 102), "2026-11-16": (103, 104), "2026-11-17": (104, 105), "2026-11-18": (105, 106)})
    a = acct([tr("AAA", hold=5, rule="reversal", ex=None)], b, hold=5, rule="reversal")
    t = a["trades"][0]
    n = 25000 * 0.2
    assert t["status"] == "open" and t["exit_px"] is None and t["last_px"] == 106 and t["notional"] == n
    assert t["pl"] == pytest.approx(n * 0.06 - n * 0.0005)    # entry cost only while open
    p = a["positions"][0]
    assert p["price"] == 106 and p["value"] == pytest.approx(n * 1.06, abs=0.01)
    assert a["unrealized"] == t["pl"] and a["realized"] == 0
    assert a["equity"] == pytest.approx(25000 + t["pl"], abs=0.01)
    assert a["invested"] == pytest.approx(n * 1.06, abs=0.01) and a["cash"] == pytest.approx(a["equity"] - n * 1.06, abs=0.02)
    cal = {c["date"]: c for c in a["calendar"]}
    assert cal["2026-11-12"]["pl"] == 0
    assert cal["2026-11-13"]["pl"] == pytest.approx(n * 0.02 - n * 0.0005, abs=0.01)   # open 100 -> close 102
    assert cal["2026-11-16"]["pl"] == pytest.approx(n * (104 - 102) / 100, abs=0.01)   # close 102 -> 104


def test_equity_compounds_across_entry_days():
    b = bars(AAA={"2026-11-13": (100, 100), "2026-11-16": (100, 100)}, BBB={"2026-11-16": (50, 50), "2026-11-17": (60, 60)})
    # day 1: AAA long, closes +10% at day-2 open; day 2: BBB sized on the equity after that close
    t1 = tr("AAA", ex="2026-11-16", xpx=110.0)
    t2 = tr("BBB", entry="2026-11-16", epx=50.0, ex="2026-11-17", xpx=60.0, sig="2026-11-13")
    a = acct([t1, t2], b)
    eq_after_1 = [c for c in a["calendar"] if c["date"] == "2026-11-13"][0]["equity"]
    nb = {t["symbol"]: t["notional"] for t in a["trades"]}
    assert nb["AAA"] == 5000 and nb["BBB"] == pytest.approx(eq_after_1 * 0.2, abs=0.01)


def test_calendar_reconciles_and_trades_sum_to_realized():
    b = bars(AAA={"2026-11-13": (100, 101), "2026-11-16": (103, 104)}, BBB={"2026-11-13": (50, 49), "2026-11-16": (48, 47), "2026-11-17": (46, 45)},
             CCC={"2026-11-16": (10, 11), "2026-11-17": (11, 12), "2026-11-18": (12, 13)})
    trades = [tr("AAA", ex="2026-11-16", xpx=103.0), tr("BBB", "short", epx=50.0, ex="2026-11-16", xpx=48.0),
              tr("CCC", entry="2026-11-16", epx=10.0, sig="2026-11-13")]   # CCC still open
    a = acct(trades, b)
    assert sum(c["pl"] for c in a["calendar"]) == pytest.approx(a["equity"] - a["start_equity"], abs=1e-9)
    assert a["calendar"][-1]["equity"] == a["equity"]
    assert a["calendar"][0]["pl"] == 0
    closed = [t for t in a["trades"] if t["status"] == "closed"]
    assert sum(t["pl"] for t in closed) == pytest.approx(a["realized"], abs=0.02)
    assert sum(t["pl"] for t in a["trades"]) == pytest.approx(a["realized"] + a["unrealized"], abs=0.03)
    assert a["equity"] == pytest.approx(25000 + a["realized"] + a["unrealized"], abs=0.03)
    assert a["balance_history"]["rows"][0]["balance_after"] == pytest.approx(25000 + a["realized"], abs=0.03)
    assert a["n_trades"] == 3 and a["n_closed"] == 2 and a["n_open"] == 1
    assert [t["status"] for t in a["trades"]][0] == "open"    # open trades first
    for m in {c["date"][:7] for c in a["calendar"]}:
        days = [c for c in a["calendar"] if c["date"].startswith(m)]
        assert sum(c["pl"] for c in days) == pytest.approx(days[-1]["equity"] - 25000, abs=1e-9)


def test_win_rate_variants_and_headline():
    b = bars(AAA={"2026-11-13": (100, 100), "2026-11-16": (110, 110)}, BBB={"2026-11-13": (100, 100), "2026-11-16": (90, 90)})
    st = {"started": "2026-11-12", "shocks": [{"id": "AAA|2026-11-12", "headlines": ["AAA beats estimates", "x"]}],
          "trades": [tr("AAA", ex="2026-11-16", xpx=110.0), tr("BBB", ex="2026-11-16", xpx=90.0), tr("AAA", hold=5, rule="llm", ex="2026-11-16", xpx=110.0)]}
    r = NA.build(st, b, "2026-11-18")["accounts"]
    assert set(r) == {"momentum-1d", "llm-5d", "llm_mem-5d"}     # the retired variants are not accounts any more
    m = r["momentum-1d"]
    assert m["win_rate"] == 0.5 and m["n_closed"] == 2 and r["llm-5d"]["n_trades"] == 1
    assert {t["symbol"]: t["headline"] for t in m["trades"]} == {"AAA": "AAA beats estimates", "BBB": ""}


def test_report_row_and_slim():
    import build_lab
    import report
    b = bars(AAA={"2026-11-13": (100, 100), "2026-11-16": (110, 110)})
    st = {"started": "2026-11-12", "shocks": [], "trades": [tr("AAA", ex="2026-11-16", xpx=110.0)]}
    na = NA.build(st, b, "2026-11-18")
    row = report.shadow_row(na, "2026-11-18")
    assert row[0] == "News trader (shadow, momentum-1d)" and row[1].startswith("$25,")
    assert report.shadow_row(None, "2026-11-18") is None
    assert "News trader (shadow" in report.all_table([("Intraday", 25000.0, 0.0, 25000.0)], row)
    s = build_lab.slim_news_account(na, max_closed=0)
    assert s["accounts"]["momentum-1d"]["trades"] == [] and s["accounts"]["momentum-1d"]["n_closed"] == 1
    assert build_lab.slim_news_account(None) is None


def test_mixed_hold_sizing_and_active_list():
    assert NA.ACTIVE == [("momentum", 1), ("llm", 5), ("llm_mem", 5)]
    assert NA.vname("learned", None) == "learned" and NA.vname("llm_mem", 5) == "llm_mem-5d"
    b = bars(AAA={"2026-11-13": (100, 100), "2026-11-16": (100, 100)}, BBB={"2026-11-13": (100, 100), "2026-11-18": (100, 100)},
             CCC={"2026-11-13": (100, 100), "2026-11-16": (100, 100)})
    t1 = tr("AAA", rule="learned", hold=1, ex="2026-11-16", xpx=100.0)
    t5 = tr("BBB", rule="learned", hold=5, ex=None)
    t5b = tr("CCC", rule="learned", hold=5, ex=None)
    a = NA.build_account("learned", None, [t1, t5, t5b, tr("ZZZ", rule="momentum")], b, D, "2026-11-18")
    n = {t["symbol"]: t["notional"] for t in a["trades"]}
    assert set(n) == {"AAA", "BBB", "CCC"}                          # only this rule's trades, whatever their hold
    assert n["AAA"] == 5000                                         # the lone 1d trade: 100% budget, capped at 20%
    assert n["BBB"] == n["CCC"] == 2500                             # two 5d trades share 20% = 5000
    assert {t["hold"] for t in a["trades"]} == {1, 5} and a["hold"] is None and a["variant"] == "learned"


def test_retired_accounts_are_not_sized_but_their_final_figures_are_kept():
    b = bars(AAA={"2026-11-13": (100, 100), "2026-11-16": (110, 110)}, BBB={"2026-11-13": (100, 100), "2026-11-16": (90, 90)})
    st = {"started": "2026-11-12", "shocks": [], "trades": [tr("AAA", ex="2026-11-16", xpx=110.0),
          tr("BBB", "short", rule="reversal", ex="2026-11-16", xpx=90.0), tr("AAA", rule="llm", hold=1, ex="2026-11-16", xpx=110.0)]}
    r = NA.build(st, b, "2026-11-18")
    assert not {"reversal-1d", "llm-1d", "reversal-5d", "momentum-5d", "learned"} & set(r["accounts"])
    ret = r["retired"]
    assert ret["retired"] == "2026-12-09" and set(ret["accounts"]) == {"momentum-5d", "reversal-1d", "reversal-5d", "llm-1d", "learned"}
    rv = ret["accounts"]["reversal-1d"]
    assert rv["n_closed"] == 1 and rv["equity"] > 25000 and rv["pnl"] == pytest.approx(rv["equity"] - 25000, abs=0.01) and "trades" not in rv
    assert ret["accounts"]["llm-1d"]["n_closed"] == 1 and ret["accounts"]["momentum-5d"]["n_closed"] == 0
    # frozen: later builds (more trades, new bars) keep the stored section; the retired trades no longer move any account
    st["trades"].append(tr("BBB", rule="reversal", sig="2026-11-13", entry="2026-11-16", epx=90.0, ex="2026-11-17", xpx=45.0))
    r2 = NA.build(st, b, "2026-11-18", prior=r)
    assert r2["retired"] == ret and r2["accounts"]["momentum-1d"]["equity"] == r["accounts"]["momentum-1d"]["equity"]


def test_learned_retired_2026_12_16_is_added_once_and_frozen():
    b = bars(AAA={"2026-11-13": (100, 100), "2026-11-16": (110, 110)})
    st = {"started": "2026-11-12", "shocks": [], "trades": [tr("AAA", rule="learned", ex="2026-11-16", xpx=110.0)]}
    old = {"retired": "2026-12-09", "note": "old", "accounts": {"llm-1d": {"rule": "llm", "hold": 1, "equity": 25100.0}}}
    r = NA.build(st, b, "2026-11-18", prior={"retired": old})
    ret = r["retired"]
    assert ret["retired"] == "2026-12-09" and ret["accounts"]["llm-1d"] == old["accounts"]["llm-1d"]      # the first batch is kept as is
    lr = ret["accounts"]["learned"]
    assert lr["retired"] == "2026-12-16" and lr["rule"] == "learned" and lr["hold"] is None and lr["n_closed"] == 1 and lr["equity"] > 25000
    assert "2026-12-09" in ret["note"] and "2026-12-16" in ret["note"] and "learned" not in r["accounts"]
    st["trades"].append(tr("AAA", rule="learned", sig="2026-11-13", entry="2026-11-16", epx=110.0, ex="2026-11-17", xpx=55.0))
    r2 = NA.build(st, b, "2026-11-18", prior=r)
    assert r2["retired"] == ret                                                                          # frozen once present


def test_new_accounts_start_on_their_first_run_and_keep_it():
    b = bars(AAA={"2026-11-13": (100, 100)})
    st = {"started": "2026-11-12", "shocks": [], "trades": []}
    r = NA.build(st, b, "2026-11-16")
    assert r["starts"]["momentum-1d"] == "2026-11-12" and r["starts"]["llm_mem-5d"] == "2026-11-16"
    assert [c["date"] for c in r["accounts"]["llm_mem-5d"]["calendar"]] == ["2026-11-16"]
    assert len(r["accounts"]["momentum-1d"]["calendar"]) == 3
    r2 = NA.build(st, b, "2026-11-18", prior=r)
    assert r2["starts"]["llm_mem-5d"] == "2026-11-16" and [c["date"] for c in r2["accounts"]["llm_mem-5d"]["calendar"]] == ["2026-11-16", "2026-11-17", "2026-11-18"]


def test_slim_news_impact_and_retired_pass_through():
    import build_lab
    cells = {"earnings": {"1": {"n": 40, "shrunk": 0.002, "hit": 0.55}, "5": {"n": 30, "shrunk": -0.004, "hit": 0.45}}, "earnings|up": {"1": {"n": 20}},
             "product": {"1": {"n": 90, "shrunk": 0.0, "hit": 0.5}}}
    s = build_lab.slim_news_impact({"events": [1, 2], "table": {"asof": "2026-12-09", "k": 20, "cells": cells}})
    assert [r["catalyst"] for r in s["rows"]] == ["product", "earnings"] and s["rows"][1]["n5"] == 30 and s["n_events"] == 2
    assert build_lab.slim_news_impact(None) is None and build_lab.slim_news_impact({"table": {}}) is None
    na = NA.build({"started": "2026-11-12", "shocks": [], "trades": []}, bars(), "2026-11-18")
    assert build_lab.slim_news_account(na)["retired"]["retired"] == "2026-12-09"


def test_report_all_accounts_lists_only_active_news_accounts():
    import report
    na = NA.build({"started": "2026-11-12", "shocks": [], "trades": []}, bars(), "2026-11-18")
    t = report.all_table([("Intraday", 25000.0, 0.0, 25000.0)], [*[report.shadow_row(na, "2026-11-18", k) for k in report.NEWS_ACTIVE], None])
    assert "momentum-1d" in t and "llm_mem-5d" in t and "reversal" not in t and "momentum-5d" not in t
