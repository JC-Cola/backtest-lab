"""Overnight data recorder (live data accumulation, NO orders; read-only Alpaca market data).

Since 2026-12-06 US exchanges trade 23/5 (overnight session 21:00-04:00 ET). Once a day, after the 09:30 open, this records for
SPY and QQQ what happened since the previous regular close (16:00 ET of the previous trading day; Sunday 20:00 ET for Monday):

  * SIP 1-minute bars -> data/overnight/<SYM>/<YYYY-MM-DD>.csv.gz (UTC timestamp, o,h,l,c,v,trade_count,vwap)
  * for each 30-minute bucket from 20:00 ET to 09:30 ET: SIP quotes of the bucket's first 2 minutes (at most QUOTE_CAP quotes),
    median half-spread in bp of the valid quotes -> a row of agent_memory/overnight_spreads.csv
    (date,symbol,bucket_start_et,session,median_half_spread_bp,n_quotes,bars_in_bucket,volume_in_bucket)

`date` is the trading date (the morning the window ends). session: 20:00-21:00 ET = post (the break after the 16:00-20:00
post-market), 21:00-04:00 = overnight, 04:00-09:30 = pre. A valid quote has 0 < bid <= ask and a spread under 2% of the mid
(crossed, locked-at-zero-price and wider quotes are dropped); half-spread = (ask - bid) / 2 / mid. The compared costs of study 22 are
these live spreads, read after the fact.

Free Alpaca plan: SIP data newer than 15 minutes is refused, so every request ends at now - 20 minutes; a day whose window has not
yet ended by then is not recorded (nothing is written, exit 0). Idempotent: a (date, symbol) already in the spreads file is skipped.
Missing data is recorded as n = 0 rows. A top-level failure (no keys, every request failing) exits non-zero with a message.

    cd src && python overnight_recorder.py --once            # today (New York date)
    cd src && python overnight_recorder.py --once --date 2026-12-07
"""
from __future__ import annotations

import argparse
import csv
import gzip
import statistics
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "overnight"
SPREADS = ROOT / "agent_memory" / "overnight_spreads.csv"
NY = ZoneInfo("America/New_York")
SYMBOLS = ["SPY", "QQQ"]
BUCKET_MIN, QUOTE_MIN, QUOTE_CAP, MAX_REL_SPREAD, LAG_MIN = 30, 2, 2000, 0.02, 20
HEADER = ["date", "symbol", "bucket_start_et", "session", "median_half_spread_bp", "n_quotes", "bars_in_bucket", "volume_in_bucket"]
BAR_COLS = ["open", "high", "low", "close", "volume", "trade_count", "vwap"]
RETRIES = 3


class RecorderError(RuntimeError):
    pass


# ------------------------------------------------------------------ calendar and windows (pure)
def _holidays() -> set:
    import calendar_util
    return set(calendar_util.nyse_holidays().date)


def is_trading_day(d: date, holidays=None) -> bool:
    return d.weekday() < 5 and d not in (_holidays() if holidays is None else holidays)


def prev_trading_day(d: date, holidays=None) -> date:
    p = d - timedelta(days=1)
    while not is_trading_day(p, holidays):
        p -= timedelta(days=1)
    return p


def et(d: date, h: int, m: int = 0) -> datetime:
    return datetime(d.year, d.month, d.day, h, m, tzinfo=NY)


def window(d: date, holidays=None):
    """(start, end) of trading date d's overnight window in ET: previous regular close 16:00 (Monday: Sunday 20:00) -> 09:30 of d."""
    if d.weekday() == 0:
        start = et(d - timedelta(days=1), 20)
    else:
        start = et(prev_trading_day(d, holidays), 16)
    return start, et(d, 9, 30)


def buckets(d: date, holidays=None):
    """30-minute bucket start times (ET, tz-aware) from 20:00 of the evening before (Sunday for Monday) to 09:00 of d.
    Stepping is done in UTC so DST changes never shift or repeat a bucket."""
    start, end = window(d, holidays)
    t = et(start.date(), 20).astimezone(timezone.utc)      # grid starts 20:00 ET of the evening the window opens
    out, e = [], end.astimezone(timezone.utc)
    while t < e:
        out.append(t.astimezone(NY))
        t += timedelta(minutes=BUCKET_MIN)
    return out


