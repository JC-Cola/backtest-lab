"""Unit tests for the paper-only pump.fun bot (no network)."""
import json
import struct
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from meme import broker, chain, feed, rugcheck, strategy  # noqa: E402

CFG = json.loads((Path(__file__).resolve().parent.parent / "config" / "meme_paper.json").read_text())
# Tests check the logic against fixed reference thresholds, independent of the live (tunable) config values.
CFG["strategy"].update({"min_mcap_multiple": 1.3, "max_mcap_multiple": 20.0, "min_real_sol": 2.0, "min_sol_at_buy": 0.0, "max_mult_at_buy": 1e9, "hot_market_only": False, "take_profit_pct": 30.0, "stop_loss_pct": -15.0,
                        "time_stop_min": 5, "watch_seconds": 120, "candidate_min_age_s": 30, "candidate_max_age_s": 120,
                        "trailing_stop_pct": 0.0})
CFG["rugcheck"]["max_creator_pct"] = 10.0
S, F, CH, RC = CFG["strategy"], CFG["fill"], CFG["chain"], CFG["rugcheck"]


def raw_curve(vt, vs, rt, rs, supply=1_000_000_000, complete=0, mayhem=0):
    b = bytearray(206)
    b[:8] = b"\x17\xb7\xf8\x37\x60\xd8\xac\x60"
    struct.pack_into("<5Q", b, 8, int(vt * 1e6), int(vs * 1e9), int(rt * 1e6), int(rs * 1e9), int(supply * 1e6))
    b[48], b[81] = complete, mayhem
    return bytes(b)


def fresh(extra_sol=0.0):
    """A sane curve after `extra_sol` SOL of buys (constant product)."""
    vs = 30.0 + extra_sol
    vt = 30.0 * 1073000000.0 / vs
    return chain.decode_curve(raw_curve(vt, vs, vt - 279900000.0, extra_sol))


# ---- curve decoding --------------------------------------------------------------------------------------
def test_decode_initial_curve():
    c = chain.decode_curve(raw_curve(1073000000, 30, 793100000, 0))
    assert c.vtok == pytest.approx(1073000000) and c.vsol == pytest.approx(30) and c.rsol == 0
    assert c.supply == pytest.approx(1e9) and not c.complete and not c.mayhem
    assert c.price == pytest.approx(30 / 1073000000)
    assert c.mcap_sol == pytest.approx(27.959, abs=0.01)   # matches PumpPortal marketCapSol for a fresh token


def test_decode_flags_and_short_data():
    assert chain.decode_curve(raw_curve(1, 1, 1, 1, complete=1)).complete
    assert chain.decode_curve(raw_curve(1, 1, 1, 1, mayhem=1)).mayhem
    assert chain.decode_curve(b"") is None and chain.decode_curve(b"\x00" * 40) is None


def test_is_sane_normal_vs_mayhem_and_anomalies():
    assert chain.is_sane(fresh(0), CH) and chain.is_sane(fresh(12.5), CH)
    assert not chain.is_sane(chain.decode_curve(raw_curve(1459956629, 0.023, 1e9, 0.0067)), CH)   # mayhem-style reserves
    assert not chain.is_sane(chain.decode_curve(raw_curve(1073000000, 1.12, 793100000, 0)), CH)    # vSol off with vTok untouched
    done = chain.decode_curve(raw_curve(1, 1, 0, 0, complete=1))
    assert chain.is_sane(done, CH)


def test_parse_dex_price_picks_liquid_sol_pair():
    pairs = [{"baseToken": {"address": "M"}, "quoteToken": {"symbol": "SOL"}, "priceNative": "0.001", "liquidity": {"usd": 10}},
             {"baseToken": {"address": "M"}, "quoteToken": {"symbol": "SOL"}, "priceNative": "0.002", "liquidity": {"usd": 500}},
             {"baseToken": {"address": "M"}, "quoteToken": {"symbol": "USDC"}, "priceNative": "9", "liquidity": {"usd": 9999}},
             {"baseToken": {"address": "X"}, "quoteToken": {"symbol": "SOL"}, "priceNative": "7", "liquidity": {"usd": 9999}}]
    assert chain.parse_dex_price(pairs, "M") == 0.002
    assert chain.parse_dex_price([], "M") is None and chain.parse_dex_price(None, "M") is None


# ---- feed ------------------------------------------------------------------------------------------------
def test_parse_create():
    msg = {"txType": "create", "mint": "Mpump", "bondingCurveKey": "K", "traderPublicKey": "C", "symbol": "S", "vTokensInBondingCurve": 1070884672.29,
           "vSolInBondingCurve": 30.059, "is_mayhem_mode": True, "pool": "pump", "solAmount": 0.059}
    t = feed.parse_create(msg)
    assert t["mint"] == "Mpump" and t["curve_key"] == "K" and t["mayhem"] and t["creation_price"] == pytest.approx(30.059 / 1070884672.29)
    assert feed.parse_create({"message": "Successfully subscribed"}) is None
    assert feed.parse_create({**msg, "txType": "buy"}) is None
    assert feed.parse_create({**msg, "bondingCurveKey": None}) is None
    assert feed.parse_create({**msg, "pool": "bonk"}) is None
    assert feed.parse_create({**msg, "vSolInBondingCurve": 0}) is None


