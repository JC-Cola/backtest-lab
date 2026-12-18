"""Study 36 (vault: Studies/Study 36 - FTMO guard on the Intraday book.md): one fixed FTMO guard on the Study 35 book. Research only.

    .venv/bin/python src/study36_guard.py      # -> results/study36.json, results/study36.md

Baseline = the Study 35 corrected book (noise band with its live 3% daily stop and 12% kill switch, crypto momentum, 2x costs, crypto
financing 10%/yr; study35_stop.simulate_live). The guard, one setting:
  - daily: equity <= the day's starting equity - 4% of initial capital -> close everything (noise AND crypto), nothing more that day;
  - overall: equity <= 91% of initial capital -> close everything and stop for the rest of the attempt (outcome "stopped (91% guard)").
Checked continuously on a conservative combined path per day: the noise band's running worst (per symbol, minute by minute, summed;
it ends exactly at Study 35's day low) plus crypto's whole daily low added at the noise band's worst minute (on days without noise,
at once). When the guard fires the day ends at the guard level - 0.25% of initial capital (slippage). If the first point of the path at
or below the guard level is already at or below FTMO's limit (gap through the level), the day fails as in Study 35. Crypto closed by
the guard is re-bought at the next 00:00 UTC rebalance (20 bp on its full target weight). Day = UTC day (Prague day approximated).
Size: Study 35's rule (best P60 on the search starts, ties smaller, sizes 1,2,3,4,6); held-out reported at that size only.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

import ftmo
import intraday as I
import study35_ftmo_book as S
import study35_stop as ST

ROOT = Path(__file__).resolve().parent.parent
OUT_JSON, OUT_MD = ROOT / "results" / "study36.json", ROOT / "results" / "study36.md"
GUARD_DAILY, GUARD_TOTAL, SLIP = 0.04, 0.91, 0.0025
BAR_P60, BAR_GAIN, BASE_P60_PREREG = 0.20, 0.03, 0.142
OUTCOMES = ("passed", "failed (daily loss)", "failed (max loss)", "unfinished", "stopped (91% guard)")


# ---------------------------------------------------------------- noise running-worst path
def minute_env(D, t):
    """(sessions x 391) running worst of the noise sleeve on one symbol at 1x, 2x costs: open trades marked at each bar's adverse
    extreme, entry costs (2 x COST) paid at entry, realized trades net of 4 x COST."""
    path = np.zeros((D.n, 391))
    cum, cur = 0.0, -1
    for i in np.lexsort((t["entry_m"], t["day"])):
        d, e, x, s = int(t["day"][i]), int(t["entry_m"][i]), int(t["exit_m"][i]), t["dir"][i]
        if d != cur:
            cum, cur = 0.0, d
        hi = min(x, 390)
        p0 = D.P[d, e]
        w = np.minimum(D.L[d, e:hi], D.P[d, e:hi]) if s > 0 else np.maximum(D.H[d, e:hi], D.P[d, e:hi])
        path[d, e:hi] = cum + s * (w / p0 - 1) - 2 * I.COST
        cum += I._ret(s, p0, D.P[d, x]) - 2 * I.COST
        path[d, hi:] = cum
    return np.minimum.accumulate(np.minimum(path, 0.0), axis=1)


def noise_env(Ds, nts, cal, nz):
    """Calendar (days x 391) running worst of the noise band (0.5 per symbol), clipped so its last value equals Study 35's day low."""
    W = np.zeros((len(cal), 391))
    for s, D in Ds.items():
        idx = cal.get_indexer(D.dates)
        ok = idx >= 0
        W[idx[ok]] += 0.5 * minute_env(D, nts[s])[ok]
    W = np.maximum(W, nz["low"][:, None])
    W[:, -1] = nz["low"]
    return W


def day_env(W_d, cut, stop_low, cl):
    """The day's combined running worst (1x): noise (truncated at a live-stop cut, ending at that stop's low) + crypto low at the
    noise band's worst minute."""
    if W_d is None:
        wn = np.zeros(1)
    elif cut is None:
        wn = W_d
    else:
        wn = np.append(np.maximum(W_d[:cut], stop_low), stop_low)
    env = wn.copy()
    env[int(np.argmin(wn)):] += min(cl, 0.0)
    return env


