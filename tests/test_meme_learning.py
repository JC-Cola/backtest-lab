"""Tests for the paper bot's self-learning: recorder, replay simulator, tuner, learned-params override (no network)."""
import gzip
import json
import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from meme import broker, chain, learned, recorder, replay, snapshot, strategy, tuner  # noqa: E402
from meme.common import Tok  # noqa: E402

CFG = json.loads((Path(__file__).resolve().parent.parent / "config" / "meme_paper.json").read_text())
# Tests check the logic against fixed reference thresholds, independent of the live (tunable) config values.
CFG["strategy"].update({"min_mcap_multiple": 1.3, "max_mcap_multiple": 20.0, "min_real_sol": 2.0, "min_sol_at_buy": 0.0, "max_mult_at_buy": 1e9, "hot_market_only": False, "take_profit_pct": 30.0, "stop_loss_pct": -15.0,
                        "time_stop_min": 5, "watch_seconds": 120, "candidate_min_age_s": 30, "candidate_max_age_s": 120,
                        "trailing_stop_pct": 0.0})
CFG["rugcheck"]["max_creator_pct"] = 10.0
S, F, CH, A = CFG["strategy"], CFG["fill"], CFG["chain"], CFG["account"]
CP = 30.0 / 1073000000.0                    # creation price of a fresh pump.fun curve
BANK = 8.0
SIZE = round(BANK * A["position_pct_of_start"] / 100.0, 6)
PARAMS = learned.current_params(CFG)
METRICS = {"creator_pct": 3.0, "top10_pct": 12.0, "rc_score": 1, "mint_auth": False, "freeze_auth": False, "rugged": False,
           "fatal_risks": []}


def curve_for(m: float, complete: bool = False) -> chain.Curve:
    """Normal curve whose price is m x the creation price (constant product, vSol = 30*sqrt(m))."""
    vs = 30.0 * math.sqrt(m)
    vt = 30.0 * 1073000000.0 / vs
    return chain.Curve(vt, vs, vt - 279900000.0, vs - 30.0, 1e9, complete, False)


def interp(knots, t):
    if t <= knots[0][0]:
        return knots[0][1]
    for (t0, m0), (t1, m1) in zip(knots, knots[1:]):
        if t <= t1:
            return m0 + (m1 - m0) * (t - t0) / (t1 - t0)
    return knots[-1][1]


def mk_track(knots, t_end, created=1_000_000.0, mint="M0", metrics=METRICS, verdict_t=None, step=2.0, complete_from=None):
    """A recorder-format track dict following piecewise-linear price multiples."""
    samples, t = [], 0.0
    while t <= t_end + 1e-9:
        c = curve_for(interp(knots, t), complete=complete_from is not None and t >= complete_from)
        samples.append([round(t, 1), round(c.vsol, 5), round(c.vtok), round(c.rsol, 5), int(c.complete)])
        t += step
    cand = None
    if metrics is not None:
        cand = {"t": 34.0, "age_s": 34.0, "mcap_mult": 1.5, "real_sol": 5.0, "verdict_t": verdict_t if verdict_t is not None else 36.0,
                "verdict": "pass", "reason": "ok", "creator_pct": metrics["creator_pct"], "top10_pct": metrics["top10_pct"],
                "rc_score": 1, "mint_auth": metrics["mint_auth"], "freeze_auth": metrics["freeze_auth"], "rugged": metrics["rugged"],
                "fatal_risks": metrics["fatal_risks"], "outcome": "entered", "entered": True}
    return {"kind": "track", "mint": mint, "symbol": mint, "creator": "CRE", "created_at": created, "creation_price": CP,
            "samples": samples, "cand": cand}


def session(start=1_000_000.0, cutoff=1e12, end=2e12, **kw):
    return {"kind": "session", "start": start, "end": end, "cutoff": cutoff, "watch_seconds": 120.0, "track_seconds": 600.0, **kw}


def sim(tracks, params=None, sess=None, **kw):
    pts = replay.prepare(tracks, sess or session())
    return replay.simulate(pts, {**PARAMS, **(params or {})}, CFG, BANK, **kw)


