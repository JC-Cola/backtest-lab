"""Study 35 (vault: Studies/Study 35 - FTMO odds of the live Intraday book.md): FTMO 2-Step pass odds of the live Intraday book.
Research only: no orders, no live code changed.

    .venv/bin/python src/study35_ftmo_book.py      # -> results/study35.json, results/study35.md

Book = noise band SPY+QQQ (live rule, 0.5 of equity per symbol; Study 24's noise arm at size 1 is exactly this) + crypto momentum
BTC/ETH/SOL exactly as src/crypto_mom_paper.py (coin_weight is imported: 28-day momentum, min(1, 20% / 60-day vol) x BUDGET 0.5 / 3 per
coin, /3 always, also before SOL has history), rebalanced daily at 00:00 UTC from the previous UTC day's closes. Costs at 2x: noise band
via study24.paths2 (lab intraday cost doubled); crypto 20 bp a side on turnover. Crypto financing 0 / 10 / 25% a year on the held
crypto position (headline 10%). Size L in {1,2,3,4,6} (L = 1 = live sizing) chosen on the SEARCH starts by highest P60 (ties ->
smaller), reported on HELD-OUT starts. Noise alone and crypto alone are chosen the same way. FTMO rules: src/ftmo.simulate.

Calendar: every calendar day from 2019-09-01 to the last day both data sets cover; crypto trades every day, the noise band only on
NYSE sessions (its NY session sits inside the same UTC day). A day counts toward FTMO's 4-day minimum when the book's P&L that day is
non-zero (noise traded, or crypto held / traded a position). "P60" etc. therefore count CALENDAR days for all three arms.
Worst moment of a day: noise from its minute path (Study 24); crypto = min(0, sum_i w_i (low_i / prev_close_i - 1)) minus that day's
costs and financing; the book's low is the SUM of the two lows (never better than the true combined low).
Data (read only): ~/backtest-lab/data/intraday (SPY, QQQ minute bars), data/study28/binance (closes, Binance spot), data/study35/klines
(Binance spot daily klines, public monthly zips from data.binance.vision, for the daily lows).
"""
from __future__ import annotations

import io
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

import crypto_mom_paper as CM
import ftmo
import intraday_data
import study24 as S24
import study24_data as D24

ROOT = Path(__file__).resolve().parent.parent
LAB = Path.home() / "backtest-lab" / "data"
OUT_JSON, OUT_MD = ROOT / "results" / "study35.json", ROOT / "results" / "study35.md"
COINS = {"BTC": "BTCUSDT", "ETH": "ETHUSDT", "SOL": "SOLUSDT"}
SIZES = [1, 2, 3, 4, 6]
P_DAYS = 60
HORIZONS = (30, 60, 120, 250)
CRYPTO_COST = 0.0020                 # 10 bp a side, doubled
FIN_RATES = (0.0, 0.10, 0.25)
FIN_HEAD = 0.10
CAL_START = "2019-09-01"
SEARCH = ("2019-09-01", "2020-12-31")
HELD_START = "2021-01-04"
BAR = {"P60": 0.25, "fail_daily": 0.20}
HIST = CM.VOL_DAYS + 1               # closes coin_weight needs


# ---------------------------------------------------------------- crypto data
def load_closes():
    """{coin: Series of Binance spot daily closes (UTC date index)}: study 28's early file + main file."""
    out = {}
    for c in COINS:
        parts = [pd.read_csv(LAB / "study28" / "binance" / f"{c}{s}.csv", parse_dates=["date"]) for s in ("_early", "")
                 if (LAB / "study28" / "binance" / f"{c}{s}.csv").exists()]
        df = pd.concat(parts).drop_duplicates("date", keep="last").set_index("date").sort_index()
        out[c] = df["spot"].astype(float)
    return out


