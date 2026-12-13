"""Study 25 data layer (STUDY25_PLAN.md): point-in-time S&P 500 membership + Alpaca SIP 30-minute / daily bars reduced to a few
numbers per symbol-day. Raw bars are NEVER stored. Research only.

    set -a; . ~/.config/backtest-lab/alpaca.env; set +a
    .venv/bin/python src/study25_data.py members            # membership CSV (pinned commit) -> membership.npz, meta.json
    .venv/bin/python src/study25_data.py calendar           # SPY sessions + early-close flags
    .venv/bin/python src/study25_data.py bars [YEAR ...]    # resumable: one npz per (year, asof anchor, batch) in bars/
    .venv/bin/python src/study25_data.py coverage           # members with data, by year; symbols with no data
    .venv/bin/python src/study25_data.py mapping SYM ...    # test ticker resolution (daily bars, 2019 and 2023)
    .venv/bin/python src/study25_data.py adjcheck           # adj daily close vs c1530, 2016-2019 only

Fields per symbol-day (float64 prices, float32 volume, NaN when the bar is missing, never forward-filled):
o0930 (open of the 09:30 bar), c1100 (close of the 11:00 bar = last trade before 11:30), c1330 (last before 14:00), c1430 (last before
15:00), c1500 (last before 15:30), o1530 (open of the 15:30 bar), c1530 (close of the 15:30 bar = last before 16:00), adj_close,
raw_close, raw_volume. Ticker mapping: every request carries `asof` (Alpaca resolves a historical ticker to the company that held it
on that date), one anchor per (symbol, year) chosen from Jan/Apr/Jul/Oct 15 as the one nearest a day the symbol was an index member.
"""
from __future__ import annotations

import io
import json
import os
import sys
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DIR = ROOT / "data" / "study25"
BARS = DIR / "bars"
NY = "America/New_York"
REPO, PINNED_SHA = "fja05680/sp500", "a2430f2af0c79ddf0748e91de11bdeb1616ab5a7"
MAIN_CSV = "S&P 500 Historical Components & Changes (Updated).csv"
CHG_CSV = "sp500_changes_since_2019.csv"
FIRST_SESSION, LAST_SESSION, PREROLL = "2016-01-04", "2026-11-30", "2015-12-01"
FIELDS_PRICE = ["o0930", "c1100", "c1330", "c1430", "c1500", "o1530", "c1530", "adj_close", "raw_close"]
FIELDS = FIELDS_PRICE + ["raw_volume"]
# (field, bar start minute-of-day, bar column)
SLOTS = [("o0930", 570, "open"), ("c1100", 660, "close"), ("c1330", 810, "close"), ("c1430", 870, "close"),
         ("c1500", 900, "close"), ("o1530", 930, "open"), ("c1530", 930, "close")]
BATCH, RATE_GAP = 40, 0.31          # 200 requests/min -> one every 0.3 s
_lock, _last = threading.Lock(), [0.0]


# ---------------------------------------------------------------- membership (pure functions + download)
def parse_members(text: str) -> pd.DataFrame:
    df = pd.read_csv(io.StringIO(text))
    df["date"] = pd.to_datetime(df["date"])
    return df.sort_values("date").reset_index(drop=True)


def membership_matrix(rows: pd.DataFrame, sessions: pd.DatetimeIndex):
    """(symbols, bool matrix sessions x symbols). Member on session d iff listed in the LATEST row dated <= d (point in time).
    rows: columns date, tickers (comma separated). Sessions before the first row have no members."""
    lists = [set(t.split(",")) for t in rows["tickers"]]
    syms = sorted(set().union(*lists)) if lists else []
    col = {s: i for i, s in enumerate(syms)}
    pos = rows["date"].values.searchsorted(sessions.values, side="right") - 1
    M = np.zeros((len(sessions), len(syms)), bool)
    cache = {}
    for d, p in enumerate(pos):
        if p < 0:
            continue
        if p not in cache:
            cache[p] = np.array([col[s] for s in lists[p]], int)
        M[d, cache[p]] = True
    return syms, M


