"""News-impact memory: walk-forward, shrinkage, learned rule, llm_mem prompt, shadow integration (fake data, no network, no orders)."""
import copy
from datetime import date, timedelta

import pytest

import news_memory as nm
import news_review as nr
import news_shadow as ns

GOOD = {"catalyst": "earnings", "company_specific": True, "is_new": True, "sentiment": 2, "bull_case": "b", "bear_case": "r",
        "direction": "continue", "confidence": 0.7, "rationale": "x"}
OK = nr.parse_review(GOOD)


def ev(i, cat="earnings", d="up", f1=None, f5=None, exit1="2026-01-05", exit5="2026-01-09"):
    out = {}
    if f1 is not None:
        out["1"] = {"exit_date": exit1, "ft": f1}
    if f5 is not None:
        out["5"] = {"exit_date": exit5, "ft": f5}
    return {"id": f"S{i}|2026-01-02", "symbol": f"S{i}", "date": "2026-01-02", "source": "live", "catalyst": cat, "dir": d, "beta": 1.0, "out": out}


def days(n, start=date(2026, 6, 1)):
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(str(d))
        d += timedelta(days=1)
    return out


# ---------- outcomes + walk-forward ----------
def test_follow_through_is_abnormal_and_directional():
    ds = days(8)
    stock = [(d, 100.0 + k, 100.0 + k) for k, d in enumerate(ds)]            # opens 100..107
    spy = [(d, 200.0 + 2 * k, 200.0 + 2 * k) for k, d in enumerate(ds)]      # opens 200, 202, ...
    bars = {"S": stock, nm.MARKET: spy}
    e = {"symbol": "S", "date": ds[0], "dir": "up", "beta": 1.5}
    o = nm.follow_through(e, 1, bars)         # entry ds[1] (101), exit ds[2] (102)
    assert o["exit_date"] == ds[2]
    assert o["ft"] == pytest.approx(102 / 101 - 1 - 1.5 * (204 / 202 - 1), abs=1e-6)
    d = nm.follow_through({**e, "dir": "down"}, 1, bars)
    assert d["ft"] == pytest.approx(-o["ft"], abs=1e-6)                      # same move, opposite shock direction
    assert nm.follow_through(e, 5, {"S": stock[:5], nm.MARKET: spy[:5]}) is None   # not matured yet
    assert nm.fill_outcomes([e0 := {**e, "out": {}}], bars) == 2 and set(e0["out"]) == {"1", "5"}


def test_walk_forward_outcome_only_usable_strictly_after_exit_date():
    e = ev(1, f1=0.01, exit1="2026-01-05")
    assert nm.usable(e, 1, "2026-01-05") is None and nm.usable(e, 1, "2026-01-04") is None
    assert nm.usable(e, 1, "2026-01-06") == 0.01
    assert nm.usable(e, 5, "2026-12-31") is None                             # no 5d outcome recorded
    assert nm.build_table([e], "2026-01-05")["cells"] == {}                  # exit day itself: still unusable
    assert nm.build_table([e], "2026-01-06")["cells"]["earnings"]["1"]["n"] == 1


def test_run_builds_the_table_before_todays_outcomes_and_never_leaks():
    ds = days(86)
    st = {"label": "", "started": None, "shocks": [], "trades": []}
    mem = {"events": [ev(i, f1=0.01, f5=0.02, exit1=ds[75], exit5=ds[79]) for i in range(20)], "table": {}}
    bars = {"X": ns_bars(ds[:80]), "SPY": [(d, 100.0, 100.0, 1) for d in ds[:80]]}
    ns.run(st, bars, ds[79], lambda *a: ["h"], lambda recs: {r["id"]: OK for r in recs}, memory=mem)
    # decision date = ds[79]: the 5d outcomes exit ON ds[79], so they are not usable; only the 1d cell (exit ds[75]) is
    lr = st["shocks"][0]["learned"]
    assert lr["hold"] == 1 and lr["n"] == 20
    assert "5" not in mem["table"]["cells"]["earnings"]


