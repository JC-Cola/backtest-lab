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

Added 2026-12-07 (study 22, STUDY22_PLAN.md): two US overnight markets, US500-N (S&P 500 index CFD) and USTECH-N (Nasdaq-100 index CFD).
Minute 0 of every session is 21:00 New York on the evening before the date (Sunday evening for Monday), so the 390 minutes cover
21:00-03:30 ET; same BID-bar convention, same search / held-out windows, same own-buy-and-hold benchmark. Their files do not exist
until study 22's cloud download (src/study22_cloud.py) has frozen them: until then the markets are skipped (see exists /
available_ids and loop.run), never an error. Cost per side = max(3 bp, half the search-window median spread); the spread starts as a
6 bp placeholder (3 bp per side) and is replaced by the value measured at freeze time (sidecar <ID>.json written by build_overnight).

    cd src && python -m iagent.global_sessions            # rebuild the six files from data/global (needs the study-19 cache)
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

import intraday as I

REPO = Path(__file__).resolve().parents[2]
DIR = REPO / "data" / "global_sessions"
IDS19 = ["FTSE", "DAX", "N225", "EURUSD-L", "GBPUSD-L", "USDJPY-T"]     # study 19's markets (rebuilt by main())
OVERNIGHT = ["US500-N", "USTECH-N"]                                    # study 22's overnight markets (frozen by study22_cloud)
IDS = IDS19 + OVERNIGHT
# study-19 split (pre-agreed, STUDY19_PLAN.md amendment 2026-12-03): search = descriptive years, held-out = the contiguous span
SEARCH_START, SEARCH_END = "2021-01-01", "2023-07-27"
HELD_START, HELD_END = "2023-07-28", "2026-11-30"
# half the SEARCH-window median relative spread of study 19's freeze table (bp), floored at 1 bp per side
SEARCH_SPREAD_BP = {"FTSE": 1.57, "DAX": 0.90, "N225": 2.49, "EURUSD-L": 0.27, "GBPUSD-L": 0.67, "USDJPY-T": 0.44,
                    "US500-N": 6.0, "USTECH-N": 6.0}       # overnight markets: conservative placeholder (6 bp spread), see <ID>.json
COST_FLOOR_BP = {"US500-N": 3.0, "USTECH-N": 3.0}          # overnight costs are at least 3 bp per side (study 22); 1 bp for the rest
COST_SIDE = {k: max(COST_FLOOR_BP.get(k, 1.0), v / 2) for k, v in SEARCH_SPREAD_BP.items()}
GRID_MIN = 390


def is_global(symbol: str) -> bool:
    return symbol in IDS


def cost_for(symbol: str) -> float:
    """Cost per side as a fraction: 1 bp (intraday.COST) for US names, the table above for global markets. An overnight market whose
    freeze wrote its measured search-window spread (<ID>.json) uses max(3 bp, half of it) instead of the placeholder."""
    if symbol not in COST_SIDE:
        return I.COST
    side = COST_SIDE[symbol]
    meta = DIR / f"{symbol}.json"
    if symbol in OVERNIGHT and meta.exists():
        side = max(COST_FLOOR_BP[symbol], float(json.loads(meta.read_text())["search_median_spread_bp"]) / 2)
    return side * 1e-4


def exists(symbol: str) -> bool:
    return path(symbol).exists()


def available_ids() -> list[str]:
    """The global markets whose frozen file exists (the overnight ones appear once study 22's download has frozen them)."""
    return [k for k in IDS if exists(k)]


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


def build_overnight(mid: str, bid: pd.DataFrame, ask: pd.DataFrame, out: Path | None = None, holidays=None) -> dict:
    """Freeze one overnight market from its Dukascopy BID / ASK minute frames (study 22): every valid overnight session (>= 80% quoted,
    first minute quoted) of SEARCH_START..HELD_END, BID open/high/low/close + tick volume, first 390 minutes from the 21:00 ET open
    mapped onto the 09:30 grid. Also writes <ID>.json with the median full spread (bp) over the SEARCH window, which cost_for uses."""
    from types import SimpleNamespace

    import numpy as np
    import study22_data as D22
    S, stats = D22.build_sessions(bid, ask, pd.Timestamp(SEARCH_START).date(), pd.Timestamp(HELD_END).date(), holidays)
    if S is None:
        raise RuntimeError(f"{mid}: no valid overnight sessions to freeze ({stats})")
    S = S.take(np.flatnonzero(S.Q[:, 0]))                       # Days.from_frame needs the session's first minute
    sess = SimpleNamespace(dates=S.dates, W=S.W, O=S.bO, H=S.bH, L=S.bL, C=S.bC, V=S.V)
    df = frame(sess)
    p = out or path(mid)
    p.parent.mkdir(parents=True, exist_ok=True)
    df.to_pickle(p, compression="gzip")
    s_sl = slice(int(S.dates.searchsorted(pd.Timestamp(SEARCH_START))), int(S.dates.searchsorted(pd.Timestamp(SEARCH_END), "right")))
    hs = S.HS[s_sl, :GRID_MIN]
    spread_bp = float(np.median(hs[np.isfinite(hs)]) * 2e4) if np.isfinite(hs).any() else SEARCH_SPREAD_BP[mid]
    p.with_name(f"{mid}.json").write_text(json.dumps({"search_median_spread_bp": round(spread_bp, 3), "sessions": int(S.n)}))
    return {"market": mid, "sessions": int(S.n), "first": str(S.dates[0].date()), "last": str(S.dates[-1].date()), "mb": round(p.stat().st_size / 1e6, 2),
            "search_median_spread_bp": round(spread_bp, 3)}


def main() -> None:
    tot = 0.0
    for mid in IDS19:
        r = build(mid)
        tot += r["mb"]
        print(r, flush=True)
    print(f"total {tot:.1f} MB in {DIR}")


if __name__ == "__main__":
    main()