def _get(url: str, timeout=60) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "study25-research"}), timeout=timeout) as r:
        return r.read()


def raw_url(name: str, sha=PINNED_SHA) -> str:
    return f"https://raw.githubusercontent.com/{REPO}/{sha}/" + urllib.parse.quote(name)


def download_members() -> dict:
    DIR.mkdir(parents=True, exist_ok=True)
    main, chg = _get(raw_url(MAIN_CSV)), _get(raw_url(CHG_CSV))
    (DIR / "sp500_components.csv").write_bytes(main)
    (DIR / "sp500_changes_since_2019.csv").write_bytes(chg)
    rows = parse_members(main.decode())
    chg_df = pd.read_csv(io.BytesIO(chg), parse_dates=["date"])
    last_main, last_chg = rows["date"].max(), chg_df["date"].max()
    ext = bool(last_chg > last_main)
    info = {"repo": REPO, "commit": PINNED_SHA, "main_file": MAIN_CSV, "main_last_row": str(last_main.date()),
            "changes_file_last_row": str(last_chg.date()), "changes_file_extends_main": ext,
            "carry_forward_from": str(last_main.date()), "needed_until": LAST_SESSION}
    if ext:   # not implemented silently: the changes file would have to be applied to the last list
        raise RuntimeError(f"changes file ends {last_chg.date()} after the main file {last_main.date()}: apply it explicitly first")
    return info


def meta_update(**kw):
    p = DIR / "meta.json"
    m = json.loads(p.read_text()) if p.exists() else {}
    m.update(kw)
    p.write_text(json.dumps(m, indent=1, default=str))
    return m


def load_meta() -> dict:
    p = DIR / "meta.json"
    return json.loads(p.read_text()) if p.exists() else {}


# ---------------------------------------------------------------- Alpaca plumbing
def _throttle():
    with _lock:
        w = _last[0] + RATE_GAP - time.monotonic()
        if w > 0:
            time.sleep(w)
        _last[0] = time.monotonic()


_tls = threading.local()


def client():
    """One StockHistoricalDataClient per thread; every HTTP call passes the 200/min limiter; 429 is retried by the SDK (+ ours)."""
    if getattr(_tls, "c", None) is None:
        from alpaca.data.historical import StockHistoricalDataClient
        import alpaca_keys
        k, s = alpaca_keys.data_keys()
        if not (k and s):
            raise RuntimeError("no Alpaca data keys in the environment")
        c = StockHistoricalDataClient(k, s)
        c._retry, c._retry_wait = 6, 15
        orig = c._one_request

        def limited(*a, **kw):
            _throttle()
            return orig(*a, **kw)
        c._one_request = limited
        _tls.c = c
    return _tls.c


def bars(syms, start, end, tf, adj, asof):
    """Multi-symbol bars -> DataFrame (symbol, timestamp) or empty. Backs off and retries on 429/5xx beyond the SDK's own retries."""
    from alpaca.data.enums import DataFeed
    from alpaca.data.requests import StockBarsRequest
    req = StockBarsRequest(symbol_or_symbols=list(syms), timeframe=tf, start=start, end=end, feed=DataFeed.SIP, adjustment=adj, asof=asof)
    for k in range(6):
        try:
            return client().get_stock_bars(req).df
        except Exception as e:
            msg = str(e)
            if "invalid symbol" in msg:      # drop the bad names, keep the rest
                bad = [s for s in syms if s in msg]
                good = [s for s in syms if s not in bad]
                if bad and good:
                    return bars(good, start, end, tf, adj, asof)
                return pd.DataFrame()
            if k == 5 or not any(c in msg for c in ("429", "rate", "Rate", "502", "503", "504", "timed out", "Connection")):
                raise
            time.sleep(20 * 2 ** k)
    return pd.DataFrame()


def utc(d, end=False):
    t = datetime.fromisoformat(d).replace(tzinfo=timezone.utc)
    return t.replace(hour=23, minute=59) if end else t


