"""Study 21 (STUDY21_PLAN.md): faster-adapting noise bands. Research only: no orders, no live code touched.

    python src/study21_bands.py        # -> results/study21.json, results/study21.md

Only the per-minute sigma of intraday.noise_decisions changes (via its sig_fn hook); everything else is the live rule.
Order of work (pre-registration): search period for all 11 variants -> pick the variant IN CODE -> held-out for chosen vs live
-> descriptive tables. Deterministic.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

import intraday as I

ROOT = I.ROOT
OUT_JSON, OUT_MD = ROOT / "results" / "study21.json", ROOT / "results" / "study21.md"
SYMS = ["SPY", "QQQ"]
CHECK, WARM, HIST = 60, 61, 60          # first 61 sessions skipped; every variant sees 60 prior sessions
IS_END, OOS_START = "2020-12-31", "2021-01-01"
BOOT_SEED, BOOT_DRAWS, BOOT_BLOCK = 20261204, 5000, 10
M13 = 209                               # the 12:59 bar = the 13:00 check
VARIANTS = ["live", "ewm_h2", "ewm_h3", "ewm_h5", "ewm_h7", "ewm_h10", "mean5", "mean7", "mean10", "median14", "trim14"]


# ---------------------------------------------------------------- sigma variants
def sigma(move, d, key):
    """Per-minute sigma (length 390) for session d from sessions strictly before d. move = |close/open0 - 1| matrix (day x minute)."""
    if key == "live":
        return move[d - 14:d].mean(axis=0)
    if key.startswith("ewm_h"):
        h = float(key[5:])
        w = 0.5 ** (np.arange(HIST)[::-1] / h)          # oldest .. newest (age HIST-1 .. 0)
        w = w / w.sum()
        return w @ move[d - HIST:d]
    if key.startswith("mean"):
        return move[d - int(key[4:]):d].mean(axis=0)
    if key == "median14":
        return np.median(move[d - 14:d], axis=0)
    if key == "trim14":
        blk = move[d - 14:d]
        drop = int(np.argmax(blk.mean(axis=1)))         # session with the largest mean move
        return np.delete(blk, drop, axis=0).mean(axis=0)
    raise KeyError(key)


def breakout(D, key, lo, hi):
    """noise_breakout for sessions lo..hi-1 with the variant's sigma; same decisions/fills as intraday.noise_breakout."""
    fn = lambda move, d: sigma(move, d, key)
    rows = []
    for d in range(lo, hi):
        decs = I.noise_decisions(D, d, 14, CHECK, sig_fn=fn)
        end = D.last[d] + 1
        side = np.zeros(end)
        for i, (m, cur, *_) in enumerate(decs):
            nxt = decs[i + 1][0] if i + 1 < len(decs) else end - 1
            side[m + 1: nxt + 1] = cur
        rows += I.runs_to_trades(D, d, side)
    return I._trades(rows)


def sigma_at(D, key, m, lo, hi):
    move = np.abs(D.C / D.O[:, :1] - 1)
    return float(np.mean([sigma(move, d, key)[m] for d in range(lo, hi)]))


# ---------------------------------------------------------------- metrics
def max_dd(r):
    eq = np.cumprod(1 + r)
    return float((eq / np.maximum.accumulate(eq) - 1).min())


def stats(r, ntr, years):
    return {"sharpe": I.sharpe(r), "cagr": I.cagr(r), "max_dd": max_dd(r), "trades_per_year": ntr / years if years else 0.0,
            "n_days": int(len(r))}


def window(D, lo_date, hi_date):
    lo = max(WARM, int(D.dates.searchsorted(pd.Timestamp(lo_date))))
    hi = int(D.dates.searchsorted(pd.Timestamp(hi_date), "right"))
    return lo, hi


