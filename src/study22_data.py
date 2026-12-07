"""Study 22 data layer (STUDY22_PLAN.md): the overnight session matrices of the US index CFDs, DST-aware, and the cost table.

Overnight session of trading day d = 21:00 ET on the evening before d (Sunday evening for Monday) to 04:00 ET on d = 420 minutes.
All New York <-> UTC conversions go through zoneinfo (never a fixed offset), so the session starts at 02:00 UTC in winter and 01:00
UTC in summer and always lies inside UTC day d (one Dukascopy day file per session). Mid = (bid + ask) / 2 field by field; tick
volume is the BID candle's. A session needs >= COVER (80%) of its minutes quoted (bid and ask both present), else it is dropped
for every candidate.

Minute m of a session is the bar starting 21:00 + m minutes. P[:, m] = open of bar m (the price at that clock time), P[:, 420] = close
of the last bar (04:00). Missing bars are forward-filled (open = previous close, high = low = open, volume 0); a missing first
minute takes the first quoted open (implementation detail, see the plan's implementation notes).
PC (previous regular close) = close of the 15:59 ET bar of the previous trading day (the price at 16:00), falling back to the last
quoted close of the preceding 10 minutes.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

NY = ZoneInfo("America/New_York")
W = 420                       # 21:00 -> 04:00
COVER = 0.80
MIN_COST = 3e-4               # 3 bp per side floor on overnight legs
HOURS = [21, 22, 23, 0, 1, 2, 3]      # clock hours of a session, in order
REG_COST = 1e-4               # regular-session legs
PC_LOOKBACK = 10


# ------------------------------------------------------------------ calendar (pure)
def nyse_holidays() -> set:
    import calendar_util
    return set(calendar_util.nyse_holidays().date)


def is_trading_day(d: date, holidays=None) -> bool:
    return d.weekday() < 5 and d not in (nyse_holidays() if holidays is None else holidays)


def trading_days(start: date, end: date, holidays=None) -> list[date]:
    hol = nyse_holidays() if holidays is None else holidays
    return [d.date() for d in pd.date_range(start, end, freq="D") if is_trading_day(d.date(), hol)]


def prev_trading_day(d: date, holidays=None) -> date:
    hol = nyse_holidays() if holidays is None else holidays
    p = d - timedelta(days=1)
    while not is_trading_day(p, hol):
        p -= timedelta(days=1)
    return p


def _utc(day: date, h: int, m: int = 0) -> pd.Timestamp:
    return pd.Timestamp(datetime(day.year, day.month, day.day, h, m, tzinfo=NY).astimezone(timezone.utc))


def session_start_utc(d: date) -> pd.Timestamp:
    """21:00 New York on the evening before d (the previous calendar day, so Sunday for Monday), in UTC."""
    return _utc(d - timedelta(days=1), 21)


def session_end_utc(d: date) -> pd.Timestamp:
    return _utc(d, 4)


def clock_hour(m: int) -> int:
    """Clock hour (ET) of the price at session minute m (m = 420, the 04:00 close, belongs to hour 3)."""
    return (21 + min(int(m), W - 1) // 60) % 24


# ------------------------------------------------------------------ matrices
def _ts(idx: pd.DatetimeIndex) -> np.ndarray:
    return idx.tz_convert("UTC").tz_localize(None).values.astype("datetime64[m]").astype("int64")


def _gather(df: pd.DataFrame, ts: np.ndarray, flat: np.ndarray) -> dict:
    """Values of df's columns at the UTC minute stamps `flat` (NaN where the minute has no bar)."""
    if not len(ts):
        return {k: np.full(len(flat), np.nan) for k in df.columns}
    pos = np.minimum(np.searchsorted(ts, flat), len(ts) - 1)
    ok = ts[pos] == flat
    return {k: np.where(ok, df[k].values[pos], np.nan) for k in df.columns}


def _fill(O, H, L, C, V):
    """Forward-fill the closes along each session, open = previous close where missing, high/low = open, volume 0."""
    Cf = pd.DataFrame(C.T).ffill().bfill().T.values
    prev = np.concatenate([Cf[:, :1], Cf[:, :-1]], axis=1)
    Of = np.where(np.isnan(O), prev, O)
    first = pd.DataFrame(np.where(np.isnan(O), np.nan, O).T).bfill().T.values[:, :1]   # a missing first minute: first quoted open
    Of[:, :1] = np.where(np.isnan(O[:, :1]), first, O[:, :1])
    Of = np.where(np.isnan(Of), Cf, Of)
    return Of, np.where(np.isnan(H), Of, H), np.where(np.isnan(L), Of, L), Cf, np.nan_to_num(V)