def ns_bars(ds, last_ret=0.05):
    px, out = 100.0, []
    for k, d in enumerate(ds):
        r = last_ret if k == len(ds) - 1 else (0.01 if k % 2 else -0.01)
        out.append((d, px, px * (1 + r), 1000.0))
        px *= 1 + r
    return out


# ---------- shrinkage ----------
def test_shrinkage_math_and_cells():
    es = [ev(i, f1=0.02) for i in range(4)] + [ev(10 + i, cat="product", d="down", f1=-0.01) for i in range(6)]
    t = nm.build_table(es, "2026-02-01")
    grand = (4 * 0.02 + 6 * -0.01) / 10
    assert t["grand"]["1"] == {"n": 10, "mean": pytest.approx(grand)}
    c = t["cells"]["earnings"]["1"]
    assert c["n"] == 4 and c["mean"] == pytest.approx(0.02) and c["hit"] == 1.0 and c["sd"] == 0.0
    assert c["shrunk"] == pytest.approx((4 * 0.02 + 20 * grand) / 24)
    p = t["cells"]["product|down"]["1"]
    assert p["shrunk"] == pytest.approx((6 * -0.01 + 20 * grand) / 26) and p["hit"] == 0.0
    assert t["cells"]["earnings"] == {"1": c} and t["cells"]["earnings|up"]["1"]["n"] == 4   # no 5d outcomes -> no 5d cell
    assert nm.build_table([], "2026-02-01") == {"asof": "2026-02-01", "k": 20, "grand": {"1": {"n": 0, "mean": 0.0}, "5": {"n": 0, "mean": 0.0}}, "cells": {}}


# ---------- learned rule ----------
def cell(n, shrunk, mean=None):
    return {"n": n, "mean": shrunk if mean is None else mean, "sd": 0.01, "hit": 0.6, "shrunk": shrunk}


def table(**cells):
    return {"cells": {k.replace("__", "|"): v for k, v in cells.items()}}


def test_learned_thresholds_side_hold_and_fallback():
    rv = OK
    # pair cell with n>=10 is used; needs n>=15 and |shrunk| > 0.20%
    t = table(earnings__up={"1": cell(15, 0.0021), "5": cell(15, 0.0035)}, earnings={"1": cell(80, 0.0100)})
    d = nm.learned_decision(rv, 0.05, t)
    assert d["hold"] == 5 and d["rule"] == "momentum" and d["n"] == 15 and d["src"] == "pair" and d["cell"] == "earnings|up"
    assert nm.learned_decision(rv, 0.05, table(earnings__up={"1": cell(15, 0.0020)})) is None          # exactly the threshold: no trade
    assert nm.learned_decision(rv, 0.05, table(earnings__up={"1": cell(14, 0.0200)})) is None          # n < 15
    # negative shrunk -> fade (reversal); tie on |shrunk| goes to 1d
    d = nm.learned_decision(rv, -0.05, table(earnings__down={"1": cell(20, -0.004), "5": cell(20, -0.004)}))
    assert d["rule"] == "reversal" and d["hold"] == 1
    # pair n < 10 falls back to the catalyst cell (per hold)
    d = nm.learned_decision(rv, 0.05, table(earnings__up={"1": cell(9, 0.05)}, earnings={"1": cell(30, 0.003)}))
    assert d["src"] == "catalyst" and d["cell"] == "earnings" and d["n"] == 30
    assert nm.learned_decision(rv, 0.05, table()) is None
    # never trades: unrelated_headline, failed or missing reviews
    big = table(unrelated_headline__up={"1": cell(50, 0.05)}, earnings__up={"1": cell(50, 0.05)})
    assert nm.learned_decision({**rv, "catalyst": "unrelated_headline"}, 0.05, big) is None
    assert nm.learned_decision({"status": "no review"}, 0.05, big) is None and nm.learned_decision(None, 0.05, big) is None


# ---------- llm_mem ----------
def test_memory_block_lists_only_rows_with_n_at_least_5():
    t = table(earnings__up={"1": cell(4, 0.5), "5": cell(6, 0.0123, mean=0.02)}, earnings={"1": cell(5, 0.001), "5": cell(40, 0.002)},
              product={"1": cell(99, 0.3)})
    b = nm.memory_block(t, "earnings")
    assert "n=6" in b and "n=5" in b and "n=40" in b and "n=4," not in b and "n=99" not in b
    assert "after a big up move, 5d" in b and "+1.23%" in b and "hit rate 60%" in b
    assert "not enough past events" in nm.memory_block(t, "m_and_a")