# ---------------------------------------------------------------- reduce bars to symbol-day numbers (pure)
def reduce_intraday(df: pd.DataFrame, dates: pd.DatetimeIndex, syms: list) -> dict:
    """30-minute bars (symbol, UTC timestamp) -> {field: array(len(dates), len(syms))}; NaN where the needed bar is absent."""
    out = {f: np.full((len(dates), len(syms)), np.nan) for f, _, _ in SLOTS}
    if df is None or len(df) == 0:
        return out
    d = df.reset_index()
    ts = d["timestamp"].dt.tz_convert(NY)
    mod = (ts.dt.hour * 60 + ts.dt.minute).values
    day = pd.DatetimeIndex(ts.dt.tz_localize(None).dt.normalize())
    di = dates.get_indexer(day)
    si = pd.Index(syms).get_indexer(d["symbol"])
    for f, slot, col in SLOTS:
        k = (mod == slot) & (di >= 0) & (si >= 0)
        out[f][di[k], si[k]] = d[col].values[k]
    return out


def reduce_daily(df: pd.DataFrame, dates, syms, cols: dict) -> dict:
    """Daily bars -> {name: array}; cols maps output name -> bar column."""
    out = {n: np.full((len(dates), len(syms)), np.nan) for n in cols}
    if df is None or len(df) == 0:
        return out
    d = df.reset_index()
    day = pd.DatetimeIndex(d["timestamp"].dt.tz_convert(NY).dt.tz_localize(None).dt.normalize())
    di, si = dates.get_indexer(day), pd.Index(syms).get_indexer(d["symbol"])
    k = (di >= 0) & (si >= 0)
    for n, c in cols.items():
        out[n][di[k], si[k]] = d[c].values[k]
    return out


# ---------------------------------------------------------------- calendar
def build_calendar():
    """Sessions = SPY daily bars (checked against Alpaca's trading calendar); early close = calendar close before 16:00. SIP also carries
    post-market trades on 13:00 closes, so a 15:30 bar existing proves nothing: the flag comes from the calendar."""
    from alpaca.data.enums import Adjustment
    from alpaca.data.timeframe import TimeFrame
    from alpaca.trading.client import TradingClient
    from alpaca.trading.requests import GetCalendarRequest
    import alpaca_keys
    dd = bars(["SPY"], utc(PREROLL), utc(LAST_SESSION, True), TimeFrame.Day, Adjustment.RAW, None)
    dates = pd.DatetimeIndex(sorted(set(dd.reset_index()["timestamp"].dt.tz_convert(NY).dt.tz_localize(None).dt.normalize())))
    k, s = alpaca_keys.data_keys()
    cal = TradingClient(k, s, paper=True).get_calendar(GetCalendarRequest(start=dates[0].date(), end=dates[-1].date()))
    close = {pd.Timestamp(c.date): c.close.hour * 60 + c.close.minute for c in cal}
    assert set(close) == set(dates), "SPY sessions differ from the trading calendar"
    close_min = np.array([close[d] for d in dates])
    early = close_min < 960
    np.savez_compressed(DIR / "calendar.npz", dates=dates.values.astype("datetime64[D]"), early_close=early, close_min=close_min)
    return dates, early


def load_calendar():
    z = np.load(DIR / "calendar.npz")
    return pd.DatetimeIndex(z["dates"]), z["early_close"]


# ---------------------------------------------------------------- download plan
def anchors(year):
    return [pd.Timestamp(f"{year}-{m:02d}-15") for m in (1, 4, 7, 10)]


def plan(syms, M, dates):
    """{(year, anchor ISO date): [symbols]}. Years needed per symbol: first member year - 1 (formation window) .. year of last member
    day + 35 days (a leaver is held to the next rebalance), floor 2015. Anchor = Jan/Apr/Jul/Oct 15 nearest a member day."""
    out = {}
    for j, s in enumerate(syms):
        mem = np.flatnonzero(M[:, j])
        if len(mem) == 0:
            continue
        md = dates[mem]
        y0, y1 = max(2015, md[0].year - 1), min(2026, (md[-1] + pd.Timedelta(days=35)).year)
        for y in range(y0, y1 + 1):
            best = min(anchors(y), key=lambda a: np.abs((md - a).days).min())
            out.setdefault((y, str(best.date())), []).append(s)
    return out


