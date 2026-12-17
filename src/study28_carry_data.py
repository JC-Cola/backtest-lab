"""Study 28 data: Binance daily spot and USD-M perp closes plus funding for a fixed coin list (data.binance.vision,
public monthly files). Cached under ~/backtest-lab/data/study28/binance/<SYM>.csv with columns
date, spot, perp, funding (funding = sum of that UTC day's 8-hourly rates)."""
from __future__ import annotations

import io
import sys
import time
import zipfile
from pathlib import Path

import pandas as pd
import requests

OUT = Path.home() / "backtest-lab" / "data" / "study28" / "binance"
COINS = ["BTC", "ETH", "SOL", "BNB", "XRP", "ADA", "DOGE", "LTC", "LINK", "DOT", "AVAX", "BCH"]
BASE = "https://data.binance.vision/data"
URL = {"spot": BASE + "/spot/monthly/klines/{s}/1d/{s}-1d-{m}.zip",
       "perp": BASE + "/futures/um/monthly/klines/{s}/1d/{s}-1d-{m}.zip",
       "funding": BASE + "/futures/um/monthly/fundingRate/{s}/{s}-fundingRate-{m}.zip"}


def get(sess, url):
    for a in range(4):
        try:
            r = sess.get(url, timeout=90)
        except requests.RequestException:
            time.sleep(30 * (a + 1))  # server is slow or throttling: back off, don't push harder
            continue
        if r.status_code == 200:
            with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                return z.read(z.namelist()[0]).decode()
        if r.status_code == 404:
            return None
        time.sleep(2 * (a + 1))
    return None


def parse_klines(txt):
    rows = [l.split(",") for l in txt.strip().splitlines() if l and l[0].isdigit()]
    t = pd.to_numeric(pd.Series([r[0] for r in rows]))
    unit = "us" if t.iloc[0] > 1e14 else "ms"
    return pd.Series([float(r[4]) for r in rows], index=pd.to_datetime(t, unit=unit).dt.normalize().values)


def parse_funding(txt):
    rows = [l.split(",") for l in txt.strip().splitlines() if l and l[0].isdigit()]
    t = pd.to_datetime(pd.to_numeric(pd.Series([r[0] for r in rows])), unit="ms")
    s = pd.Series([float(r[2]) for r in rows], index=t.values)
    return s.groupby(s.index.normalize()).sum()


def fetch(coin, months):
    s = coin + "USDT"
    sess = requests.Session()
    parts = {k: [] for k in URL}
    for m in months:
        for k, u in URL.items():
            txt = get(sess, u.format(s=s, m=m))
            if txt:
                parts[k].append(parse_funding(txt) if k == "funding" else parse_klines(txt))
            time.sleep(1.0)  # polite pacing
    df = pd.DataFrame({k: pd.concat(v) if v else pd.Series(dtype=float) for k, v in parts.items()})
    df = df[~df.index.duplicated()].sort_index()
    df.index.name = "date"
    df.to_csv(OUT / f"{coin}.csv")
    print(coin, len(df), df.dropna().index.min(), df.index.max(), flush=True)


def fetch_early_spot(coin, months):
    """Study 30: spot daily closes before the perp era (2018-01 to 2019-08), to <SYM>_early.csv (date, spot)."""
    s = coin + "USDT"
    sess = requests.Session()
    parts = []
    for m in months:
        txt = get(sess, URL["spot"].format(s=s, m=m))
        if txt:
            parts.append(parse_klines(txt))
        time.sleep(1.0)  # polite pacing
    sp = pd.concat(parts) if parts else pd.Series(dtype=float)
    df = pd.DataFrame({"spot": sp[~sp.index.duplicated()].sort_index()})
    df.index.name = "date"
    df.to_csv(OUT / f"{coin}_early.csv")
    print(coin, "early", len(df), flush=True)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    if sys.argv[1:2] == ["--early"]:
        early = [p.strftime("%Y-%m") for p in pd.period_range("2018-01", "2019-08", freq="M")]
        for c in sys.argv[2:] or COINS[:8]:
            if not (OUT / f"{c}_early.csv").exists():
                fetch_early_spot(c, early)
        sys.exit(0)
    months = [p.strftime("%Y-%m") for p in pd.period_range("2019-09", "2026-11", freq="M")]
    for c in sys.argv[1:] or COINS:
        if not (OUT / f"{c}.csv").exists():
            fetch(c, months)
