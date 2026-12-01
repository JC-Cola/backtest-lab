"""Study 20 data layer (STUDY20_PLAN.md): extended-hours minute bars, the BOATS overnight session, quote-based
half-spreads, and the day x minute matrices the study works on. Cache: data/intraday/ext/ (git-ignored).

    python src/study20_data.py bars   [SYMS...]     # SIP 04:00-20:00 NY, 2016-today
    python src/study20_data.py boats  [SYMS...]     # BOATS 20:00-04:00 NY (Alpaca overnight venue), from its start
    python src/study20_data.py spreads [SYMS...]    # sampled NBBO half-spreads by clock hour

Column j of every matrix is the bar that STARTS at 04:00 + j minutes (NY time), j = 0..959 (04:00..19:59).
Regular session = columns 330..719 (09:30..15:59). Bars exist only where trades printed, so extended hours are sparse:
a missing bar is NaN, never filled in the matrices.
"""
from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DIR = ROOT / "data" / "intraday" / "ext"
NY = "America/New_York"
NCOL, RTH0, RTH1 = 960, 330, 720        # 04:00 .. 20:00; 09:30; 16:00
EARLY_COL = 540                          # 13:00, the early-close time
SPREAD_FILE = DIR / "spreads.json"
SPREAD_DAYS = 40
SPREAD_FALLBACK_EXT, SPREAD_FLOOR = 3e-4, 1e-4   # 3 bp if no quotes; never below 1 bp (the regular-session cost)
MIN_QUOTES = 200


def _client():
    import alpaca_keys
    from alpaca.data.historical import StockHistoricalDataClient
    k, s = alpaca_keys.data_keys()
    if not (k and s):
        raise RuntimeError("no Alpaca data keys in the environment")
    return StockHistoricalDataClient(k, s)


def download_bars(symbol: str, start="2016-01-01", feed="sip"):
    """Per-year pickles ext/<SYM>_<year>.pkl of minute bars with start time in 04:00..19:59 NY (SIP) or the overnight
    window 20:00..03:59 (feed='boats', files ext/<SYM>_boats_<year>.pkl). Split- and dividend-adjusted."""
    from alpaca.data.enums import Adjustment
    from alpaca.data.requests import StockBarsRequest
    from alpaca.data.timeframe import TimeFrame
    cl = _client()
    DIR.mkdir(parents=True, exist_ok=True)
    now_cap = datetime.now(timezone.utc) - timedelta(minutes=20)
    tag = "" if feed == "sip" else "_boats"
    for y in range(int(start[:4]), now_cap.year + 1):
        cache = DIR / f"{symbol}{tag}_{y}.pkl"
        if cache.exists() and y < now_cap.year:
            print(f"  {symbol}{tag} {y}: cached", flush=True)
            continue
        t0 = datetime(y, 1, 1, tzinfo=timezone.utc)
        t1 = min(datetime(y, 12, 31, 23, 59, tzinfo=timezone.utc), now_cap)
        df = cl.get_stock_bars(StockBarsRequest(symbol_or_symbols=symbol, timeframe=TimeFrame.Minute, start=t0, end=t1,
                                                feed=feed, adjustment=Adjustment.ALL)).df
        if df.empty:
            print(f"  {symbol}{tag} {y}: no bars", flush=True)
            continue
        df = df.droplevel(0)
        df.index = df.index.tz_convert(NY)
        t = df.index.hour * 60 + df.index.minute
        df = df[(t >= 240) & (t < 1200)] if feed == "sip" else df[(t >= 1200) | (t < 240)]
        df = df[["open", "high", "low", "close", "volume"]]
        df = df[~df.index.duplicated()]
        df.to_pickle(cache)
        print(f"  {symbol}{tag} {y}: {len(df):,} bars", flush=True)


def load_frame(symbol: str, tag: str = "") -> pd.DataFrame:
    parts = [pd.read_pickle(p) for p in sorted(DIR.glob(f"{symbol}{tag}_[0-9][0-9][0-9][0-9].pkl"))]
    out = pd.concat(parts).sort_index()
    return out[~out.index.duplicated()]