# ---- strategy --------------------------------------------------------------------------------------------
def test_candidate_rule():
    p0 = 30 / 1073000000
    ok = dict(age_s=60, price=p0 * 1.6, creation_price=p0, real_sol=3.5, complete=False, cfg=S)
    assert strategy.is_candidate(**ok)
    assert not strategy.is_candidate(**{**ok, "age_s": 29})
    assert not strategy.is_candidate(**{**ok, "age_s": 121})
    assert strategy.is_candidate(**{**ok, "age_s": 30}) and strategy.is_candidate(**{**ok, "age_s": 120})
    assert not strategy.is_candidate(**{**ok, "price": p0 * (S["min_mcap_multiple"] - 0.01)})
    assert not strategy.is_candidate(**{**ok, "real_sol": S["min_real_sol"] - 0.01})
    assert not strategy.is_candidate(**{**ok, "complete": True})


def test_exit_rule():
    tp, sl, ts = S["take_profit_pct"], S["stop_loss_pct"], S["time_stop_min"] * 60
    assert strategy.exit_reason(tp - 0.1, 10, False, S) is None
    assert strategy.exit_reason(tp, 10, False, S) == "take_profit"
    assert strategy.exit_reason(sl, 10, False, S) == "stop_loss"
    assert strategy.exit_reason(sl + 0.1, ts - 1, False, S) is None
    assert strategy.exit_reason(5, ts, False, S) == "time_stop"
    assert strategy.exit_reason(500, 5, True, S) == "graduated"
    assert strategy.pnl_pct(1.6, 1.0) == pytest.approx(60.0)


def test_can_enter():
    assert strategy.can_enter(2.0, 0, False, 0.1, 0.0002, 5) is None
    assert strategy.can_enter(2.0, 5, False, 0.1, 0.0002, 5) == "max_open"
    assert strategy.can_enter(0.1, 1, False, 0.1, 0.0002, 5) == "no_cash"
    assert strategy.can_enter(2.0, 1, True, 0.1, 0.0002, 5) == "already_open"


# ---- fill model ------------------------------------------------------------------------------------------
def test_buy_fill_math_matches_constant_product():
    c = fresh(0)
    f = broker.quote_buy(c, 0.1, F)
    net = 0.1 * (1 - 0.0125)
    ideal = c.vtok - c.vsol * c.vtok / (c.vsol + net)
    assert f.tokens == pytest.approx(ideal * 0.99, rel=1e-9)
    assert f.fee_sol == pytest.approx(0.00125) and f.priority_sol == 0.0002
    assert f.price > c.price * 1.0125 * 0.99   # paid more than spot: impact + fee + slippage


def test_round_trip_loses_money_without_price_move():
    c = fresh(0)
    buy = broker.quote_buy(c, 0.1, F)
    c2 = chain.decode_curve(raw_curve(c.vtok - buy.tokens, c.vsol + 0.1 * 0.9875, c.rtok - buy.tokens, c.rsol + 0.1 * 0.9875))
    sell = broker.quote_sell(c2, buy.tokens, F)
    assert sell.sol - sell.priority_sol < 0.1 - 0.0002 - 0.002   # at least ~2 fees + slippage lost


def test_sell_capped_by_real_sol_and_fallback_prices():
    c = fresh(0)
    s = broker.quote_sell(c, 5e8, F)
    assert s.sol < c.rsol + 1e-9
    g = broker.quote_sell_at_price(1e-7, 1e6, F, "dex")
    assert g.sol == pytest.approx(1e6 * 1e-7 * (1 - 0.0125) * 0.99) and g.mode == "dex"
    pb = broker.PaperBroker(F)
    assert pb.sell(None, 1e6) is None and pb.sell(None, 1e6, 1e-7, "haircut").mode == "haircut"
    done = chain.decode_curve(raw_curve(1, 1, 0, 0, complete=1))
    assert pb.sell(done, 1e6, 1e-7).mode == "curve"  # fallback price used, label passed through default
    assert pb.buy(chain.decode_curve(raw_curve(1e9, 30, 10, 0)), 0.1) is None   # more than real tokens left -> no fill


def test_ledger_open_close_stats_and_persistence(tmp_path):
    led = broker.Ledger(2.0, 2.0)
    c = fresh(0)
    fill = broker.quote_buy(c, 0.1, F)
    led.open("K", "M", "SYM", fill, c.price, 1.6, 1000.0)
    assert led.cash == pytest.approx(2.0 - 0.1 - 0.0002) and len(led.positions) == 1
    sell = broker.quote_sell_at_price(fill.price * 1.6, fill.tokens, F, "curve")
    t = led.close("M", sell, "take_profit", 1100.0)
    assert t["pnl_sol"] > 0 and led.n_wins == 1 and led.n_trades == 1 and not led.positions
    assert led.cash == pytest.approx(2.0 + t["pnl_sol"])
    led.open("K2", "M2", "B", fill, c.price, 1.6, 1200.0)
    led.close("M2", broker.quote_sell_at_price(fill.price * 0.7, fill.tokens, F, "curve"), "stop_loss", 1300.0)
    st = led.stats()
    assert st["trades"] == 2 and st["win_rate"] == 0.5 and st["avg_loss_sol"] < 0 < st["avg_win_sol"]
    led.bump("rejects", "rugged")
    p = tmp_path / "s.json"
    led.open("K3", "M3", "C", fill, c.price, 1.6, 1400.0)
    broker.save_state(str(p), led)
    back = broker.load_state(str(p), 2.0)
    assert back.n_trades == 2 and back.cash == pytest.approx(led.cash) and "M3" in back.positions and back.rejects == {"rugged": 1}
    assert broker.load_state(str(tmp_path / "none.json"), 2.0).cash == 2.0


