"""Study 39: London first-candle retrace on BTCUSDT 1-minute bars, 2018-2020. Pre-registered.

Data: Binance monthly zips BTCUSDT-1m-YYYY-MM.zip in --data; nothing from 2021 on. No forward fill.
Per weekday (London date), times Europe/London with DST:
- FC = bar starting 08:00. Missing -> skip the day (counted). close == open -> no trade.
- Both directions d = +1/-1 are simulated (for the luck check); the strategy takes d = sign(FC close - open).
- Entry: bars starting 08:01..08:14, first touch, one trade a day.
    mid: limit at (FC high + FC low)/2; buy fills when low <= limit at min(open, limit), sell mirrored.
    fvg: first gap over three consecutive minutes a, b, c with b at 08:00 or later (bull: c.low > a.high,
         edge c.low; bear: c.high < a.low, edge c.high). Only bars after c fill, at the edge, same logic.
- Stop: recent = min low / max high of the 15 minutes before the entry bar. asian = min low / max high
  from 00:00 UTC to 08:00 London, or the recent stop if that is further from entry.
  Stop not strictly on the losing side of entry -> no trade.
- Target = entry + d*3*risk. Entry bar: only the stop can hit. Later bars: open beyond stop (exit at open),
  touch stop, open beyond target or touch target (exit at target). Stop before target within a bar.
  Still open -> exit at the open of the 17:00 bar (or of the last bar before it if missing).
- gross = d*(exit/entry - 1); net = gross - 2c; net R = net / risk_frac; c = 0.0005 (1x), 0.0010 (2x).
Variants: {mid, fvg} x {recent, asian}.
Luck check: 2000 fixed-seed draws, a fair coin picks each eligible day's direction (no trade = 0);
statistic = mean daily gross return over eligible days; p = (1 + #draws >= actual)/2001.
Benjamini-Hochberg q over the four. Pass: p < 0.05, q < 0.10, mean net > 0 at 1x and 2x.
"""
import argparse
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

LONDON = ZoneInfo("Europe/London")
ENTRIES, STOPS = ("mid", "fvg"), ("recent", "asian")
VARIANTS = [(e, s) for e in ENTRIES for s in STOPS]
COSTS = {"1x": 0.0005, "2x": 0.0010}
DRAWS, SEED = 2000, 39
FIRST, LAST = date(2018, 1, 1), date(2020, 12, 31)


def load(folder):
    frames = []
    for year in range(FIRST.year, LAST.year + 1):
        for month in range(1, 13):
            path = Path(folder) / f"BTCUSDT-1m-{year}-{month:02d}.zip"
            frames.append(pd.read_csv(path, header=None, usecols=range(5)))
    df = pd.concat(frames, ignore_index=True)
    df.columns = ["open_time", "open", "high", "low", "close"]
    df.index = pd.to_datetime(df.pop("open_time"), unit="ms", utc=True).dt.floor("min")
    assert df.index.max() < pd.Timestamp("2021-01-01", tz="UTC"), "data from 2021 or later"
    return df[~df.index.duplicated()].sort_index()