def load_klines(coin):
    """Daily OHLC from the Binance public monthly kline zips (no header; open time in ms, or us from 2025)."""
    rows = []
    for z in sorted((LAB / "study35" / "klines").glob(f"{COINS[coin]}-1d-*.zip")):
        with zipfile.ZipFile(z) as zf:
            raw = zf.read(zf.namelist()[0]).decode()
        df = pd.read_csv(io.StringIO(raw), header=None, usecols=[0, 1, 2, 3, 4])
        df = df[pd.to_numeric(df[0], errors="coerce").notna()].astype(float)
        rows.append(df)
    df = pd.concat(rows)
    t = df[0].where(df[0] < 1e14, df[0] / 1000)
    df.index = pd.to_datetime(t, unit="ms").dt.normalize()
    df.columns = ["t", "open", "high", "low", "close"]
    return df[~df.index.duplicated()].sort_index()[["open", "high", "low", "close"]]


# ---------------------------------------------------------------- crypto sleeve (pure, tested)
def crypto_weights(closes: pd.DataFrame) -> pd.DataFrame:
    """closes: UTC days x coins (NaN before a coin lists). Weight held during day t = crypto_mom_paper.coin_weight on the closes up to
    and including day t-1 (the 00:00 UTC run). /3 per coin always: a coin without history simply gets 0."""
    w = pd.DataFrame(0.0, index=closes.index, columns=closes.columns)
    for c in closes.columns:
        x = closes[c].to_numpy()
        for t in range(1, len(x)):
            h = x[max(0, t - HIST):t]
            h = h[~np.isnan(h)]
            w.iat[t, w.columns.get_loc(c)] = CM.coin_weight(list(h))[0] if len(h) >= HIST else 0.0
    return w


def crypto_paths(closes, lows, w, cost=CRYPTO_COST, fin=FIN_HEAD):
    """Per UTC day (final, low) of the crypto sleeve at live size. Turnover is measured against the drifted weights of the previous
    day; costs are paid at 00:00 (before the day's worst moment) and financing is charged on the day's held weight."""
    c, lo, W = closes.to_numpy(), lows.to_numpy(), w.to_numpy()
    prev = np.vstack([np.full(c.shape[1], np.nan), c[:-1]])
    r = np.nan_to_num(c / prev - 1)
    dl = np.minimum(np.nan_to_num(lo / prev - 1), 0.0)
    drift = np.vstack([np.zeros(c.shape[1]), W[:-1] * (1 + r[:-1])])
    turn = np.abs(W - drift).sum(axis=1)
    charge = cost * turn + fin / 365 * W.sum(axis=1)
    final = (W * r).sum(axis=1) - charge
    low = day_low(np.zeros(len(final)), np.minimum((W * dl).sum(axis=1), 0.0) - charge)
    return final, np.minimum(low, final)


def day_low(noise_low, crypto_low):
    """The book's worst moment of a day: the sleeves' lows added (conservative: never better than the true combined low)."""
    return np.asarray(noise_low, float) + np.asarray(crypto_low, float)


def combine(noise, crypto):
    final = noise["final"] + crypto["final"]
    return {"final": final, "low": np.minimum(day_low(noise["low"], crypto["low"]), final)}


# ---------------------------------------------------------------- FTMO replay
def summarize(res):
    n = len(res)
    ok = [d for r, d in res if r == "passed"]
    out = {"attempts": n, **{f"P{h}": sum(d <= h for d in ok) / n for h in HORIZONS}}
    out.update(median_days=float(np.median(ok)) if ok else None, fail_daily=sum(r == "failed (daily loss)" for r, _ in res) / n,
               fail_max=sum(r == "failed (max loss)" for r, _ in res) / n, unfinished=sum(r == "unfinished" for r, _ in res) / n)
    return out


def choose_and_hold(arm, cal):
    """Size by the pre-registered rule on the search starts (series cut at the search end, as Study 24), then held-out at every size."""
    first = int(cal.searchsorted(pd.Timestamp(SEARCH[0])))
    s_end = int(cal.searchsorted(pd.Timestamp(SEARCH[1]), "right"))
    size, sc = S24.best_size(arm, s_end, first)
    h0 = int(cal.searchsorted(pd.Timestamp(HELD_START)))
    starts = range(h0, len(cal) - P_DAYS)
    held = {z: summarize(S24.replay(arm["final"], arm["low"], starts, z)) for z in SIZES}
    return {"chosen_size": size, "search_P60_by_size": sc, "search_starts": [str(cal[first].date()), str(cal[s_end - P_DAYS - 1].date())],
            "held_starts": [str(cal[h0].date()), str(cal[starts[-1]].date())], "held": held[size], "held_all_sizes_NOT_USED_FOR_CHOICE": held}


