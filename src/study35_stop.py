"""Study 35 correction (requested after the first run): the live noise band's risk stops, as src/live_noise.risk_step applies them.
Research only. Run through study35_ftmo_book.py (it appends this section to results/study35.json / .md).

At each live run (the hourly checks 10:00..15:00 New York and the 15:55 flatten run), before planning:
  - kill switch: account equity <= peak x (1 - KILL_DD) -> noise flattened, no more noise trading for the rest of the FTMO phase
    (no --rearm; the peak starts at the phase's initial capital and rises with the equity seen at each run);
  - daily stop: account equity <= the day's starting equity x (1 - DAILY_STOP) -> noise flattened, no more noise trading that day.
Account equity = noise + crypto at size L. Crypto is never stopped. Crypto's value at a check is approximated pro rata: the fraction of
the UTC day elapsed x that day's crypto close-to-close P&L (only daily crypto bars are used). The day's starting equity (00:00 UTC)
stands in for Alpaca's last_equity (previous 16:00 ET close). A flatten fills at the next minute's open; between checks the day's
low counts fully (the stop is not continuous). Without the stops this replay equals ftmo.simulate exactly (checked at run time).
"""
from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

import ftmo
import intraday as I
from live_noise import DAILY_STOP, KILL_DD

NY, UTC = ZoneInfo("America/New_York"), ZoneInfo("UTC")
CHECK_M = list(I.noise_checks(60)) + [384]      # decision bars: 10:00..15:00 checks and the 15:55 flatten run
K = len(CHECK_M)


def cut_paths(D, t, cut):
    """Per session (final, low) at 1x and 2x costs like study24.paths2, but with every trade entered before minute `cut` closed at
    the open of minute `cut` (trades entering at/after `cut` dropped). cut=None -> the full day (equals paths2 before calendar mapping)."""
    final, low = np.zeros(D.n), np.zeros(D.n)
    ntr = np.zeros(D.n)
    order = np.lexsort((t["entry_m"], t["day"]))
    cum, worst, cur = 0.0, 0.0, -1
    for i in order:
        d, e, x, s = int(t["day"][i]), int(t["entry_m"][i]), int(t["exit_m"][i]), t["dir"][i]
        if d != cur:
            if cur >= 0:
                final[cur], low[cur] = cum, worst
            cum, worst, cur = 0.0, 0.0, d
        if cut is not None:
            if e >= cut:
                continue
            x = min(x, cut)
        ret = I._ret(s, D.P[d, e], D.P[d, x])
        ntr[d] += 1
        p0 = D.P[d, e]
        hi = min(x, 390)
        lows = np.minimum(D.L[d, e:hi], D.P[d, e:hi]) if s > 0 else np.maximum(D.H[d, e:hi], D.P[d, e:hi])
        path = s * (lows / p0 - 1) if len(lows) else np.array([0.0])
        worst = min(worst, cum + float(np.min(path)) - I.COST)
        cum += ret
        worst = min(worst, cum)
    if cur >= 0:
        final[cur], low[cur] = cum, worst
    extra = 2 * I.COST * ntr
    fin2 = final - extra
    return fin2, np.minimum(low - extra / 2, fin2)


def utc_fraction(date, m):
    """Share of the UTC day elapsed at the run after decision bar m (09:30 NY + m + 1 minutes) on `date`."""
    t = datetime(date.year, date.month, date.day, 9, 30, tzinfo=NY) + timedelta(minutes=m + 1)
    u = t.astimezone(UTC)
    return (u.hour * 60 + u.minute) / 1440


def noise_checks(Ds, nts, cal):
    """Calendar arrays for the noise sleeve (0.5 per symbol): full-day (final, low) and, per check k, (final, low) if flattened there."""
    n = len(cal)
    sf, sl = np.zeros((n, K)), np.zeros((n, K))
    full_f, full_l = np.zeros(n), np.zeros(n)
    for s, D in Ds.items():
        idx = cal.get_indexer(D.dates)
        ok = idx >= 0
        f, lo = cut_paths(D, nts[s], None)
        full_f[idx[ok]] += 0.5 * f[ok]
        full_l[idx[ok]] += 0.5 * lo[ok]
        for k, m in enumerate(CHECK_M):
            f, lo = cut_paths(D, nts[s], m + 1)
            sf[idx[ok], k] += 0.5 * f[ok]
            sl[idx[ok], k] += 0.5 * lo[ok]
    nyse = cal.isin(next(iter(Ds.values())).dates)
    frac = np.zeros((n, K))
    for i in np.flatnonzero(nyse):
        frac[i] = [utc_fraction(cal[i], m) for m in CHECK_M]
    return {"final": full_f, "low": full_l, "stop_final": sf, "stop_low": sl, "frac": frac, "nyse": nyse}


