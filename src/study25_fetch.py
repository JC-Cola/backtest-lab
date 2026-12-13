"""Study 25 download, fast request shape (coordinator instruction 2026-12-12). Alpaca's 10,000 `limit` counts underlying MINUTE bars, so a 30Min
request returns ~530 bars a page. For each (year, asof anchor) group the cheaper of two shapes is used:
  5m : one request per session and narrow window for the whole group, timeframe 5Min, adjustment ALL, SIP, same `asof` anchor:
       [09:30,09:45) o0930 = open of first bar | [11:15,11:30) c1100 = last close | [13:45,14:00) c1330 | [14:45,15:00) c1430 |
       [15:20,15:35) c1500 = close of the last bar starting before 15:30, o1530 = open of the first bar starting at/after 15:30 | [15:45,16:00) c1530.
       `end` is inclusive, so it is sent as window end - 1 s and bars starting at/after the window end are dropped. Early closes: morning windows only.
  30m: monthly multi-symbol 30Min requests (study25_data.reduce_intraday), for small groups.
Daily adj / raw bars: 1-year multi-symbol batches (alpaca-py). Files: bars/i_<year>_<anchor>_<mm>.npz (7 intraday fields), bars/d_<year>_<anchor>_<k>.npz
(adj_close, raw_close, raw_volume). Resumable per file. Limiter ~180 requests/min shared by every request in this process. Keys are never printed.

    .venv/bin/python src/study25_fetch.py plan | run [YEAR ...] | verify | continuity
"""
from __future__ import annotations

import math
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
import requests

import study25_data as DT

DT.RATE_GAP = 0.334
URL = "https://data.alpaca.markets/v2/stocks/bars"
PAGE_PER_SYM_YEAR_30M = 16        # ~1.3 pages per symbol-month at 530 bars a page
# (lo, hi minute of day, morning?, [(field, kind, cut)]); cut 'lt'/'ge' splits the 15:20-15:35 window at 15:30
WIN = [(570, 585, True, [("o0930", "first_open", None)]), (675, 690, True, [("c1100", "last_close", None)]),
       (825, 840, False, [("c1330", "last_close", None)]), (885, 900, False, [("c1430", "last_close", None)]),
       (920, 935, False, [("c1500", "last_close", "lt"), ("o1530", "first_open", "ge")]), (945, 960, False, [("c1530", "last_close", None)])]
F7 = ["o0930", "c1100", "c1330", "c1430", "c1500", "o1530", "c1530"]
_sess, _hdr = requests.Session(), {}
_sess.mount("https://", requests.adapters.HTTPAdapter(pool_connections=16, pool_maxsize=16))


class BadSymbol(Exception):
    pass


def _call(params):
    if not _hdr:
        import alpaca_keys
        k, s = alpaca_keys.data_keys()
        if not (k and s):
            raise RuntimeError("no Alpaca data keys in the environment")
        _hdr.update({"APCA-API-KEY-ID": k, "APCA-API-SECRET-KEY": s})
    for a in range(8):
        DT._throttle()
        try:
            r = _sess.get(URL, params=params, headers=_hdr, timeout=60)
        except requests.RequestException:
            time.sleep(5 * 2 ** min(a, 5))
            continue
        if r.status_code == 200:
            return r.json()
        if r.status_code == 400 and "invalid symbol" in r.text:
            raise BadSymbol(r.text.split("invalid symbol:")[1].strip().strip('"}\\n ').split(",")[0].strip())
        if r.status_code in (429, 500, 502, 503, 504):
            time.sleep(10 * 2 ** min(a, 5))
            continue
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:100]}")
    raise RuntimeError("request failed after retries")


def fetch(syms, start, end, tf, asof):
    """All pages of a multi-symbol bars request -> DataFrame(symbol, t UTC, o, c). Names the API calls invalid are dropped."""
    syms, rows, tok = list(syms), [], None
    while True:
        p = {"symbols": ",".join(syms), "timeframe": tf, "start": start, "end": end, "limit": 10000, "adjustment": "all", "feed": "sip", "sort": "asc"}
        if asof:
            p["asof"] = asof
        if tok:
            p["page_token"] = tok
        try:
            j = _call(p)
        except BadSymbol as e:
            syms = [s for s in syms if s != str(e)]
            if not syms or str(e) == "":
                break
            continue
        for s, bl in (j.get("bars") or {}).items():
            rows += [(s, b["t"], b["o"], b["c"]) for b in bl]
        tok = j.get("next_page_token")
        if not tok:
            break
    df = pd.DataFrame(rows, columns=["symbol", "t", "o", "c"])
    if len(df):
        df["t"] = pd.to_datetime(df["t"], utc=True)
    return df


def utcs(day, minute):
    """ISO UTC string of New York wall time `minute` (minute of day) on `day`; DST handled by localising the wall-clock time."""
    t = pd.Timestamp(f"{day:%Y-%m-%d} {minute // 60:02d}:{minute % 60:02d}").tz_localize(DT.NY, ambiguous=True)
    return t.tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")


