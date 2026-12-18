"""Audit parts that are not the big Monte Carlos: coin-flip anatomy, cost/fill check, known effects, trend artifact."""
from __future__ import annotations

import glob
import json
import random
from pathlib import Path

import numpy as np
import pandas as pd

import audit_synth as A
import intraday as I
import study22
from iagent import features as F
from iagent import platform as P
from iagent import shots as H
from iagent import spec as S
from stats import bh_qvalues

REPO = Path(__file__).resolve().parent.parent
SPENT = [5813, 8146, 21429, 26621, 126453, 126525, 127624]      # spent SPY/QQQ shots (journal n); the PLTR owner shot has no local bars


def journal(only=None, market=None):
    for f in sorted(glob.glob(str(REPO / "agent_memory" / "intraday" / "journal*.jsonl"))):
        for line in open(f):
            try:
                t = json.loads(line)
            except ValueError:
                continue
            if t.get("spec") and (only is None or t["n"] in only) and (market is None or t["spec"]["market"] == market):
                yield t


# ------------------------------------------------------------------ anatomy of the coin-flip null on real data (spent shots only)
def nominal_exit(s: dict, t: dict, D) -> np.ndarray:
    end = D.last[t["day"]] + 1
    return np.minimum(s["time"] + s["exit"]["n"], end) if s["exit"]["type"] == "hold" else end


def anatomy(quick: bool) -> dict:
    sims = 3000 if quick else 20000
    saved = I.N_SIMS
    try:
        I.N_SIMS = sims
        return _anatomy(sims, quick)
    finally:
        I.N_SIMS = saved


def _anatomy(sims: int, quick: bool) -> dict:
    mk = {k: P.Market(k) for k in ("SPY", "QQQ")}
    rows = []
    for t0 in journal(set(SPENT)):
        s, ho = S.canonical(t0["spec"]), t0["holdout"]
        m = mk[s["market"]]
        t = S.trades(s, m.D, m.cube, m.th, m.holdout)
        k = len(t["ret"])
        vals = I.coin_vals(m.D, t, 7, m.cost)
        strat = float(t["ret"].sum())
        nom = dict(t, exit_m=nominal_exit(s, t, m.D))
        vals_nom = I.coin_vals(m.D, nom, 7, m.cost)
        s_nostop = s | {"stop_bp": None}
        s_nostop.pop("target_r", None)
        tn = S.trades(s_nostop, m.D, m.cube, m.th, m.holdout)
        hold = t["exit_m"] - t["entry_m"]
        span = (m.D.last[t["day"]] + 2 - np.maximum(1, hold))
        rows.append({"n": t0["n"], "spec": S.describe(s), "journal_p": ho["p_value"], "k": k, "strat_bp_per_trade": strat / k * 1e4,
                     "null_mean_bp_per_trade": float(vals.mean() / k * 1e4), "null_sd_of_sum_bp": float(vals.std() * 1e4),
                     "z": float((strat - vals.mean()) / vals.std()), "p_cf_rerun": float((1 + (vals >= strat).sum()) / (1 + sims)),
                     "p_cf_if_nominal_hold": float((1 + (vals_nom >= strat).sum()) / (1 + sims)),
                     "p_random_days": A.random_days_p(m, s, t, sims, 5), "stopped_share": float((hold < (nominal_exit(s, t, m.D) - t["entry_m"])).mean()),
                     "mean_entry_range_min": float(span.mean()), "sharpe_1x": ho["sharpe"], "sharpe_2x": ho["sharpe_2x_cost"],
                     "no_stop_variant_p": float((1 + (I.coin_vals(m.D, tn, 7, m.cost) >= tn["ret"].sum()).sum()) / (1 + sims)) if len(tn["ret"]) else None})
    return {"spent_shots": rows, "needed_sharpe": needed_sharpe(mk, sims, quick)}