class Sess22:
    """Valid overnight sessions x 420 minutes. O/H/L/C/V: mid prices (filled); bO/bH/bL/bC: BID (filled, for the frozen files);
    Q: minute was quoted; HS: half-spread as a fraction of the mid (NaN where not quoted); PC: previous regular close (NaN if absent)."""

    def __init__(self, dates, mid, bid, Q, HS, PC):
        self.dates = pd.DatetimeIndex(dates)
        self.O, self.H, self.L, self.C, self.V = mid
        self.bO, self.bH, self.bL, self.bC = bid
        self.Q, self.HS, self.PC = Q, HS, PC
        self.n, self.W = self.O.shape
        P = np.empty((self.n, self.W + 1))
        P[:, :self.W] = self.O
        P[:, self.W] = self.C[:, -1]
        self.P = P
        tp = (self.H + self.L + self.C) / 3
        cv = np.cumsum(self.V, axis=1)
        self.vwap = np.where(cv > 0, np.cumsum(tp * self.V, axis=1) / np.where(cv > 0, cv, 1), self.C)   # tick-volume weighted
        self.move = np.abs(self.C / self.O[:, :1] - 1)

    def take(self, keep) -> "Sess22":
        k = np.asarray(keep)
        return Sess22(self.dates[k], (self.O[k], self.H[k], self.L[k], self.C[k], self.V[k]),
                      (self.bO[k], self.bH[k], self.bL[k], self.bC[k]), self.Q[k], self.HS[k], self.PC[k])


def build_sessions(bid: pd.DataFrame, ask: pd.DataFrame, start: date, end: date, holidays=None, cover: float = COVER):
    """(Sess22 | None, stats) of every NYSE trading day d in [start, end] whose overnight session is >= `cover` quoted.
    bid / ask: UTC bar-start indexed frames (open/high/low/close/volume), as global_data.parse_bi5 / build produce."""
    hol = nyse_holidays() if holidays is None else holidays
    days = trading_days(start, end, hol)
    stats = {"trading_days": len(days), "valid": 0, "dropped_coverage": 0, "no_data": 0}
    if not days or not len(bid) or not len(ask):
        stats["no_data"] = len(days)
        return None, stats
    tb, ta = _ts(bid.index), _ts(ask.index)
    s0 = np.array([session_start_utc(d).tz_convert("UTC").tz_localize(None).to_datetime64().astype("datetime64[m]").astype("int64") for d in days])
    flat = (s0[:, None] + np.arange(W)[None, :]).ravel()
    gb, ga = _gather(bid, tb, flat), _gather(ask, ta, flat)
    shape = (len(days), W)
    f = lambda a: a.reshape(shape)
    mid = {k: f((gb[k] + ga[k]) / 2) for k in ("open", "high", "low", "close")}
    Q = np.isfinite(mid["open"]) & np.isfinite(mid["close"])
    frac = Q.mean(1)
    seen = np.isfinite(f(gb["close"])).any(1) | np.isfinite(f(ga["close"])).any(1)
    keep = frac >= cover
    stats |= {"valid": int(keep.sum()), "no_data": int((~seen).sum()), "dropped_coverage": int((~keep & seen).sum())}
    if not keep.any():
        return None, stats
    hs = np.where(Q & (f(ga["open"]) >= f(gb["open"])), (f(ga["open"]) - f(gb["open"])) / 2 / mid["open"], np.nan)
    vol = f(gb["volume"])
    pc = np.full(len(days), np.nan)
    for i in np.flatnonzero(keep):                         # previous regular close: 15:59 ET bar of the previous trading day
        end_m = _utc(prev_trading_day(days[i], hol), 15, 59).tz_convert("UTC").tz_localize(None).to_datetime64().astype("datetime64[m]").astype("int64")
        c = (_gather(bid, tb, np.arange(end_m - PC_LOOKBACK + 1, end_m + 1))["close"] + _gather(ask, ta, np.arange(end_m - PC_LOOKBACK + 1, end_m + 1))["close"]) / 2
        ok = np.flatnonzero(np.isfinite(c))
        pc[i] = c[ok[-1]] if len(ok) else np.nan
    midf = _fill(mid["open"], mid["high"], mid["low"], mid["close"], vol)
    bidf = _fill(f(gb["open"]), f(gb["high"]), f(gb["low"]), f(gb["close"]), vol)[:4]
    S = Sess22(pd.DatetimeIndex([pd.Timestamp(d) for d in days]), midf, bidf, Q, hs, pc).take(keep)
    return S, stats


# ------------------------------------------------------------------ windows and costs
def window_slice(S, period, min_idx: int = 0) -> slice:
    lo, hi = pd.Timestamp(period[0]), pd.Timestamp(period[1])
    return slice(max(int(S.dates.searchsorted(lo)), min_idx), int(S.dates.searchsorted(hi, "right")))


def hour_half_spreads(S, sl: slice) -> dict:
    """{clock hour: median half-spread (fraction) over the quoted minutes of that hour in the window; None if none}."""
    out = {}
    for k, h in enumerate(HOURS):
        v = S.HS[sl, 60 * k:60 * (k + 1)]
        v = v[np.isfinite(v)]
        out[h] = float(np.median(v)) if len(v) else None
    return out


def cost_table(S, search: slice) -> dict:
    """{clock hour: per-side overnight cost (fraction)} = max(3 bp, median half-spread of that hour over the SEARCH window)."""
    return {h: max(MIN_COST, v if v is not None else 0.0) for h, v in hour_half_spreads(S, search).items()}