def simulate_live(nz, cf, cl, start, lev, daily_stop=DAILY_STOP, kill_dd=KILL_DD, events=None):
    """ftmo.simulate with the live noise stops. nz: noise_checks output; cf/cl: crypto (final, low) per calendar day (zeros for noise
    alone). Same FTMO rules and outcomes as ftmo.simulate; events (dict) counts daily stops and kills if given."""
    eq, init = 1.0, 1.0
    d = start
    n = len(cf)
    for target in (0.10, 0.05):
        eq = init
        traded, peak, killed = 0, init, False
        for _ in range(ftmo.MAX_DAYS):
            if d >= n:
                return "unfinished", d - start
            day_start = eq
            nf, nl = nz["final"][d], nz["low"][d]
            if killed:
                nf = nl = 0.0
            elif nz["nyse"][d]:
                for k in range(K):
                    e_k = day_start * (1 + lev * (nz["stop_final"][d, k] + nz["frac"][d, k] * cf[d]))
                    peak = max(peak, e_k)
                    if e_k <= peak * (1 - kill_dd) + 1e-12:
                        killed = True
                    elif e_k > day_start * (1 - daily_stop) + 1e-12:
                        continue
                    if events is not None:
                        events["kill" if killed else "daily_stop"] = events.get("kill" if killed else "daily_stop", 0) + 1
                    nf, nl = nz["stop_final"][d, k], nz["stop_low"][d, k]
                    break
            final, low = nf + cf[d], min(nl + cl[d], nf + cf[d])
            lo = day_start * (1 + lev * low)
            if lo <= day_start - 0.05 * init or lo <= 0.90 * init:
                return "failed (daily loss)" if lo <= day_start - 0.05 * init else "failed (max loss)", d - start + 1
            eq = day_start * (1 + lev * final)
            if final != 0:
                traded += 1
            d += 1
            if eq >= init * (1 + target) and traded >= 4:
                break
        else:
            return "unfinished", d - start
    return "passed", d - start


def correction(cal, Ds, nts, noise_cal, crypto, summarize, sizes, search, held_start, p_days):
    """Same pre-registered procedure (size on the search starts by P60, ties smaller; held-out report) for book and noise alone."""
    nz = noise_checks(Ds, nts, cal)
    assert np.allclose(nz["final"], noise_cal["final"]) and np.allclose(nz["low"], noise_cal["low"]), "cut_paths != paths2"
    zero = np.zeros(len(cal))
    arms = {"book": (crypto["final"], crypto["low"]), "noise": (zero, zero)}
    first = int(cal.searchsorted(pd.Timestamp(search[0])))
    s_end = int(cal.searchsorted(pd.Timestamp(search[1]), "right"))
    h0 = int(cal.searchsorted(pd.Timestamp(held_start)))
    held_starts = range(h0, len(cal) - p_days)
    out = {}
    for name, (cf, cl) in arms.items():
        # no-stop sanity check: identical to ftmo.simulate on the plain sums
        f0, l0 = nz["final"] + cf, np.minimum(nz["low"] + cl, nz["final"] + cf)
        for s in list(held_starts)[::97]:
            for z in sizes:
                assert simulate_live(nz, cf, cl, s, z, 9.0, 9.0) == ftmo.simulate(f0, l0, s, z)
        nz_s = {k: (v[:s_end] if k != "nyse" else v[:s_end]) for k, v in nz.items()}
        sc = {}
        for z in sizes:
            res = [simulate_live(nz_s, cf[:s_end], cl[:s_end], s, z) for s in range(first, s_end - p_days)]
            sc[z] = summarize(res)["P60"]
        size = max(sizes, key=lambda z: (sc[z], -z))
        held, ev = {}, {}
        for z in sizes:
            ev[z] = {}
            held[z] = summarize([simulate_live(nz, cf, cl, s, z, events=ev[z]) for s in held_starts])
        out[name] = {"chosen_size": size, "search_P60_by_size": sc, "held": held[size], "held_stop_events_at_chosen": ev[size],
                     "held_all_sizes_NOT_USED_FOR_CHOICE": held, "held_stop_events_by_size": ev}
    return out