LATE = ["c1330", "c1430", "c1500", "o1530", "c1530"]


def mask_early(P, early):
    """Post-market prints on 13:00 closes are not regular-session prices: the afternoon fields are NaN on early-close days."""
    for f in LATE:
        P[f][early] = np.nan
    return P


# (ticker, first, last session) where the ticker belonged to a DIFFERENT company than the S&P 500 member of that name. Found by the
# year-boundary and large-jump scan on 2026-12-13, before any rule result existed. Blanked, never patched with another series.
TICKER_FIXES = [("META", "2016-01-04", "2021-12-31"), ("WTW", "2016-01-04", "2021-12-31"), ("FI", "2016-01-04", "2022-12-30"),
                ("BNY", "2016-01-04", "2025-12-31"), ("DOC", "2016-01-04", "2023-12-29"), ("CTRA", "2016-01-04", "2020-12-31"),
                ("GEN", "2016-01-04", "2022-11-07"), ("IR", "2020-03-02", "2020-12-31"), ("DD", "2017-09-01", "2018-12-31"),
                ("DOW", "2017-09-01", "2019-03-19")]


def load_panel(syms, dates):
    """{field: array(len(dates), len(syms))} from bars/i_*.npz (intraday) and bars/d_*.npz (daily). Rows from different asof groups never collide:
    the first writer wins where a cell is still NaN. Segments listed in TICKER_FIXES are set to NaN."""
    P = {f: np.full((len(dates), len(syms)), np.nan, np.float32 if f == "raw_volume" else float) for f in FIELDS}
    col = pd.Index(syms)
    for fp in sorted(BARS.glob("[id]_*.npz")):
        z = np.load(fp)
        ci = col.get_indexer(z["syms"])
        ri = dates.get_indexer(pd.DatetimeIndex(z["dates"]))
        for f in FIELDS:
            if f not in z.files:
                continue
            blk = z[f]
            for c_loc, c in enumerate(ci):
                if c < 0:
                    continue
                cur = P[f][ri, c]
                P[f][ri, c] = np.where(np.isnan(cur), blk[:, c_loc], cur)
    for sym, first, last in TICKER_FIXES:
        if sym in col:
            for f in FIELDS:
                P[f][(dates >= pd.Timestamp(first)) & (dates <= pd.Timestamp(last)), col.get_loc(sym)] = np.nan
    cd, early = load_calendar()
    return mask_early(P, early[cd.get_indexer(dates)])


# ---------------------------------------------------------------- reports
def coverage(syms, M, dates, P):
    """Per year: member stock-days, share with a usable o0930 and c1530, and the symbols that were members that year with no data at all."""
    out = {}
    for y in sorted(set(dates.year)):
        r = np.flatnonzero((dates.year == y) & (dates >= FIRST_SESSION))
        if len(r) == 0:
            continue
        m = M[r]
        ok = np.isfinite(P["o0930"][r]) & np.isfinite(P["adj_close"][r]) & m
        anym = m.any(axis=0)
        nodata = [s for j, s in enumerate(syms) if anym[j] and not np.isfinite(P["adj_close"][r][:, j]).any()]
        out[int(y)] = {"member_stock_days": int(m.sum()), "usable_share": float(ok.sum() / max(1, m.sum())),
                       "daily_share": float((np.isfinite(P["adj_close"][r]) & m).sum() / max(1, m.sum())), "symbols_no_data": nodata}
    return out