# ---- recorder --------------------------------------------------------------------------------------------------
def test_recorder_writes_and_reads_a_track(tmp_path):
    rec = recorder.Recorder(CFG["recorder"], S, str(tmp_path), 1_000_000.0, 1_003_600.0, 1_002_700.0, {"learned_version": 2})
    tok = Tok("MINT1", "AAA", "KEY1", "CRE", CP, 1_000_000.0)
    other = Tok("MINT2", "BBB", "KEY2", "CRE", CP, 1_000_000.0)
    rec.start(tok.mint, tok.symbol, tok.creator, tok.created_at, tok.creation_price, tok.curve_key)
    rec.start(other.mint, other.symbol, other.creator, other.created_at, other.creation_price, other.curve_key)
    rec.start("ANOM", "X", "CRE", 1_000_000.0, CP, "KEYX")
    rec.drop("ANOM")
    for i in range(10):
        now = 1_000_000.0 + 30 + i * 2.0
        rec.sample_all({"KEY1": curve_for(1.0 + i * 0.05), "KEY2": curve_for(1.0), "KEYX": curve_for(1.0)}, now)
        if i == 2:
            rec.candidate(tok, now, 34.0, 1.1, 2.5)
            rec.verdict("MINT1", now + 2.4, True, "ok", {**METRICS, "creator_pct": 3.1234})
            rec.outcome("MINT1", "entered")
    path = rec.flush()                                          # partial file while still running
    assert Path(path).name == "1970-01-12_1346.jsonl.gz" and path.startswith(str(tmp_path))
    head, tracks = recorder.read_tracks(path)
    assert head["final"] is False and head["learned_version"] == 2 and head["cutoff"] == 1_002_700.0 and head["watch_seconds"] == 120
    assert {t["mint"] for t in tracks} == {"MINT1", "MINT2"}     # anomalous token was dropped, nothing written
    t1 = next(t for t in tracks if t["mint"] == "MINT1")
    assert len(t1["samples"]) == 10 and t1["samples"][0][0] == 30.0 and len(t1["samples"][0]) == 5
    assert t1["samples"][3][1] == round(curve_for(1.15).vsol, 5) and t1["samples"][0][4] == 0
    assert t1["cand"]["creator_pct"] == 3.1234 and t1["cand"]["entered"] is True and t1["cand"]["verdict_t"] == 36.4
    assert t1["cand"]["verdict"] == "pass" and t1["cand"]["fatal_risks"] == [] and t1["cand"]["mint_auth"] is False
    assert next(t for t in tracks if t["mint"] == "MINT2")["cand"] is None
    final = rec.flush(final=True)                                # same file name, overwritten atomically
    head2, tracks2 = recorder.read_tracks(final)
    assert final == path and head2["final"] is True and all(t["truncated"] for t in tracks2)
    with gzip.open(final, "rt") as f:
        assert len(f.read().splitlines()) == 3                   # header + 2 tracks


def test_recorder_extends_candidates_and_caps_tracks(tmp_path):
    rcfg = {**CFG["recorder"], "max_tracked": 2}
    rec = recorder.Recorder(rcfg, S, str(tmp_path), 0.0, 3600.0, 3000.0)
    tok = Tok("A", "A", "KA", "C", CP, 0.0)
    for t in (tok, Tok("B", "B", "KB", "C", CP, 0.0)):
        rec.start(t.mint, t.symbol, t.creator, t.created_at, t.creation_price, t.curve_key)
    assert rec.start("C", "C", "C", 0.0, CP, "KC") is None and rec.n_skipped_cap == 1
    rec.candidate(tok, 60.0, 60.0, 1.5, 3.0)
    assert rec.keys(100.0) == set()                              # still inside the watch window: the bot polls it already
    assert rec.keys(200.0) == {"KA"}                             # past watch (125 s) but inside 600 s after candidacy
    rec.sample_all({"KA": curve_for(1.4), "KB": curve_for(1.0)}, 100.0)
    rec.sample_all({"KA": curve_for(1.4), "KB": curve_for(1.0)}, 101.0)
    rec.sample_all({"KA": curve_for(1.3)}, 200.0)               # B expired (never a candidate), A continues
    assert [json.loads(x)["mint"] for x in rec.done] == ["B"] and "A" in rec.active
    rec.sample_all({"KA": curve_for(1.3)}, 661.0)               # 600 s after candidacy: track ends
    assert [json.loads(x)["mint"] for x in rec.done] == ["B", "A"] and not rec.active and rec.keys(662.0) == set()


