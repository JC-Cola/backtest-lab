"""Study 24 data layer (STUDY24_PLAN.md): GLD / SLV / USO regular-session minute bars, 2016 on, via the lab's own
intraday_data.download (SIP, split/dividend adjusted, end = now - 20 min) -> data/intraday/<SYM>_<YEAR>.pkl and <SYM>.pkl.
Run with the keys in the environment (never printed here):
    set -a; . ~/.config/backtest-lab/alpaca.env; set +a; .venv/bin/python src/study24_data.py
Data endpoints only; at most 3 requests in flight (one thread per symbol). Never overwrites a symlinked (main-cache) file.
"""
from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor

import intraday_data
import intraday as I
import numpy as np
import pandas as pd

SYMS = ["GLD", "SLV", "USO"]


def one(sym: str) -> str:
    if any(p.is_symlink() for p in intraday_data.DIR.glob(f"{sym}*.pkl")):
        return f"{sym}: SKIPPED (symlinked cache files present)"
    try:
        df = intraday_data.download(sym, start="2016-01-01")
        return f"{sym}: {len(df):,} bars, {df.index.min()} .. {df.index.max()}"
    except Exception as e:  # report, keep the other symbols going
        return f"{sym}: FAILED {type(e).__name__} {str(e)[:100]}"


EXT_START, EXT_END = "2026-11-02", "2026-12-02"


def fetch_ext(sym: str) -> str:
    """The main SPY/QQQ cache stops at 2026-11-03: fetch the missing bars (same request as intraday_data.download) into the NEW file
    data/intraday/<SYM>_ext24.pkl. The symlinked main-cache files are never touched; load_days() concatenates them read-only."""
    import pandas as pd
    from datetime import datetime, timezone
    from alpaca.data.enums import Adjustment, DataFeed
    from alpaca.data.requests import StockBarsRequest
    from alpaca.data.timeframe import TimeFrame
    f = lambda d: datetime.fromisoformat(d).replace(tzinfo=timezone.utc)
    df = intraday_data._client(False).get_stock_bars(StockBarsRequest(
        symbol_or_symbols=sym, timeframe=TimeFrame.Minute, start=f(EXT_START), end=f(EXT_END),
        feed=DataFeed.SIP, adjustment=Adjustment.ALL)).df.droplevel(0)
    df.index = df.index.tz_convert(intraday_data.NY)
    t = df.index.hour * 60 + df.index.minute
    df = df[(t >= 570) & (t < 960)][["open", "high", "low", "close", "volume"]]
    df.to_pickle(intraday_data.DIR / f"{sym}_ext24.pkl")
    return f"{sym} ext: {len(df):,} bars, {df.index.min()} .. {df.index.max()}"


def load_days(sym: str):
    """intraday.Days for sym: the cached minute bars plus (if present) the study-24 extension file, deduplicated (cache wins)."""
    import pandas as pd
    df = intraday_data.load(sym)
    ext = intraday_data.DIR / f"{sym}_ext24.pkl"
    if ext.exists():
        df = pd.concat([df, pd.read_pickle(ext)])
        df = df[~df.index.duplicated(keep="first")].sort_index()
    return I.Days.from_frame(df)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--ext"]:
        for s in ("SPY", "QQQ"):
            print(fetch_ext(s), flush=True)
    else:
        with ThreadPoolExecutor(3) as ex:
            for msg in ex.map(one, sys.argv[1:] or SYMS):
                print(msg, flush=True)


# ------------------------------------------------------------------ rules and daily series (no network below this line)
SEARCH = ("2016-01-04", "2020-12-31")
HELD = ("2021-01-04", "2026-11-30")
CHECK, LOOKBACK = 60, 14           # the live noise rule: hourly checks 10:00-15:00, 14-session sigma (intraday.noise_breakout)
R2_SIG_BAR, R2_EXIT_M = 359, 389   # signal = close of the 15:29 bar (the price at 15:30); hold from the 15:30 open to the 15:59 open
R2_MIN_ABS = 1e-5                  # 0.1 bp


def r1_trades(D):
    """R1: the live noise band, exactly as the lab's backtest of it (study 21 'live' variant): intraday.noise_breakout, 14 sessions, hourly."""
    return I.noise_breakout(D, LOOKBACK, CHECK)


def r2_trades(D, sig_bar=R2_SIG_BAR, exit_m=R2_EXIT_M, min_abs=R2_MIN_ABS):
    """R2 market intraday momentum: sign of (price at 15:30 / previous close - 1); long/short from the 15:30 open (bar sig_bar+1) to the
    15:59 open (minute exit_m); none if |ret| < 0.1 bp. The decision reads only bars <= sig_bar (bars that closed by 15:30).
    Skipped: sessions that do not run to 15:59 (half days) and sessions whose previous close is more than 5 calendar days old."""
    rows = []
    e = sig_bar + 1
    for d in range(1, D.n):
        if D.last[d] < exit_m or (D.dates[d] - D.dates[d - 1]).days > 5:
            continue
        r = D.C[d, sig_bar] / D.prev_close[d] - 1
        if not np.isfinite(r) or abs(r) < min_abs:
            continue
        s = 1.0 if r > 0 else -1.0
        rows.append((d, e, exit_m, s, I._ret(s, D.P[d, e], D.P[d, exit_m])))
    return I._trades(rows)


def daily(D, t, mult=1):
    """Per-session return (sum of trade returns). mult=2: one more round trip (2 x COST) per trade."""
    r = np.zeros(D.n)
    np.add.at(r, t["day"], t["ret"])
    if mult != 1:
        np.subtract.at(r, t["day"], (mult - 1) * 2 * I.COST)
    return r


def window(dates, span):
    """slice of the sessions with span[0] <= date <= span[1]."""
    return slice(int(dates.searchsorted(pd.Timestamp(span[0]))), int(dates.searchsorted(pd.Timestamp(span[1]), "right")))


def onto(D, x, cal):
    """Series x (one value per D session) placed on the calendar `cal` (0 where D has no session)."""
    out = np.zeros(len(cal))
    i = cal.get_indexer(D.dates)
    ok = i >= 0
    out[i[ok]] = np.asarray(x)[ok]
    return out