class ExtDays:
    """Day x minute matrices O,H,L,C,V (n, 960), NaN where no trade printed. Only sessions that have a 09:30 bar."""

    def __init__(self, dates, O, H, L, C, V, early=None):
        """early: boolean per session, True on a 13:00 early close (from Alpaca's calendar). The regular session of such a day
        ends at column 539 (13:00); later prints are extended-hours trades and not part of the "close"."""
        self.dates = pd.DatetimeIndex(dates)
        self.O, self.H, self.L, self.C, self.V = O, H, L, C, V
        self.n = len(self.dates)
        self.early = np.zeros(self.n, bool) if early is None else np.asarray(early, bool)
        rth = ~np.isnan(C[:, RTH0:RTH1])
        rth[self.early, EARLY_COL - RTH0:] = False
        has = rth.any(axis=1)
        self.rth_last = np.where(has, RTH0 + (RTH1 - RTH0 - 1 - np.argmax(rth[:, ::-1], axis=1)), -1)   # last RTH bar column
        self.rth_close = np.where(has, C[np.arange(self.n), np.maximum(self.rth_last, 0)], np.nan)
        self.rth_open = O[:, RTH0]
        # half days close at 13:00: no 15:55+ bar. They have no usable after-hours study session.
        self.full = (self.rth_last >= RTH1 - 5) & ~self.early
        # forward-filled close within the day (NaN before the day's first bar): "last price" at the end of bar j
        self.F = pd.DataFrame(C.T).ffill().values.T

    @classmethod
    def from_frame(cls, df, early_dates=None):
        day = df.index.normalize().tz_localize(None)
        j = (df.index.hour * 60 + df.index.minute - 240).values
        ok = (j >= 0) & (j < NCOL)
        df, day, j = df[ok], day[ok], j[ok]
        dates = pd.DatetimeIndex(sorted(set(day)))
        di = dates.get_indexer(day)
        mats = {}
        for k in ("open", "high", "low", "close", "volume"):
            a = np.full((len(dates), NCOL), np.nan)
            a[di, j] = df[k].values
            mats[k] = a
        keep = ~np.isnan(mats["open"][:, RTH0])
        dates = dates[keep]
        if early_dates is not None:
            early = np.array([d in early_dates for d in dates])
        else:
            early = None
        if len(dates) and np.isnan(mats["close"][keep][-1, 950:]).all():     # the last session is still in progress
            keep[np.flatnonzero(keep)[-1]] = False
            dates = dates[:-1]
            early = None if early is None else early[:-1]
        return cls(dates, *(mats[k][keep] for k in ("open", "high", "low", "close", "volume")), early=early)

    @classmethod
    def load(cls, symbol: str):
        return cls.from_frame(load_frame(symbol), early_dates=early_close_dates())


def early_close_dates(path: Path = DIR / "calendar_early.json") -> set:
    """Dates (Timestamps) of 13:00 early closes, from Alpaca's trading calendar (cached)."""
    if not path.exists():
        from alpaca.trading.client import TradingClient
        from alpaca.trading.requests import GetCalendarRequest
        import alpaca_keys
        k, s = alpaca_keys.data_keys()
        cal = TradingClient(k, s, paper=True).get_calendar(GetCalendarRequest(start=datetime(2016, 1, 1).date(), end=datetime(2027, 1, 1).date()))
        path.write_text(json.dumps([str(c.date) for c in cal if c.close.hour * 60 + c.close.minute < 15 * 60]))
    return {pd.Timestamp(x) for x in json.loads(path.read_text())}


def boats_overnight(symbol: str, dates: pd.DatetimeIndex):
    """For each session date d (the evening 20:00 of d -> 03:59 of the next calendar day) the first/last BOATS bar prices:
    returns DataFrame indexed by d with first_open, last_close, n_bars, volume. Empty when no BOATS file exists."""
    if not list(DIR.glob(f"{symbol}_boats_[0-9]*.pkl")):
        return pd.DataFrame()
    f = load_frame(symbol, "_boats")
    ts = f.index
    sess = (ts - pd.Timedelta(hours=12)).normalize().tz_localize(None)    # 20:00 evening -> that date; 00:00..03:59 -> previous date
    f = f.assign(sess=sess)
    g = f.groupby("sess")
    out = pd.DataFrame({"first_open": g.open.first(), "last_close": g.close.last(), "n_bars": g.size(), "volume": g.volume.sum()})
    return out


# ------------------------------------------------------------------ quote-based half-spreads
def _bucket_windows():
    """(key, minute-of-day start, length) of the sampled quote windows: the first and second half hour's first 5 minutes
    of every extended hour, plus 09:25-09:30. Keys are the clock hour as a string ('4'..'9', '16'..'19') or '925'."""
    w = []
    for h in list(range(4, 10)) + list(range(16, 20)):
        w += [(str(h), h * 60, 5), (str(h), h * 60 + 30, 5)]
    w.append(("925", 9 * 60 + 25, 5))
    return w