def to_arrays(df):
    """(epoch minute, open, high, low, close) numpy arrays."""
    minute = ((df.index - pd.Timestamp(0, tz="UTC")) // pd.Timedelta(minutes=1)).to_numpy()
    return (minute,) + tuple(df[k].to_numpy(float) for k in ("open", "high", "low", "close"))


def day_times(day):
    """Epoch minutes of 08:00 London, 00:00 UTC and 17:00 London."""
    def minute(hour, tz):
        return int(datetime(day.year, day.month, day.day, hour, tzinfo=tz).timestamp()) // 60
    return minute(8, LONDON), minute(0, timezone.utc), minute(17, LONDON)


def find_entry(bars, T, fc, d, kind):
    """(bar index, price) of the first limit touch in 08:01..08:14, or None."""
    t, o, h, l, _ = bars
    after = T  # fills must be on bars strictly after this minute
    if kind == "mid":
        limit = (h[fc] + l[fc]) / 2
    else:
        for k in range(2, len(t)):
            a = k - 2
            if t[a] < T - 1 or t[k] > T + 13 or t[k] - t[a] != 2:
                continue
            if (l[k] > h[a]) if d > 0 else (h[k] < l[a]):
                limit, after = (l[k] if d > 0 else h[k]), t[k]
                break
        else:
            return None
    for i in range(np.searchsorted(t, after, "right"), np.searchsorted(t, T + 14, "right")):
        if d > 0 and l[i] <= limit:
            return i, min(o[i], limit)
        if d < 0 and h[i] >= limit:
            return i, max(o[i], limit)
    return None


def find_stop(bars, T, i, d, kind):
    t, _, h, l, _ = bars
    extreme, side = (np.min, l) if d > 0 else (np.max, h)
    recent = side[np.searchsorted(t, t[i] - 15):i]
    levels = [extreme(recent)] if len(recent) else []
    if kind == "asian":
        asian = side[:np.searchsorted(t, T)]  # the slice starts at 00:00 UTC
        if len(asian):
            levels.append(extreme(asian))
    return extreme(levels) if levels else None  # the one further out on the losing side


def find_exit(bars, E, i, d, entry, stop):
    """(minute, price, reason). d*price turns a sell into a buy."""
    t, o, h, l, c = bars
    target = entry + d * 3 * (d * (entry - stop))
    worst, best = (l, h) if d > 0 else (h, l)
    if d * (worst[i] - stop) <= 0:
        return t[i], stop, "stop"
    end = np.searchsorted(t, E)
    for j in range(i + 1, end):
        if d * (o[j] - stop) <= 0:
            return t[j], o[j], "stop"
        if d * (worst[j] - stop) <= 0:
            return t[j], stop, "stop"
        if d * (o[j] - target) >= 0 or d * (best[j] - target) >= 0:
            return t[j], target, "target"
    if end < len(t) and t[end] == E:
        return t[end], o[end], "time"
    last = end - 1
    return t[last], (o[last] if last > i else c[last]), "time"


def simulate_day(arrays, day):
    """None if the FC bar is missing, else (fc_sign, {(entry, stop, d): trade or None})."""
    T, U0, E = day_times(day)
    lo, hi = np.searchsorted(arrays[0], U0), np.searchsorted(arrays[0], E, "right")
    bars = tuple(x[lo:hi] for x in arrays)
    t, o, _, _, c = bars
    fc = np.searchsorted(t, T)
    if fc >= len(t) or t[fc] != T:
        return None
    trades = {}
    for d in (1, -1):
        for ekind in ENTRIES:
            hit = find_entry(bars, T, fc, d, ekind)
            for skind in STOPS:
                trades[ekind, skind, d] = None
                if hit is None:
                    continue
                i, entry = hit
                stop = find_stop(bars, T, i, d, skind)
                if stop is None or not d * (entry - stop) > 0:
                    continue
                when, price, reason = find_exit(bars, E, i, d, entry, stop)
                trades[ekind, skind, d] = {
                    "entry_min": int(t[i]), "entry": float(entry), "stop": float(stop),
                    "exit_min": int(when), "exit": float(price), "reason": reason,
                    "risk_frac": float(abs(entry - stop) / entry),
                    "gross": float(d * (price / entry - 1)),
                    "gross_r": float(d * (price - entry) / abs(entry - stop))}
    return int(np.sign(c[fc] - o[fc])), trades


def costed(trade):
    """Net return and net R at each cost level."""
    out = {}
    for name, c in COSTS.items():
        out[f"net_{name}"] = trade["gross"] - 2 * c
        out[f"net_r_{name}"] = out[f"net_{name}"] / trade["risk_frac"]
    return out


def sharpe(daily):
    sd = daily.std(ddof=1)
    return float(daily.mean() / sd * np.sqrt(260)) if sd > 0 else None


def summarize(days, sims, key):
    """Stats for one variant on the actual direction; days[k] goes with sims[k]."""
    picked = [(k, s[1].get(key + (s[0],))) for k, s in enumerate(sims) if s and s[0]]
    picked = [(k, t) for k, t in picked if t]
    out = {"trades": len(picked)}
    if not picked:
        return out
    col = lambda name: np.array([t[name] for _, t in picked])
    gross, risk = col("gross"), col("risk_frac")
    out.update(win_rate=float((gross > 0).mean()),
               **{f"share_{r}": float((col("reason") == r).mean()) for r in ("target", "stop", "time")},
               median_risk_pct=float(np.median(risk) * 100),
               median_minutes=float(np.median(col("exit_min") - col("entry_min"))),
               mean_gross_bp=float(gross.mean() * 1e4), mean_gross_r=float(col("gross_r").mean()))
    index = [k for k, _ in picked]
    years = np.array([days[k].year for k in index])
    for name, c in (("gross", 0.0), *COSTS.items()):
        ret = gross - 2 * c
        daily = np.zeros(len(days))
        daily[index] = ret
        out[f"sharpe_{name}"] = sharpe(daily)
        if name == "gross":
            continue
        out[f"mean_net_bp_{name}"] = float(ret.mean() * 1e4)
        out[f"mean_net_r_{name}"] = float((ret / risk).mean())
        out[f"by_year_net_bp_{name}"] = {int(y): float(ret[years == y].mean() * 1e4)
                                         for y in np.unique(years)}
    out["sum_net_1x"] = float((gross - 2 * COSTS["1x"]).sum())
    return out


def luck_check(sims, key, draws=DRAWS, seed=SEED):
    """(actual mean daily gross over eligible days, one-sided p)."""
    eligible = [s for s in sims if s and s[0]]
    if not eligible:
        return None, 1.0
    up, down = (np.array([(s[1][key + (d,)] or {}).get("gross", 0.0) for s in eligible])
                for d in (1, -1))
    actual = np.where(np.array([s[0] for s in eligible]) > 0, up, down).mean()
    flips = np.random.default_rng(seed).integers(0, 2, (draws, len(eligible))).astype(bool)
    stats = np.where(flips, up, down).mean(axis=1)
    return float(actual), float((1 + (stats >= actual).sum()) / (draws + 1))


def bh_q(pvalues):
    p = np.asarray(pvalues, float)
    order = np.argsort(p)
    ranked = p[order] * len(p) / np.arange(1, len(p) + 1)
    q = np.empty(len(p))
    q[order] = np.minimum(np.minimum.accumulate(ranked[::-1])[::-1], 1.0)
    return q


def run(arrays, first=FIRST, last=LAST):
    days = [first + timedelta(n) for n in range((last - first).days + 1)]
    days = [d for d in days if d.weekday() < 5]
    sims = [simulate_day(arrays, d) for d in days]
    variants = {}
    for key in VARIANTS:
        stats = summarize(days, sims, key)
        stats["mean_daily_gross"], stats["p"] = luck_check(sims, key)
        variants["_".join(key)] = stats
    for stats, q in zip(variants.values(), bh_q([v["p"] for v in variants.values()])):
        stats["q"] = float(q)
        stats["pass"] = bool(stats["p"] < 0.05 and q < 0.10 and stats.get("mean_net_bp_1x", 0) > 0
                             and stats.get("mean_net_bp_2x", 0) > 0)
    iso = lambda m: datetime.fromtimestamp(m * 60, timezone.utc).isoformat()
    records = [{"day": str(day), "entry_kind": e, "stop_kind": s, "d": d, "actual": d == sim[0],
                **t, **costed(t), "entry_time": iso(t["entry_min"]), "exit_time": iso(t["exit_min"])}
               for day, sim in zip(days, sims) if sim
               for (e, s, d), t in sim[1].items() if t]
    return {"weekdays": len(days), "skipped_missing_fc": sum(s is None for s in sims),
            "doji_fc": sum(bool(s) and s[0] == 0 for s in sims),
            "eligible_days": sum(bool(s) and s[0] != 0 for s in sims),
            "variants": variants, "trades": records}


def table(result):
    cols = [("n", "trades", "{:d}"), ("win", "win_rate", "{:.3f}"), ("tgt", "share_target", "{:.3f}"),
            ("stp", "share_stop", "{:.3f}"), ("time", "share_time", "{:.3f}"),
            ("risk%", "median_risk_pct", "{:.3f}"), ("mins", "median_minutes", "{:.0f}"),
            ("grossbp", "mean_gross_bp", "{:.2f}"), ("net1bp", "mean_net_bp_1x", "{:.2f}"),
            ("net2bp", "mean_net_bp_2x", "{:.2f}"), ("grossR", "mean_gross_r", "{:.3f}"),
            ("netR1", "mean_net_r_1x", "{:.3f}"), ("netR2", "mean_net_r_2x", "{:.3f}"),
            ("sum1", "sum_net_1x", "{:.3f}"), ("SRg", "sharpe_gross", "{:.2f}"),
            ("SR1", "sharpe_1x", "{:.2f}"), ("SR2", "sharpe_2x", "{:.2f}"),
            ("p", "p", "{:.4f}"), ("q", "q", "{:.4f}"), ("pass", "pass", "{}")]
    cell = lambda v, key, fmt: "-" if v.get(key) is None else fmt.format(v[key])
    frame = pd.DataFrame({name: {h: cell(v, k, f) for h, k, f in cols}
                          for name, v in result["variants"].items()})
    head = " ".join(f"{k}={result[k]}" for k in
                    ("weekdays", "skipped_missing_fc", "doji_fc", "eligible_days"))
    years = [f"{name} net bp by year {c}: " + " ".join(
                 f"{y}={x:.2f}" for y, x in v.get(f"by_year_net_bp_{c}", {}).items())
             for name, v in result["variants"].items() for c in COSTS]
    return "\n".join([head, frame.to_string()] + years)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    result = run(to_arrays(load(args.data)))
    Path(args.out).write_text(json.dumps(result, indent=1))
    print(table(result))


if __name__ == "__main__":
    main()
