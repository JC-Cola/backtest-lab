"""Known-answer audit of the lab's statistical tests (see AUDIT_PLAN.md). Read-only use of existing modules.

    cd src && python audit_known.py            # full run (about 15-30 min on 8 cores)
    cd src && python audit_known.py --quick    # smoke run (about 1-2 min)
Writes results/audit_known.json and results/audit_known.md."""
from __future__ import annotations

import argparse
import functools
import json
import math
import random
import sys
import time
import zlib
from multiprocessing import get_context
from pathlib import Path

import numpy as np
import pandas as pd

import audit_synth as A
import intraday as I
import study22
from iagent import platform as P
from iagent import shots as H
from iagent import spec as S
from stats import bh_qvalues

REPO = Path(__file__).resolve().parent.parent
NOISE_BAND, SPY_BH = 0.4409, 0.846          # benchmarks used by IMemory.holdout_verdicts (SPY/QQQ ideas, single stocks)
SPENT_P = [0.568, 0.997, 0.547, 1.0, 0.921, 0.873, 0.946, 0.995]     # the 8 spent shots' coin-flip p (journal)
LEVELS = [0.25, 0.5, 0.75, 1.0, 1.5, 2.0]
CFG = {}


@functools.lru_cache(maxsize=1)
def _prior_p() -> tuple:
    out = []
    for f in ("intraday.json", "intraday3.json", "intraday4.json"):
        p = REPO / "results" / f
        if p.exists():
            out += [r["coin_flip"]["p_value"] for r in json.loads(p.read_text()).get("results", [])
                    if r.get("coin_flip") and r["coin_flip"].get("p_value") is not None]
    return tuple(out)


def prior_p() -> list[float]:
    return list(_prior_p())


# ------------------------------------------------------------------ one strategy through every test path
def holdout_series(m: P.Market, t: dict) -> tuple[np.ndarray, np.ndarray]:
    r = P._daily(m.D.n, t, t["ret"])[m.holdout]
    r2 = P._daily(m.D.n, t, t["ret"] - 2 * m.cost)[m.holdout]
    return r, r2


def eval_spec(m: P.Market, s: dict, sid: str) -> dict:
    """Real holdout_test (coin flip) + comparison random-days null + the study bootstrap on the same daily series."""
    ho = P.holdout_test(m, s, sid)
    t = S.trades(s, m.D, m.cube, m.th, m.holdout)
    r, r2 = holdout_series(m, t)
    seed = zlib.crc32(sid.encode()) % 100000
    return {"p_cf": ho["p_value"], "sh": ho["sharpe"], "sh2": ho["sharpe_2x_cost"], "bh": ho["buy_hold_sharpe"], "k": ho["trades"],
            "p_rd": A.random_days_p(m, s, t, CFG["sims"], seed), "p_boot": study22.boot_p(r, n_boot=CFG["boot"], seed=seed),
            "f": float(np.mean(r != 0)), "mean_bp": float(r.mean() * 1e4)}


def verdict_intraday(p: float, sh: float, sh2: float, bench: float, others: list[float], lock_ok: bool = True) -> dict:
    """IMemory.holdout_verdicts rules for one shot among `others` (the real spent shots + earlier hunt tests)."""
    q = float(bh_qvalues([p] + others)[0])
    stat = q < 0.10 and sh > 0 and sh2 > 0
    return {"q": q, "stat": stat, "beats": sh2 > bench, "pass": bool(stat and sh2 > bench and lock_ok)}


def verdict_study(p: float, sh2: float, bh: float, rng: np.random.Generator) -> dict:
    """study22-style: BH q<0.05 among 10 tests (9 other null tests), Sharpe>0 at 2x, beats buy-and-hold."""
    q = float(bh_qvalues([p] + list(rng.random(9)))[0])
    return {"q": q, "pass": bool(q < 0.05 and sh2 > 0 and sh2 > bh), "p05": p < 0.05}


# ------------------------------------------------------------------ part 1: null calibration
def null_task(a):
    seed, drift, nspec, nsel = a
    on, idm = A.qqq_drift()
    D = A.synth_days(seed, on_mu=on * drift, id_mu=idm * drift)
    m = P.Market("QQQ", D)
    rng, out, cand = random.Random(seed), [], []
    for _ in range(600):
        if len(cand) >= max(nspec, 8 * nsel):
            break
        s = S.canonical(S.random_spec(rng, None, "QQQ"))
        if P.precheck(m, s) is None:
            cand.append(s)
    for i, s in enumerate(cand[:nspec]):
        out.append(eval_spec(m, s, f"null{seed}-{i}") | _tag(s, drift, False))
    if nsel:       # search-selected: the top specs by robustness on the search years, then the one-shot held-out test
        sc = sorted(((H.robustness(P.robust_eval(m, s)), j) for j, s in enumerate(cand)), reverse=True)
        for rob, j in sc[:nsel]:
            out.append(eval_spec(m, cand[j], f"sel{seed}-{j}") | _tag(cand[j], drift, True) | {"rob": rob})
    return out