# ---- rugcheck filter -------------------------------------------------------------------------------------
def report(**kw):
    base = {"creator": "CRE", "creatorBalance": 0, "token": {"supply": 10 ** 15}, "mintAuthority": None, "freezeAuthority": None,
            "rugged": False, "risks": [], "score_normalised": 1, "totalHolders": 20,
            "topHolders": [{"owner": "CURVE", "pct": 63.0}] + [{"owner": f"h{i}", "pct": 2.0} for i in range(10)]}
    base.update(kw)
    return base


def ev(rep, creators=("CRE",)):
    return rugcheck.evaluate(rep, set(creators), "CURVE", RC)


def test_rugcheck_curve_holder_is_excluded():
    ok, reason, m = ev(report())
    assert ok and reason == "ok" and m["top10_pct"] == pytest.approx(20.0)
    risky = report(risks=[{"name": "Single holder ownership", "level": "danger"}, {"name": "High holder concentration"}])
    assert ev(risky)[0]   # RugCheck's own curve false positives are not fatal


def test_rugcheck_rejections():
    assert ev(None)[1] == "rugcheck_error" and ev({})[1] == "rugcheck_error"
    assert ev(report(rugged=True))[1] == "rugged"
    assert ev(report(risks=[{"name": "Creator history of rugged tokens"}]))[1].startswith("risk:creator history")
    assert ev(report(risks=[{"name": "Copycat token"}]))[1] == "risk:copycat token"
    assert ev(report(mintAuthority="X"))[1] == "mint_authority"
    assert ev(report(freezeAuthority="X"))[1] == "freeze_authority"
    heavy = report(topHolders=[{"owner": "CURVE", "pct": 50}, {"owner": "CRE", "pct": 10.5}])
    assert ev(heavy)[1] == "creator_holds_gt_limit"
    assert ev(report(creatorBalance=11 * 10 ** 13))[1] == "creator_holds_gt_limit"   # 11% of supply by balance
    assert ev(report(creatorBalance=9 * 10 ** 13))[0]
    top = report(topHolders=[{"owner": "CURVE", "pct": 40}] + [{"owner": f"h{i}", "pct": 3.1} for i in range(10)])
    assert ev(top)[1] == "top10_holders_gt_limit"
    assert ev(report(creator="OTHER", topHolders=[{"owner": "OTHER", "pct": 12}]), creators=("CRE",))[1] == "creator_holds_gt_limit"


def test_rugcheck_incomplete_reports_never_pass():
    inc = "rugcheck_incomplete"
    for k in ("mintAuthority", "freezeAuthority", "creatorBalance", "token"):
        rep = report(); del rep[k]
        assert ev(rep)[1] == inc, k
    assert ev(report(topHolders=[]))[1] == inc                                   # nothing listed yet
    assert ev(report(topHolders=[{"owner": "CURVE", "pct": 90}]))[1] == inc     # only the curve
    assert ev(report(topHolders=[{"owner": "CURVE", "pct": 60}, {"owner": "h1", "pct": "n/a"}]))[1] == inc
    assert ev(report(topHolders=[{"owner": "CURVE", "pct": 60}, {"owner": "h1"}]))[1] == inc
    assert ev(report(topHolders=[{"owner": "CURVE", "pct": 60}, {"owner": "h1", "pct": 140}]))[1] == inc
    assert ev(report(topHolders=[{"owner": "CURVE", "pct": 60}, "junk"]))[1] == inc
    assert ev(report(topHolders={"owner": "h1"}))[1] == inc
    assert ev(report(creatorBalance=None))[1] == inc
    assert ev(report(token={"supply": 0}))[1] == inc
    assert ev(report(token={"supply": "nan"}))[1] == inc


def test_sell_adds_back_our_own_buy_to_the_curve():
    c = fresh(0)                                   # on-chain curve never saw our paper buy
    buy = broker.quote_buy(c, 0.1, F)
    net_in = buy.sol - buy.fee_sol
    flat = broker.quote_sell(c, buy.tokens, F, phantom_sol=net_in)       # nobody else traded: we get our SOL back minus costs
    assert flat.sol == pytest.approx(net_in * (1 - 0.0125) * 0.99 * 0.99, rel=1e-6)
    assert broker.quote_sell(c, buy.tokens, F).sol < flat.sol            # without the add-back we'd be shorted (curve has rSol 0)
    assert broker.PaperBroker(F).sell(c, buy.tokens, phantom_sol=net_in).sol == pytest.approx(flat.sol)


# ---- live snapshot / push / stop / cutoff ------------------------------------------------------------------
import asyncio  # noqa: E402
import time  # noqa: E402

from meme import bot as meme_bot, live, snapshot  # noqa: E402

SNAP_KEYS = {"v", "at", "paper", "session", "account", "stats", "equity_curve", "ticker", "working", "positions", "recent",
             "rejects", "counters", "events", "learning"}


def live_state():
    led = broker.Ledger(2.0, 2.0)
    return led, snapshot.LiveState(led, CFG, 60, 1000.0, 4600.0)