def session_of(t_et: datetime) -> str:
    h = t_et.hour
    return "pre" if 4 <= h < 9 or (h == 9 and t_et.minute < 30) else "overnight" if (h >= 21 or h < 4) else "post"


def half_spread_bp(quotes) -> tuple[float | None, int]:
    """Median half-spread (bp of the mid) over the valid quotes; (None, 0) when none. quotes: iterable of (bid, ask)."""
    vals = []
    for bid, ask in quotes:
        try:
            bid, ask = float(bid), float(ask)
        except (TypeError, ValueError):
            continue
        if not (bid > 0 and ask > 0) or ask < bid:
            continue
        mid = (bid + ask) / 2
        if (ask - bid) / mid > MAX_REL_SPREAD:
            continue
        vals.append((ask - bid) / 2 / mid * 1e4)
    return (statistics.median(vals), len(vals)) if vals else (None, 0)


# ------------------------------------------------------------------ data access (client injected for tests)
def make_client():
    import alpaca_keys
    from alpaca.data.historical import StockHistoricalDataClient
    k, s = alpaca_keys.data_keys()
    if not (k and s):
        raise RecorderError("no Alpaca data keys in the environment (ALPACA_INTRADAY_API_KEY / ALPACA_INTRADAY_SECRET_KEY)")
    return StockHistoricalDataClient(k, s)


def _retry(fn, what: str, sleep=time.sleep):
    last = None
    for k in range(RETRIES):
        try:
            return fn()
        except Exception as ex:                                  # network / rate limit / API error: retry, then give up on this piece
            last = ex
            sleep(2 ** k)
    raise RecorderError(f"{what}: {type(last).__name__}")


def fetch_bars(client, sym: str, start: datetime, end: datetime, sleep=time.sleep) -> pd.DataFrame:
    from alpaca.data.enums import DataFeed
    from alpaca.data.requests import StockBarsRequest
    from alpaca.data.timeframe import TimeFrame
    req = StockBarsRequest(symbol_or_symbols=sym, timeframe=TimeFrame.Minute, start=start, end=end, feed=DataFeed.SIP)
    df = _retry(lambda: client.get_stock_bars(req).df, f"bars {sym}", sleep)
    if df is None or len(df) == 0:
        return pd.DataFrame(columns=BAR_COLS, index=pd.DatetimeIndex([], tz="UTC", name="timestamp"))
    if isinstance(df.index, pd.MultiIndex):
        df = df.droplevel(0)
    df = df.copy()
    for c in BAR_COLS:
        if c not in df.columns:
            df[c] = float("nan")
    df.index = pd.DatetimeIndex(df.index).tz_convert("UTC")
    df.index.name = "timestamp"
    return df[BAR_COLS].sort_index()


def fetch_quotes(client, sym: str, start: datetime, end: datetime, sleep=time.sleep) -> list:
    """[(bid, ask)] of the first QUOTE_CAP SIP quotes in [start, end)."""
    from alpaca.data.enums import DataFeed
    from alpaca.data.requests import StockQuotesRequest
    req = StockQuotesRequest(symbol_or_symbols=sym, start=start, end=end, limit=QUOTE_CAP, feed=DataFeed.SIP)
    got = _retry(lambda: client.get_stock_quotes(req), f"quotes {sym}", sleep)
    data = getattr(got, "data", got)
    rows = data.get(sym, []) if isinstance(data, dict) else []
    return [(q.bid_price, q.ask_price) for q in rows[:QUOTE_CAP]]


# ------------------------------------------------------------------ recording
def recorded(path: Path = SPREADS) -> set:
    """{(date, symbol)} already in the spreads file."""
    if not path.exists():
        return set()
    with open(path, newline="") as f:
        return {(r["date"], r["symbol"]) for r in csv.DictReader(f)}


def append_rows(rows: list[dict], path: Path = SPREADS):
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists() or path.stat().st_size == 0
    with open(path, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=HEADER)
        if new:
            w.writeheader()
        w.writerows(rows)