# ---------------------------------------------------------------- FTMO replay with the live stops and the guard
def simulate_guard(nz, cf, cl, wsum, start, lev, guard=True, events=None):
    """study35_stop.simulate_live plus the Study 36 guard. nz: study35_stop.noise_checks output plus "env" (noise_env);
    cf, cl: crypto (final, low) per day at 1x; wsum: crypto target weight per day at 1x (for the re-entry cost)."""
    init = 1.0
    d = start
    n = len(cf)
    for target in (0.10, 0.05):
        eq = init
        traded, peak, killed, reentry = 0, init, False, 0.0
        for _ in range(ftmo.MAX_DAYS):
            if d >= n:
                return "unfinished", d - start
            E0 = eq
            nf, cut, sl = nz["final"][d], None, None
            W_d = nz["env"][d] if nz["nyse"][d] and not killed else None
            if killed or not nz["nyse"][d]:
                nf = 0.0
            else:
                for k in range(ST.K):
                    e_k = E0 * (1 + lev * (nz["stop_final"][d, k] + nz["frac"][d, k] * cf[d]))
                    peak = max(peak, e_k)
                    if e_k <= peak * (1 - ST.KILL_DD) + 1e-12:
                        killed = True
                    elif e_k > E0 * (1 - ST.DAILY_STOP) + 1e-12:
                        continue
                    nf, cut, sl = nz["stop_final"][d, k], ST.CHECK_M[k] + 1, nz["stop_low"][d, k]
                    break
            cfd, cld = cf[d] - reentry, cl[d] - reentry
            reentry = 0.0
            final = nf + cfd
            env = day_env(W_d, cut, sl, cld)
            low = min(env[-1], final)
            lim_d, lim_o = E0 - 0.05 * init, 0.90 * init
            G_d, G_o = E0 - GUARD_DAILY * init, GUARD_TOTAL * init
            G = max(G_d, G_o)
            eqv = E0 * (1 + lev * env)
            hit = np.flatnonzero(eqv <= G + 1e-12) if guard else np.array([], int)
            if len(hit):
                v = eqv[hit[0]]
                if v <= lim_d or v <= lim_o:                      # gapped through the guard: the FTMO limit was already breached
                    return "failed (daily loss)" if v <= lim_d else "failed (max loss)", d - start + 1
                if events is not None:
                    key = "overall" if G_o >= G_d else "daily"
                    events[key] = events.get(key, 0) + 1
                if G_o >= G_d:
                    return "stopped (91% guard)", d - start + 1
                eq = G - SLIP * init
                traded += 1
                reentry = CRYPTO_COST * wsum[d + 1] if d + 1 < n else 0.0
                d += 1
                continue
            lo = E0 * (1 + lev * low)
            if lo <= lim_d or lo <= lim_o:
                return "failed (daily loss)" if lo <= lim_d else "failed (max loss)", d - start + 1
            eq = E0 * (1 + lev * final)
            if final != 0:
                traded += 1
            d += 1
            if eq >= init * (1 + target) and traded >= 4:
                break
        else:
            return "unfinished", d - start
    return "passed", d - start


CRYPTO_COST = S.CRYPTO_COST


def summarize(res):
    n = len(res)
    ok = [d for r, d in res if r == "passed"]
    out = {"attempts": n, **{f"P{h}": sum(d <= h for d in ok) / n for h in S.HORIZONS}, "median_days": float(np.median(ok)) if ok else None}
    out.update({k: sum(r == o for r, _ in res) / n for k, o in (("fail_daily", OUTCOMES[1]), ("fail_max", OUTCOMES[2]),
                                                                  ("unfinished", OUTCOMES[3]), ("stopped_91", OUTCOMES[4]))})
    return out


def run_arm(sim, cal):
    """Study 35's procedure: P60 on the search starts (series cut at the search end), ties smaller; held-out at that size."""
    first = int(cal.searchsorted(pd.Timestamp(S.SEARCH[0])))
    s_end = int(cal.searchsorted(pd.Timestamp(S.SEARCH[1]), "right"))
    h0 = int(cal.searchsorted(pd.Timestamp(S.HELD_START)))
    sc = {z: summarize([sim(s, z, s_end, None) for s in range(first, s_end - S.P_DAYS)])["P60"] for z in S.SIZES}
    size = max(S.SIZES, key=lambda z: (sc[z], -z))
    ev = {}
    held = summarize([sim(s, size, len(cal), ev) for s in range(h0, len(cal) - S.P_DAYS)])
    return {"chosen_size": size, "search_P60_by_size": sc, "held": held, "held_guard_events": ev}