def test_snapshot_shape_and_limits():
    led, ls = live_state()
    c = fresh(0)
    fill = broker.quote_buy(c, 0.1, F)
    ls.candidate_found("M1", "AAA", 45, 41.2, 1.62, 4.1)
    snap = snapshot.build_snapshot(ls, [], 1100.0)
    assert [s["state"] for s in snap["working"]["steps"]] == ["ok", "pending", "pending", "pending"]
    ls.rug_active("M1")
    assert snapshot.build_snapshot(ls, [], 1100.0)["working"]["steps"][1]["state"] == "active"
    ls.rug_result("M1", "AAA", True, "ok", {"creator_pct": 3.0, "top10_pct": 12.0}, 1101.0)
    led.open("K1", "M1", "AAA", fill, c.price, 1.6, 1102.0)
    ls.entered("M1", "AAA", 0.1, 43.0, 1102.0)
    snap = snapshot.build_snapshot(ls, [], 1110.0)
    st = {s["key"]: s for s in snap["working"]["steps"]}
    assert st["rug"]["state"] == "ok" and [ch["text"] for ch in st["rug"]["chips"]] == ["dev 3%", "top10 12%", "no mint auth", "no freeze auth"]
    assert st["buy"]["state"] == "ok" and st["exit"]["state"] == "active" and "live" in st["exit"]["detail"] and f"+{S['take_profit_pct']:.0f}%" in st["exit"]["detail"]
    assert len(snap["positions"]) == 1 and set(snap["positions"][0]) == {"symbol", "mint", "pnl_pct", "held_s", "cost_sol", "value_sol", "unobserved_s"}
    # sell it; 40 rejects and 25 more events push past the limits
    led.positions["M1"].last_price = fill.price * 1.6
    trade = led.close("M1", broker.quote_sell_at_price(fill.price * 1.6, fill.tokens, F, "curve"), "take_profit", 1200.0)
    ls.sold(trade, 1200.0)
    for i in range(40):
        ls.rug_result(f"R{i}", f"T{i}", False, "creator_holds_gt_limit", {"creator_pct": 34.0}, 1300.0 + i)
        led.bump("rejects", "creator_holds_gt_limit")
    ls.after_5m("R39", -88.04)
    for i in range(25):
        ls.entered(f"E{i}", f"E{i}", 0.1, 40.0, 1400.0 + i)
    for i in range(30):
        led.add_equity_point(2000 + i * 60, 2.0 + i / 1000)
    toks = [{"symbol": f"S{i}", "mint": f"m{i}", "mult": 1.0 + i / 10, "created_at": 1000.0 + i} for i in range(20)]
    snap = snapshot.build_snapshot(ls, toks, 1500.0)
    assert set(snap) == SNAP_KEYS and snap["v"] == 1 and snap["paper"] is True
    assert set(snap["session"]) == {"n", "started_at", "ends_at", "minutes", "trades", "pnl_sol"} and snap["session"]["trades"] == 1
    assert set(snap["account"]) == {"start_usd", "start_sol", "equity_sol", "cash_sol", "pnl_sol", "mult", "sol_usd", "spot_equity_sol"} and snap["account"]["sol_usd"] is None
    assert set(snap["stats"]) == {"trades", "wins", "win_rate", "best_sol", "worst_sol", "max_dd_pct", "open", "unverified_exits", "unverified_pnl_sol", "max_unobserved_s"} and snap["stats"]["wins"] == 1
    assert set(snap["counters"]) == {"tokens_seen", "candidates", "entries"}
    assert len(snap["recent"]) == 30 and len(snap["events"]) == 20 and len(snap["ticker"]) == 12
    assert snap["recent"][0]["kind"] == "reject" and snap["recent"][0]["after_5m_pct"] == -88.0 and snap["recent"][0]["note"] == "skipped · dev held 34%"
    assert snap["recent"][1]["after_5m_pct"] is None and {r["kind"] for r in snap["recent"]} == {"reject"}   # trade pushed out by 40 rejects
    assert snap["ticker"][0]["symbol"] == "S19" and set(snap["ticker"][0]) == {"symbol", "mint", "mult", "age_s"}
    ids = [e["id"] for e in snap["events"]]
    assert ids == sorted(ids, reverse=True) and len(set(ids)) == 20 and snap["events"][0]["kind"] == "buy"
    assert set(snap["events"][0]) == {"id", "at", "kind", "symbol", "text", "sub", "pnl_sol"}
    assert snap["rejects"] == {"creator_holds_gt_limit": 40} and len(snap["equity_curve"]) == 30
    json.dumps(snap)


def test_snapshot_trade_entry_and_sold_working():
    led, ls = live_state()
    c = fresh(0)
    fill = broker.quote_buy(c, 0.1, F)
    ls.candidate_found("M1", "AAA", 45, 41.2, 1.62, 4.1)
    led.open("K1", "M1", "AAA", fill, c.price, 1.6, 1000.0)
    ls.entered("M1", "AAA", 0.1, 43.0, 1000.0)
    t = led.close("M1", broker.quote_sell_at_price(fill.price * 1.6, fill.tokens, F, "curve"), "take_profit", 1100.0)
    ls.sold(t, 1100.0)
    snap = snapshot.build_snapshot(ls, [], 1200.0)
    r = snap["recent"][0]
    assert set(r) == {"kind", "symbol", "mint", "pnl_sol", "pnl_pct", "reason", "at", "note"} and r["kind"] == "trade" and r["reason"] == "take_profit"
    assert snap["working"]["steps"][3]["state"] == "ok" and snap["working"]["steps"][3]["label"] == "Sold"   # kept until a newer candidate
    assert snap["stats"]["best_sol"] == pytest.approx(t["pnl_sol"]) and snap["events"][0]["kind"] == "sell" and snap["events"][0]["pnl_sol"] > 0
    ls.candidate_found("M2", "BBB", 50, 40.0, 1.5, 3.2)
    ls.rug_result("M2", "BBB", False, "mint_authority", {"creator_pct": 1.0, "top10_pct": 5.0}, 1210.0)
    w = snapshot.build_snapshot(ls, [], 1220.0)["working"]
    assert w["symbol"] == "BBB" and [s["state"] for s in w["steps"]] == ["ok", "fail", "skip", "skip"] and w["steps"][2]["label"] == "Skipped"
    assert any(not ch["ok"] for ch in w["steps"][1]["chips"])