def run_period(Ds, keys, lo_date, hi_date):
    """{key: {'SPY': r, 'QQQ': r, 'book': r, 'trades': n, 'sig13': x, 'dates': DatetimeIndex}} for the window."""
    out = {}
    for k in keys:
        rec = {}
        ntr = 0
        for s in SYMS:
            D = Ds[s]
            lo, hi = window(D, lo_date, hi_date)
            t = breakout(D, k, lo, hi)
            r = np.zeros(D.n)
            np.add.at(r, t["day"], t["ret"])
            rec[s] = r[lo:hi]
            ntr += len(t["ret"])
            rec["sig13_" + s] = sigma_at(D, k, M13, lo, hi)
            rec["dates"] = D.dates[lo:hi]
        rec["book"] = 0.5 * rec["SPY"] + 0.5 * rec["QQQ"]
        rec["trades"] = ntr
        rec["sig13"] = 0.5 * (rec["sig13_SPY"] + rec["sig13_QQQ"])
        out[k] = rec
    return out


def table(res):
    out = {}
    for k, rec in res.items():
        yrs = len(rec["book"]) / 252
        out[k] = stats(rec["book"], rec["trades"], yrs) | {"sharpe_SPY": I.sharpe(rec["SPY"]), "sharpe_QQQ": I.sharpe(rec["QQQ"]),
                                                          "mean_sigma_13h_bp": rec["sig13"] * 1e4}
    return out


# ---------------------------------------------------------------- bootstrap
def stationary_bootstrap_p(diff, draws=BOOT_DRAWS, seed=BOOT_SEED, mean_block=BOOT_BLOCK):
    """One-sided p that mean(diff) > 0. Circular stationary bootstrap (Politis-Romano): the next index continues the block
    with prob 1 - 1/mean_block (geometric block lengths, mean `mean_block`), otherwise jumps to a random index. The null is
    imposed by recentring (subtract the observed mean). p = share of bootstrap means >= the observed mean."""
    x = np.asarray(diff, float)
    n = len(x)
    obs = float(x.mean())
    rng = np.random.default_rng(seed)
    jump = rng.random((draws, n)) < 1.0 / mean_block
    jump[:, 0] = True
    start = rng.integers(0, n, (draws, n))
    idx = np.empty((draws, n), dtype=np.int64)
    idx[:, 0] = start[:, 0]
    for j in range(1, n):
        idx[:, j] = np.where(jump[:, j], start[:, j], (idx[:, j - 1] + 1) % n)
    means = (x - obs)[idx].mean(axis=1)
    return float((means >= obs).mean()), obs


# ---------------------------------------------------------------- shock windows
def shock_flags(D):
    """Session d is a shock if |close/open - 1| >= the 95th percentile of the previous 252 sessions' same measure."""
    mv = np.abs(D.close / D.O[:, 0] - 1)
    f = np.zeros(D.n, bool)
    for d in range(252, D.n):
        f[d] = mv[d] >= np.percentile(mv[d - 252:d], 95)
    return f


def post_shock_mask(Ds, dates, window_days=14):
    """True on sessions 1..14 after a shock session in SPY or QQQ (sessions where the 252 history exists)."""
    D0 = Ds["SPY"]
    f = shock_flags(D0) | shock_flags(Ds["QQQ"])
    post = np.zeros(D0.n, bool)
    for d in np.flatnonzero(f):
        post[d + 1: d + 1 + window_days] = True
    pos = D0.dates.get_indexer(dates)
    return post[pos], f[pos]


def post_shock_table(Ds, res):
    out = {}
    for k, rec in res.items():
        post, shock = post_shock_mask(Ds, rec["dates"])
        r = rec["book"]
        out[k] = {"post_mean_bp": float(r[post].mean() * 1e4) if post.any() else None,
                  "other_mean_bp": float(r[~post].mean() * 1e4), "n_post": int(post.sum()), "n_other": int((~post).sum()),
                  "n_shocks": int(shock.sum())}
    return out


# ---------------------------------------------------------------- pipeline
def select(search_tab):
    cand = [k for k in VARIANTS if k != "live"]
    return max(cand, key=lambda k: (search_tab[k]["sharpe"], -cand.index(k)))