# ---------------------------------------------------------------- driver
def build():
    intraday_data.DIR = LAB / "intraday"           # read-only main cache (the worktree has no minute bars)
    Ds = {s: D24.load_days(s) for s in ("SPY", "QQQ")}
    nyse = Ds["SPY"].dates
    assert Ds["QQQ"].dates.equals(nyse)
    closes = pd.DataFrame(load_closes())
    kl = {c: load_klines(c) for c in COINS}
    end = min(nyse[-1], closes.index[-1], *(k.index[-1] for k in kl.values()))
    cal = pd.date_range(CAL_START, end, freq="D")
    nt = {s: D24.r1_trades(Ds[s]) for s in Ds}
    sp = {s: S24.paths2(Ds[s], nt[s], cal) for s in Ds}
    noise = {"final": 0.5 * (sp["SPY"][0] + sp["QQQ"][0]), "low": 0.5 * (sp["SPY"][1] + sp["QQQ"][1])}
    udays = pd.date_range(closes.index[0], end, freq="D")
    cl = closes.reindex(udays)                       # study-28 closes: one row per UTC day (NaN before a coin lists)
    lows = pd.DataFrame({c: kl[c]["low"] for c in COINS}).reindex(udays)
    kcl = pd.DataFrame({c: kl[c]["close"] for c in COINS}).reindex(udays)
    in_cal = udays >= cal[0]
    gaps = {c: int((cl[c].notna() & lows[c].isna())[in_cal].sum()) for c in COINS}
    lows = lows.fillna(cl)                          # a missing kline day: the close stands in for the low (counted in `gaps`)
    w = crypto_weights(cl)
    crypto = {}
    for f in FIN_RATES:
        fin, low = crypto_paths(cl, lows, w, CRYPTO_COST, f)
        crypto[f] = {"final": fin[in_cal], "low": low[in_cal]}
    w, cl, kcl = w[in_cal], cl[in_cal], kcl[in_cal]
    rel = (kcl / cl - 1).abs()
    meta = {"calendar": [str(cal[0].date()), str(cal[-1].date())], "days": len(cal), "nyse_sessions_in_cal": int(cal.isin(nyse).sum()),
            "kline_gaps_filled_with_close": gaps, "kline_vs_study28_close_max_rel_diff": {c: float(rel[c].max()) for c in COINS},
            "sol_first_close": str(closes["SOL"].first_valid_index().date()),
            "sol_first_nonzero_weight": str(w["SOL"][w["SOL"] > 0].index[0].date()) if (w["SOL"] > 0).any() else None,
            "mean_crypto_weight_held": float(w.sum(axis=1)[cal >= pd.Timestamp(HELD_START)].mean())}
    return cal, noise, crypto, meta, Ds, nt