def test_equity_curve_capping_and_persistence(tmp_path):
    curve = []
    for i in range(1000):
        broker.add_equity_point(curve, 1000 + i * 60, 2.0 + i / 1e4)
        assert len(curve) <= broker.EQUITY_CAP
    assert curve[0][0] == 1000 and curve[-1][0] == 1000 + 999 * 60            # spans from the first point to the newest
    assert [p[0] for p in curve] == sorted(p[0] for p in curve) and len(curve) > broker.EQUITY_CAP // 2
    one = []
    broker.add_equity_point(one, 5.2, 2.0)
    broker.add_equity_point(one, 5.7, 2.5)
    assert one == [[5, 2.5]]                                                     # same second replaces
    led = broker.Ledger(2.0, 2.0)
    led.equity_curve, led.event_seq, led.best_pnl = curve, 7, 0.01
    p = tmp_path / "s.json"
    broker.save_state(str(p), led)
    back = broker.load_state(str(p), 2.0)
    assert back.equity_curve == curve and back.event_seq == 7 and back.best_pnl == 0.01


def test_stop_decision_and_parse():
    assert live.decide_stop(True, 0, None) and not live.decide_stop(False, 10, None) and not live.decide_stop(None, 10, None)
    assert live.decide_stop(False, 60, 60) and not live.decide_stop(False, 59.9, 60)       # simulated --stop-after-s
    assert live.parse_stop(b'{"stop": true}') and not live.parse_stop('{"stop": false}') and live.parse_stop([{"stop": True}])
    assert not live.parse_stop(b"garbage") and not live.parse_stop(None) and not live.parse_stop('{"stop": "yes"}')


def test_publisher_stop_from_push_ends_session(monkeypatch):
    calls, stopped = [], []
    monkeypatch.setattr(live, "put", lambda status, snap, a, b, timeout=5: (calls.append(status), (True, status == "running"))[1])
    monkeypatch.setenv("BACKTEST_LIVE_URL", "http://x")
    monkeypatch.setenv("BACKTEST_LIVE_KEY", "k")
    monkeypatch.setenv("BACKTEST_LIVE_TOKEN", "t")
    led, ls = live_state()
    state = {"status": "running"}

    def on_stop():
        stopped.append(1)
        state["status"] = "stopping"

    async def go():
        pub = live.Publisher(lambda: snapshot.build_snapshot(ls, [], time.time()), lambda: state["status"], ls, "a", "b", lambda m: None, on_stop)
        await pub.push_now()
        await pub.push_now()          # status is now "stopping"; the fake server only answers stop to "running"
        await pub.close()
        return pub

    pub = asyncio.run(go())
    assert stopped == [1] and calls == ["running", "stopping", "stopping", "idle"] and pub.closed and pub.n_fail == 0


def test_publisher_simulated_stop_without_network(monkeypatch):
    for v in live.VARS:
        monkeypatch.delenv(v, raising=False)
    stopped = []
    led, ls = live_state()

    async def go():
        pub = live.Publisher(lambda: snapshot.build_snapshot(ls, [], time.time()), lambda: "running", ls, "a", "b", lambda m: None,
                             lambda: stopped.append(1), stop_after_s=0.0)
        await pub.push_now()
        await pub.push_now()
        await pub.close()

    asyncio.run(go())
    assert stopped == [1]            # fires once even though live is disabled


def test_signature_ignores_ticking_fields():
    led, ls = live_state()
    toks = [{"symbol": "A", "mint": "m", "mult": 1.2, "created_at": 1000.0}]
    a, b = snapshot.build_snapshot(ls, toks, 1010.0), snapshot.build_snapshot(ls, toks, 1020.0)
    assert live.signature(a) == live.signature(b)
    assert live.signature(a) != live.signature(snapshot.build_snapshot(ls, [{**toks[0], "mult": 1.3}], 1020.0))


def test_sol_usd_parsers_and_disabled_put(monkeypatch):
    assert live.parse_jup({live.SOL_MINT: {"usdPrice": 57.18}}) == 57.18
    assert live.parse_coingecko({"solana": {"usd": 140}}) == 140.0
    assert live.parse_coingecko({"solana": {"usd": 0}}) is None
    for v in live.VARS:
        monkeypatch.delenv(v, raising=False)
    assert live.put("running", {}, None, None) == (False, False)


def test_entry_cutoff_rule():
    assert meme_bot.effective_cutoff_min(20, 60) == 15          # 60-min session still trades for 45 min
    assert meme_bot.effective_cutoff_min(20, 340) == 20
    assert meme_bot.effective_cutoff_min(20, 4) == 1.0
    assert meme_bot.effective_cutoff_min(5, 60) == 5