def adj_check(P, M, dates, until=LAST_SESSION):
    """Adj daily close vs c1530 on member stock-days up to `until` (a data check, not a strategy return), plus the symbols with the most failures."""
    k = (dates >= FIRST_SESSION) & (dates <= until)
    a, c = P["adj_close"][k], P["c1530"][k]
    ok = np.isfinite(a) & np.isfinite(c) & M[k]
    rel = np.where(ok, np.abs(a / c - 1), 0.0)
    bad = ok & (rel >= 0.01)
    by_year = {int(y): float(((rel < 0.01) & ok)[dates[k].year == y].sum() / max(1, ok[dates[k].year == y].sum())) for y in sorted(set(dates[k].year))}
    return {"n": int(ok.sum()), "share_within_1pct": float(1 - bad.sum() / max(1, ok.sum())), "median_abs_diff_bp": float(np.median(rel[ok]) * 1e4),
            "share_within_1pct_by_year": by_year, "_bad_by_symbol": bad.sum(axis=0), "_n_by_symbol": ok.sum(axis=0)}


def main(argv):
    DIR.mkdir(parents=True, exist_ok=True)
    cmd, rest = (argv + ["help"])[0], argv[1:]
    if cmd == "members":
        info = download_members()
        rows = parse_members((DIR / "sp500_components.csv").read_text())
        cal = load_calendar()[0] if (DIR / "calendar.npz").exists() else None
        meta_update(membership=info)
        print(info)
        if cal is not None:
            syms, M = membership_matrix(rows, cal)
            np.savez_compressed(DIR / "membership.npz", syms=np.array(syms), dates=cal.values.astype("datetime64[D]"), M=M)
            print(len(syms), "symbols;", int(M[cal >= FIRST_SESSION].any(axis=0).sum()), "ever members from", FIRST_SESSION)
    elif cmd == "calendar":
        dates, early = build_calendar()
        print(len(dates), "sessions", dates[0].date(), dates[-1].date(), "early closes:", int(early.sum()))
        print([str(d.date()) for d in dates[early]][:40])
    elif cmd == "bars":
        import study25_fetch
        study25_fetch.run_all(set(int(a) for a in rest) or None, int(os.environ.get("STUDY25_THREADS", 6)))
    elif cmd == "continuity":
        import study25_fetch
        z = np.load(DIR / "membership.npz")
        dates, syms = pd.DatetimeIndex(z["dates"]), list(z["syms"])
        res = study25_fetch.continuity(syms, dates, load_panel(syms, dates))
        for r in res:
            print(r)
        meta_update(continuity_flags=res)
    elif cmd in ("coverage", "adjcheck"):
        z = np.load(DIR / "membership.npz")
        dates, syms, M = pd.DatetimeIndex(z["dates"]), list(z["syms"]), z["M"]
        P = load_panel(syms, dates)
        if cmd == "coverage":
            c = coverage(syms, M, dates, P)
            for y, v in c.items():
                print(y, f"member stock-days {v['member_stock_days']:,}  usable {v['usable_share']:.3f}  daily {v['daily_share']:.3f}  no data: {len(v['symbols_no_data'])}")
                print("    ", " ".join(v["symbols_no_data"]))
            meta_update(coverage=c)
        else:
            r = adj_check(P, M, dates)
            bad, n = r.pop("_bad_by_symbol"), r.pop("_n_by_symbol")
            fail = sorted(((int(b), syms[j]) for j, b in enumerate(bad) if b > 0.01 * max(1, n[j])), reverse=True)
            r["symbols_over_1pct_failures"] = [[s, b] for b, s in fail]
            print({k: v for k, v in r.items() if k != "symbols_over_1pct_failures"}, "\nfailing symbols (>1% of their days):", len(fail), [s for _, s in fail][:60])
            meta_update(adj_check_all_years=r)
    elif cmd == "mapping":
        from alpaca.data.enums import Adjustment
        from alpaca.data.timeframe import TimeFrame
        for s in rest:
            for a in ("2019-06-03", "2023-06-05"):
                d = bars([s], utc(a), utc("2023-06-09", True) if a > "2020" else utc("2019-06-07", True), TimeFrame.Day, Adjustment.ALL, a)
                print(s, "asof", a, "->", "no data" if len(d) == 0 else f"{len(d)} bars, last close {d['close'].iloc[-1]:.2f}")
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