# ---- replay ----------------------------------------------------------------------------------------------------
UP = [(0, 1.0), (30, 1.0), (34, 1.5), (400, 1.5)]


def test_replay_enters_when_threshold_met_and_matches_broker_fills():
    tr = mk_track(UP + [], 400, verdict_t=36.0)
    tr_tp = mk_track([(0, 1.0), (30, 1.0), (34, 1.5), (60, 1.5), (90, 2.4), (400, 2.4)], 400)
    res = sim([tr_tp])
    t = res["trades"][0]
    pts = replay.prepare([tr_tp], session())[0]
    # candidate = first sample with age>=30, mult>=1.3: t=32 is 1.25x (no), t=34 is 1.5x; verdict 2 s later (default delay), +1 s latency
    live_idx = next(i for i, ts in enumerate(pts.ts) if strategy.is_candidate(ts, pts.px[i], CP, pts.rs[i], pts.cmp[i], S))
    assert pts.ts[live_idx] == 34.0 and replay.find_candidate(pts, PARAMS) == live_idx
    assert t["entry_abs"] - 1_000_000.0 == 38.0 and t["entry_mcap_mult"] == pytest.approx(1.5, abs=0.01)
    e = pts.ts.index(38.0)
    buy = broker.PaperBroker(F).buy(replay.curve_at(pts, e, CH), SIZE)
    assert t["cost_sol"] == pytest.approx(round(buy.sol + buy.priority_sol, 6)) and t["reason"] == "take_profit"
    j = next(i for i in range(e + 1, len(pts.ts)) if strategy.pnl_pct(pts.px[i], buy.price) >= S["take_profit_pct"])
    s = next(i for i, x in enumerate(pts.ts) if x >= pts.ts[j] + 1.0)   # sold >= one latency later, on that sample's curve
    sell = broker.PaperBroker(F).sell(replay.curve_at(pts, s, CH), buy.tokens, phantom_sol=buy.sol - buy.fee_sol)
    assert t["proceeds_sol"] == pytest.approx(round(sell.sol - sell.priority_sol, 6))
    assert t["pnl_sol"] == pytest.approx(round(sell.sol - sell.priority_sol - buy.sol - buy.priority_sol, 6))
    assert res["n_trades"] == 1 and res["pnl_sol"] == t["pnl_sol"] and res["win_rate"] == 1.0 and res["max_dd_sol"] == 0.0
    assert sim([tr])["n_trades"] == 1                            # flat 1.5x track: exits on the time stop, no TP
    assert sim([tr], {"min_mcap_multiple": 1.6})["n_trades"] == 0   # never reaches the threshold: no entry
    assert sim([tr], {"candidate_min_age_s": 36})["trades"][0]["entry_abs"] - 1_000_000.0 == 40.0   # candidate at 36 s, +2 s verdict +1 s latency


def test_replay_exit_rules():
    tp = sim([mk_track([(0, 1), (30, 1), (34, 1.5), (60, 1.5), (90, 2.4), (400, 2.4)], 400)])["trades"][0]
    sl = sim([mk_track([(0, 1), (30, 1), (34, 1.5), (60, 1.5), (90, 1.0), (400, 1.0)], 400)])["trades"][0]
    ts = sim([mk_track(UP, 400)])["trades"][0]
    assert (tp["reason"], sl["reason"], ts["reason"]) == ("take_profit", "stop_loss", "time_stop")
    assert tp["pnl_sol"] > 0 > sl["pnl_sol"] and sl["pnl_pct"] < -15
    assert 300 <= ts["hold_s"] <= 303 and ts["pnl_sol"] < 0                       # time stop at 5 min, flat price still loses to costs
    assert sim([mk_track(UP, 400)], {"time_stop_min": 2})["trades"][0]["hold_s"] < 125
    gone = sim([mk_track([(0, 1), (30, 1), (34, 1.5), (400, 1.5)], 400, complete_from=80.0)])["trades"][0]
    assert gone["reason"] == "graduated" and gone["exit_mode"] == "haircut"
    cut = sim([mk_track(UP, 60)])                                                 # recording stopped mid-trade, session not over
    assert cut["n_trades"] == 0 and cut["skips"].get("censored") == 1            # censored: excluded, never a fake exit
    ended = sim([mk_track(UP, 60)], sess=session(end=1_000_000.0 + 62))["trades"][0]
    assert ended["reason"] == "session_end"                                       # session over: liquidated like the live bot
    trunc = mk_track(UP, 400); trunc["truncated"] = True
    assert sim([trunc], {"time_stop_min": 60})["skips"].get("censored") == 1


