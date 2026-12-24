"""Read-only market data for live_noise.py (which imports these names): band history and today's bars."""
from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np

NY = ZoneInfo("America/New_York")
LOOKBACK = 14


def history_bands(data_client, today, sym):
    """sigma per minute from the last LOOKBACK complete sessions (full-market SIP, older than today)."""
    from alpaca.data.enums import Adjustment, DataFeed
    from alpaca.data.requests import StockBarsRequest
    from alpaca.data.timeframe import TimeFrame
    start = datetime.combine(today - timedelta(days=LOOKBACK * 2 + 10), datetime.min.time(), NY)
    end = datetime.combine(today, datetime.min.time(), NY)
    df = data_client.get_stock_bars(StockBarsRequest(symbol_or_symbols=sym, timeframe=TimeFrame.Minute, start=start,
                                                     end=end, feed=DataFeed.SIP, adjustment=Adjustment.ALL)).df.droplevel(0)
    df.index = df.index.tz_convert(NY)
    t = df.index.hour * 60 + df.index.minute
    df = df[(t >= 570) & (t < 960)]
    days = sorted(set(df.index.date))[-LOOKBACK:]
    moves, prev_close = [], None
    for d in days:
        x = df[df.index.date == d]
        o = x.open.iloc[0]
        m = ((x.index.hour * 60 + x.index.minute) - 570).values
        row = np.full(390, np.nan)
        row[m] = np.abs(x.close.values / o - 1)
        moves.append(pd_ffill(row))
        prev_close = x.close.iloc[-1]
    return np.nanmean(np.array(moves), axis=0), prev_close, days[-1]


def pd_ffill(a):
    out = a.copy()
    for i in range(1, len(out)):
        if np.isnan(out[i]):
            out[i] = out[i - 1]
    return out


def today_bars(data_client, now, sym):
    from alpaca.data.enums import DataFeed
    from alpaca.data.requests import StockBarsRequest
    from alpaca.data.timeframe import TimeFrame
    start = now.replace(hour=9, minute=30, second=0, microsecond=0)
    df = data_client.get_stock_bars(StockBarsRequest(symbol_or_symbols=sym, timeframe=TimeFrame.Minute, start=start,
                                                     end=now, feed=DataFeed.IEX)).df.droplevel(0)
    df.index = df.index.tz_convert(NY)
    return df[df.index < now.replace(second=0, microsecond=0)]  # completed bars only


def early_close_points(pts, close):
    """Half days (13:00 close): keep the checks up to 30 min before the close and flatten there, which the :31 cloud run acts on
    (the :56 run is the retry). Normal days, or an unknown close: pts unchanged. close: the exchange's next close, tz-aware."""
    if not isinstance(close, datetime) or close.tzinfo is None:
        return pts
    close = close.astimezone(NY)
    if close.date() != pts[-1].date() or close > pts[-1]:
        return pts
    flat = close - timedelta(minutes=30)
    return [p for p in pts if p < flat] + [flat]
