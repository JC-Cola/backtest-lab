"""Helpers for audit_known: synthetic minute paths, real-QQQ block resampling, edge planting, calibration.
Read-only use of the lab's modules (intraday.Days, iagent.features/spec/platform)."""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

import intraday as I
from iagent import features as F
from iagent import platform as P
from iagent import spec as S

NM = 390
REPO = Path(__file__).resolve().parent.parent
FROM_M = 210                       # 13:00
PLANT_SPEC = {"market": "QQQ", "time": FROM_M, "side": "long", "entry": [{"feature": "ret_open", "op": ">", "q": 60}],
              "exit": {"type": "close"}, "stop_bp": None}
PLANT_SPEC_PRIOR = {**PLANT_SPEC, "entry": [{"feature": "rv_5d", "op": ">", "q": 60}]}   # known before the open (daily history)
PLANTS = {"ret_open": PLANT_SPEC, "rv_5d": PLANT_SPEC_PRIOR}
MORNING_SIGNED = {"ret_open", "ret_prev_close", "ret_30", "vwap_dist", "range_pos", "noise_z", "orb5", "orb15", "orb30", "gap_fill"}


def minute_weights() -> np.ndarray:
    m = np.arange(NM)
    w = 1 + 2.2 * np.exp(-m / 25) + 1.2 * np.exp(-(NM - 1 - m) / 40)       # U-shaped intraday vol
    return w / np.sqrt((w ** 2).sum())


def qqq_drift(path=REPO / "data" / "QQQ.csv", start="2023-07-28") -> tuple[float, float]:
    """(mean overnight, mean intraday) daily simple return of QQQ since `start` (adjusted daily file)."""
    d = pd.read_csv(path, index_col=0, parse_dates=True)
    on = (d["Open"] / d["Close"].shift(1) - 1)[start:].mean()
    idr = (d["Close"] / d["Open"] - 1)[start:].mean()
    return float(on), float(idr)


def synth_days(seed: int, n_days: int | None = None, start="2016-01-04", end="2026-11-20", on_mu=0.0, id_mu=0.0,
               id_sigma=0.010, on_sigma=0.006, phi=0.975, lv_sd=0.35, search_pm_mu=None) -> "I.Days":
    """No-edge intraday paths: log-price increments = vol_d * w[m] * t4 noise (U-shape x AR(1) log-vol clustering) + drift.
    on_mu / id_mu: mean daily log drift overnight / during the session (spread evenly over minutes). search_pm_mu: optional extra
    per-minute drift after 13:00 applied ONLY before 2021 (non-stationary afternoon drift, for the trend-artifact demo)."""
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(start, end) if n_days is None else pd.bdate_range(start, periods=n_days)
    n = len(dates)
    lv = np.zeros(n)
    eta = rng.normal(0, lv_sd * math.sqrt(1 - phi ** 2), n)
    for d in range(1, n):
        lv[d] = phi * lv[d - 1] + eta[d]
    vol = np.exp(lv - lv_sd ** 2 / 2)
    t4 = lambda shape: rng.standard_t(4, shape) / math.sqrt(2)
    w = minute_weights()
    inc = id_sigma * vol[:, None] * w[None, :] * t4((n, NM)) + id_mu / NM
    if search_pm_mu is not None:
        pre = dates < pd.Timestamp("2021-01-01")
        inc[pre, FROM_M:] += search_pm_mu
    gap = on_sigma * vol * t4(n) + on_mu
    # continuous path: O[d,m] = open of bar m, C[d,m] = O[d,m+1]
    start_lvl = np.cumsum(gap + inc.sum(axis=1))
    lo = np.r_[0.0, start_lvl[:-1]] + gap                                     # log price at the open of each day
    path = lo[:, None] + np.concatenate([np.zeros((n, 1)), np.cumsum(inc, axis=1)], axis=1)   # (n, 391) bar-boundary log prices
    O, C = 100 * np.exp(path[:, :-1]), 100 * np.exp(path[:, 1:])
    ext = np.abs(rng.normal(0, 1, (n, NM))) * id_sigma * vol[:, None] * w[None, :] * 0.5
    H, L = np.maximum(O, C) * np.exp(ext), np.minimum(O, C) * np.exp(-ext)
    base = 1e5 * (1 + 2.0 * np.exp(-np.arange(NM) / 25) + 1.0 * np.exp(-(NM - 1 - np.arange(NM)) / 40))
    V = base[None, :] * vol[:, None] * rng.lognormal(0, 0.3, (n, NM))
    return I.Days.from_arrays(dates, O, H, L, C, V, np.full(n, NM - 1))