def window_values(df, lo, hi, spec):
    """{field: Series by symbol} from 5Min bars: only bars whose NY start minute is in [lo, hi) count (a bar starting at `hi` is dropped)."""
    if len(df) == 0:
        return {}
    t = df["t"].dt.tz_convert(DT.NY)
    m = (t.dt.hour * 60 + t.dt.minute).values
    d = df[(m >= lo) & (m < hi)].assign(m=m[(m >= lo) & (m < hi)]).sort_values(["symbol", "t"])
    out = {}
    for field, kind, cut in spec:
        x = d if cut is None else (d[d.m < 930] if cut == "lt" else d[d.m >= 930])
        g = x.groupby("symbol")
        out[field] = g["o"].first() if kind == "first_open" else g["c"].last()
    return out


def month_sessions(dates, y, mth):
    return dates[(dates.year == y) & (dates.month == mth) & (dates >= DT.FIRST_SESSION)]


def run_month(job, dates, early):
    y, a, mth, shape, ss = job
    f = DT.BARS / f"i_{y}_{a}_{mth:02d}.npz"
    if f.exists():
        return f"{f.name}: cached"
    days = month_sessions(dates, y, mth)
    if shape == "5m":
        arr = {k: np.full((len(days), len(ss)), np.nan) for k in F7}
        col = pd.Index(ss)
        for i, d in enumerate(days):
            e = bool(early[dates.get_loc(d)])
            for lo, hi, morning, spec in WIN:
                if e and not morning:
                    continue
                df = fetch(ss, utcs(d, lo), (pd.Timestamp(utcs(d, hi)) - pd.Timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%SZ"), "5Min", a)
                for field, ser in window_values(df, lo, hi, spec).items():
                    ci = col.get_indexer(ser.index)
                    arr[field][i, ci[ci >= 0]] = ser.values[ci >= 0]
    else:
        df = fetch(ss, utcs(days[0], 0), utcs(days[-1], 23 * 60 + 59), "30Min", a)
        d2 = df.rename(columns={"o": "open", "c": "close", "t": "timestamp"}).set_index(["symbol", "timestamp"])
        arr = DT.reduce_intraday(d2, days, ss)
    DT.BARS.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp.npz")
    np.savez_compressed(tmp, syms=np.array(ss), dates=days.values.astype("datetime64[D]"), **arr)
    tmp.rename(f)
    return f"{f.name} [{shape}]: {len(ss)} symbols x {len(days)} days, {int(np.isfinite(arr['c1530']).sum()):,} c1530 cells"


def run_daily(job, dates):
    from alpaca.data.enums import Adjustment
    from alpaca.data.timeframe import TimeFrame
    y, a, k, ss = job
    f = DT.BARS / f"d_{y}_{a}_{k:03d}.npz"
    if f.exists():
        return f"{f.name}: cached"
    lo, hi = f"{y}-01-01", min(f"{y}-12-31", DT.LAST_SESSION)
    yd = dates[(dates >= max(lo, DT.FIRST_SESSION)) & (dates <= hi)]
    s, e = DT.utc(lo), DT.utc(hi, True)
    dadj = DT.reduce_daily(DT.bars(ss, s, e, TimeFrame.Day, Adjustment.ALL, a), yd, ss, {"adj_close": "close"})
    draw = DT.reduce_daily(DT.bars(ss, s, e, TimeFrame.Day, Adjustment.RAW, a), yd, ss, {"raw_close": "close", "raw_volume": "volume"})
    arr = {**dadj, **draw}
    arr["raw_volume"] = arr["raw_volume"].astype(np.float32)
    DT.BARS.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp.npz")
    np.savez_compressed(tmp, syms=np.array(ss), dates=yd.values.astype("datetime64[D]"), **arr)
    tmp.rename(f)
    return f"{f.name}: {len(ss)} symbols, {int(np.isfinite(arr['adj_close']).sum()):,} daily bars"


def make_plan(syms, M, dates, early, years=None):
    """([('i', month job)...], [('d', daily job)...], per-group table). Shape per group = the one with fewer estimated requests."""
    ij, dj, table = [], [], []
    for (y, a), ss in sorted(DT.plan(syms, M, dates).items()):
        if y < 2016 or (years and y not in years):
            continue
        ses = dates[(dates.year == y) & (dates >= DT.FIRST_SESSION)]
        ne = int((~early[dates.get_indexer(ses)]).sum())
        n = len(ss)
        r5 = (ne * 6 + (len(ses) - ne) * 2) * max(1, math.ceil(15 * n / 10000))
        r30 = PAGE_PER_SYM_YEAR_30M * n
        shape = "5m" if r5 <= r30 else "30m"
        nd = math.ceil(n / DT.BATCH) * 2 * 2
        table.append((y, a, n, shape, min(r5, r30), r5, r30, nd))
        for m in sorted(set(ses.month)):
            ij.append((y, a, int(m), shape, ss))
        for k in range(0, n, DT.BATCH):
            dj.append((y, a, k // DT.BATCH, ss[k:k + DT.BATCH]))
    return ij, dj, table


def load_inputs():
    z = np.load(DT.DIR / "membership.npz")
    dates, syms, M = pd.DatetimeIndex(z["dates"]), list(z["syms"]), z["M"]
    cd, early = DT.load_calendar()
    return syms, M, dates, early[cd.get_indexer(dates)]


def run_all(years=None, threads=6):
    syms, M, dates, early = load_inputs()
    ij, dj, table = make_plan(syms, M, dates, early, years)
    print(f"plan: {sum(t[4] for t in table):,} intraday requests + ~{sum(t[7] for t in table):,} daily; {len(ij)} month files, {len(dj)} daily files", flush=True)
    jobs = [("i", j) for j in ij] + [("d", j) for j in dj]
    t0 = time.time()
    with ThreadPoolExecutor(threads) as ex:
        futs = [ex.submit(run_month, j, dates, early) if k == "i" else ex.submit(run_daily, j, dates) for k, j in jobs]
        for n, (fu, (k, j)) in enumerate(zip(futs, jobs)):
            try:
                print(f"[{n + 1}/{len(jobs)} {time.time() - t0:.0f}s]", fu.result(), flush=True)
            except Exception as e:
                print(f"[{n + 1}/{len(jobs)}] FAILED {k} {j[:3]}: {type(e).__name__} {str(e)[:120]}", flush=True)


def verify_old(old_glob="2016_2016-01-15_*.npz", anchor="2016-01-15", year=2016):
    """New month files vs the old 30Min-based files of one group: share identical where both are finite, and NaN differences, per field."""
    old = {}
    for fp in sorted(DT.BARS.glob(old_glob)):
        z = np.load(fp)
        for j, s in enumerate(z["syms"]):
            old[str(s)] = (pd.DatetimeIndex(z["dates"]), {f: z[f][:, j] for f in F7})
    new = {}
    for fp in sorted(DT.BARS.glob(f"i_{year}_{anchor}_*.npz")):
        z = np.load(fp)
        d = pd.DatetimeIndex(z["dates"])
        for j, s in enumerate(z["syms"]):
            for i, day in enumerate(d):
                new[(str(s), day)] = {f: z[f][i, j] for f in F7}
    _, early = DT.load_calendar()
    cd = DT.load_calendar()[0]
    out = {f: {"both": 0, "same": 0, "new_nan_old_finite": 0, "old_nan_new_finite": 0} for f in F7}
    worst = []
    for s, (od, of) in old.items():
        for i, day in enumerate(od):
            nv = new.get((s, day))
            if nv is None:
                continue
            e = bool(early[cd.get_loc(day)])
            for f in F7:
                if e and f in DT.LATE:
                    continue
                a, b = of[f][i], nv[f]
                st = out[f]
                if np.isfinite(a) and np.isfinite(b):
                    st["both"] += 1
                    ok = abs(a - b) <= 1e-9 * max(1.0, abs(a))
                    st["same"] += ok
                    if not ok and len(worst) < 15:
                        worst.append((s, str(day.date()), f, float(a), float(b)))
                elif np.isfinite(a):
                    st["new_nan_old_finite"] += 1
                elif np.isfinite(b):
                    st["old_nan_new_finite"] += 1
    for f, st in out.items():
        st["same_share"] = st["same"] / max(1, st["both"])
    return out, worst


def continuity(syms, dates, P, thr=0.25):
    """Adjusted close-to-close moves above `thr` across calendar-year boundaries (last session of Y -> first of Y+1), where the asof anchor can change."""
    adj, raw = P["adj_close"], P["raw_close"]
    res = []
    for y in sorted(set(dates.year))[:-1]:
        i = np.flatnonzero(dates.year == y).max()
        for j in np.flatnonzero(np.isfinite(adj[i]) & np.isfinite(adj[i + 1])):
            mv = adj[i + 1, j] / adj[i, j] - 1
            if abs(mv) > thr:
                res.append((syms[j], int(y), float(mv), float(adj[i, j] / raw[i, j]), float(adj[i + 1, j] / raw[i + 1, j])))
    return res


if __name__ == "__main__":
    cmd, rest = (sys.argv[1:] + ["help"])[0], sys.argv[2:]
    if cmd == "plan":
        s, M, d, e = load_inputs()
        ij, dj, table = make_plan(s, M, d, e, set(int(x) for x in rest) or None)
        for t in table:
            print(t)
        print("TOTAL intraday requests", sum(t[4] for t in table), "daily ~", sum(t[7] for t in table))
    elif cmd == "run":
        run_all(set(int(x) for x in rest) or None, int(__import__("os").environ.get("STUDY25_THREADS", 6)))
    elif cmd == "verify":
        out, worst = verify_old()
        for f, st in out.items():
            print(f, st)
        print(worst)
    else:
        print(__doc__)