def needed_sharpe(mk, sims, quick) -> list[dict]:
    """Edge-private sensitivity: add delta bp to every trade of a rule on REAL held-out bars until the coin-flip p reaches 0.05 /
    the BH level for a lone shot among 48 (0.10/48); report the resulting held-out Sharpe at 1x and 2x costs. Features: ret_open and
    vwap_dist use the same day's morning path (inside the random traders' entry range); prev_day_ibs / rv_5d are known before the open."""
    out = []
    cfgs = [("ret_open", ">", 60, 210), ("ret_open", ">", 90, 210), ("prev_day_ibs", "<", 40, 210), ("rv_5d", ">", 60, 210), ("prev_day_ibs", "<", 40, 120)]
    cfgs = cfgs[:1] + cfgs[2:3] if quick else cfgs
    for sym in ("QQQ", "SPY"):
        m = mk[sym]
        for side in ("long", "short"):
            for feat, op, q, tm in cfgs:
                s = {"market": sym, "time": tm, "side": side, "entry": [{"feature": feat, "op": op, "q": q}], "exit": {"type": "close"}, "stop_bp": None}
                t = S.trades(s, m.D, m.cube, m.th, m.holdout)
                k = len(t["ret"])
                vals = I.coin_vals(m.D, t, 11, m.cost)
                s0 = float(t["ret"].sum())
                r, cnt = np.zeros(m.D.n), np.zeros(m.D.n)
                np.add.at(r, t["day"], t["ret"])
                np.add.at(cnt, t["day"], 1)
                pf = lambda dl: (1 + float((vals >= s0 + k * dl).sum())) / (1 + len(vals))

                def solve(target):
                    lo, hi = -0.05, 0.05
                    for _ in range(60):
                        mid = (lo + hi) / 2
                        lo, hi = (mid, hi) if pf(mid) > target else (lo, mid)
                    return hi

                row = {"market": sym, "side": side, "rule": f"{feat}{op}p{q} @{S.clock(tm)}",
                       "trades": k, "p_at_zero_edge": pf(0.0), "sharpe_1x_at_zero_edge": I.sharpe(r[m.holdout]), "strat_bp_per_trade": s0 / k * 1e4,
                       "null_mean_bp": float(vals.mean() / k * 1e4), "bh_sharpe": I.sharpe(np.r_[0.0, m.D.close[1:] / m.D.close[:-1] - 1][m.holdout])}
                for lab, tg in (("p05", 0.05), ("bh", 0.10 / 48)):
                    dl = solve(tg)
                    row[lab] = {"edge_bp_per_trade": dl * 1e4, "sharpe_1x": I.sharpe((r + dl * cnt)[m.holdout]),
                                "sharpe_2x": I.sharpe((r + (dl - 2 * m.cost) * cnt)[m.holdout])}
                out.append(row)
    return out


# ------------------------------------------------------------------ part 3: cost / fill / timing against closed-form prices
def toy_days(n=80, spike_day=None, through_day=None):
    dates = pd.bdate_range("2020-11-02", periods=n)
    d = np.arange(n)[:, None]
    m = np.arange(390)[None, :]
    rd = 1e-4 * (1 + 0.5 * (np.arange(n) % 2))[:, None]
    O = 100 * np.exp(rd * m + 1e-3 * d)
    C = 100 * np.exp(rd * (m + 1) + 1e-3 * d)
    H_, L_ = C.copy(), O.copy()
    if spike_day is not None:
        L_[spike_day, 35] = O[spike_day, 30] * 0.99            # low crosses a 50 bp stop inside bar 35
    if through_day is not None:                                # bar 40 opens 2% below the entry price: gap through the stop
        O[through_day, 40:], C[through_day, 40:] = O[through_day, 40:] * 0.98, C[through_day, 40:] * 0.98
        H_[through_day, 40:], L_[through_day, 40:] = H_[through_day, 40:] * 0.98, L_[through_day, 40:] * 0.98
    return I.Days.from_arrays(dates, O, H_, L_, C, np.full((n, 390), 1e4), np.full(n, 389)), rd[:, 0]


