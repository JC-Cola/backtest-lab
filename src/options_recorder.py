"""Options-quote recorder (live data accumulation, NO orders; read-only Alpaca market data).

Alpaca opened extended-hours options trading: Early Morning session 07:30-09:25 ET (single stocks also 16:00-16:15; SPY/QQQ trade
regular hours until 16:15). The historical options API has bars, trades, latest quotes and snapshots/chain but NO historical quotes,
so spreads can only be captured live. Each `--once` run snapshots the SPY and QQQ option chains (2 nearest expirations, calls and
puts within +-3% of the underlying, at most 40 contracts per symbol and expiry, the closest to the money first):

  * every contract -> data/options/<YYYY-MM-DD>.csv.gz (one file per New York date, appended per snapshot, see COLS; `feed` is the
    options feed name, "indicative" on the free plan: indicative quotes are NOT executable OPRA quotes)
  * one summary row per underlying/expiry/type -> agent_memory/options_spreads.csv (see SUMMARY_HEADER)

Half-spread = (ask - bid) / 2, in $ and in bp of the mid. A quote counts as two-sided when 0 < bid <= ask; one-sided, zero or crossed
quotes stay in the contract rows (blank spread) but are excluded from the medians. Session: early_morning 07:30 <= NY < 09:25,
regular 09:30 <= NY < 16:00, else other. Closed days (weekend / NYSE holiday) log and exit 0 without writing. Idempotent: a
(snapshot minute, contract) already in the day's file is not written again, a summary row already present is not repeated.
Partial failures record what worked; every symbol failing (no keys, API down) exits 1.

`--bars YYYY-MM-DD`: 1-minute option BARS 07:30-09:30 ET of the contracts seen in that day's early_morning snapshots ->
data/options/bars_<date>.csv.gz (trade activity of the early session); an existing file is left alone.

    cd src && python options_recorder.py --once
    cd src && python options_recorder.py --bars 2026-12-08
"""
from __future__ import annotations

import argparse
import csv
import gzip
import re
import statistics
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "options"
SPREADS = ROOT / "agent_memory" / "options_spreads.csv"
NY = ZoneInfo("America/New_York")
SYMBOLS = ["SPY", "QQQ"]
BAND, N_EXPIRIES, CAP, EXPIRY_LOOKAHEAD_DAYS, BARS_CHUNK, RETRIES = 0.03, 2, 40, 10, 50, 3
FEED = "indicative"
COLS = ["snapshot_utc", "snapshot_ny", "session", "underlying", "underlying_price", "contract", "expiry", "type", "strike",
        "moneyness_pct", "bid", "ask", "bid_size", "ask_size", "mid", "half_spread_bp", "half_spread_usd", "quote_time_utc",
        "quote_age_s", "trade_price", "trade_time_utc", "iv", "delta", "gamma", "theta", "vega", "rho", "feed"]
SUMMARY_HEADER = ["date", "time_ny", "session", "underlying", "expiry", "type", "n_contracts", "median_half_spread_bp",
                  "median_half_spread_usd", "median_quote_age_s", "n_with_two_sided_quote", "feed"]
BAR_COLS = ["open", "high", "low", "close", "volume", "trade_count", "vwap"]
OCC = re.compile(r"^([A-Z0-9]{1,6})(\d{6})([CP])(\d{8})$")


class RecorderError(RuntimeError):
    pass


# ------------------------------------------------------------------ calendar and labels (pure)
def _holidays() -> set:
    import calendar_util
    return set(calendar_util.nyse_holidays().date)


def is_trading_day(d: date, holidays=None) -> bool:
    return d.weekday() < 5 and d not in (_holidays() if holidays is None else holidays)


def session_label(t: datetime) -> str:
    """early_morning 07:30 <= NY < 09:25, regular 09:30 <= NY < 16:00, else other. t must be tz-aware."""
    m = t.astimezone(NY)
    x = m.hour * 60 + m.minute
    return "early_morning" if 7 * 60 + 30 <= x < 9 * 60 + 25 else "regular" if 9 * 60 + 30 <= x < 16 * 60 else "other"


def parse_occ(sym: str):
    """(root, expiry date, 'call'|'put', strike) of an OCC option symbol, None when it does not parse."""
    m = OCC.match(sym)
    if not m:
        return None
    root, ymd, cp, k = m.groups()
    try:
        exp = date(2000 + int(ymd[:2]), int(ymd[2:4]), int(ymd[4:]))
    except ValueError:
        return None
    return root, exp, "call" if cp == "C" else "put", int(k) / 1000


def two_sided(bid, ask) -> bool:
    try:
        return float(bid) > 0 and float(ask) > 0 and float(ask) >= float(bid)
    except (TypeError, ValueError):
        return False