def test_usd_bankroll_and_position_size(tmp_path, monkeypatch):
    from meme import bot, live
    acfg = {"start_bankroll_usd": 500.0, "start_bankroll_sol_fallback": 8.0, "position_pct_of_start": 5.0}
    monkeypatch.setattr(live, "fetch_sol_usd", lambda: 50.0)
    assert bot.start_bankroll_sol(acfg, str(tmp_path / "none.json")) == 10.0      # new account: $500 / $50
    monkeypatch.setattr(live, "fetch_sol_usd", lambda: None)
    assert bot.start_bankroll_sol(acfg, str(tmp_path / "none.json")) == 8.0       # price unknown: fallback
    assert bot.position_size_sol(10.0, acfg) == 0.5


def test_duplicate_create_is_ignored():
    from meme import bot as meme_bot
    b = meme_bot.Bot.__new__(meme_bot.Bot)
    b.seen, b.tokens = {}, {}
    b.cfg, b.scfg = {"chain": {"skip_mayhem": True}}, {"watchlist_max": 400}
    b.cutoff, b.stop, b.last_ok_read = 1e18, asyncio.Event(), 1e18

    class L:
        counters, skips = {}, {}
        def bump(self, bucket, key, n=1):
            d = getattr(self, bucket); d[key] = d.get(key, 0) + n
    b.ledger = L()

    class R:
        n = 0
        def start(self, *a): R.n += 1
    b.rec = R()
    t = {"mint": "M1pump", "symbol": "M1", "curve_key": "C1", "creator": "X", "creation_price": 1e-8, "created_at": 1.0, "mayhem": False}
    b.on_create(t)
    first = b.tokens["M1pump"]
    b.on_create({**t, "created_at": 99.0})
    assert b.tokens["M1pump"] is first and first.created_at == 1.0     # age not reset, token not re-added
    assert b.ledger.counters["tokens_seen"] == 1 and b.ledger.skips["duplicate_create"] == 1 and R.n == 1


# ---- review fixes: fills, persistence, outages ------------------------------------------------------------
def test_pool_sell_has_impact_and_unverified_marks_are_counted():
    small = broker.quote_sell_pool(1e9, 100.0, 1e6, F)            # 0.1% of the pool: close to spot
    big = broker.quote_sell_pool(1e9, 100.0, 1e8, F)              # 10% of the pool: real impact
    assert small.mode == "dex_pool" and small.price > big.price * 1.08
    led = broker.Ledger(8.0, 8.0)
    fill = broker.Fill("buy", 1e6, 0.4, 0.005, 0.0002, 0.4 / 1e6, "curve")
    for mint, mode in (("A", "haircut"), ("B", "dex_pool")):
        led.open("K" + mint, mint, mint, fill, 0.4 / 1e6, 1.4, 0.0)
        t = led.close(mint, broker.Fill("sell", 1e6, 0.3, 0.004, 0.0002, 0.3 / 1e6, mode), "stop_loss", 10.0)
        assert t["fill_verified"] is (mode == "dex_pool")
    assert led.n_unverified == 1 and led.unverified_pnl < 0
    again = broker.Ledger.from_json(led.to_json(), 8.0)
    assert again.n_unverified == 1 and again.unverified_pnl == pytest.approx(led.unverified_pnl)


def test_liquidation_equity_is_below_spot_and_drives_drawdown():
    led = broker.Ledger(8.0, 7.6)
    fill = broker.Fill("buy", 1e6, 0.4, 0.005, 0.0002, 0.4 / 1e6, "curve")
    p = led.open("K", "M", "M", fill, 0.4 / 1e6, 1.4, 0.0)
    p.last_price, p.liq_value = 0.4 / 1e6, 0.37
    assert led.liq_equity() < led.equity()
    led.update_drawdown()
    assert led.equity_peak >= led.liq_equity() and led.max_dd_sol == pytest.approx(led.equity_peak - led.liq_equity())


def test_corrupt_state_is_kept_and_refused(tmp_path):
    p = tmp_path / "state.json"
    assert broker.load_state(str(p), 8.0).cash == 8.0                # missing file: new account
    p.write_text("{not json")
    with pytest.raises(broker.CorruptState):
        broker.load_state(str(p), 8.0)
    assert list(tmp_path.glob("state.json.corrupt-*"))               # original kept aside, never silently reset


def test_reconcile_trims_trade_rows_the_ledger_never_booked(tmp_path):
    path = str(tmp_path / "trades.csv")
    for i in range(3):
        broker.append_csv(path, ["symbol", "pnl_sol"], {"symbol": f"T{i}", "pnl_sol": i})
    led = broker.Ledger(8.0, 8.0)
    led.n_trades = 2
    msgs = []
    broker.reconcile_trades(path, led, msgs.append)
    import csv as _csv
    assert [r["symbol"] for r in _csv.DictReader(open(path))] == ["T0", "T1"] and "T2" in msgs[0]
    broker.reconcile_trades(path, led, msgs.append)
    assert len(msgs) == 1                                             # consistent: no-op


def test_feed_lag_uses_chain_block_time():
    from meme import health
    from meme.common import Tok

    class Chain:
        def __init__(self, bt): self.bt = bt
        async def block_time_of(self, sig): return self.bt

    class B(health.HealthMixin):
        def __init__(self, bt):
            self.chain, self.ledger = Chain(bt), broker.Ledger(8.0, 8.0)
    tok = Tok("M", "M", "K", "C", 1e-8, 1000.0, signature="SIG")
    assert asyncio.run(B(999.0).feed_lag(tok)) == 1.0
    late = B(960.0)
    assert asyncio.run(late.feed_lag(tok)) == 40.0 and late.ledger.counters["feed_late"] == 1
    none = B(None)
    assert asyncio.run(none.feed_lag(tok)) is None and none.ledger.counters["age_unverified"] == 1