def cost_check() -> list[dict]:
    rows = []

    def add(name, exp, obs, tol=1e-12):
        rows.append({"check": name, "expected": float(exp), "observed": float(obs), "ok": bool(abs(exp - obs) <= tol)})

    D, rd = toy_days(spike_day=50, through_day=51)
    cube, c = F.build(D), I.COST
    th = S.thresholds(cube, slice(0, D.n))
    th[(30, "ret_open")] = np.full(101, -1e18)                    # entry condition true on every day
    base = {"market": "SPY", "time": 30, "side": "long", "entry": [{"feature": "ret_open", "op": ">", "q": 50}], "stop_bp": None}
    t = S.trades(base | {"exit": {"type": "hold", "n": 30}}, D, cube, th)
    d = 10
    add("hold-30 trade: entry open of bar 30, exit open of bar 60, 1x = one 2 x 1bp round trip", np.exp(rd[d] * 30) - 1 - 2 * c, t["ret"][list(t["day"]).index(d)])
    add("entry minute = decision bar + 1 (no extra-bar delay)", 30, t["entry_m"][0])
    tc = S.trades(base | {"exit": {"type": "close"}}, D, cube, th)
    add("close exit = last bar's close", np.exp(rd[d] * 360) - 1 - 2 * c, tc["ret"][list(tc["day"]).index(d)])
    ts = S.trades(base | {"exit": {"type": "hold", "n": 120}, "stop_bp": 50}, D, cube, th)
    add("stop crossed intraday: exit at stop level, 1x costs", -0.005 - 2 * c, ts["ret"][list(ts["day"]).index(50)])
    add("stop crossed intraday: exit minute is the crossing bar", 35, ts["exit_m"][list(ts["day"]).index(50)])
    add("stop gapped through: exit at the bar open (worse than the stop)", 0.98 * np.exp(rd[51] * 10) - 1 - 2 * c, ts["ret"][list(ts["day"]).index(51)])
    # holdout_test-level arithmetic with a Market over the toy path (holdout = Jan 2021+)
    D, rd = toy_days()                                            # clean path (no stop-test anomalies) for the Sharpe arithmetic
    m = P.Market("SPY", D)
    m.th[(30, "ret_open")] = np.full(101, -1e18)
    s = base | {"exit": {"type": "hold", "n": 30}}
    ho = P.holdout_test(m, s, "toy")
    X = m.holdout
    g = np.exp(rd * 30) - 1
    r1, r2 = (g - 2 * c)[X], (g - 4 * c)[X]
    sh = lambda r: r.mean() / r.std(ddof=1) * np.sqrt(252)
    add("holdout_test Sharpe at 1x (2 bp round trip)", sh(r1), ho["sharpe"], 1e-9)
    add("holdout_test Sharpe at 2x (4 bp round trip, not 3-4x gross)", sh(r2), ho["sharpe_2x_cost"], 1e-9)
    # coin-flip consistency: flat prices -> strategy and random traders both net exactly -2c per trade
    n = 60
    Df = I.Days.from_arrays(pd.bdate_range("2020-11-02", periods=n), np.full((n, 390), 100.0), np.full((n, 390), 100.0), np.full((n, 390), 100.0),
                            np.full((n, 390), 100.0), np.full((n, 390), 1e4), np.full(n, 389))
    cf = F.build(Df)
    thf = S.thresholds(cf, slice(0, n))
    thf[(30, "ret_open")] = np.full(101, -1e18)
    tf = S.trades(base | {"exit": {"type": "hold", "n": 30}}, Df, cf, thf)
    saved = I.N_SIMS   # module-wide setting: restored so later callers (and tests in the same process) see the default
    try:
        I.N_SIMS = 200
        vals = I.coin_vals(Df, tf, 3)
    finally:
        I.N_SIMS = saved
    add("coin-flip random traders pay the same 2c per trade as the strategy (flat prices)", float(tf["ret"].sum()), float(vals.mean()), 1e-12)
    # look-ahead: bars >= m of day d (and only those) must not change features at decision m
    d0 = 50
    O2, H2, L2, C2 = D.O.copy(), D.H.copy(), D.L.copy(), D.C.copy()
    for a in (O2, H2, L2, C2):
        a[d0, 30:] *= 1.05
    cube2 = F.build(I.Days.from_arrays(D.dates, O2, H2, L2, C2, D.V, D.last))
    add("features at decision 30 unchanged by bars >= 30 (1 = unchanged)", 1, int(np.array_equal(cube[d0, 0], cube2[d0, 0], equal_nan=True)))
    O3, H3, L3, C3 = D.O.copy(), D.H.copy(), D.L.copy(), D.C.copy()
    for a in (O3, H3, L3, C3):
        a[d0, 29] *= 1.05
    cube3 = F.build(I.Days.from_arrays(D.dates, O3, H3, L3, C3, D.V, D.last))
    add("test has teeth: bar 29 (the decision bar) DOES change them (1 = changed)", 1, int(not np.array_equal(cube[d0, 0], cube3[d0, 0], equal_nan=True)))
    return rows