def write_bars(df: pd.DataFrame, sym: str, d: date, root: Path = DATA) -> Path:
    p = root / sym / f"{d}.csv.gz"
    p.parent.mkdir(parents=True, exist_ok=True)
    out = df.rename(columns={"open": "o", "high": "h", "low": "l", "close": "c", "volume": "v"})
    with gzip.open(p, "wt", newline="") as f:
        out.to_csv(f, index_label="timestamp", date_format="%Y-%m-%dT%H:%M:%SZ")
    return p


def record_symbol(client, sym: str, d: date, cap: datetime, sleep=time.sleep, holidays=None) -> tuple[list[dict], pd.DataFrame, int]:
    """(spread rows, bars, number of failed requests) of one symbol and trading date. Failed pieces count as missing (n = 0)."""
    start, end = window(d, holidays)
    failed = 0
    try:
        bars = fetch_bars(client, sym, start.astimezone(timezone.utc), min(end, cap).astimezone(timezone.utc), sleep)
    except RecorderError as ex:
        print(f"  {sym}: {ex}", flush=True)
        bars, failed = pd.DataFrame(columns=BAR_COLS, index=pd.DatetimeIndex([], tz="UTC")), failed + 1
    rows = []
    for b in buckets(d, holidays):
        b0, b1 = b.astimezone(timezone.utc), (b + timedelta(minutes=BUCKET_MIN)).astimezone(timezone.utc)
        q = []
        try:
            q = fetch_quotes(client, sym, b0, b0 + timedelta(minutes=QUOTE_MIN), sleep)
        except RecorderError as ex:
            print(f"  {sym} {b:%H:%M}: {ex}", flush=True)
            failed += 1
        med, n = half_spread_bp(q)
        inb = bars[(bars.index >= b0) & (bars.index < b1)] if len(bars) else bars
        rows.append({"date": str(d), "symbol": sym, "bucket_start_et": b.strftime("%Y-%m-%dT%H:%M"), "session": session_of(b),
                     "median_half_spread_bp": "" if med is None else f"{med:.3f}", "n_quotes": n, "bars_in_bucket": len(inb),
                     "volume_in_bucket": int(inb["volume"].sum()) if len(inb) else 0})
    return rows, bars, failed


def run(d: date, client=None, now: datetime | None = None, symbols=SYMBOLS, spreads: Path = SPREADS, data: Path = DATA,
        sleep=time.sleep, holidays=None) -> dict:
    """Record one trading date. Returns {"status": ..., per-symbol info}. Raises RecorderError on a top-level failure."""
    if not is_trading_day(d, holidays):
        return {"status": "not a trading day"}
    now = now or datetime.now(timezone.utc)
    cap = now - timedelta(minutes=LAG_MIN)
    if cap < window(d, holidays)[1]:
        return {"status": "too early: the window ends after now - 20 min (free SIP delay), nothing recorded"}
    todo = [s for s in symbols if (str(d), s) not in recorded(spreads)]
    if not todo:
        return {"status": "already recorded"}
    client = client or make_client()
    out, total_fail, total_req = {}, 0, 0
    for sym in todo:
        rows, bars, failed = record_symbol(client, sym, d, cap, sleep, holidays)
        n_req = 1 + len(rows)
        total_fail, total_req = total_fail + failed, total_req + n_req
        if failed < n_req:                                   # at least one request answered: the API works, the rest is missing data
            write_bars(bars, sym, d, data)
            append_rows(rows, spreads)
        out[sym] = {"bars": len(bars), "buckets_with_quotes": sum(r["n_quotes"] > 0 for r in rows), "failed_requests": failed}
        print(f"{d} {sym}: {out[sym]}", flush=True)
    if total_fail == total_req:
        raise RecorderError(f"every request failed for {d} (keys, plan or network): nothing recorded")
    return {"status": "recorded"} | out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="record the latest completed overnight window and exit (the only mode)")
    ap.add_argument("--date", help="trading date YYYY-MM-DD (default: today in New York)")
    a = ap.parse_args(argv)
    d = date.fromisoformat(a.date) if a.date else datetime.now(NY).date()
    try:
        res = run(d)
    except Exception as ex:
        print(f"overnight_recorder FAILED for {d}: {type(ex).__name__}: {ex}", file=sys.stderr)
        return 1
    print(res.get("status"), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