def spread_of(bid, ask):
    """(mid, half-spread bp of mid, half-spread $) for a two-sided quote, else None."""
    if not two_sided(bid, ask):
        return None
    bid, ask = float(bid), float(ask)
    mid = (bid + ask) / 2
    return mid, (ask - bid) / 2 / mid * 1e4, (ask - bid) / 2


def select_contracts(chain: dict, under: float, today: date, n_exp=N_EXPIRIES, cap=CAP, band=BAND) -> list:
    """[(contract symbol, snapshot, expiry, type, strike)] of the n_exp nearest expirations (>= today) with strike within +-band of
    the underlying; per expiry at most `cap` contracts, closest to the money first."""
    parsed = []
    for sym, snap in chain.items():
        p = parse_occ(sym)
        if p and p[1] >= today and abs(p[3] / under - 1) <= band + 1e-9:    # epsilon: 103/100 - 1 is 0.0300000000000000027
            parsed.append((sym, snap, p[1], p[2], p[3]))
    exps = sorted({r[2] for r in parsed})[:n_exp]
    out = []
    for e in exps:
        rows = sorted((r for r in parsed if r[2] == e), key=lambda r: (abs(r[4] - under), r[3], r[0]))
        out.extend(rows[:cap])
    return out


def _f(x, nd=6):
    return "" if x is None else f"{float(x):.{nd}f}".rstrip("0").rstrip(".")


def _iso(t):
    if t is None:
        return ""
    t = pd.Timestamp(t)
    t = t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")
    return t.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def contract_row(now: datetime, sym: str, under: str, under_px: float, snap, expiry: date, typ: str, strike: float, feed: str) -> dict:
    q, tr, g = getattr(snap, "latest_quote", None), getattr(snap, "latest_trade", None), getattr(snap, "greeks", None)
    bid, ask = (q.bid_price, q.ask_price) if q else (None, None)
    sp = spread_of(bid, ask)
    qt = pd.Timestamp(q.timestamp) if q is not None and q.timestamp is not None else None
    if qt is not None and qt.tzinfo is None:
        qt = qt.tz_localize("UTC")
    age = None if qt is None else max((pd.Timestamp(now) - qt).total_seconds(), 0.0)
    return {"snapshot_utc": _iso(now), "snapshot_ny": now.astimezone(NY).strftime("%Y-%m-%dT%H:%M:%S"), "session": session_label(now),
            "underlying": under, "underlying_price": _f(under_px), "contract": sym, "expiry": str(expiry), "type": typ,
            "strike": _f(strike), "moneyness_pct": _f((strike / under_px - 1) * 100, 4),
            "bid": _f(bid), "ask": _f(ask), "bid_size": _f(getattr(q, "bid_size", None)), "ask_size": _f(getattr(q, "ask_size", None)),
            "mid": "" if sp is None else _f(sp[0]), "half_spread_bp": "" if sp is None else _f(sp[1], 3),
            "half_spread_usd": "" if sp is None else _f(sp[2]), "quote_time_utc": _iso(qt),
            "quote_age_s": "" if age is None else _f(age, 1), "trade_price": _f(getattr(tr, "price", None)),
            "trade_time_utc": _iso(getattr(tr, "timestamp", None)), "iv": _f(getattr(snap, "implied_volatility", None)),
            "delta": _f(getattr(g, "delta", None)), "gamma": _f(getattr(g, "gamma", None)), "theta": _f(getattr(g, "theta", None)),
            "vega": _f(getattr(g, "vega", None)), "rho": _f(getattr(g, "rho", None)), "feed": feed}


def summarize(rows: list[dict], now: datetime) -> list[dict]:
    """One summary row per underlying/expiry/type of one snapshot's contract rows (medians over the two-sided quotes)."""
    groups: dict = {}
    for r in rows:
        groups.setdefault((r["underlying"], r["expiry"], r["type"]), []).append(r)
    out = []
    for (u, e, t), rs in sorted(groups.items()):
        ok = [r for r in rs if r["half_spread_bp"] != ""]
        ages = [float(r["quote_age_s"]) for r in rs if r["quote_age_s"] != ""]
        med = lambda col: "" if not ok else _f(statistics.median(float(r[col]) for r in ok), 4 if col == "half_spread_usd" else 3)
        out.append({"date": str(now.astimezone(NY).date()), "time_ny": now.astimezone(NY).strftime("%H:%M"), "session": session_label(now),
                    "underlying": u, "expiry": e, "type": t, "n_contracts": len(rs), "median_half_spread_bp": med("half_spread_bp"),
                    "median_half_spread_usd": med("half_spread_usd"),
                    "median_quote_age_s": _f(statistics.median(ages), 1) if ages else "", "n_with_two_sided_quote": len(ok), "feed": rs[0]["feed"]})
    return out