# ------------------------------------------------------------------ part 4: known effects on daily SPY / QQQ
def load_daily(sym):
    return pd.read_csv(REPO / "data" / f"{sym}.csv", index_col=0, parse_dates=True)


def sh252(r):
    r = np.asarray(r, float)
    return float(r.mean() / r.std(ddof=1) * np.sqrt(252)) if len(r) > 1 and r.std(ddof=1) > 0 else 0.0


def known_effects(quick: bool) -> dict:
    nb = 1000 if quick else 5000
    c = I.COST
    tests = []
    for sym in ("SPY", "QQQ"):
        d = load_daily(sym)
        ovn, idy, bh = (d["Open"] / d["Close"].shift(1) - 1), (d["Close"] / d["Open"] - 1), d["Close"].pct_change()
        mom = d["Close"].shift(21) / d["Close"].shift(252) - 1
        pos = (mom.shift(1) > 0).astype(float)
        ts = pos * bh - c * pos.diff().abs().fillna(0)
        series = {"overnight_long": (ovn - 2 * c, ovn - 4 * c), "intraday_long": (idy - 2 * c, idy - 4 * c), "buy_and_hold (control)": (bh, bh)}
        if sym == "SPY":
            ts2 = pos * bh - 2 * c * pos.diff().abs().fillna(0)
            series["tsmom_12_1_long_flat"] = (ts, ts2)
        for name, (r1, r2) in series.items():
            for win, (a, b) in {"to_2020": ("1990-01-01", "2020-12-31"), "2021_on": ("2021-01-01", "2030-01-01")}.items():
                x1, x2 = r1[a:b].dropna(), r2[a:b].dropna()
                if name.startswith("tsmom"):
                    x1, x2 = x1[x1.index >= d.index[260]], x2[x2.index >= d.index[260]]
                bhw = bh[a:b].dropna()
                tests.append({"market": sym, "test": name, "window": win, "n_days": len(x1), "mean_bp_per_day_1x": float(x1.mean() * 1e4),
                              "sharpe_1x": sh252(x1), "sharpe_2x": sh252(x2), "bh_sharpe": sh252(bhw), "p": study22.boot_p(x1.values, n_boot=nb)})
    q = bh_qvalues([t["p"] for t in tests])
    for t, qq in zip(tests, q):
        t["q"] = float(qq)
        t["flagged"] = bool(qq < 0.05 and t["sharpe_2x"] > 0)
        t["beats_bh"] = bool(t["sharpe_2x"] > t["bh_sharpe"])
        t["study_pass"] = bool(t["flagged"] and t["beats_bh"])
    return {"tests": tests, "note": "BH over all tests together (study22 uses 10); costs 1 bp/side"}