def sample_dates(dates: pd.DatetimeIndex, k=SPREAD_DAYS, first="2016-06-01"):
    d = dates[dates >= pd.Timestamp(first)]
    return [d[int(i)] for i in np.linspace(0, len(d) - 1, k)]


def median_half_spread(bid, ask):
    """Median of (ask - bid) / (ask + bid) (the half-spread as a fraction of mid) over valid, uncrossed quotes."""
    bid, ask = np.asarray(bid, float), np.asarray(ask, float)
    ok = (bid > 0) & (ask > bid)
    hs = (ask[ok] - bid[ok]) / (ask[ok] + bid[ok])
    hs = hs[hs < 0.02]                    # garbage quotes (2% half-spread) dropped
    return (float(np.median(hs)), int(len(hs))) if len(hs) else (None, 0)


def _quotes(cl, symbol, day, start_min, length):
    import pytz
    from alpaca.data.enums import DataFeed
    from alpaca.data.requests import StockQuotesRequest
    ny = pytz.timezone(NY)
    base = ny.localize(datetime(day.year, day.month, day.day))
    a, b = base + timedelta(minutes=start_min), base + timedelta(minutes=start_min + length)
    try:
        q = cl.get_stock_quotes(StockQuotesRequest(symbol_or_symbols=symbol, start=a, end=b, feed=DataFeed.SIP, limit=3000)).df
    except Exception as e:                                   # one bad window must not kill the sampling
        print("   quote error", symbol, day.date(), start_min, str(e)[:80], flush=True)
        return np.array([]), np.array([])
    if q.empty:
        return np.array([]), np.array([])
    return q.bid_price.values, q.ask_price.values


def sample_spreads(symbols, days_by_sym):
    """Pooled per-(symbol, bucket) half-spread and the same by era; written to ext/spreads.json."""
    cl = _client()
    out = {}
    for sym in symbols:
        jobs = [(d, key, s, ln) for d in days_by_sym[sym] for key, s, ln in _bucket_windows()]
        with ThreadPoolExecutor(4) as ex:
            res = list(ex.map(lambda j: _quotes(cl, sym, j[0], j[2], j[3]), jobs))
        pool, era = {}, {}
        for (d, key, _, _), (bid, ask) in zip(jobs, res):
            hs, n = median_half_spread(bid, ask)
            if hs is not None:
                pool.setdefault(key, []).append((hs, n))
                era.setdefault((key, "2016-2020" if d.year <= 2020 else "2021+"), []).append((hs, n))
        out[sym] = {"pooled": {k: _summ(v) for k, v in pool.items()},
                    "by_era": {f"{k[0]}|{k[1]}": _summ(v) for k, v in era.items()}}
        print(sym, {k: round(v["median"] * 1e4, 2) for k, v in out[sym]["pooled"].items()}, flush=True)
    SPREAD_FILE.write_text(json.dumps({"generated": datetime.now(timezone.utc).isoformat(timespec="seconds"), "days": SPREAD_DAYS,
                                       "windows": "first 5 min of each half hour in extended hours, plus 09:25-09:30", "spreads": out}))
    return out


def _summ(v):
    return {"median": float(np.median([a for a, _ in v])), "quotes": int(sum(n for _, n in v)), "windows": len(v)}


def cost_table(path: Path = SPREAD_FILE) -> dict:
    """{symbol: {bucket: per-side half-spread (fraction)}}: the measured pooled median floored at 1 bp, or 3 bp where a bucket
    has fewer than MIN_QUOTES sampled quotes (or no spread file exists)."""
    try:
        raw = json.loads(path.read_text())["spreads"]
    except (FileNotFoundError, KeyError, json.JSONDecodeError):
        raw = {}
    table = {}
    for sym, d in raw.items():
        table[sym] = {}
        for key in [str(h) for h in list(range(4, 10)) + list(range(16, 20))] + ["925"]:
            v = d["pooled"].get(key)
            table[sym][key] = max(v["median"], SPREAD_FLOOR) if v and v["quotes"] >= MIN_QUOTES else SPREAD_FALLBACK_EXT
    return table


if __name__ == "__main__":
    what, syms = sys.argv[1], sys.argv[2:] or ["SPY", "QQQ"]
    if what == "bars":
        for s in syms:
            download_bars(s)
    elif what == "boats":
        for s in syms:
            download_bars(s, start="2024-08-01", feed="boats")
    elif what == "spreads":
        days = {s: sample_dates(ExtDays.load(s).dates) for s in syms}
        sample_spreads(syms, days)