def test_strategy_lab_summary_and_reader(tmp_path):
    import importlib.util
    import os
    from meme.common import read_lab
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
    spec = importlib.util.spec_from_file_location("lab", os.path.join(root, "scripts", "meme_strategy_lab.py"))
    lab = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lab)
    mk = lambda name, entry, n, exp, h1, h2: {"name": name, "entry": entry, "n": n, "win": 40, "exp_pct": exp, "h1_usd": h1, "h2_usd": h2}
    rows = [mk(lab.CURRENT, lab.CUR_ENTRY, 50, -3.0, -1, -2), mk("a | x", "a", 50, 2.0, 1, 1), mk("a | y", "a", 50, 1.0, 1, -1),
            mk("tiny | x", "tiny", lab.MIN_N - 1, 90.0, 5, 5), {"name": "none | x", "entry": "none", "n": 0}]
    d = lab.summary([1, 2, 3], [1], rows)
    assert (d["launches"], d["tested"], d["profitable_both"]) == (3, 3, 1)      # too-small samples never lead
    assert d["current"]["exp_pct"] == -3.0 and [r["name"] for r in d["top"]] == ["a | x", lab.CURRENT]
    p = tmp_path / "lab.json"
    p.write_text(json.dumps(d))
    assert read_lab(str(p)) == d
    p.write_text("{half")
    assert read_lab(str(p)) is None and read_lab(None) is None and read_lab(str(tmp_path / "no.json")) is None
    cand = type("P", (), {"cand": {"creator_pct": 2.0}})()
    assert lab.ember_entry(cand, {"mult": 2.0, "max_creator": 0.01}) is None    # dev still holds: skipped


def test_trailing_stop_rule_and_dev_text():
    cfg = {"stop_loss_pct": -40.0, "take_profit_pct": 100.0, "time_stop_min": 1, "trailing_stop_pct": 25.0}
    ex = lambda pnl, peak, c=cfg, t=10: strategy.exit_reason(pnl, t, False, c, peak)
    assert ex(20.0, 60.0) == "trailing_stop" and ex(21.0, 60.0) is None        # 1.60 x 0.75 = 1.20
    assert ex(-30.0, 4.0) is None and ex(-22.0, 6.0) == "trailing_stop"         # armed only after +5%
    assert ex(-45.0, 60.0) == "stop_loss" and ex(105.0, 105.0) == "take_profit"
    assert ex(20.0, 60.0, {**cfg, "trailing_stop_pct": 0.0}) is None
    from meme.snapshot import dev_pct, sell_sub
    assert [dev_pct(v) for v in (0, 0.05, 0.4, 12.3)] == ["0%", "<0.1%", "0.4%", "12%"]
    assert "peak" in sell_sub("trailing_stop", 20.0)


def test_live_and_replay_agree_on_trailing_stop():
    from meme import replay
    raw = json.loads((Path(__file__).resolve().parent.parent / "config" / "meme_paper.json").read_text())
    raw["strategy"].update({"trailing_stop_pct": 25.0, "min_sol_at_buy": 0.0, "max_mult_at_buy": 1e9, "hot_market_only": False})
    samples = []
    for k in range(60):                           # 2.2x at 30 s, up to ~3.2x, then fades back
        t = k * 2.0
        m = 1 + 1.2 * min(t, 30) / 30 + (max(0, min(t - 34, 12)) / 12) - max(0, t - 48) * 0.06
        vs = 30.0 * max(m, 0.2) ** 0.5
        samples.append([t, vs, 30.0 * 1073000000.0 / vs, vs - 30.0, 0])
    cand = {"t": 30.0, "verdict_t": 31.0, "creator_pct": 0.0, "top10_pct": 12.0, "fatal_risks": []}
    tr = {"mint": "M", "created_at": 1e6, "creation_price": 30.0 / 1073000000.0, "samples": samples, "cand": cand}
    from meme import learned
    params = {**learned.current_params(raw), "min_mcap_multiple": 2.0, "max_mcap_multiple": 4.0, "time_stop_min": 5}
    r = replay.simulate(replay.prepare([tr], {}), params, raw, 8.0)
    assert r["n_trades"] == 1 and r["trades"][0]["reason"] == "trailing_stop"
    cand["creator_pct"] = 0.5
    assert replay.simulate(replay.prepare([tr], {}), {**params, "max_creator_pct": 0.01}, raw, 8.0)["n_trades"] == 0


def test_live_scan_tracks_peak_and_fires_trailing_stop():
    from meme import bot as meme_bot
    b = meme_bot.Bot.__new__(meme_bot.Bot)
    b.scfg = {"stop_loss_pct": -40.0, "take_profit_pct": 100.0, "time_stop_min": 1, "trailing_stop_pct": 25.0}
    b.broker, b.missing, fired = broker.PaperBroker(F), {}, []
    b.fast = type("NoHelius", (), {"owns": lambda self, m, t: False})()
    b.close_position = lambda mint, why: why
    b.spawn = fired.append
    at = lambda m: chain.Curve(30.0 * 1073000000.0 / (30.0 * m ** 0.5), 30.0 * m ** 0.5, 5e8, 30.0 * m ** 0.5 - 30.0, 1e9, False, False)
    p0 = at(2.0).price
    pos = broker.Position("M", "M", "C", 1000.0, p0, 0.4, 0.0, 2.0, p0)
    for t, m in ((2, 2.4), (4, 3.2), (6, 2.6)):
        b.scan_position(pos, at(m), t)
    assert fired == [] and pos.peak_price == pytest.approx(at(3.2).price)
    b.scan_position(pos, at(2.3), 8)                    # 28% below the 3.2x peak, still above entry
    assert fired == ["trailing_stop"]