# ------------------------------------------------------------------ part 5: single-stock trend artifact
def trend_artifact(quick: bool, pool) -> dict:
    top, loose = [], []
    recs = [t for t in journal() if t.get("status") == "scored" and t.get("fold_sharpes_2x")]
    top = sorted(recs, key=H.robustness, reverse=True)[:10]
    be = [t for t in recs if t["spec"]["market"] == "BE"]
    be_short = [t for t in be if t["spec"]["side"] == "short"]
    nearly = lambda t: all((c["op"] == "<" and c["q"] >= 90) or (c["op"] == ">" and c["q"] <= 10) for c in t["spec"]["entry"])
    base = [t for t in be_short if t["spec"]["time"] == 210 and nearly(t)]
    fmt = lambda t: {"spec": S.describe(t["spec"]), "trades": t["trades"], "raw_sharpe": t["sharpe"], "excess_sharpe": t["excess_sharpe"], "folds": t["fold_sharpes"]}
    out = {"top10": [fmt(t) | {"market": t["spec"]["market"]} for t in top], "be_trials": len(be), "be_short_trials": len(be_short),
           "be_mean_raw_sharpe_short": float(np.mean([t["sharpe"] for t in be_short])) if be_short else None,
           "be_mean_excess_sharpe_short": float(np.mean([t["excess_sharpe"] for t in be_short])) if be_short else None,
           "be_near_unfiltered_short_13_00": [fmt(t) for t in base[:12]],
           "be_search_days_T": be[0].get("T") if be else None,
           "be_note": "BE minute/5-min bars are not cached locally (no network allowed), so the unfiltered BE rule's held-out result is NOT computable here"}
    nseeds = 3 if quick else 12
    rows = [r for rs in pool.map(trend_task, [(900 + i, quick) for i in range(nseeds)]) for r in rs]
    out["synthetic_demo"] = {k: float(np.mean([r[k] for r in rows])) for k in rows[0]} | {"n_ideas": len(rows)} if rows else None
    return out


def excess_fixed_folds(m: P.Market, s: dict) -> list[float]:
    """Proposed fix: excess over the SAME-TIME unconditional return (same side / time / exit / stop on every search day), costs kept."""
    feat = s["entry"][0]["feature"]
    th2 = dict(m.th)
    th2[(s["time"], feat)] = np.full(101, -1e18)
    tu = S.trades(s | {"entry": [{"feature": feat, "op": ">", "q": 50}]}, m.D, m.cube, th2, m.search)
    gross_u = float(tu["ret"].mean() + 2 * m.cost)
    t = S.trades(s, m.D, m.cube, m.th, m.search)
    r = P._daily(m.search.stop, t, t["ret"] - gross_u)
    return [I.sharpe(r[f]) for f in m.folds]


def trend_task(a):
    seed, quick = a
    D = A.synth_days(seed, id_mu=0.0, on_mu=0.0, search_pm_mu=-6e-6)       # afternoon decline only before 2021 (about 11 bp/day), none after
    m = P.Market("QQQ", D)
    rng, cand = random.Random(seed), []
    for _ in range(400 if not quick else 120):
        s = S.canonical(S.random_spec(rng, None, "QQQ") | {"side": "short"})
        s["time"] = rng.choice([180, 210, 240, 270])
        if P.precheck(m, s) is None:
            cand.append(s)
    ev = sorted(((H.robustness(P.robust_eval(m, s)), j) for j, s in enumerate(cand)), reverse=True)[:(2 if quick else 5)]
    out = []
    for rob, j in ev:
        s = cand[j]
        ho = P.holdout_test(m, s, f"trend{seed}-{j}")
        rv = P.robust_eval(m, s)
        tr = S.trades(s, m.D, m.cube, m.th, m.search)
        out.append({"search_raw_sharpe": I.sharpe(P._daily(m.search.stop, tr, tr["ret"])), "search_median_fold_sharpe_current": float(np.median(rv["fold_sharpes"])), "search_median_fold_sharpe_fixed": float(np.median(excess_fixed_folds(m, s))),
                    "heldout_sharpe_1x": ho["sharpe"], "heldout_sharpe_2x": ho["sharpe_2x_cost"], "heldout_p_cf": ho["p_value"]})
    return out