def test_replay_rejects_lookahead_rug_reports():
    knots = [(0, 1), (8, 1.5), (30, 1.5), (400, 1.5)]                       # already 1.5x from 8 s
    base = sim([mk_track(knots, 400, verdict_t=36.0)])                      # recorded candidate at 34 s, report at 36 s
    assert base["n_trades"] == 1
    early = sim([mk_track(knots, 400, verdict_t=36.0)], {"candidate_min_age_s": 10})   # counterfactual entry at ~12 s:
    assert early["n_trades"] == 0 and early["skips"]["no_contemporaneous_report"] == 1  # the 36 s report did not exist yet
    stale = sim([mk_track(knots, 400, verdict_t=36.0)], {"candidate_min_age_s": 110, "candidate_max_age_s": 120})
    assert stale["n_trades"] == 0 and stale["skips"]["no_contemporaneous_report"] == 1  # report ~76 s old: too stale


def test_replay_unknown_rug_metrics_are_skipped_never_assumed_to_pass():
    pump = [(0, 1), (30, 1), (34, 1.5), (60, 1.5), (90, 2.4), (400, 2.4)]
    unknown = mk_track(pump, 400, mint="U", metrics=None)
    assert sim([unknown])["n_trades"] == 0 and sim([unknown], count_unknown=True)["n_unknown_skipped"] == 1
    bad = {**METRICS, "creator_pct": 15.0}
    assert sim([mk_track(pump, 400, metrics=bad)])["n_trades"] == 0                # creator 15% > 10%
    assert sim([mk_track(pump, 400, metrics=bad)], {"max_creator_pct": 20})["n_trades"] == 1
    assert sim([mk_track(pump, 400, metrics={**METRICS, "mint_auth": True})], {"max_creator_pct": 30})["n_trades"] == 0
    assert sim([mk_track(pump, 400, metrics={**METRICS, "fatal_risks": ["copycat token"]})])["n_trades"] == 0
    assert sim([mk_track(pump, 400, metrics={**METRICS, "top10_pct": 35.0})])["n_trades"] == 0


def test_replay_portfolio_limits_and_cutoff():
    pump = [(0, 1), (30, 1), (34, 1.5), (400, 1.5)]
    many = [mk_track(pump, 400, created=1_000_000.0 + i, mint=f"T{i}") for i in range(8)]
    res = sim(many)
    assert res["n_trades"] == A["max_open"] and res["skips"] == {"max_open": 3}
    late = replay.prepare([mk_track(pump, 400)], session(cutoff=1_000_030.0))      # cutoff before the 34 s candidate
    assert replay.simulate(late, PARAMS, CFG, BANK)["n_trades"] == 0


# ---- learned params / clamps ----------------------------------------------------------------------------------
def test_learned_params_override_config_and_stay_in_bounds():
    lr = {"version": 2, "params": {"take_profit_pct": 25, "stop_loss_pct": 7, "max_creator_pct": 8.0, "candidate_max_age_s": 200,
                                   "bogus": 1, "min_real_sol": "x"}}
    cfg = learned.apply(CFG, lr)
    assert cfg["strategy"]["take_profit_pct"] == 25 and cfg["rugcheck"]["max_creator_pct"] == 8.0
    assert cfg["strategy"]["stop_loss_pct"] == -5.0                  # a positive/disabled stop is clamped to the hard -5 limit
    assert cfg["strategy"]["min_real_sol"] == CFG["strategy"]["min_real_sol"] and "bogus" not in cfg["strategy"]
    assert cfg["strategy"]["watch_seconds"] == 200                   # watch window grows to cover the max candidate age
    assert CFG["strategy"]["take_profit_pct"] == 30.0               # baseline dict untouched
    assert learned.apply(CFG, None) == CFG and learned.apply(CFG, {"params": {}}) == CFG
    assert learned.load("/nonexistent/x.json") is None
    assert learned.describe_changes({"take_profit_pct": 30, "stop_loss_pct": -15}, {"take_profit_pct": 25, "stop_loss_pct": -12}) \
        == "TP 30→25%, SL −15→−12%"