def study():
    Ds = {s: I.Days(s) for s in SYMS}
    for s in SYMS:
        assert Ds[s].dates.equals(Ds["SPY"].dates)
    last = str(Ds["SPY"].dates[-1].date())
    # 1. search period, all variants
    res_s = run_period(Ds, VARIANTS, "2016-01-01", IS_END)
    tab_s = table(res_s)
    chosen = select(tab_s)                                           # 2. selection, in code, before any held-out number
    # 3. held-out, chosen vs live
    res_h = run_period(Ds, ["live", chosen], OOS_START, last)
    rl, rc = res_h["live"], res_h[chosen]
    p, obs = stationary_bootstrap_p(rc["book"] - rl["book"])
    sh = {k: {"book": I.sharpe(v["book"]), "SPY": I.sharpe(v["SPY"]), "QQQ": I.sharpe(v["QQQ"])} for k, v in res_h.items()}
    c1 = sh[chosen]["book"] > sh["live"]["book"]
    c2 = p < 0.05
    c3 = all(sh[chosen][s] >= sh["live"][s] - 0.10 for s in SYMS)
    verdict = {"chosen": chosen, "held_out_sharpe_chosen": sh[chosen], "held_out_sharpe_live": sh["live"],
               "mean_daily_diff_bp": obs * 1e4, "p_value": p, "rule1_sharpe_higher": bool(c1), "rule2_p_lt_0.05": bool(c2),
               "rule3_each_symbol_within_0.10": bool(c3), "pass": bool(c1 and c2 and c3)}
    # 4. descriptive: all variants held-out, post-shock windows, band at 2026-12-03
    res_hall = run_period(Ds, VARIANTS, OOS_START, last)
    tab_h = table(res_hall)
    shock = {"search": post_shock_table(Ds, res_s), "held_out": post_shock_table(Ds, res_hall)}
    extra = band_2026_12_03(Ds)
    return {"cache_last_session": last, "warmup_sessions": WARM, "search_window": [str(res_s["live"]["dates"][0].date()), IS_END],
            "held_out_window": [str(rl["dates"][0].date()), last], "search": tab_s, "held_out_all": tab_h, "verdict": verdict,
            "post_shock": shock, "iwm_dia": "not cached", "band_2026_12_03": extra,
            "bootstrap": {"method": "circular stationary block bootstrap, geometric blocks mean 10, recentred null",
                          "draws": BOOT_DRAWS, "seed": BOOT_SEED}}


def band_2026_12_03(Ds):
    D = Ds["QQQ"]
    day = pd.Timestamp("2026-12-03")
    if day not in set(D.dates):
        return {"available": False, "note": f"2026-12-03 is not in the cache (last cached session {D.dates[-1].date()})"}
    d = int(D.dates.get_loc(day))
    move = np.abs(D.C / D.O[:, :1] - 1)
    ref = max(D.O[d, 0], D.prev_close[d])
    return {"available": True, "upper": {k: float(ref * (1 + sigma(move, d, k)[M13])) for k in VARIANTS}}


# ---------------------------------------------------------------- report
def fmt(x, nd=2):
    return "-" if x is None else f"{x:.{nd}f}"