# ---- watch-only entry checks (meme/watch.py) ------------------------------------------------------------------------
def _watch_track(mint="m", created=1000.0, creator="dev", symbol="AAA", rsol=30.0, px=(1.0, 1.0, 1.1), top10=20.0):
    from meme import replay
    s = [[10.0 * (i + 1), 30.0 * x, 30.0, rsol, 0] for i, x in enumerate(px)]
    return replay.PTrack({"mint": mint, "symbol": symbol, "creator": creator, "created_at": created, "creation_price": 0.5,
                          "samples": s, "cand": {"top10_pct": top10}}, {})


def test_watch_checks_pass_fail_and_missing():
    from meme import watch
    p = _watch_track()
    assert watch.evaluate(p, 30.0, watch.History([p])) == dict.fromkeys(watch.CHECKS, True)
    bad = _watch_track(rsol=5.0, px=(1.0, 1.0, 1.5), top10=29.0)
    old = _watch_track("o", created=500.0, symbol=" aaa ")
    later = _watch_track("z", created=2000.0)
    assert watch.evaluate(bad, 30.0, watch.History([bad, old, later])) == dict.fromkeys(watch.CHECKS, False)
    assert watch.evaluate(p, 30.0, watch.History([p, later]))["creator"] is True          # a later launch is not history
    far = _watch_track("f", created=1000.0 - watch.SAME_NAME_S - 1, creator="x")
    assert watch.evaluate(p, 30.0, watch.History([p, far]))["name"] is True
    unk = watch.evaluate(_watch_track(top10=None), 30.0, watch.History([p]))
    assert unk["top10"] is None and unk["all"] is None
    early = watch.evaluate(bad, 25.0, watch.History([bad]))                               # the spike at 30 s is in the future
    assert early["run"] is True


def test_watch_score_splits_only_new_trades():
    from meme import watch
    from meme.broker import iso
    t0 = watch.epoch(watch.SINCE) + 100
    a, b = _watch_track("a", created=t0, creator="c1", symbol="A"), _watch_track("b", created=t0, creator="c2", symbol="B", rsol=5.0)
    row = lambda m, t, pnl: {"mint": m, "opened_at": iso(t), "pnl_pct": str(pnl)}
    d = watch.score([row("a", t0 + 31, 50), row("b", t0 + 31, -40), row("gone", t0 + 31, 1), row("a", t0 - 500, 99)], [a, b], 1.0)
    assert d["trades"] == 2 and d["no_track"] == 1
    r = {x["key"]: x for x in d["rows"]}
    assert r["sol"]["keep"] == {"n": 1, "win": 100, "avg": 50.0} and r["sol"]["skip"] == {"n": 1, "win": 0, "avg": -40.0}
    assert r["top10"]["keep"]["n"] == 2 and r["top10"]["skip"] == {"n": 0, "win": None, "avg": None}


def test_watch_checks_never_reach_the_bot():
    import os
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "meme")
    for f in os.listdir(root):
        if f.endswith(".py") and f != "watch.py":
            assert "import watch" not in open(os.path.join(root, f)).read()


def test_round_two_checks_split_new_trades_without_lookahead():
    from types import SimpleNamespace as N
    from meme import watch
    t0 = watch.epoch(watch.SINCE2) + 5000
    iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))
    coins = [N(mint=f"h{i}", created=t0 - 900 - i, maxmult=5.0) for i in range(6)] + [N(mint=f"c{i}", created=t0 - 900, maxmult=2.5) for i in range(4)]
    assert watch.hot_market(coins, t0) is True
    assert watch.hot_market(coins, t0 - 400) is None                    # their ten minutes are not over yet: unknown
    cold = [N(created=c.created, maxmult=2.5) for c in coins]
    assert watch.hot_market(cold, t0) is False and watch.hot_market(coins[:7], t0) is None
    rows = [{"mint": m, "opened_at": iso(t), "pnl_pct": p} for m, t, p in
            (("a", t0, "50"), ("b", t0, "-40"), ("c", t0, "10"), ("a", t0 - 9000, "999"))]
    wal = [{"mint": "a", "status": "ok", "creator_launch_pct": "5.0"}, {"mint": "b", "status": "ok", "creator_launch_pct": "4.9"},
           {"mint": "c", "status": "history_too_long", "creator_launch_pct": ""}]
    own = [N(mint=m, created=t0 - 41, maxmult=1.0, cp=1.0, ts=[0, 38, 41], px=[1.0, x, 9.0], cmp=[0, 0, 0]) for m, x in (("a", 2.4), ("b", 2.5))]
    d = watch.score2(rows, coins + own, wal, 1.0)
    assert d["trades"] == 3 and all(d["rows"][i]["keep"] == {"n": 1, "win": 100, "avg": 50.0} and d["rows"][i]["skip"]["avg"] == -40.0 for i in (0, 1))
    assert d["rows"][2]["keep"]["n"] == 3