def study():
    cal, noise, crypto, meta, Ds, nt = build()
    arms = {"book": combine(noise, crypto[FIN_HEAD]), "noise": noise, "crypto": crypto[FIN_HEAD]}
    R = {"generated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
         "prereg": "BacktestVault/Studies/Study 35 - FTMO odds of the live Intraday book.md", "meta": meta,
         "arms": {k: choose_and_hold(a, cal) for k, a in arms.items()}}
    h0 = int(cal.searchsorted(pd.Timestamp(HELD_START)))
    starts = range(h0, len(cal) - P_DAYS)
    sens = {}
    for f in FIN_RATES:
        for k, a in (("book", combine(noise, crypto[f])), ("crypto", crypto[f])):
            z = R["arms"][k]["chosen_size"]
            sens[f"{k}_fin{int(f * 100)}"] = {"size": z, **summarize(S24.replay(a["final"], a["low"], starts, z))}
    R["financing_sensitivity_at_headline_size"] = sens
    b, n = R["arms"]["book"]["held"], R["arms"]["noise"]["held"]
    R["pass_bar"] = {"book_P60": b["P60"], "noise_P60": n["P60"], "book_fail_daily": b["fail_daily"],
                     "P60_ge_25": b["P60"] >= BAR["P60"], "beats_noise": b["P60"] > n["P60"], "fail_daily_le_20": b["fail_daily"] <= BAR["fail_daily"]}
    R["pass_bar"]["met"] = bool(R["pass_bar"]["P60_ge_25"] and R["pass_bar"]["beats_noise"] and R["pass_bar"]["fail_daily_le_20"])
    import study35_stop as ST
    C = ST.correction(cal, Ds, nt, noise, crypto[FIN_HEAD], summarize, SIZES, SEARCH, HELD_START, P_DAYS)
    b, n = C["book"]["held"], C["noise"]["held"]
    C["pass_bar"] = {"book_P60": b["P60"], "noise_P60": n["P60"], "book_fail_daily": b["fail_daily"], "P60_ge_25": b["P60"] >= BAR["P60"],
                     "beats_noise": b["P60"] > n["P60"], "fail_daily_le_20": b["fail_daily"] <= BAR["fail_daily"]}
    C["pass_bar"]["met"] = bool(C["pass_bar"]["P60_ge_25"] and C["pass_bar"]["beats_noise"] and C["pass_bar"]["fail_daily_le_20"])
    C["note"] = (f"live_noise DAILY_STOP {ST.DAILY_STOP} and KILL_DD {ST.KILL_DD} at the live run times; see src/study35_stop.py. "
                 "The pre-registered result above stays the pre-registered result.")
    R["correction_live_daily_stop"] = C
    return R


def pct(x):
    return "n/a" if x is None else f"{100 * x:.1f}%"


def days(x):
    return "n/a" if x is None else f"{x:.0f}"


def row(name, z, s):
    return (f"| {name} | {z} | {pct(s['P30'])} | {pct(s['P60'])} | {pct(s['P120'])} | {pct(s['P250'])} | "
            f"{days(s['median_days'])} | {pct(s['fail_daily'])} | {pct(s['fail_max'])} | {pct(s['unfinished'])} |")


HDR = ["| arm | size L | P30 | P60 | P120 | P250 | median days | fail daily | fail max | unfinished |", "|---|---|---|---|---|---|---|---|---|---|"]