def study():
    cal, noise, crypto, meta, Ds, nt = S.build()
    nz = ST.noise_checks(Ds, nt, cal)
    nz["env"] = noise_env(Ds, nt, cal, nz)
    closes = pd.DataFrame(S.load_closes())
    udays = pd.date_range(closes.index[0], cal[-1], freq="D")
    wsum = S.crypto_weights(closes.reindex(udays)).sum(axis=1).reindex(cal).to_numpy()
    cf, cl = crypto[S.FIN_HEAD]["final"], crypto[S.FIN_HEAD]["low"]
    cut = lambda s_end: ({k: v[:s_end] for k, v in nz.items()}, cf[:s_end], cl[:s_end], wsum[:s_end])
    # the guard switched off must reproduce the Study 35 corrected replay exactly
    for s in range(int(cal.searchsorted(pd.Timestamp(S.HELD_START))), len(cal) - S.P_DAYS, 53):
        for z in S.SIZES:
            assert simulate_guard(nz, cf, cl, wsum, s, z, guard=False) == ST.simulate_live(nz, cf, cl, s, z), (s, z)

    def guarded(s, z, s_end, ev):
        a, b, c, w = cut(s_end)
        return simulate_guard(a, b, c, w, s, z, True, ev)

    def base(s, z, s_end, ev):
        a, b, c, _ = cut(s_end)
        return ST.simulate_live(a, b, c, s, z, events=ev)

    R = {"generated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
         "prereg": "BacktestVault/Studies/Study 36 - FTMO guard on the Intraday book.md",
         "guard": {"daily_of_initial": GUARD_DAILY, "overall_floor": GUARD_TOTAL, "slippage": SLIP},
         "calendar": meta["calendar"], "guarded": run_arm(guarded, cal), "baseline_study35_corrected": run_arm(base, cal)}
    g, b = R["guarded"]["held"], R["baseline_study35_corrected"]["held"]
    R["pass_bar"] = {"guarded_P60": g["P60"], "baseline_P60": b["P60"], "P60_ge_20": g["P60"] >= BAR_P60,
                     "gain_ge_3pts_vs_14.2": g["P60"] >= BASE_P60_PREREG + BAR_GAIN - 1e-12}
    R["pass_bar"]["met"] = bool(R["pass_bar"]["P60_ge_20"] and R["pass_bar"]["gain_ge_3pts_vs_14.2"])
    return R


def markdown(R):
    pct, g, b, pb = S.pct, R["guarded"], R["baseline_study35_corrected"], R["pass_bar"]
    hdr = ["| arm | L | P30 | P60 | P120 | P250 | median days | fail daily | fail max | unfinished | stopped at 91% |", "|---" * 11 + "|"]
    row = lambda name, a: (f"| {name} | {a['chosen_size']} | " + " | ".join(pct(a["held"][k]) for k in ("P30", "P60", "P120", "P250"))
                           + f" | {S.days(a['held']['median_days'])} | " + " | ".join(pct(a["held"][k]) for k in
                                                                                     ("fail_daily", "fail_max", "unfinished", "stopped_91")) + " |")
    L = ["# Study 36: one FTMO guard on the Intraday book", "",
         f"Generated {R['generated']} by `src/study36_guard.py` (pre-registration: `{R['prereg']}`). Research only.", "",
         f"**Pass bar {'MET' if pb['met'] else 'NOT met'}.** Guarded held-out P60 {pct(pb['guarded_P60'])} (>= 20%: {pb['P60_ge_20']}; "
         f">= 14.2% + 3 points: {pb['gain_ge_3pts_vs_14.2']}). Study 35 corrected book recomputed here: {pct(pb['baseline_P60'])}.", "",
         f"## Held-out (starts {S.HELD_START} on; each arm at its own search-chosen size; 2x costs, crypto financing 10%/yr)", "", *hdr,
         row("book + guard", g), row("Study 35 corrected book", b), "",
         f"Guard events over all held-out replays: {g['held_guard_events']}. Start days overlap: not the odds of one paid attempt.", "",
         "## Search-window P60 by size (the choice)", "", "| arm | " + " | ".join(f"L={z}" for z in S.SIZES) + " | chosen |",
         "|---" * (len(S.SIZES) + 2) + "|"]
    L += [f"| {n} | " + " | ".join(pct(a["search_P60_by_size"][z]) for z in S.SIZES) + f" | {a['chosen_size']} |"
          for n, a in (("book + guard", g), ("Study 35 corrected book", b))]
    L += ["", "## Approximations", "",
          "- Prague day approximated by the UTC day (as Study 35). The guard is continuous on a conservative path: each symbol at its worst "
          "so far, crypto's daily low added at the noise band's worst minute.",
          "- A guard fill = guard level - 0.25% of initial capital; a first breach already beyond FTMO's limit is a failure (gap).",
          "- Crypto closed by the guard is re-bought at the next 00:00 UTC rebalance at 20 bp on its full target weight.",
          "- 'Stopped at 91%' attempts never pass (no FTMO failure, but no more trading)."]
    return "\n".join(L) + "\n"


def main():
    R = study()
    OUT_JSON.write_text(json.dumps(R, indent=1, default=float))
    OUT_MD.write_text(markdown(R))
    print(OUT_MD.read_text())


if __name__ == "__main__":
    main()