def write_md(R):
    v, s, h = R["verdict"], R["search"], R["held_out_all"]
    ch = v["chosen"]
    hc, hl = v["held_out_sharpe_chosen"], v["held_out_sharpe_live"]
    L = ["# Study 21: faster-adapting noise bands", "", "## Summary", "",
         f"**Verdict: {'PASS' if v['pass'] else 'FAIL (null not rejected)'}.** Variant chosen on the search period (2016 to 2020): `{ch}` "
         f"(search Sharpe {fmt(s[ch]['sharpe'])} vs live {fmt(s['live']['sharpe'])}).",
         f"Held-out {R['held_out_window'][0]} to {R['held_out_window'][1]}: book Sharpe {fmt(hc['book'])} for `{ch}` vs {fmt(hl['book'])} for live "
         f"(SPY {fmt(hc['SPY'])} vs {fmt(hl['SPY'])}; QQQ {fmt(hc['QQQ'])} vs {fmt(hl['QQQ'])}). Mean daily difference {v['mean_daily_diff_bp']:.2f} bp, "
         f"one-sided bootstrap p = {v['p_value']:.3f}.",
         f"Pass rule: (1) Sharpe higher: {v['rule1_sharpe_higher']}; (2) p < 0.05: {v['rule2_p_lt_0.05']}; (3) both symbols within 0.10 of live: {v['rule3_each_symbol_within_0.10']}.",
         "Research only: no live code was changed. Caveat from the plan: 2021+ was seen before for the live rule, not for choosing a sigma estimator.", "",
         "## Search period (book = 50% SPY + 50% QQQ, 1 bp per side)", "",
         f"{R['search_window'][0]} to {R['search_window'][1]} (first {R['warmup_sessions']} sessions are warm-up for every variant, so `live` differs "
         "slightly from results/vbt_noise_robustness.md, which starts at its 15th session: 0.74 there).", "",
         "| variant | Sharpe | SPY | QQQ | CAGR | max DD | trades/yr | mean sigma 13:00 (bp) |", "|---|---|---|---|---|---|---|---|"]
    for k in VARIANTS:
        t = s[k]
        L.append(f"| {'**' + k + '**' if k == ch else k} | {fmt(t['sharpe'])} | {fmt(t['sharpe_SPY'])} | {fmt(t['sharpe_QQQ'])} | {t['cagr']:.1%} | {t['max_dd']:.1%} | {t['trades_per_year']:.0f} | {t['mean_sigma_13h_bp']:.1f} |")
    L += ["", f"## Held-out ({R['held_out_window'][0]} to {R['held_out_window'][1]}), all variants (descriptive; only `{ch}` vs live is tested)", "",
          "| variant | Sharpe | SPY | QQQ | CAGR | max DD | trades/yr | mean sigma 13:00 (bp) |", "|---|---|---|---|---|---|---|---|"]
    for k in VARIANTS:
        t = h[k]
        L.append(f"| {k} | {fmt(t['sharpe'])} | {fmt(t['sharpe_SPY'])} | {fmt(t['sharpe_QQQ'])} | {t['cagr']:.1%} | {t['max_dd']:.1%} | {t['trades_per_year']:.0f} | {t['mean_sigma_13h_bp']:.1f} |")
    L += ["", "## Post-shock windows (descriptive)", "",
          "Shock session: |close/open - 1| in the top 5% of the previous 252 sessions, per symbol (needs 252 sessions of history). Post-shock = the 14 sessions after a "
          "shock in SPY or QQQ. Cells: mean book return per day in bp (post-shock / all other sessions).", "",
          "| variant | search post | search other | held-out post | held-out other |", "|---|---|---|---|---|"]
    for k in VARIANTS:
        a, b = R["post_shock"]["search"][k], R["post_shock"]["held_out"][k]
        L.append(f"| {k} | {fmt(a['post_mean_bp'])} | {fmt(a['other_mean_bp'])} | {fmt(b['post_mean_bp'])} | {fmt(b['other_mean_bp'])} |")
    a, b = R["post_shock"]["search"]["live"], R["post_shock"]["held_out"]["live"]
    L += ["", f"Sessions: search {a['n_post']} post-shock / {a['n_other']} other ({a['n_shocks']} shock sessions); held-out {b['n_post']} / {b['n_other']} ({b['n_shocks']}).", "",
          "## Other notes", "",
          "- IWM and DIA: not cached (data/intraday has SPY, QQQ, XLI, XLP, XLV, XLY only), so not run.",
          f"- Bootstrap: circular stationary block bootstrap (Politis-Romano), geometric block lengths with mean 10, {BOOT_DRAWS} draws, seed {BOOT_SEED}. "
          "The daily difference (chosen minus live) is recentred by its observed mean to impose the null; p = share of bootstrap means >= the observed mean.",
          "- Book daily return = 0.5 x SPY day return + 0.5 x QQQ day return (sum of trade returns per day, net of 1 bp per side)."]
    e = R["band_2026_12_03"]
    if e["available"]:
        L.append("- QQQ upper band at the 2026-12-03 13:00 check (bar 12:59, m=209): " + ", ".join(f"{k} {x:.2f}" for k, x in e["upper"].items()) + ".")
    else:
        L.append(f"- QQQ upper band at the 2026-12-03 13:00 check: not computed. {e['note']}.")
    OUT_MD.write_text("\n".join(L) + "\n")


def main():
    R = study()
    OUT_JSON.write_text(json.dumps(R, indent=1, default=float))
    write_md(R)
    v = R["verdict"]
    print("chosen", v["chosen"], "pass", v["pass"], "p", v["p_value"])
    for k, t in R["search"].items():
        print(f"{k:9s} search {t['sharpe']:.2f}  held-out {R['held_out_all'][k]['sharpe']:.2f}")


if __name__ == "__main__":
    main()