# ------------------------------------------------------------------ data access (clients injected for tests)
def make_clients():
    import alpaca_keys
    from alpaca.data.historical import OptionHistoricalDataClient, StockHistoricalDataClient
    k, s = alpaca_keys.data_keys()
    if not (k and s):
        raise RecorderError("no Alpaca data keys in the environment (ALPACA_INTRADAY_API_KEY / ALPACA_INTRADAY_SECRET_KEY)")
    return StockHistoricalDataClient(k, s), OptionHistoricalDataClient(k, s)


def _retry(fn, what: str, sleep=time.sleep):
    last = None
    for k in range(RETRIES):
        try:
            return fn()
        except Exception as ex:                                  # network / rate limit / API error: retry, then give up on this piece
            last = ex
            sleep(2 ** k)
    raise RecorderError(f"{what}: {type(last).__name__}")


def underlying_price(stock_client, sym: str, sleep=time.sleep) -> float:
    """Latest IEX trade price of the underlying, else the latest IEX quote mid."""
    from alpaca.data.enums import DataFeed
    from alpaca.data.requests import StockLatestQuoteRequest, StockLatestTradeRequest
    try:
        t = _retry(lambda: stock_client.get_stock_latest_trade(StockLatestTradeRequest(symbol_or_symbols=sym, feed=DataFeed.IEX)),
                   f"latest trade {sym}", sleep)[sym]
        if t is not None and float(t.price) > 0:
            return float(t.price)
    except (RecorderError, KeyError):
        pass
    q = _retry(lambda: stock_client.get_stock_latest_quote(StockLatestQuoteRequest(symbol_or_symbols=sym, feed=DataFeed.IEX)),
               f"latest quote {sym}", sleep)[sym]
    if not two_sided(q.bid_price, q.ask_price):
        raise RecorderError(f"no usable underlying price for {sym}")
    return (float(q.bid_price) + float(q.ask_price)) / 2


def fetch_chain(option_client, sym: str, under: float, today: date, sleep=time.sleep) -> dict:
    """{contract symbol: OptionsSnapshot} of strikes within +-BAND of `under`, expirations today..today+EXPIRY_LOOKAHEAD_DAYS."""
    from alpaca.data.enums import OptionsFeed
    from alpaca.data.requests import OptionChainRequest
    req = OptionChainRequest(underlying_symbol=sym, feed=OptionsFeed.INDICATIVE, strike_price_gte=under * (1 - BAND),
                             strike_price_lte=under * (1 + BAND), expiration_date_gte=today,
                             expiration_date_lte=today + timedelta(days=EXPIRY_LOOKAHEAD_DAYS))
    return _retry(lambda: option_client.get_option_chain(req), f"option chain {sym}", sleep) or {}


# ------------------------------------------------------------------ recording
def _day_path(d: date, root: Path) -> Path:
    return root / f"{d}.csv.gz"


def seen_keys(path: Path) -> set:
    """{(snapshot minute, contract)} already in the day's file."""
    if not path.exists():
        return set()
    with gzip.open(path, "rt", newline="") as f:
        return {(r["snapshot_utc"][:16], r["contract"]) for r in csv.DictReader(f)}


def append_contracts(rows: list[dict], path: Path) -> int:
    seen = seen_keys(path)
    new = [r for r in rows if (r["snapshot_utc"][:16], r["contract"]) not in seen]
    if new:
        path.parent.mkdir(parents=True, exist_ok=True)
        fresh = not path.exists()
        with gzip.open(path, "at", newline="") as f:
            w = csv.DictWriter(f, fieldnames=COLS)
            if fresh:
                w.writeheader()
            w.writerows(new)
    return len(new)


