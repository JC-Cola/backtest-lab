"""Regime classifier + read-only daily-bar data for the regime SHADOW accounts (regime_shadow.py).
NO ORDERS are ever placed, no trading endpoint and no broker trading client is used: only Alpaca historical MARKET DATA (daily bars).

Everything here is causal: the row for bar t uses only bars up to and including t (tests check that cutting the series at t
reproduces row t). Per symbol:
  vol      std of the last 20 daily log returns;  vol_pct = share of the last 252 vol values (today's included) that are <= today's
  ADX(14), ATR(14) Wilder; SMA20/50/200; Bollinger(20, 2) with the population std
  raw      free_fall if vol_pct >= .90 and close < SMA50 and close < SMA200; else nervous if vol_pct >= .70; else calm if ADX >= 25;
           else ranging
  regime   the confirmed label: it changes only after the same raw label on 3 consecutive bars, else the previous one holds
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

NY = ZoneInfo("America/New_York")
REGIMES = ("calm", "ranging", "nervous", "free_fall")
CONFIRM = 3
WARMUP = 300                       # bars before a regime is trusted (the first valid row is about bar 272)


# ------------------------------------------------------------------ indicators
def wilder(x, n=14, seed_at=None):
    """Wilder smoothing of x (nan-led): the first value is the mean of the first n valid points, then s = (s*(n-1) + x) / n."""
    x = np.asarray(x, float)
    out = np.full(len(x), np.nan)
    first = int(np.argmax(~np.isnan(x))) if (~np.isnan(x)).any() else len(x)
    s = first + n
    if s > len(x):
        return out
    out[s - 1] = x[first:s].mean()
    for i in range(s, len(x)):
        out[i] = (out[i - 1] * (n - 1) + x[i]) / n
    return out


def atr_adx(h, l, c, n=14):
    """(ATR, ADX), both Wilder. h, l, c: numpy arrays."""
    pc = np.r_[np.nan, c[:-1]]
    tr = np.fmax(h - l, np.fmax(np.abs(h - pc), np.abs(l - pc)))
    tr[0] = h[0] - l[0]
    up, dn = np.r_[np.nan, np.diff(h)], np.r_[np.nan, -np.diff(l)]
    pdm = np.where((up > dn) & (up > 0), up, 0.0)
    mdm = np.where((dn > up) & (dn > 0), dn, 0.0)
    pdm[0] = mdm[0] = np.nan
    trs = wilder(np.r_[np.nan, tr[1:]], n)
    pdi = 100 * wilder(pdm, n) / trs
    mdi = 100 * wilder(mdm, n) / trs
    dx = 100 * np.abs(pdi - mdi) / (pdi + mdi)
    return wilder(tr, n), wilder(dx, n)


def ordinal(k):
    k = int(k)
    return f"{k}{'th' if 10 <= k % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(k % 10, 'th')}"


def label_row(vol_pct, adx, close, sma50, sma200):
    """The raw regime label of one bar, or None while the indicators are still warming up."""
    if any(v is None or v != v for v in (vol_pct, adx, close, sma50, sma200)):
        return None
    if vol_pct >= 0.90 and close < sma50 and close < sma200:
        return "free_fall"
    if vol_pct >= 0.70:
        return "nervous"
    return "calm" if adx >= 25 else "ranging"


def confirm(raw, k=CONFIRM):
    """Confirmed regime per bar plus the run length of the current raw label. None until a label has held k bars."""
    conf, run, cur, prev = [], [], None, None
    n = 0
    for r in raw:
        n = n + 1 if (r is not None and r == prev) else (1 if r is not None else 0)
        prev = r
        if r is not None and n >= k:
            cur = r
        conf.append(cur)
        run.append(n)
    return conf, run


def features(df):
    """df: daily bars (index = date strings, columns open high low close volume) -> the same frame with indicator, raw, regime, why columns."""
    d = df[["open", "high", "low", "close", "volume"]].astype(float).copy()
    c = d["close"]
    d["vol"] = np.log(c).diff().rolling(20).std()
    d["vol_pct"] = d["vol"].rolling(252).apply(lambda w: float((w <= w[-1]).mean()), raw=True)
    d["atr"], d["adx"] = atr_adx(d["high"].to_numpy(), d["low"].to_numpy(), c.to_numpy())
    d["sma20"], d["sma50"], d["sma200"] = c.rolling(20).mean(), c.rolling(50).mean(), c.rolling(200).mean()
    sd = c.rolling(20).std(ddof=0)
    d["bb_up"], d["bb_lo"] = d["sma20"] + 2 * sd, d["sma20"] - 2 * sd
    d["ret20"] = c / c.shift(20) - 1
    d["vavg20"] = d["volume"].shift(1).rolling(20).mean()          # the 20 bars BEFORE today
    d["raw"] = [label_row(*r) for r in zip(d["vol_pct"], d["adx"], c, d["sma50"], d["sma200"])]
    d["regime"], d["run"] = confirm(list(d["raw"]))
    d["why"] = [why(r) for r in d.itertuples()]
    return d


def why(r):
    """One line for a features row: the confirmed regime, today's numbers, and the pending raw label when it differs."""
    if not isinstance(r.regime, str):
        return "warming up: not enough history for a regime yet"
    s = f"{r.regime}: vol at {ordinal(round(r.vol_pct * 100))} percentile, ADX {r.adx:.0f}"
    if r.regime == "free_fall" or r.raw == "free_fall":
        s += f", close {r.close:.2f} vs SMA50 {r.sma50:.2f} / SMA200 {r.sma200:.2f}"
    if r.raw != r.regime:
        s += f" (raw label today: {r.raw}, {r.run} of {CONFIRM} bars to switch)"
    return s


