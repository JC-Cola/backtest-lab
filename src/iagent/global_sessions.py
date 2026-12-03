"""Frozen global session markets for the intraday agent (study 19's six markets, added 2026-12-03).

Each market is one file data/global_sessions/<ID>.pkl.gz (committed to the repo, so the cloud research job finds it in the
checkout; it cannot download Dukascopy): float32 open/high/low/close/volume minute bars of every VALID study-19 session
(src/study19.Sess.build: first and last 5 minutes traded, enough traded minutes), the first 390 minutes from the market's session
open, indexed on a 09:30-16:00 America/New_York wall-clock grid on the session's own date (minute k after the open -> 09:30 + k),
which is what intraday.Days.from_frame reads. Minute 0 of every session is that market's open (FTSE 08:00 London, DAX 09:00
Frankfurt, N225 and USDJPY-T 09:00 Tokyo, EURUSD-L / GBPUSD-L 08:00 London). Prices are Dukascopy BID minute bars, exactly the
bars study 19 trades on: the ASK side exists only on a 1-in-20 sample of days, so a true mid cannot be built; the quoted spread is
charged separately as cost (COST_SIDE), so bid bars + half-spread per side is the mid-price convention. Volume is Dukascopy tick
volume (0 where nothing traded); it feeds the volume features, whose percentile thresholds are per market anyway.
Frozen: data through 2026-11-30, never refreshed.

    cd src && python -m iagent.global_sessions            # rebuild the six files from data/global (needs the study-19 cache)
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

import intraday as I

REPO = Path(__file__).resolve().parents[2]
DIR = REPO / "data" / "global_sessions"
IDS = ["FTSE", "DAX", "N225", "EURUSD-L", "GBPUSD-L", "USDJPY-T"]
# study-19 split (pre-agreed, STUDY19_PLAN.md amendment 2026-12-03): search = descriptive years, held-out = the contiguous span
SEARCH_START, SEARCH_END = "2021-01-01", "2023-07-27"
HELD_START, HELD_END = "2023-07-28", "2026-11-30"
# half the SEARCH-window median relative spread of study 19's freeze table (bp), floored at 1 bp per side
SEARCH_SPREAD_BP = {"FTSE": 1.57, "DAX": 0.90, "N225": 2.49, "EURUSD-L": 0.27, "GBPUSD-L": 0.67, "USDJPY-T": 0.44}
COST_SIDE = {k: max(1.0, v / 2) for k, v in SEARCH_SPREAD_BP.items()}
GRID_MIN = 390


def is_global(symbol: str) -> bool:
    return symbol in IDS


def cost_for(symbol: str) -> float:
    """Cost per side as a fraction: 1 bp (intraday.COST) for US names, the table above for global markets."""
    return COST_SIDE[symbol] * 1e-4 if symbol in COST_SIDE else I.COST


def path(symbol: str) -> Path:
    return DIR / f"{symbol}.pkl.gz"


def load_frame(symbol: str) -> pd.DataFrame:
    p = path(symbol)
    if not p.exists():
        raise FileNotFoundError(f"no frozen session file for {symbol} ({p.name} missing from data/global_sessions/)")
    return pd.read_pickle(p)


def frame(sess, n: int = GRID_MIN) -> pd.DataFrame:
    """Study-19 session matrix (Sess, n sessions x W minutes) -> the NY wall-clock minute frame Days.from_frame reads.
    Sessions shorter than n minutes leave their last minutes out (NaN in Days, the engine's coverage rule handles it)."""
    w = min(n, sess.W)
    days = pd.DatetimeIndex(sess.dates).normalize().values.astype("datetime64[m]")
    idx = (days[:, None] + np.timedelta64(570, "m") + np.arange(w)[None, :].astype("timedelta64[m]")).ravel()
    cols = {k: np.asarray(a)[:, :w].astype("float32").ravel() for k, a in
            (("open", sess.O), ("high", sess.H), ("low", sess.L), ("close", sess.C), ("volume", sess.V))}
    return pd.DataFrame(cols, index=pd.DatetimeIndex(idx).tz_localize("America/New_York"))


def build(mid: str, out: Path | None = None) -> dict:
    """Build and write one market's file from the study-19 cache (data/global/*_bid.pkl)."""
    import global_data
    import study19 as S19
    cfg = S19.MARKETS[mid]
    bid = global_data.load(cfg["inst"], "bid")
    sess, n_days, n_valid = S19.Sess.build(bid, cfg["tz"], cfg["start"], cfg["end"], cfg["pre"], cfg["cover"],
                                           first=pd.Timestamp(SEARCH_START).date(), last=pd.Timestamp(HELD_END).date())
    df = frame(sess)
    p = out or path(mid)
    p.parent.mkdir(parents=True, exist_ok=True)
    df.to_pickle(p, compression="gzip")
    return {"market": mid, "sessions": int(sess.n), "weekdays": n_days, "first": str(sess.dates[0].date()),
            "last": str(sess.dates[-1].date()), "mb": round(p.stat().st_size / 1e6, 2)}


def main() -> None:
    tot = 0.0
    for mid in IDS:
        r = build(mid)
        tot += r["mb"]
        print(r, flush=True)
    print(f"total {tot:.1f} MB in {DIR}")


if __name__ == "__main__":
    main()