def test_snapshot_carries_learning_block():
    led = broker.Ledger(2.0, 2.0)
    ls = snapshot.LiveState(led, CFG, 60, 1000.0, 4600.0)
    assert snapshot.build_snapshot(ls, [], 1100.0)["learning"] == {"version": 0, "status": "baseline (no learned params yet)",
                                                                    "updated_at": None, "changes": ""}
    ls.learning = learned.snapshot_info({"version": 3, "status": "kept v3: x", "updated_at": "T",
                                         "history": [{"version": 3, "changes": "TP 30→25%"}]})
    assert snapshot.build_snapshot(ls, [], 1100.0)["learning"] == {"version": 3, "status": "kept v3: x", "updated_at": "T",
                                                                    "changes": "TP 30→25%"}


def test_step_size_clamp_and_hard_bounds():
    lo, hi = learned.BOUNDS["take_profit_pct"][1:]
    assert tuner.clamp_step(30, 200, lo, hi) == pytest.approx(30 + 0.25 * (hi - lo))      # wants 200, may only move 25% of the range
    assert tuner.clamp_step(30, -50, lo, hi) == 10                                         # hard lower bound wins
    assert tuner.clamp_step(30, 35, lo, hi) == 35
    new = tuner.clamp_params(PARAMS, {**PARAMS, "stop_loss_pct": 0.0, "min_mcap_multiple": 9.0, "time_stop_min": 30})
    assert new["stop_loss_pct"] == -5.0                                                  # "off" (0) is clamped to the hard -5 limit
    assert new["min_mcap_multiple"] == pytest.approx(1.3 + 0.25 * 1.9) and new["time_stop_min"] == pytest.approx(5 + 0.25 * 29)
    cs = tuner.combos(PARAMS, {"watch_s": 120.0, "track_s": 600.0}, 400, 1)
    assert 1 < len(cs) <= 400 and cs[0] == PARAMS
    for c in cs:
        for k, (_, blo, bhi) in learned.BOUNDS.items():
            assert blo <= c[k] <= bhi and abs(c[k] - PARAMS[k]) <= 0.25 * (bhi - blo) + 1e-9
        assert c["candidate_max_age_s"] >= c["candidate_min_age_s"] + 10 and c["candidate_max_age_s"] <= 120 and c["time_stop_min"] <= 9


def test_decide_accepts_only_when_both_train_and_heldout_improve():
    d = tuner.decide
    assert d(0.0, 0.0, 0.5, 0.2, 30, 8.0)[0]
    assert not d(0.0, 0.0, -0.1, 0.5, 30, 8.0)[0]                    # no train gain
    assert not d(0.0, 0.1, 0.5, 0.15, 30, 8.0)[0]                    # held-out gain +0.05 < margin max(0.02, 1% of 8 = 0.08)
    ok, why = d(0.0, 0.1, 0.5, 0.15, 30, 1.0)
    assert ok and "held-out" in why                                  # margin 0.02 on a tiny account
    assert not d(0.0, 0.0, 0.5, 0.9, 19, 8.0)[0]                     # too few held-out trades
    assert d(0.0, 0.04, 0.5, 0.01, 30, 8.0)[1] == "best candidate failed held-out (+0.01 vs +0.04)"


# ---- tuner end to end ------------------------------------------------------------------------------------------
def write_session(path: Path, tracks: list[dict], start: float) -> None:
    lines = [json.dumps(session(start=start))] + [json.dumps(t) for t in tracks]
    with gzip.open(path, "wt") as f:
        f.write("\n".join(lines) + "\n")


def fleet(n, peak, start=1_000_000.0):
    """n candidate tokens, one per 200 s: pump to ~1.5x, hold, then `peak` (up) or a crash back to 1.0x."""
    knots = [(0, 1), (30, 1), (34, 1.4), (60, 1.4), (80, peak), (200, peak), (260, 1.0), (400, 1.0)]
    return [mk_track(knots, 400, created=start + i * 200.0, mint=f"T{i}") for i in range(n)]


def test_tuner_refuses_with_fewer_than_300_candidates(tmp_path):
    d = tmp_path / "tracks"
    d.mkdir()
    write_session(d / "a.jsonl.gz", fleet(120, 1.62), 1_000_000.0)
    out = tmp_path / "learned.json"
    res = tuner.tune(CFG, str(d), str(out), BANK, max_combos=20)
    assert res["accepted"] is False and res["status"] == "collecting data (120/300)"
    saved = json.loads(out.read_text())
    assert saved["version"] == 0 and saved["params"] == {} and saved["history"] == [] and saved["status"] == "collecting data (120/300)"
    assert tuner.tune(CFG, str(tmp_path / "empty"), str(out), BANK)["status"] == "collecting data (0/300)"