def resample_real(D: "I.Days", rng: np.random.Generator, block: int = 10) -> "I.Days":
    """Block bootstrap of whole real sessions (keeps intraday shape, tails, vol clustering within blocks). Each block is rescaled so
    its first open keeps the REAL gap of the session it came from; calendar (dates, half-day pattern of `last`) of the resample is
    the resample's own, so the 2020/2021 search/held-out split is the same as the real one."""
    n = D.n
    starts = rng.integers(0, n - block, int(math.ceil(n / block)))
    idx = np.concatenate([np.arange(s, s + block) for s in starts])[:n]
    O, H, L, C, V, last = (a[idx].copy() for a in (D.O, D.H, D.L, D.C, D.V, D.last))
    gaps = D.O[idx, 0] / np.where(np.isfinite(D.prev_close[idx]), D.prev_close[idx], D.O[idx, 0])
    lvl = D.O[idx[0], 0]
    scale = np.ones(n)
    prev_close = lvl
    for b0 in range(0, n, block):
        sl = slice(b0, min(n, b0 + block))
        f = prev_close * gaps[b0] / O[b0, 0]
        for a in (O, H, L, C):
            a[sl] *= f
        scale[sl] = f
        prev_close = C[sl.stop - 1, last[sl.stop - 1]]
    return I.Days.from_arrays(D.dates, O, H, L, C, V, last)


def plant(D: "I.Days", mask: np.ndarray, a: float, from_m: int = FROM_M) -> "I.Days":
    """Add `a` (log, per bar) to every bar >= from_m on masked days. The planted move persists (later days shift with it), so
    overnight gaps and every other bar's return are unchanged. Trading from_m -> close on a masked day earns a * (bars held)."""
    n = D.n
    O, H, L, C = D.O.copy(), D.H.copy(), D.L.copy(), D.C.copy()
    m = np.arange(NM)[None, :]
    inside = m <= D.last[:, None]
    nb = np.where(mask[:, None] & inside & (m >= from_m), m - from_m, 0)        # planted bars before bar m opens
    live = mask[:, None] & inside & (m >= from_m)
    fo = np.exp(a * nb)
    fc = np.exp(a * (nb + live))
    fh = np.exp(a * (nb + 0.5 * live))
    tot = np.where(mask, a * np.maximum(0, D.last - from_m + 1), 0.0)
    shift = np.exp(np.r_[0.0, np.cumsum(tot)[:-1]])[:, None]
    return I.Days.from_arrays(D.dates, O * fo * shift, H * fh * shift, L * fh * shift, C * fc * shift, D.V, D.last)


def feature_mask(D: "I.Days", spec: dict) -> np.ndarray:
    cube = F.build(D)
    th = S.thresholds(cube, slice(0, int(D.dates.searchsorted(pd.Timestamp(I.IS_END), "right"))))
    return S.entry_mask(spec, cube, th)


def strat_daily(D: "I.Days", spec: dict, cost_mult: float = 1.0) -> tuple[np.ndarray, np.ndarray, int]:
    """(daily series over the whole sample, bool trade-day mask, n trades) of `spec` with thresholds from the whole sample."""
    cube = F.build(D)
    th = S.thresholds(cube, slice(0, D.n))
    t = S.trades(spec, D, cube, th)
    r = np.zeros(D.n)
    np.add.at(r, t["day"], t["ret"] - (cost_mult - 1) * 2 * I.COST)
    return r, np.isin(np.arange(D.n), t["day"]), len(t["ret"])


def calibrate(make, spec: dict, n_paths: int = 6) -> dict:
    """Pooled population stats of the UNPLANTED strategy over several paths: per-day mean/sd of the daily series (zeros on
    no-trade days), trade-day fraction. Used to solve the per-trade planted edge for a target true Sharpe."""
    rs, fs = [], []
    for k in range(n_paths):
        r, mk, _ = strat_daily(make(k), spec)
        rs.append(r)
        fs.append(mk.mean())
    r = np.concatenate(rs)
    return {"mean": float(r.mean()), "sd": float(r.std(ddof=1)), "f": float(np.mean(fs))}


def a_for_sharpe(target: float, cal: dict, bars: float = NM - FROM_M) -> tuple[float, float]:
    """Per-bar planted drift a (and per-trade total delta) such that the strategy's population annualised Sharpe net of 1x
    costs equals `target`: (mean + f * delta) / sd * sqrt(252) = target."""
    delta = (target * cal["sd"] / math.sqrt(252) - cal["mean"]) / cal["f"]
    return delta / bars, delta


def random_days_p(m: P.Market, s: dict, t: dict, n_sims: int, seed: int) -> float:
    """Comparison null: same time / hold / stop / side applied to RANDOM held-out days (unfiltered trades), same trade count."""
    k = len(t["ret"])
    if k == 0:
        return 1.0
    feat = s["entry"][0]["feature"]
    th2 = dict(m.th)
    th2[(s["time"], feat)] = np.full(101, -1e18)
    tu = S.trades(s | {"entry": [{"feature": feat, "op": ">", "q": 50}]}, m.D, m.cube, th2, m.holdout)["ret"]
    if len(tu) < k:
        return 1.0
    strat, rng, hits = float(t["ret"].sum()), np.random.default_rng(seed), 0
    for a in range(0, n_sims, 500):
        b = min(n_sims, a + 500) - a
        idx = rng.random((b, len(tu))).argpartition(k - 1, axis=1)[:, :k]
        hits += int((tu[idx].sum(axis=1) >= strat - 1e-15).sum())
    return (1 + hits) / (1 + n_sims)