# ------------------------------------------------------------------ bar completeness
def bar_complete(day, crypto, now):
    """Is the daily bar dated `day` (YYYY-MM-DD) finished at `now` (aware)? Stocks: after 16:15 New York. Crypto bars are UTC days."""
    d = datetime.strptime(day, "%Y-%m-%d")
    if crypto:
        return now >= (d + timedelta(days=1)).replace(tzinfo=timezone.utc)
    return now >= d.replace(hour=16, minute=15, tzinfo=NY)


# ------------------------------------------------------------------ data (read-only market data)
def _keys():
    k, s = os.environ.get("ALPACA_INTRADAY_API_KEY"), os.environ.get("ALPACA_INTRADAY_SECRET_KEY")
    if k and s:
        return k, s
    import alpaca_keys                       # same fallback order the rest of the lab uses, without the network probe
    p = alpaca_keys.pairs()
    if not p:
        raise SystemExit("no Alpaca data keys set (ALPACA_INTRADAY_API_KEY / ALPACA_INTRADAY_SECRET_KEY); read-only data use")
    return p[0][1], p[0][2]


def fetch_daily(symbol, start, now=None, client=None):
    """Daily bars for `symbol` from `start` (YYYY-MM-DD): stocks SIP with adjustment ALL, crypto as is. Index = date strings (stocks: NY
    session date, crypto: UTC day). Market-data requests only."""
    from alpaca.data.timeframe import TimeFrame
    now = now or datetime.now(timezone.utc)
    t0 = datetime.strptime(start, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    t1 = now - timedelta(minutes=20)         # the free plan has no SIP data from the last 15 minutes
    crypto = "/" in symbol
    if client is None:
        k, s = _keys()
        if crypto:
            from alpaca.data.historical import CryptoHistoricalDataClient
            client = CryptoHistoricalDataClient(k, s)
        else:
            from alpaca.data.historical import StockHistoricalDataClient
            client = StockHistoricalDataClient(k, s)
    if crypto:
        from alpaca.data.requests import CryptoBarsRequest
        df = client.get_crypto_bars(CryptoBarsRequest(symbol_or_symbols=symbol, timeframe=TimeFrame.Day, start=t0, end=t1)).df
    else:
        from alpaca.data.enums import Adjustment, DataFeed
        from alpaca.data.requests import StockBarsRequest
        df = client.get_stock_bars(StockBarsRequest(symbol_or_symbols=symbol, timeframe=TimeFrame.Day, start=t0, end=t1,
                                                    feed=DataFeed.SIP, adjustment=Adjustment.ALL)).df
    if df.empty:
        return df
    df = df.droplevel(0)
    idx = df.index.tz_convert("UTC" if crypto else NY)
    df = df[["open", "high", "low", "close", "volume"]].copy()
    df.index = [x.strftime("%Y-%m-%d") for x in idx]
    return df[~df.index.duplicated(keep="last")].sort_index()