def _tag(s, drift, sel):
    morning = any(c["feature"] in A.MORNING_SIGNED for c in s["entry"])    # condition built from the same day's signed price path before the decision
    return {"side": s["side"], "stop": bool(s.get("stop_bp")), "exit": s["exit"]["type"], "drift": drift, "sel": sel, "morning": morning}


def run_null(pool) -> dict:
    jobs = [(1000 + k + 5000 * d, d, CFG["nspec"], CFG["nsel"]) for d in (0, 1) for k in range(CFG["null_paths"])]
    rows = []
    for i, rs in enumerate(pool.imap_unordered(null_task, jobs)):
        rows += rs
        print(f"  null job {i + 1}/{len(jobs)}", flush=True)
    return {"rows": rows}


def ks_uniform(p) -> float:
    p = np.sort(np.asarray(p))
    n = len(p)
    return float(max(np.max(np.arange(1, n + 1) / n - p), np.max(p - np.arange(0, n) / n))) if n else float("nan")


def summarize_null(rows: list[dict]) -> dict:
    df = pd.DataFrame(rows)
    oth = prior_p() + SPENT_P[:7]
    out = {}
    rng = np.random.default_rng(1)

    def block(d):
        n = len(d)
        h, _ = np.histogram(d["p_cf"], bins=10, range=(0, 1))
        pr = [verdict_intraday(p, a, b, NOISE_BAND, oth) for p, a, b in zip(d["p_cf"], d["sh"], d["sh2"])]
        sv = [verdict_study(p, b, bh, rng) for p, b, bh in zip(d["p_boot"], d["sh2"], d["bh"])]
        return {"n": n, "hist_p_cf": h.tolist(), "ks_cf": ks_uniform(d["p_cf"]), "frac_p_cf_lt05": float((d["p_cf"] < 0.05).mean()),
                "frac_p_cf_gt95": float((d["p_cf"] > 0.95).mean()), "mean_p_cf": float(d["p_cf"].mean()),
                "frac_p_rd_lt05": float((d["p_rd"] < 0.05).mean()), "mean_p_rd": float(d["p_rd"].mean()), "ks_rd": ks_uniform(d["p_rd"]),
                "frac_p_boot_lt05": float((d["p_boot"] < 0.05).mean()),
                "intraday_pass_stat": float(np.mean([v["stat"] for v in pr])), "intraday_pass_all": float(np.mean([v["pass"] for v in pr])),
                "study_pass": float(np.mean([v["pass"] for v in sv])), "study_pass_no_bench": float(np.mean([v["q"] < 0.05 and b > 0 for v, b in zip(sv, d["sh2"])])),
                "mean_sharpe_1x": float(d["sh"].mean()), "mean_sharpe_2x": float(d["sh2"].mean())}
    for dr in (0, 1):
        d = df[df.drift == dr]
        key = "zero_drift" if dr == 0 else "qqq_drift"
        out[key] = {"all": block(d), "selected": block(d[d.sel]) if d.sel.any() else None, "long": block(d[d.side == "long"]),
                    "short": block(d[d.side == "short"]), "stop": block(d[d.stop]), "no_stop": block(d[~d.stop]),
                    "exit_close": block(d[d.exit == "close"]), "exit_hold": block(d[d.exit == "hold"]),
                    "morning_feature": block(d[d.morning]), "no_morning_feature": block(d[~d.morning]),
                    "long_morning": block(d[(d.side == "long") & d.morning]) if ((d.side == "long") & d.morning).any() else None,
                    "short_morning": block(d[(d.side == "short") & d.morning]) if ((d.side == "short") & d.morning).any() else None,
                    "long_no_morning": block(d[(d.side == "long") & ~d.morning]) if ((d.side == "long") & ~d.morning).any() else None,
                    "short_no_morning": block(d[(d.side == "short") & ~d.morning]) if ((d.side == "short") & ~d.morning).any() else None}
    # family pass rate: batches of 8 shots drawn from the null pool, full verdict (lockbox ignored = upper bound on false passes)
    fam = {}
    for dr, key in ((0, "zero_drift"), (1, "qqq_drift")):
        d = df[df.drift == dr].reset_index(drop=True)
        hits, B = 0, 4000
        for _ in range(B):
            ix = rng.choice(len(d), 8)
            q = bh_qvalues(list(d["p_cf"].values[ix]) + prior_p())[:8]
            hits += any(q[i] < 0.10 and d["sh"].values[ix[i]] > 0 and d["sh2"].values[ix[i]] > NOISE_BAND for i in range(8))
        fam[key] = hits / B
    out["family_false_pass_rate_8_shots"] = fam
    return out