def markdown(R):
    A, pb, m = R["arms"], R["pass_bar"], R["meta"]
    L = ["# Study 35: FTMO 2-Step odds of the live Intraday book", "",
         f"Generated {R['generated']} by `src/study35_ftmo_book.py` (pre-registration: `{R['prereg']}`). Research only.", "",
         "## Verdict", "",
         f"**Pass bar {'MET' if pb['met'] else 'NOT met'}.** Book held-out P60 {pct(pb['book_P60'])} (bar >= 25%: {pb['P60_ge_25']}), "
         f"noise alone {pct(pb['noise_P60'])} (book higher: {pb['beats_noise']}), book fail-daily {pct(pb['book_fail_daily'])} (bar <= 20%: "
         f"{pb['fail_daily_le_20']}).", "",
         f"## Held-out (start days {A['book']['held_starts'][0]} to {A['book']['held_starts'][1]}), each arm at its search-chosen size, "
         "crypto financing 10%/yr, 2x costs", "", *HDR]
    L += [row(k, A[k]["chosen_size"], A[k]["held"]) for k in ("book", "noise", "crypto")]
    L += ["", "Days are calendar days (all arms on one daily calendar). Start days overlap: these are not the odds of one paid attempt.", "",
          f"## Size choice (search starts {A['book']['search_starts'][0]} to {A['book']['search_starts'][1]}, P60 by size)", "",
          "| arm | " + " | ".join(f"L={z}" for z in SIZES) + " | chosen |", "|---|" + "---|" * (len(SIZES) + 1)]
    L += [f"| {k} | " + " | ".join(pct(A[k]["search_P60_by_size"][z]) for z in SIZES) + f" | {A[k]['chosen_size']} |" for k in A]
    L += ["", "## Crypto financing sensitivity (held-out, at the headline's chosen size)", "", *HDR]
    L += [row(k, v["size"], v) for k, v in R["financing_sensitivity_at_headline_size"].items()]
    L += ["", "## All sizes on held-out (transparency only: NOT used for the choice)", "", *HDR]
    L += [row(f"{k}", z, s) for k in A for z, s in A[k]["held_all_sizes_NOT_USED_FOR_CHOICE"].items()]
    L += ["", "## Data and approximations", "",
          f"- Calendar {m['calendar'][0]} to {m['calendar'][1]} ({m['days']} days, {m['nyse_sessions_in_cal']} NYSE sessions); held-out starts end "
          f"{P_DAYS} days before the data end so P60 is always observable (Study 24 convention); later outcomes are censored as unfinished.",
          "- FTMO's day runs midnight to midnight CE(S)T; here crypto uses the UTC day and the noise band its NY session inside that UTC day.",
          "- Lows add across sleeves and coins (conservative). Crypto costs and financing come off the day's low as well as its close.",
          f"- SOL closes start {m['sol_first_close']}; the /3 per-coin weights apply always (SOL weight 0 until it has 61 closes, first "
          f"long {m['sol_first_nonzero_weight']}).",
          "- Crypto rebalances every day to target (the live 2% no-trade band is not modelled: slightly more cost than live).",
          "- The live noise band's 3% daily stop and 12% kill switch are not modelled (as in Study 24).",
          f"- Kline gaps filled with the close: {m['kline_gaps_filled_with_close']}; kline close vs study-28 close max rel. diff: "
          f"{ {k: round(v, 5) for k, v in m['kline_vs_study28_close_max_rel_diff'].items()} }.",
          f"- Mean crypto weight held on the held-out window at L=1: {pct(m['mean_crypto_weight_held'])} of equity."]
    C = R["correction_live_daily_stop"]
    cp = C["pass_bar"]
    L += ["", "## Correction: live daily stop included (missed in the first run)", "",
          "Added after the first run at the coordinator's request; the tables above remain the pre-registered result. The noise band's "
          "live risk stops (src/live_noise.py: 3% daily stop vs the day's starting equity, 12% kill switch vs peak, both on ACCOUNT equity "
          "= noise + crypto at size L) are checked at each live run (10:00..15:00 hourly and 15:55 NY); a stop flattens the noise band at "
          "the next minute's open and ends its trading for the day (kill: for the rest of the phase). Crypto is never stopped; its value "
          "at a check is approximated pro rata from its daily close-to-close P&L. Between checks the day's low counts fully. "
          "Same procedure: size on the search starts by P60 (ties smaller), held-out report, crypto financing 10%/yr.", "",
          f"**Pass bar {'MET' if cp['met'] else 'NOT met'}** with the stop: book P60 {pct(cp['book_P60'])} (>= 25%: {cp['P60_ge_25']}), "
          f"noise alone {pct(cp['noise_P60'])} (book higher: {cp['beats_noise']}), book fail-daily {pct(cp['book_fail_daily'])} "
          f"(<= 20%: {cp['fail_daily_le_20']}).", "", *HDR]
    L += [row(k + " (live stop)", C[k]["chosen_size"], C[k]["held"]) for k in ("book", "noise")]
    L += ["", "| arm | " + " | ".join(f"search P60 L={z}" for z in SIZES) + " | chosen | held-out stop events at chosen size |",
          "|---|" + "---|" * (len(SIZES) + 2)]
    L += [f"| {k} | " + " | ".join(pct(C[k]["search_P60_by_size"][z]) for z in SIZES) + f" | {C[k]['chosen_size']} | "
          f"{C[k]['held_stop_events_at_chosen']} |" for k in ("book", "noise")]
    L += ["", "All sizes on held-out with the stop (NOT used for the choice):", "", *HDR]
    L += [row(k + " (live stop)", z, s) for k in ("book", "noise") for z, s in C[k]["held_all_sizes_NOT_USED_FOR_CHOICE"].items()]
    L += ["", "Stop events (count over all held-out replays, by size): " +
          "; ".join(f"{k} L={z}: {e}" for k in ("book", "noise") for z, e in C[k]["held_stop_events_by_size"].items())]
    return "\n".join(L) + "\n"


def main():
    R = study()
    OUT_JSON.write_text(json.dumps(R, indent=1, default=float))
    OUT_MD.write_text(markdown(R))
    print(OUT_MD.read_text())


if __name__ == "__main__":
    main()