def test_tuner_proposes_then_promotes_only_after_new_sessions(tmp_path):
    d = tmp_path / "tracks"
    d.mkdir()
    write_session(d / "a.jsonl.gz", fleet(330, 1.62), 1_000_000.0)          # every token peaks at +16%: lower TP wins everywhere
    out = tmp_path / "learned.json"
    res = tuner.tune(CFG, str(d), str(out), BANK, max_combos=60)
    saved = json.loads(out.read_text())
    assert res["accepted"] is False and res.get("proposed") is True               # proposal only: nothing applied yet
    assert saved["version"] == 0 and saved["params"] == {} and "not applied" in saved["status"]
    prop = saved["proposal"]
    assert prop["params"]["take_profit_pct"] < 30 and prop["holdout_pnl"] >= prop["prev_holdout_pnl"] + 0.08
    for k, (_, blo, bhi) in learned.BOUNDS.items():                           # step limit per tune
        assert abs(prop["params"][k] - PARAMS[k]) <= 0.25 * (bhi - blo) + 1e-9
    assert learned.snapshot_info(saved)["changes"].startswith("proposed: ")

    # a re-run on the same data never promotes: the proposal waits for sessions recorded after it
    res2 = tuner.tune(CFG, str(d), str(out), BANK, max_combos=60)
    assert res2["accepted"] is False and "testing proposal" in res2["status"] and res2["prospective_trades"] == 0

    later = prop["proposed_at"] + 100.0
    write_session(d / "b.jsonl.gz", fleet(30, 1.62, start=later), later)     # new sessions, same behaviour
    res3 = tuner.tune(CFG, str(d), str(out), BANK, max_combos=60)               # auto_promote is off in the config
    assert res3["accepted"] is False and res3["status"].startswith("proposal ready for approval")
    assert json.loads(out.read_text())["params"] == {}

    auto = {**CFG, "learning": {"auto_promote": True}}
    res4 = tuner.tune(auto, str(d), str(out), BANK, max_combos=60)
    saved = json.loads(out.read_text())
    assert res4["accepted"] is True and saved["version"] == 1 and saved["params"] == prop["params"] and "proposal" not in saved
    assert learned.apply(CFG, saved)["strategy"]["take_profit_pct"] == prop["params"]["take_profit_pct"]


def test_tuner_drops_proposal_that_fails_on_new_sessions(tmp_path):
    d = tmp_path / "tracks"
    d.mkdir()
    write_session(d / "a.jsonl.gz", fleet(330, 1.62), 1_000_000.0)
    out = tmp_path / "learned.json"
    tuner.tune(CFG, str(d), str(out), BANK, max_combos=60)
    prop = json.loads(out.read_text())["proposal"]
    later = prop["proposed_at"] + 100.0
    write_session(d / "b.jsonl.gz", fleet(30, 2.4, start=later), later)      # regime change: big runs, the old TP wins
    res = tuner.tune({**CFG, "learning": {"auto_promote": True}}, str(d), str(out), BANK, max_combos=60)
    saved = json.loads(out.read_text())
    assert res["accepted"] is False and res["status"].startswith("dropped proposal") and "proposal" not in saved
    assert saved["params"] == {}


def test_tuner_rejects_when_heldout_does_not_improve(tmp_path):
    d = tmp_path / "tracks"
    d.mkdir()
    old, new = fleet(231, 1.62), fleet(99, 2.4, start=1_000_000.0 + 231 * 200.0)   # newest 30% would rather keep the +30% target
    write_session(d / "a.jsonl.gz", old + new, 1_000_000.0)
    out = tmp_path / "learned.json"
    res = tuner.tune(CFG, str(d), str(out), BANK, max_combos=60)
    assert res["accepted"] is False and res["best_train"] > res["cur_train"] and res["best_holdout"] < res["cur_holdout"]
    saved = json.loads(out.read_text())
    assert saved["version"] == 0 and saved["params"] == {} and saved["history"] == []
    assert saved["status"].startswith("kept v0 (baseline): best candidate failed held-out (") and " vs " in saved["status"]