# ------------------------------------------------------------------ part 2: power
def power_task(a):
    kind, fkey, level, rep, a_drift = a
    on, idm = A.qqq_drift()
    spec = A.PLANTS[fkey]
    sd = zlib.crc32(f"{kind}{fkey}{level}".encode()) % 100000
    if kind == "synth":
        D0 = A.synth_days(70000 + rep + sd, on_mu=on, id_mu=idm)
    else:
        D0 = A.resample_real(CFG["_real"], np.random.default_rng(rep + sd))
    Dp = A.plant(D0, A.feature_mask(D0, spec), a_drift)
    return {"kind": f"{kind}/{fkey}", "level": level} | eval_spec(P.Market("QQQ", Dp), spec, f"pow{kind}{fkey}{level}-{rep}")


def lockbox_task(a):
    level, rep, a_drift, fkey = a
    on, idm = A.qqq_drift()
    spec, mk = A.PLANTS[fkey], {}
    for i in range(8):
        D0 = A.synth_days(90000 + rep * 17 + i + int(level * 1000), on_mu=on, id_mu=idm)
        mk[f"L{i}"] = P.Market("QQQ", A.plant(D0, A.feature_mask(D0, spec), a_drift))
    res = P.lockbox_check(lambda nm: mk[nm], spec, list(mk))
    return {"level": level, "fkey": fkey, "ok": bool(res["ok"])}


def _progress(pool, fn, jobs, tag):
    out = []
    for i, r in enumerate(pool.imap_unordered(fn, jobs, chunksize=4)):
        out.append(r)
        if (i + 1) % 50 == 0:
            print(f"  {tag} {i + 1}/{len(jobs)}", flush=True)
    return out


def run_power(pool) -> dict:
    on, idm = A.qqq_drift()
    real, cal, jobs, lj = CFG["_real"], {}, [], []
    for fkey, spec in A.PLANTS.items():
        cal[f"synth/{fkey}"] = A.calibrate(lambda k: A.synth_days(500 + k, on_mu=on, id_mu=idm), spec, 6)
        cal[f"real/{fkey}"] = A.calibrate(lambda k: A.resample_real(real, np.random.default_rng(900 + k)), spec, 6)
        for kind in ("synth", "real"):
            for lv in CFG["levels"]:
                a_, _ = A.a_for_sharpe(lv, cal[f"{kind}/{fkey}"])
                jobs += [(kind, fkey, lv, r, a_) for r in range(CFG["reps"])]
        for lv in CFG["levels"]:
            a_, _ = A.a_for_sharpe(lv, cal[f"synth/{fkey}"])
            lj += [(lv, r, a_, fkey) for r in range(CFG["lock_reps"])]
    return {"cal": cal, "rows": _progress(pool, power_task, jobs, "power"), "lock": _progress(pool, lockbox_task, lj, "lockbox")}