def append_summary(rows: list[dict], path: Path = SPREADS) -> int:
    have = set()
    if path.exists():
        with open(path, newline="") as f:
            have = {(r["date"], r["time_ny"], r["underlying"], r["expiry"], r["type"]) for r in csv.DictReader(f)}
    new = [r for r in rows if (r["date"], r["time_ny"], r["underlying"], r["expiry"], r["type"]) not in have]
    if new:
        path.parent.mkdir(parents=True, exist_ok=True)
        fresh = not path.exists() or path.stat().st_size == 0
        with open(path, "a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=SUMMARY_HEADER)
            if fresh:
                w.writeheader()
            w.writerows(new)
    return len(new)


def run(clients=None, now: datetime | None = None, symbols=SYMBOLS, spreads: Path = SPREADS, data: Path = DATA, sleep=time.sleep,
        holidays=None) -> dict:
    """One snapshot of every symbol. Raises RecorderError when every symbol failed."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    today = now.astimezone(NY).date()
    if not is_trading_day(today, holidays):
        return {"status": "market closed (weekend/holiday): nothing recorded"}
    stock, opt = clients or make_clients()
    rows, failed, out = [], 0, {}
    for sym in symbols:
        try:
            px = underlying_price(stock, sym, sleep)
            chosen = select_contracts(fetch_chain(opt, sym, px, today, sleep), px, today)
        except RecorderError as ex:
            print(f"  {sym}: {ex}", flush=True)
            failed += 1
            continue
        got = [contract_row(now, c, sym, px, s, e, t, k, FEED) for c, s, e, t, k in chosen]
        rows += got
        out[sym] = {"underlying_price": px, "contracts": len(got)}
        print(f"{now:%Y-%m-%d %H:%M}Z {sym}: {out[sym]}", flush=True)
    if failed == len(symbols):
        raise RecorderError("every symbol failed (keys, plan or network): nothing recorded")
    if not rows:
        return {"status": "no contracts in range"} | out
    n = append_contracts(rows, _day_path(today, data))
    if n:
        append_summary(summarize(rows, now), spreads)
    return {"status": "recorded" if n else "duplicate snapshot, nothing new", "rows_written": n} | out


# ------------------------------------------------------------------ bars mode
def early_contracts(d: date, data: Path = DATA) -> list:
    path = _day_path(d, data)
    if not path.exists():
        return []
    with gzip.open(path, "rt", newline="") as f:
        return sorted({r["contract"] for r in csv.DictReader(f) if r["session"] == "early_morning"})


def fetch_option_bars(option_client, symbols: list, start: datetime, end: datetime, sleep=time.sleep) -> pd.DataFrame:
    from alpaca.data.requests import OptionBarsRequest
    from alpaca.data.timeframe import TimeFrame
    req = OptionBarsRequest(symbol_or_symbols=symbols, timeframe=TimeFrame.Minute, start=start, end=end)
    df = _retry(lambda: option_client.get_option_bars(req).df, f"option bars x{len(symbols)}", sleep)
    if df is None or len(df) == 0:
        return pd.DataFrame(columns=["symbol"] + BAR_COLS, index=pd.DatetimeIndex([], tz="UTC", name="timestamp"))
    df = df.reset_index()
    df["timestamp"] = pd.DatetimeIndex(df["timestamp"]).tz_localize("UTC") if pd.DatetimeIndex(df["timestamp"]).tz is None \
        else pd.DatetimeIndex(df["timestamp"]).tz_convert("UTC")
    for c in BAR_COLS:
        if c not in df.columns:
            df[c] = float("nan")
    return df[["timestamp", "symbol"] + BAR_COLS].set_index("timestamp")


def run_bars(d: date, option_client=None, now: datetime | None = None, data: Path = DATA, sleep=time.sleep) -> dict:
    out = data / f"bars_{d}.csv.gz"
    if out.exists():
        return {"status": "already recorded"}
    syms = early_contracts(d, data)
    if not syms:
        return {"status": "no early_morning snapshots for that date, nothing recorded"}
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    start, end = datetime(d.year, d.month, d.day, 7, 30, tzinfo=NY), datetime(d.year, d.month, d.day, 9, 30, tzinfo=NY)
    if now < end:
        return {"status": "too early: the 07:30-09:30 ET window has not ended, nothing recorded"}
    option_client = option_client or make_clients()[1]
    frames, failed, chunks = [], 0, [syms[i:i + BARS_CHUNK] for i in range(0, len(syms), BARS_CHUNK)]
    for ch in chunks:
        try:
            frames.append(fetch_option_bars(option_client, ch, start.astimezone(timezone.utc), end.astimezone(timezone.utc), sleep))
        except RecorderError as ex:
            print(f"  bars: {ex}", flush=True)
            failed += 1
    if failed == len(chunks):
        raise RecorderError(f"every bars request failed for {d}: nothing recorded")
    df = pd.concat(frames).reset_index().sort_values(["timestamp", "symbol"]).set_index("timestamp")
    df = df.reset_index().drop_duplicates(["timestamp", "symbol"]).set_index("timestamp")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    with gzip.open(tmp, "wt", newline="") as f:
        df.rename(columns={"open": "o", "high": "h", "low": "l", "close": "c", "volume": "v"}).to_csv(
            f, index_label="timestamp", date_format="%Y-%m-%dT%H:%M:%SZ")
    tmp.replace(out)
    return {"status": "recorded", "contracts": len(syms), "bars": len(df), "failed_chunks": failed}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--once", action="store_true", help="one options snapshot of SPY and QQQ")
    g.add_argument("--bars", metavar="YYYY-MM-DD", help="1-minute option bars 07:30-09:30 ET of that day's early_morning contracts")
    a = ap.parse_args(argv)
    try:
        res = run() if a.once else run_bars(date.fromisoformat(a.bars))
    except Exception as ex:
        print(f"options_recorder FAILED: {type(ex).__name__}: {ex}", file=sys.stderr)
        return 1
    print(res.get("status"), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
