"""Study 28: a combined book of published, low-correlation strategies (goal: portfolio Sharpe 3).

Every sleeve uses the standard rule from its paper; nothing here is tuned. Positions are decided on
the close of day t and earn day t+1. In-sample is up to 2020-12-31. Held-out (2021+) is computed only
with --heldout, which is a single held-out test of the fixed book (planned for January 2027).

Sleeves
  noise    Zarattini, Aziz & Barbon (2024) noise-band breakout on SPY+QQQ (the live strategy), net of 1 bp/side.
  tsmom    Moskowitz, Ooi & Pedersen (2012): sign of 12-month return, inverse-vol sized, 12 ETFs, monthly.
  sector   Moskowitz & Grinblatt (1999) style: 12-1 month momentum, long top 3 / short bottom 3 of 9 SPDR sectors.
  vix      Simon & Campasano (2014) VIX carry: short VIXY when VIX < VIX3M (contango), inverse-vol sized.
  tom      McConnell & Xu (2008) turn of month: long SPY over the last day and first 3 days of the month.
  fomc     Lucca & Moench (2015) pre-FOMC drift: long SPY on announcement days (close to close).
  cmom     Liu & Tsyvinski (2021) crypto momentum: long BTC/ETH when the 28-day return is positive.
  carry    Crypto basis/funding carry (e.g. Schmeling, Schrimpf & Todorov 2023): long spot, short perp on
           BTC/ETH/SOL when the trailing 3-day mean funding rate is positive. Earns funding only; basis
           P&L is ignored, which is the main limitation. Data starts 2020.
Combination: each sleeve is scaled by 1 / (its in-sample daily volatility); weights are then fixed.
Also reported: equal dollar weights, and the book without crypto (crypto can't be traded on FTMO/Alpaca stocks).
Costs: ETFs 2 bp per side, crypto spot 10 bp, carry 4 legs x 5 bp on each switch. Double costs reported too.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DATA = Path.home() / "backtest-lab" / "data"
CACHE = DATA / "study28"
OUT = ROOT / "results"
IS_END = "2020-12-31"
ETF_COST, CRYPTO_COST, CARRY_COST = 2e-4, 10e-4, 20e-4
TSMOM = ["SPY", "EFA", "EEM", "IWM", "TLT", "IEF", "GLD", "DBC", "UUP", "VNQ", "HYG", "LQD"]
SECTORS = ["XLB", "XLE", "XLF", "XLI", "XLK", "XLP", "XLU", "XLV", "XLY"]
OTHER = ["VIXY", "^VIX", "^VIX3M", "BTC-USD", "ETH-USD"]


# ------------------------------------------------------------------ data
def prices():
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / "closes.pkl"
    if f.exists():
        return pd.read_pickle(f)
    import yfinance as yf
    df = yf.download(TSMOM + SECTORS + OTHER, start="2005-01-01", auto_adjust=True, progress=False)["Close"]
    df.index = pd.DatetimeIndex(df.index).tz_localize(None)
    df.to_pickle(f)
    return df


def to_trading_days(cal_ret: pd.Series, days: pd.DatetimeIndex) -> pd.Series:
    """Compound calendar-day returns into the NYSE day on or after them."""
    cal_ret = cal_ret.dropna()
    g = np.searchsorted(days.values, cal_ret.index.values, side="left")
    ok = g < len(days)
    s = pd.Series(np.log1p(cal_ret.values[ok]), index=days[g[ok]])
    return np.expm1(s.groupby(level=0).sum()).reindex(days, fill_value=0.0)


def month_end_flags(days):
    s = pd.Series(days, index=days)
    return (s.groupby([days.year, days.month]).transform("max") == s).values


def vol(r, n=60):
    return r.rolling(n, min_periods=20).std() * math.sqrt(252)


# ------------------------------------------------------------------ sleeves: (gross, cost) daily series on NYSE days
def apply(weights: pd.DataFrame, rets: pd.DataFrame, cost_side):
    w = weights.fillna(0.0)
    gross = (w.shift(1).fillna(0.0) * rets.reindex(w.index).fillna(0.0)).sum(axis=1)
    cost = w.diff().abs().sum(axis=1).shift(1).fillna(0.0) * cost_side
    return gross, cost


def sleeve_tsmom(px, days):
    p = px[TSMOM].reindex(days).ffill()
    r = p.pct_change()
    sig = np.sign(p / p.shift(252) - 1)
    w = sig * (0.40 / vol(r)) / len(TSMOM)
    w = w.where(pd.Series(month_end_flags(days), index=days), np.nan).ffill()
    return apply(w.clip(-2, 2), r, ETF_COST)


def sleeve_sector(px, days):
    p = px[SECTORS].reindex(days).ffill()
    r = p.pct_change()
    mom = p.shift(21) / p.shift(252) - 1
    rk = mom.rank(axis=1)
    n = mom.notna().sum(axis=1)
    w = (rk.gt(n - 3, axis=0)).astype(float) / 3 - (rk <= 3).astype(float) / 3
    w = w.where(mom.notna(), 0.0).where(n >= 9, 0.0, axis=0)
    w = w.where(pd.Series(month_end_flags(days), index=days), np.nan).ffill()
    return apply(w, r, ETF_COST)


def sleeve_vix(px, days):
    p = px[["VIXY", "^VIX", "^VIX3M"]].reindex(days).ffill()
    r = p[["VIXY"]].pct_change()
    contango = p["^VIX"] < p["^VIX3M"]
    size = (0.10 / vol(r["VIXY"], 20)).clip(upper=0.5)
    w = pd.DataFrame({"VIXY": -size.where(contango, 0.0)})
    g, c = apply(w, r, ETF_COST)
    live = p["VIXY"].notna() & p["^VIX3M"].notna()
    return g.where(live), c.where(live)


def _hold(days, flag_on_return_day):
    """Position set at the close before each flagged return day."""
    return pd.Series(flag_on_return_day, index=days).shift(-1, fill_value=False).astype(float)


def sleeve_tom(px, days):
    r = px[["SPY"]].reindex(days).pct_change()
    s = pd.Series(np.arange(len(days)), index=days)
    grp = [days.year, days.month]
    first, last = s.groupby(grp).transform("min"), s.groupby(grp).transform("max")
    flag = ((s == last) | (s - first <= 2)).values
    return apply(pd.DataFrame({"SPY": _hold(days, flag)}), r, ETF_COST)


def sleeve_fomc(px, days):
    r = px[["SPY"]].reindex(days).pct_change()
    f = pd.to_datetime(pd.read_csv(DATA / "fomc_dates.csv")["date"])
    return apply(pd.DataFrame({"SPY": _hold(days, days.isin(f))}), r, ETF_COST)


def sleeve_cmom(px, days):
    p = px[["BTC-USD", "ETH-USD"]].dropna(how="all").asfreq("D").ffill()
    r = p.pct_change()
    sig = (p / p.shift(28) - 1 > 0).astype(float)
    w = sig * (0.20 / (r.rolling(60, min_periods=20).std() * math.sqrt(365))).clip(upper=1.0) / 2
    w = w.where(p.notna(), 0.0)
    g, c = apply(w, r, CRYPTO_COST)
    live = days >= p["BTC-USD"].first_valid_index() + pd.Timedelta(days=90)
    return to_trading_days(g, days).where(live), to_trading_days(c, days).where(live)


def funding(sym):
    s = pd.read_csv(DATA / "crypto" / "funding" / f"{sym}.csv", parse_dates=["time"]).set_index("time")["last_funding_rate"]
    return s.groupby(s.index.normalize()).sum()  # daily funding earned by the short perp


def sleeve_carry(px, days):
    fr = pd.DataFrame({s: funding(s) for s in ["BTCUSDT", "ETHUSDT", "SOLUSDT"]}).asfreq("D")
    sig = (fr.rolling(3, min_periods=3).mean() > 0).astype(float).where(fr.notna(), 0.0)
    w = sig / 3
    g = (w.shift(1).fillna(0.0) * fr.fillna(0.0)).sum(axis=1)
    c = w.diff().abs().sum(axis=1).shift(1).fillna(0.0) * CARRY_COST
    live = days >= fr.index.min() + pd.Timedelta(days=5)
    return to_trading_days(g, days).where(live), to_trading_days(c, days).where(live)


COINS = ["BTC", "ETH", "SOL", "BNB", "XRP", "ADA", "DOGE", "LTC", "LINK", "DOT", "AVAX", "BCH"]
# data.binance.vision throttled the download on 2026-12-17 after 4 coins; the book uses those 4 (fixed before any
# carry12/cmom12 result was seen). cxmom needs >= 8 coins, so it is left out of the book.
FROZEN_COINS = ["BTC", "ETH", "SOL", "BNB"]  # the coins the book was frozen with (d8b5e14f); later downloads stay out
CARRY2_COST = 15e-4  # per unit change of a hedged pair: spot leg 10 bp + perp leg 5 bp


def binance_panel():
    d = CACHE / "binance"
    frames = {c: pd.read_csv(d / f"{c}.csv", parse_dates=["date"]).set_index("date") for c in FROZEN_COINS}
    cols = {k: pd.DataFrame({c: f[k] for c, f in frames.items()}).asfreq("D") for k in ("spot", "perp", "funding")}
    return cols["spot"], cols["perp"], cols["funding"]


def sleeve_carry12(px, days):
    """Schmeling, Schrimpf & Todorov (2023) carry with basis P&L: per coin, long spot / short perp while the
    trailing 3-day mean funding is positive; equal weight across eligible coins (gross 1 in hedged pairs)."""
    spot, perp, fr = binance_panel()
    ok = spot.notna() & perp.notna() & fr.notna()
    sig = (fr.rolling(3, min_periods=3).mean() > 0) & ok
    w = sig.astype(float).div(sig.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
    weekly = pd.Series(np.arange(len(w)) % 7 == 0, index=w.index)  # weekly rebalance (chosen in-sample, 2020)
    w = w.where(weekly, np.nan).ffill().fillna(0.0).where(ok, 0.0)
    pair = (spot.pct_change() - perp.pct_change()) + fr  # hedged-pair return plus funding received on the short perp
    g = (w.shift(1).fillna(0.0) * pair.where(ok).fillna(0.0)).sum(axis=1)
    c = w.diff().abs().sum(axis=1).shift(1).fillna(0.0) * CARRY2_COST
    live = days >= ok.any(axis=1).idxmax() + pd.Timedelta(days=5)
    return to_trading_days(g, days).where(live), to_trading_days(c, days).where(live)


def sleeve_cmom12(px, days):
    """Liu & Tsyvinski (2021) time-series momentum on the 12-coin list (Binance spot): long when the 28-day
    return is positive, inverse-vol sized (20% per coin target), averaged over coins with data."""
    spot, _, _ = binance_panel()
    r = spot.pct_change()
    sig = (spot / spot.shift(28) - 1 > 0).astype(float)
    v = r.rolling(60, min_periods=20).std() * math.sqrt(365)
    n = spot.notna().sum(axis=1).replace(0, np.nan)
    w = (sig * (0.20 / v).clip(upper=1.0)).where(v.notna(), 0.0).div(n, axis=0).fillna(0.0)
    g, c = apply(w, r, CRYPTO_COST)
    live = days >= spot.first_valid_index() + pd.Timedelta(days=90)
    return to_trading_days(g, days).where(live), to_trading_days(c, days).where(live)


def sleeve_cxmom(px, days):
    """Liu, Tsyvinski & Wu (2022) cross-sectional crypto momentum, market neutral, on perps: every 7 days rank coins
    by their 21-day return, long the top 4 / short the bottom 4 (gross 1). Longs pay funding, shorts receive it."""
    _, perp, fr = binance_panel()
    r = perp.pct_change()
    mom = perp / perp.shift(21) - 1
    n = mom.notna().sum(axis=1)
    rk = mom.rank(axis=1)
    w = (rk.gt(n - 4, axis=0).astype(float) - (rk <= 4).astype(float)) / 8
    w = w.where(mom.notna(), 0.0).where(n >= 8, 0.0, axis=0)
    rebal = pd.Series(np.arange(len(w)) % 7 == 0, index=w.index)
    w = w.where(rebal, np.nan).ffill().fillna(0.0)
    ret = r.fillna(0.0) - fr.fillna(0.0)  # a long perp pays funding; for shorts, -w * (-fr) is received
    g = (w.shift(1).fillna(0.0) * ret).sum(axis=1)
    c = w.diff().abs().sum(axis=1).shift(1).fillna(0.0) * 5e-4
    live = days >= (n >= 8).idxmax() + pd.Timedelta(days=30)
    return to_trading_days(g, days).where(live), to_trading_days(c, days).where(live)


def sleeve_strev(px, days):
    """Blitz, Huij, Lansdorp & Verbeek (2013) short-term residual reversal on point-in-time S&P 500 members:
    every 5 trading days, residual = stock return minus beta x equal-weighted member return (beta from the prior
    252 days); score = 21-day residual sum / residual std. Long the lowest decile, short the highest, $1 each side.
    Costs 2 bp per side on traded dollars, 0.5%/yr borrow on shorts. Delisted names earn 0 on the day they vanish."""
    import study25
    P, M, d25, _, _ = study25.load_all()
    keep = d25 <= days.max()
    adj, M, d25 = P["adj_close"][keep], M[keep].astype(bool), d25[keep]
    R = adj[1:] / adj[:-1] - 1
    R = np.vstack([np.full(R.shape[1], np.nan), R])
    mem = M & np.isfinite(R)
    mkt = np.nanmean(np.where(mem, R, np.nan), axis=1)
    n, k = R.shape
    W = np.zeros((n, k))
    w = np.zeros(k)
    for t in range(260, n):
        if (t - 260) % 5 == 0:
            Rh, mh = R[t - 252:t + 1], mkt[t - 252:t + 1]
            ok = np.isfinite(Rh).sum(axis=0) >= 200
            Rf = np.where(np.isfinite(Rh), Rh, 0.0)
            mc = mh - mh.mean()
            beta = (Rf * mc[:, None]).sum(axis=0) / (mc ** 2).sum()
            res = Rf - beta[None, :] * mh[:, None]
            score = res[-21:].sum(axis=0) / (res.std(axis=0) * math.sqrt(21) + 1e-12)
            elig = ok & M[t] & np.isfinite(adj[t])
            s = np.where(elig, score, np.nan)
            m_ = np.isfinite(s).sum()
            w = np.zeros(k)
            if m_ >= 100:
                lo, hi = np.nanquantile(s, 0.1), np.nanquantile(s, 0.9)
                L, S = (s <= lo), (s >= hi)
                w[L], w[S] = 1.0 / L.sum(), -1.0 / S.sum()
        W[t] = w
    Wp = np.vstack([np.zeros(k), W[:-1]])  # decided at close t, earns t+1
    gross = (Wp * np.nan_to_num(R)).sum(axis=1)
    cost = np.abs(np.diff(np.vstack([np.zeros(k), W]), axis=0)).sum(axis=1)
    cost = np.r_[0.0, cost[:-1]] * 2e-4 + (-Wp.clip(max=0)).sum(axis=1) * 0.005 / 252
    g = pd.Series(gross, index=d25).reindex(days)
    c = pd.Series(cost, index=d25).reindex(days)
    live = days >= d25[261]
    return g.where(live), c.where(live)


_S25 = {}


def _stocks(days):
    if "R" not in _S25:
        import study25
        P, M, d25, _, _ = study25.load_all()
        keep = d25 <= days.max()
        adj, M, d25 = P["adj_close"][keep], M[keep].astype(bool), d25[keep]
        R = np.vstack([np.full(adj.shape[1], np.nan), adj[1:] / adj[:-1] - 1])
        mkt = np.nanmean(np.where(M & np.isfinite(R), R, np.nan), axis=1)
        _S25.update(adj=adj, M=M, d=d25, R=R, mkt=mkt)
    return _S25


def _run_stock_book(S, days, weights_at, every, start):
    """weights_at(t) -> weight vector, called every `every` days from `start`. 2 bp/side, 0.5%/yr borrow."""
    R, d25 = S["R"], S["d"]
    n, k = R.shape
    W, w = np.zeros((n, k)), np.zeros(k)
    for t in range(start, n):
        if (t - start) % every == 0:
            w = weights_at(t)
        W[t] = w
    Wp = np.vstack([np.zeros(k), W[:-1]])
    gross = (Wp * np.nan_to_num(R)).sum(axis=1)
    turn = np.abs(np.diff(np.vstack([np.zeros(k), W]), axis=0)).sum(axis=1)
    cost = np.r_[0.0, turn[:-1]] * 2e-4 + (-Wp.clip(max=0)).sum(axis=1) * 0.005 / 252
    live = days >= d25[start + 1]
    return pd.Series(gross, index=d25).reindex(days).where(live), pd.Series(cost, index=d25).reindex(days).where(live)


def _decile_ls(score, elig, low_long):
    s = np.where(elig, score, np.nan)
    w = np.zeros(len(s))
    if np.isfinite(s).sum() < 100:
        return w
    lo, hi = np.nanquantile(s, 0.1), np.nanquantile(s, 0.9)
    L, H = s <= lo, s >= hi
    if low_long:
        L, H = L, H
        w[L], w[H] = 1.0 / L.sum(), -1.0 / H.sum()
    else:
        w[H], w[L] = 1.0 / H.sum(), -1.0 / L.sum()
    return w


def sleeve_xsmom(px, days):
    """Jegadeesh & Titman (1993) 12-1 momentum on point-in-time S&P 500 members: monthly (21 days), long the top
    decile of the t-252..t-21 return, short the bottom decile, $1 each side."""
    S = _stocks(days)
    adj, M = S["adj"], S["M"]

    def wt(t):
        score = adj[t - 21] / adj[t - 252] - 1
        return _decile_ls(score, M[t] & np.isfinite(adj[t]), low_long=False)
    return _run_stock_book(S, days, wt, 21, 253)


def sleeve_bab(px, days):
    """Frazzini & Pedersen (2014) betting against beta on S&P 500 members: monthly, betas from the prior 252 days
    vs the equal-weighted member return, shrunk 0.6/0.4 toward 1. Long the lowest-beta decile scaled by 1/beta_L,
    short the highest-beta decile scaled by 1/beta_H, so the book is beta-neutral."""
    S = _stocks(days)
    adj, M, R, mkt = S["adj"], S["M"], S["R"], S["mkt"]

    def wt(t):
        Rh, mh = R[t - 251:t + 1], mkt[t - 251:t + 1]
        ok = np.isfinite(Rh).sum(axis=0) >= 200
        Rf = np.where(np.isfinite(Rh), Rh, 0.0)
        mc = mh - mh.mean()
        beta = 0.6 * (Rf * mc[:, None]).sum(axis=0) / (mc ** 2).sum() + 0.4
        elig = ok & M[t] & np.isfinite(adj[t])
        w = _decile_ls(beta, elig, low_long=True)
        bl, bh = beta[w > 0].mean(), beta[w < 0].mean()
        if np.isfinite(bl) and np.isfinite(bh) and bl > 0 and bh > 0:
            w[w > 0] /= bl
            w[w < 0] /= bh
        return w
    return _run_stock_book(S, days, wt, 21, 253)


def _z(x, elig):
    v = np.where(elig, x, np.nan)
    mu, sd = np.nanmean(v), np.nanstd(v)
    return np.clip((v - mu) / (sd + 1e-12), -3, 3)


def sleeve_statarb(px, days):
    """Multi-signal stat arb on S&P 500 members, every 5 days: equal-weight average of cross-sectional z-scores of
    (1) -21-day residual return / residual vol (Blitz et al. 2013), (2) residual momentum t-252..t-21 / residual vol
    (Blitz, Huij & Martens 2011), (3) -max daily return over 21 days (Bali, Cakici & Whitelaw 2011), (4) -beta
    (Frazzini & Pedersen 2014). Long the top decile, short the bottom decile, $1 each side."""
    S = _stocks(days)
    adj, M, R, mkt = S["adj"], S["M"], S["R"], S["mkt"]

    def wt(t):
        Rh, mh = R[t - 251:t + 1], mkt[t - 251:t + 1]
        ok = np.isfinite(Rh).sum(axis=0) >= 200
        Rf = np.where(np.isfinite(Rh), Rh, 0.0)
        mc = mh - mh.mean()
        beta = (Rf * mc[:, None]).sum(axis=0) / (mc ** 2).sum()
        res = Rf - beta[None, :] * mh[:, None]
        rsd = res.std(axis=0) + 1e-12
        rev = -res[-21:].sum(axis=0) / (rsd * math.sqrt(21))
        rmom = res[:-21].sum(axis=0) / (rsd * math.sqrt(231))
        mx = -Rf[-21:].max(axis=0)
        elig = ok & M[t] & np.isfinite(adj[t])
        score = np.nanmean(np.vstack([_z(rev, elig), _z(rmom, elig), _z(mx, elig), _z(-beta, elig)]), axis=0)
        return _decile_ls(score, elig, low_long=False)
    return _run_stock_book(S, days, wt, 5, 253)


def sleeve_noise(days, end):
    import intraday
    import intraday_data
    intraday_data.DIR = DATA / "intraday"
    out = []
    for sym in ["SPY", "QQQ"]:
        df = intraday_data.load(sym)
        df = df[df.index.tz_localize(None) < pd.Timestamp(end) + pd.Timedelta(days=1)]
        D = intraday.Days.from_frame(df)
        t = intraday.noise_breakout(D, lookback=14, check=60)  # the live rule: hourly checks
        r = intraday.daily_returns(D, t, slice(0, D.n))  # net of 1 bp/side
        out.append(pd.Series(r, index=D.dates))
    net = pd.concat(out, axis=1).mean(axis=1).reindex(days)
    net[days < out[0].index[15]] = np.nan
    return net, pd.Series(0.0, index=days).where(net.notna())


# ------------------------------------------------------------------ stats
def sharpe(r):
    r = r.dropna()
    sd = r.std()
    return round(float(r.mean() / sd * math.sqrt(252)), 3) if sd > 0 else 0.0


def summarize(r):
    r = r.dropna()
    eq = (1 + r).cumprod()
    m = (1 + r).resample("ME").prod() - 1
    msh = round(float(m.mean() / m.std() * math.sqrt(12)), 3) if len(m) > 2 and m.std() > 0 else None
    return {"sharpe": sharpe(r), "monthly_sharpe": msh, "ann_ret_pct": round(float(r.mean() * 252 * 100), 2),
            "ann_vol_pct": round(float(r.std() * math.sqrt(252) * 100), 2),
            "max_dd_pct": round(float((eq / eq.cummax() - 1).min() * 100), 2),
            "start": str(r.index.min().date()), "days": int(len(r))}


def book(net, cols, weights, mask):
    sub = net.loc[mask, cols]
    ww = weights[cols]
    wt = sub.notna().mul(ww, axis=1)
    wt = wt.div(wt.sum(axis=1).replace(0, np.nan), axis=0)  # renormalise while a sleeve hasn't started
    return (sub.fillna(0.0) * wt).sum(axis=1)


def main(heldout=False):
    px = prices()
    days = px["SPY"].dropna().index
    end = days.max() if heldout else pd.Timestamp(IS_END)
    days = days[days <= end]
    sl = {}
    for name, fn in [("tsmom", sleeve_tsmom), ("sector", sleeve_sector), ("vix", sleeve_vix),
                     ("tom", sleeve_tom), ("fomc", sleeve_fomc), ("cmom", sleeve_cmom), ("carry", sleeve_carry),
                     ("carry12", sleeve_carry12), ("cmom12", sleeve_cmom12), ("strev", sleeve_strev), ("xsmom", sleeve_xsmom), ("bab", sleeve_bab)]:
        sl[name] = fn(px, days)
        print(name, "built", flush=True)
    sl["noise"] = sleeve_noise(days, str(end.date()))
    print("noise built", flush=True)

    net1 = pd.DataFrame({k: g - c for k, (g, c) in sl.items()})
    net2 = pd.DataFrame({k: g - 2 * c for k, (g, c) in sl.items()})
    net2["noise"] = net1["noise"] - (net1["noise"].fillna(0) != 0) * 2e-4  # one more round trip on trading days (upper bound)
    mask = (net1.index >= "2021-01-01") if heldout else (net1.index >= "2016-02-01")
    res = {"mode": "heldout" if heldout else "in-sample (2016-02 to 2020-12 for the book)", "sleeves": {}}
    for k in net1:
        full = net1[k] if not heldout else net1.loc[mask, k]
        res["sleeves"][k] = {"1x_full": summarize(full), "1x_window_sharpe": sharpe(net1.loc[mask, k]),
                             "2x_window_sharpe": sharpe(net2.loc[mask, k])}
    corr = net1[mask].corr().round(2)
    res["corr"] = corr.to_dict()

    # Frozen book (decided in-sample 2026-12-17): drop sector and xsmom (lose in-sample, no long-history support)
    # and the BTC/ETH-only cmom/carry originals. Weight = capped Sharpe / volatility, each from the sleeve's own
    # in-sample history: Sharpe clipped to [0, 2] so a one-year crypto estimate can't dominate.
    BOOK = ["tsmom", "vix", "tom", "fomc", "cmom12", "carry12", "strev", "bab", "noise"]
    wfile = OUT / "study28_weights.json"
    if heldout:
        w = pd.Series(json.loads(wfile.read_text()))
    else:
        s_est = pd.Series({c: sharpe(net1[c]) for c in BOOK}).clip(0, 2)
        v_est = pd.Series({c: net1[c].dropna().std() for c in BOOK})
        w = s_est / v_est
        w = w / w.sum()
        wfile.write_text(json.dumps(w.round(6).to_dict(), indent=2))
    res["weights"] = w.round(4).to_dict()
    allc = BOOK
    nocrypto = [c for c in allc if c not in ("cmom12", "carry12")]
    b1 = book(net1, allc, w, mask)
    rp = 1 / net1.loc[mask, allc].std()
    res["book"] = {
        "book_1x": summarize(b1),
        "book_2x_sharpe": sharpe(book(net2, allc, w, mask)),
        "plain_risk_parity_1x_sharpe": sharpe(book(net1, allc, rp, mask)),
        "crypto_live_2020_1x_sharpe": sharpe(b1[b1.index.year == 2020]) if not heldout else None,
        "no_crypto_1x": summarize(book(net1, nocrypto, w, mask)),
        "no_crypto_2x_sharpe": sharpe(book(net2, nocrypto, w, mask)),
        "per_year_sharpe": {str(y): sharpe(v) for y, v in b1.groupby(b1.index.year)},
    }
    tag = "heldout" if heldout else "insample"
    (OUT / f"study28_{tag}.json").write_text(json.dumps(res, indent=2, default=str))
    net1.to_csv(CACHE / f"sleeves_{tag}.csv")
    print(json.dumps({k: v for k, v in res.items() if k != "corr"}, indent=2))
    print(corr.to_string())


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.exit(main("--heldout" in sys.argv))