def summarize_power(res: dict) -> dict:
    df, lk = pd.DataFrame(res["rows"]), pd.DataFrame(res["lock"])
    oth = prior_p() + SPENT_P[:7]
    rng = np.random.default_rng(2)
    out = {"calibration": res["cal"], "levels": {}, "min_detectable_sharpe_80pct": {}}
    for kind in sorted(df.kind.unique()):
        fkey, tab = kind.split("/")[1], []
        for lv in sorted(df.level.unique()):
            d = df[(df.kind == kind) & (df.level == lv)]
            lock_p = float(lk[(lk.level == lv) & (lk.fkey == fkey)].ok.mean()) if len(lk) else float("nan")
            vi = [verdict_intraday(p, a, b, NOISE_BAND, oth) for p, a, b in zip(d.p_cf, d.sh, d.sh2)]
            vs = [verdict_intraday(p, a, b, SPY_BH, oth) for p, a, b in zip(d.p_cf, d.sh, d.sh2)]
            vr = [verdict_intraday(p, a, b, NOISE_BAND, oth) for p, a, b in zip(d.p_rd, d.sh, d.sh2)]
            st = [verdict_study(p, b, bh, rng) for p, b, bh in zip(d.p_boot, d.sh2, d.bh)]
            tab.append({"level": lv, "n": len(d), "realised_sharpe_1x": float(d.sh.mean()), "realised_sharpe_2x": float(d.sh2.mean()),
                        "p_cf_lt05": float((d.p_cf < 0.05).mean()), "p_rd_lt05": float((d.p_rd < 0.05).mean()), "p_boot_lt05": float((d.p_boot < 0.05).mean()),
                        "bh_q_lt10_cf": float(np.mean([v["q"] < 0.10 for v in vi])), "sharpe_pos_1x_2x": float(((d.sh > 0) & (d.sh2 > 0)).mean()),
                        "stat_pass_cf": float(np.mean([v["stat"] for v in vi])), "beats_band": float((d.sh2 > NOISE_BAND).mean()), "beats_spy_bh": float((d.sh2 > SPY_BH).mean()),
                        "lockbox_ok": lock_p, "overall_band": float(np.mean([v["pass"] for v in vi])) * lock_p,
                        "overall_single_stock_bench": float(np.mean([v["pass"] for v in vs])) * lock_p,
                        "overall_if_random_days_null": float(np.mean([v["pass"] for v in vr])) * lock_p,
                        "study_bh05": float(np.mean([v["q"] < 0.05 for v in st])), "study_pass": float(np.mean([v["pass"] for v in st]))})
        out["levels"][kind] = tab
        out["min_detectable_sharpe_80pct"][kind] = {key: mds([(r["level"], r[key]) for r in tab]) for key in ("overall_band", "overall_if_random_days_null", "study_pass", "stat_pass_cf")}
    return out


def mds(pairs):
    """Smallest level with >= 80% power (linear interpolation); None if never reached in the tested range."""
    pairs = sorted(pairs)
    for (l0, p0), (l1, p1) in zip(pairs, pairs[1:]):
        if p0 < 0.8 <= p1:
            return round(l0 + (l1 - l0) * (0.8 - p0) / (p1 - p0), 2)
    return pairs[0][0] if pairs and pairs[0][1] >= 0.8 else None


# ------------------------------------------------------------------ main
def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--out", default=str(REPO / "results" / "audit_known"))
    ap.add_argument("--null-paths", type=int, default=None)
    ap.add_argument("--reps", type=int, default=None)
    ap.add_argument("--lock-reps", type=int, default=None)
    ap.add_argument("--levels", default=None)
    ap.add_argument("--parts", default="anatomy,null,power,cost,known,trend")
    a = ap.parse_args(argv)
    q = a.quick
    CFG.update(sims=1500 if q else 5000, boot=500 if q else 2000, nspec=6 if q else 30, nsel=1 if q else 2, null_paths=3 if q else 60,
               levels=[0.5, 2.0] if q else LEVELS, reps=6 if q else 100, lock_reps=4 if q else 40)
    for k_, v_ in (("null_paths", a.null_paths), ("reps", a.reps), ("lock_reps", a.lock_reps)):
        if v_:
            CFG[k_] = v_
    if a.levels:
        CFG["levels"] = [float(x) for x in a.levels.split(",")]
    P.HOLDOUT_SIMS = CFG["sims"]
    parts, res, t0 = a.parts.split(","), {"quick": q, "config": {k: v for k, v in CFG.items() if not k.startswith("_")}}, time.time()
    import audit_extra as X
    if "power" in parts:
        CFG["_real"] = I.Days("QQQ")          # loaded BEFORE the pool forks so workers inherit it
    with get_context("fork").Pool(a.workers) as pool:
        if "anatomy" in parts:
            res["anatomy"] = X.anatomy(q); print("anatomy", round(time.time() - t0), flush=True)
        if "null" in parts:
            res["null"] = summarize_null(run_null(pool)["rows"]); print("null", round(time.time() - t0), flush=True); Path(a.out + ".partial.json").write_text(json.dumps(res, default=float))
        if "power" in parts:
            res["power"] = summarize_power(run_power(pool)); print("power", round(time.time() - t0), flush=True)
        if "cost" in parts:
            res["cost"] = X.cost_check()
        if "known" in parts:
            res["known"] = X.known_effects(q); print("known", round(time.time() - t0), flush=True)
        if "trend" in parts:
            res["trend"] = X.trend_artifact(q, pool); print("trend", round(time.time() - t0), flush=True)
    res["runtime_s"] = round(time.time() - t0)
    Path(a.out + ".json").write_text(json.dumps(res, indent=1, default=float))
    try:
        import audit_report
        Path(a.out + ".md").write_text(audit_report.render(res))
    except ImportError:
        pass
    return res


if __name__ == "__main__":
    main()
    sys.exit(0)