def test_mem_prompt_extends_the_base_prompt_and_review_parses():
    sh = {"id": "A|2026-01-02", "symbol": "A", "date": "2026-01-02", "ret": 0.05, "mult": 3.0, "headlines": ["A beats"], "review": OK}
    t = table(earnings={"1": cell(7, 0.004)})
    p = nm.build_mem_prompt(sh, t)
    assert p.startswith(nr.build_prompt(sh)) and "What past news like this did" in p and "n=7" in p
    seen = []

    def ask(prompt, schema, timeout=0):
        seen.append(prompt)
        return {**GOOD, "direction": "reverse"}
    out = nr.review_all([sh], ask=ask, prompt_fn=lambda s: nm.build_mem_prompt(s, t), workers=1)
    assert out[sh["id"]]["status"] == "ok" and "What past news like this did" in seen[0]
    assert ns.llm_rule({"review_mem": out[sh["id"]]}, "review_mem") == "reversal" and ns.llm_rule({"review_mem": {"status": "no review"}}, "review_mem") is None


# ---------- shadow integration ----------
def test_run_records_learned_and_llm_mem_trades_and_is_idempotent():
    ds = days(86)
    full = ns_bars(ds[:80])
    bars = {"X": full + [(d, 105.0 + k, 105.0 + k, 1.0) for k, d in enumerate(ds[80:86])], "SPY": [(d, 100.0, 100.0, 1) for d in ds]}
    mem = {"events": [ev(i, f1=0.002, f5=0.01, exit1="2026-02-02", exit5="2026-02-09") for i in range(20)], "table": {}}
    st = {"label": "", "started": None, "shocks": [], "trades": []}
    calls = []
    mem_fn = lambda recs, table: calls.append((len(recs), table["asof"])) or {r["id"]: {**OK, "direction": "reverse"} for r in recs}
    new = ns.run(st, {k: v[:80] if k == "X" else v[:80] for k, v in bars.items()}, ds[79], lambda *a: ["Beat"],
                 lambda recs: {r["id"]: OK for r in recs}, memory=mem, mem_review_fn=mem_fn)
    assert len(new) == 1 and calls == [(1, ds[79])]
    t = {(x["rule"], x["hold"]): x for x in st["trades"]}
    assert t[("learned", 5)]["side"] == "long" and t[("learned", 5)]["cell"]["n"] == 20 and t[("learned", 5)]["cell"]["src"] == "pair"
    assert t[("llm_mem", 5)]["side"] == "short" and len(st["trades"]) == 4 + 2 + 2   # momentum/reversal x2, llm x2 (continue), learned, llm_mem
    assert any(e["id"] == new[0]["id"] and e["dir"] == "up" for e in mem["events"])
    snap = copy.deepcopy((st, mem))
    ns.run(st, {k: v[:80] for k, v in bars.items()}, ds[79], lambda *a: ["Beat"], lambda recs: {}, memory=mem, mem_review_fn=mem_fn)
    assert (st, mem) == snap
    # next nights fill the new event's outcomes from bars
    ns.run(st, {k: v[:86] for k, v in bars.items()}, ds[85], None, memory=mem)
    e = [x for x in mem["events"] if x["id"] == new[0]["id"]][0]
    assert set(e["out"]) == {"1", "5"} and e["out"]["5"]["exit_date"] == ds[85]


def test_without_memory_nothing_new_is_traded():
    ds = days(81)
    bars = {"X": ns_bars(ds[:80]), "SPY": [(d, 100.0, 100.0, 1) for d in ds[:80]]}
    st = {"label": "", "started": None, "shocks": [], "trades": []}
    ns.run(st, bars, ds[79], lambda *a: ["Beat"], lambda recs: {r["id"]: OK for r in recs})
    assert {t["rule"] for t in st["trades"]} == {"momentum", "reversal", "llm"}
