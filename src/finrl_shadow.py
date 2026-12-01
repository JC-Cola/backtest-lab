"""FinRL shadow account: a simulated $25,000 book run by the study-16 SAC agent, retrained every month on ALL data so far
(walk-forward, expanding window) and judged only on the months it never trained on. NO ORDERS are ever placed.

    cd src && python finrl_shadow.py                       # retrain if the month is new, then step every new session
    cd src && python finrl_shadow.py --replay [--months N] # walk-forward replay of 2022-01 .. last session (backtest, not live)
Runs in .venv-finrl (finrl 0.3.7 + stable-baselines3); everything except training/model loading needs only numpy/pandas.

Same universe, features, trade mechanics, cost and algorithm as study 16 (FINRL_PLAN_16.md, src/finrl_env.py): 28 Dow stocks,
FinRL StockTradingEnv rules (hmax 100, long-only, no leverage, 0.10% per side, sells first, turbulence switch at the 90th
percentile of the training years), SAC 70,000 steps, one fixed seed. LIVE FILLS ARE LAGGED ONE SESSION: the decision is made from
day t's close and filled at day t+1's close (study 16's lag-1 stress setting; its same-close fills were optimistic by up to a
day). The same-close variant is kept only as a replay comparison. The policy was trained on a $1,000,000 book
(hmax = 100 shares only makes sense at that scale and the state holds share counts), so the book is simulated at $1,000,000
and every dollar is reported x 0.025 = $25,000 (fractional shares): weights, returns and cost ratios are identical.
Retrain rule: the model for month M is trained on 2010-01-01 .. the last session before M-01 and used for every session of M.
Go-live is the first session of 2026-12; nothing before it is back-filled into the account (the replay block is a labelled
backtest). Output: agent_memory/finrl_shadow.json, shaped like agent_memory/news_account.json (accounts{...}).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

import finrl_data
from news_account import LABEL, _ny_epoch, _r2

ROOT = Path(__file__).resolve().parent.parent
MEM = ROOT / "agent_memory"
STATE = MEM / "finrl_shadow.json"
MODELS = ROOT / "data" / "finrl_shadow"      # the Actions cache (not committed)
REPLAY_DIR = ROOT / "data" / "finrl_replay"  # replay models + features (not cached)

START_EQ = 25_000.0
VIRTUAL = 1_000_000.0                         # the book the policy was trained on; dollars are reported x SCALE
SCALE = START_EQ / VIRTUAL
COST = 0.001                                  # per side (study 16, 1x)
HMAX = 100
ALGO, SEED, STEPS = "SAC", 0, 70_000
TRAIN_START = "2010-01-01"
GO_LIVE = "2026-12-01"
LAG = 1                                       # sessions between a decision (day t close) and its fill (day t+1 close)
TURB_Q = 0.90
IND = ["macd", "boll_ub", "boll_lb", "rsi_30", "cci_30", "dx_30", "close_30_sma", "close_60_sma"]   # == finrl.config.INDICATORS
VARIANT = "finrl-sac"
RULE = ("SAC, retrained monthly on all data to date (expanding window), long-only, 28 Dow stocks, 0.10%/side; "
        "decided on day t's close, filled at day t+1's close (lag 1)")
SHOWN = 300                                   # closed trades listed in the account (the book keeps all of them)


# ------------------------------------------------------------------ book: StockTradingEnv trade rules on a virtual $1M
class Book:
    """Cash, whole-share holdings (virtual units), average cost per share incl. buy fee, and the closed-trade ledger."""

    def __init__(self, tics, cash=VIRTUAL):
        self.tics = list(tics)
        self.cash = float(cash)
        self.shares = np.zeros(len(self.tics))
        self.avg = np.zeros(len(self.tics))     # cost per share incl. the buy fee
        self.opened = [None] * len(self.tics)
        self.closed, self.equity, self.last_px = [], [], np.zeros(len(self.tics))
        self.fees = 0.0
        self.fills = 0
        self.last_day = None
        self.pending = None                      # lag-1: the last decision, filled at the next session's close

    def value(self, px):
        return self.cash + float((self.shares * np.asarray(px, float)).sum())

    def to_json(self):
        return {"tics": self.tics, "cash": self.cash, "shares": self.shares.tolist(), "avg": self.avg.tolist(), "opened": self.opened,
                "closed": self.closed, "equity": self.equity, "last_px": self.last_px.tolist(), "fees": self.fees,
                "fills": self.fills, "last_day": self.last_day, "pending": self.pending}

    @classmethod
    def from_json(cls, d):
        b = cls(d["tics"], d["cash"])
        b.shares, b.avg, b.opened = np.array(d["shares"], float), np.array(d["avg"], float), list(d["opened"])
        b.closed, b.equity, b.last_px = list(d["closed"]), [list(x) for x in d["equity"]], np.array(d["last_px"], float)
        b.fees, b.fills, b.last_day = d["fees"], d["fills"], d["last_day"]
        b.pending = d.get("pending")
        return b


def observation(book, px, ind):
    """StockTradingEnv state: [cash] + closes + shares + each indicator across the tics. ind: (len(IND), n)."""
    return np.r_[book.cash, px, book.shares, np.asarray(ind, float).reshape(-1)].astype(np.float32)


def apply_actions(book, day, px, ind0, actions, turb, thr, cost=COST):
    """One step of FinRL StockTradingEnv's trading rules at the close `px`: actions*hmax -> int, sells (most negative first) then buys
    (most positive first), whole shares, buys limited by cash incl. the fee, everything sold when turbulence >= thr and no buys.
    ind0 = the first indicator (the env's can-trade flag test `!= True`). Mutates the book and appends closed-trade rows."""
    n = len(book.tics)
    a = (np.asarray(actions, float) * HMAX).astype(int)
    crisis = thr is not None and turb >= thr
    if crisis:
        a = np.array([-HMAX] * n)
    order = np.argsort(a)
    sells, buys = order[:int(np.sum(a < 0))], order[::-1][:int(np.sum(a > 0))]
    for i in sells:
        if px[i] <= 0 or book.shares[i] <= 0:
            continue
        if not crisis and ind0[i] == 1:        # the env's `!= True` test (macd exactly 1.0 blocks trading, as in FinRL)
            continue
        q = book.shares[i] if crisis else min(abs(a[i]), book.shares[i])
        fee = px[i] * q * cost
        pl = q * (px[i] * (1 - cost) - book.avg[i])
        book.cash += px[i] * q - fee
        book.fees += fee
        book.fills += 1
        book.closed.append({"symbol": book.tics[i], "entry_date": book.opened[i], "entry_px": float(book.avg[i]), "exit_date": day,
                            "exit_px": float(px[i]), "shares": float(q), "pl": float(pl), "held_after": float(book.shares[i] - q)})
        book.shares[i] -= q
        if book.shares[i] <= 0:
            book.shares[i], book.avg[i], book.opened[i] = 0.0, 0.0, None
    if crisis:
        return
    for i in buys:
        if ind0[i] == 1:
            continue
        q = min(book.cash // (px[i] * (1 + cost)), a[i])
        if q <= 0:
            continue
        fee = px[i] * q * cost
        book.avg[i] = (book.avg[i] * book.shares[i] + px[i] * q + fee) / (book.shares[i] + q)
        if book.shares[i] <= 0:
            book.opened[i] = day
        book.cash -= px[i] * q + fee
        book.fees += fee
        book.fills += 1
        book.shares[i] += q


def step_day(book, day, rows, policy, thr, lag=LAG):
    """Decide from `rows` (that day's feature rows, one per stock: nothing after `day`). lag=1: first fill the PREVIOUS day's decision at
    this close, then decide for tomorrow's close (the day's equity is marked after the fill). lag=0: decide and fill at this close."""
    rows = rows.sort_values("tic")
    if list(rows["tic"]) != book.tics:
        raise ValueError(f"{day}: universe mismatch")
    px = rows["close"].to_numpy(float)
    ind = np.stack([rows[k].to_numpy(float) for k in IND])
    turb = float(rows["turbulence"].iloc[0])
    if not (np.isfinite(px).all() and np.isfinite(ind).all()):
        raise ValueError(f"{day}: non-finite price/feature")
    if lag and book.pending:
        p = book.pending
        apply_actions(book, day, px, ind[0], np.array(p["a"]), p["turb"], p["thr"])
        book.pending = None
    actions = policy(observation(book, px, ind))
    if lag:
        book.pending = {"a": [float(x) for x in actions], "turb": turb, "thr": thr, "decided": day}
    else:
        apply_actions(book, day, px, ind[0], actions, turb, thr)
    book.last_px = px
    book.equity.append([day, round(book.value(px) * SCALE, 2)])
    book.last_day = day


# ------------------------------------------------------------------ account (Lab shape, see news_account.build_account)
def build_account(book, started, model, asof):
    S = SCALE
    cal, prev = [], _r2(START_EQ)
    for day, e in book.equity:
        e = _r2(e)
        pl = _r2(e - prev)
        cal.append({"date": day, "pl": pl, "pct": round(pl / prev * 100, 2) if prev else 0.0, "equity": e})
        prev = e
    equity = cal[-1]["equity"] if cal else _r2(START_EQ)
    last_eq = cal[-2]["equity"] if len(cal) > 1 else _r2(START_EQ)
    positions, opens, unreal, invested = [], [], 0.0, 0.0
    for i, s in enumerate(book.tics):
        q = book.shares[i]
        if q <= 0:
            continue
        px, n = float(book.last_px[i]), q * book.avg[i] * S
        pl = q * (px - book.avg[i]) * S
        unreal += pl
        invested += q * px * S
        positions.append({"symbol": s, "side": "long", "notional": _r2(n), "entry_px": round(float(book.avg[i]), 4), "price": px,
                          "value": _r2(q * px * S), "pl": _r2(pl), "pl_pct": round(pl / n * 100, 3) if n else 0.0, "shares": round(q * S, 4)})
        opens.append({"id": f"{s}|{book.opened[i]}|open", "symbol": s, "side": "long", "status": "open", "signal_date": book.opened[i],
                      "entry_date": book.opened[i], "entry_px": round(float(book.avg[i]), 4), "exit_date": None, "exit_px": None,
                      "last_px": px, "notional": _r2(n), "pl": _r2(pl), "pct": round(pl / n * 100, 3) if n else 0.0,
                      "headline": f"holding {q * S:.2f} sh"})
    realized = sum(c["pl"] for c in book.closed) * S
    rows, bal, closed = [], START_EQ, []
    for k, c in enumerate(book.closed):
        n, pl = c["shares"] * c["entry_px"] * S, c["pl"] * S
        closed.append({"id": f"{c['symbol']}|{c['exit_date']}|{k}", "symbol": c["symbol"], "side": "long", "status": "closed",
                       "signal_date": c["exit_date"], "entry_date": c["entry_date"], "entry_px": round(c["entry_px"], 4),
                       "exit_date": c["exit_date"], "exit_px": c["exit_px"], "last_px": c["exit_px"], "notional": _r2(n), "pl": _r2(pl),
                       "pct": round(pl / n * 100, 3) if n else 0.0,
                       "headline": f"sold {c['shares'] * S:.2f} sh" + (" (position closed)" if c["held_after"] <= 0 else "")})
        rows.append({"time": f"{c['exit_date']} 09:30:00", "balance_before": _r2(bal), "balance_after": _r2(bal + pl), "realized_pnl": _r2(pl),
                     "action": f"Sell long position for symbol {c['symbol']} at price {c['exit_px']} (avg cost {c['entry_px']:.2f}, ${n:,.0f})"})
        bal += pl
    rows.reverse()
    closed.reverse()
    hist = ([[_ny_epoch(cal[0]["date"], 9, 30), _r2(START_EQ)]] + [[_ny_epoch(c["date"]), c["equity"]] for c in cal]) if cal else []
    wins = sum(1 for c in book.closed if c["pl"] > 0)
    cash = book.cash * S
    return {"variant": VARIANT, "rule": "finrl", "hold": None, "label": LABEL, "mode": "shadow", "start_equity": _r2(START_EQ),
            "equity": equity, "last_equity": last_eq, "cash": _r2(cash), "invested": _r2(invested), "realized": _r2(realized),
            "unrealized": _r2(unreal), "positions": positions, "calendar": cal,
            "history": {"ALL": hist, "1M": hist[-23:], "1W": hist[-6:], "1D": hist[-2:]},
            "balance_history": {"rows": rows[:SHOWN], "realized": _r2(realized), "unrealized": _r2(unreal), "equity": equity,
                                "available": _r2(cash), "margin": _r2(invested), "start_balance": _r2(START_EQ)},
            "n_trades": len(opens) + len(closed), "n_closed": len(closed), "n_open": len(opens),
            "win_rate": round(wins / len(closed), 4) if closed else None, "trades": opens + closed[:SHOWN], "trades_shown": SHOWN,
            "total_fees": _r2(book.fees * S), "fills": book.fills, "model": model,
            "generated": datetime.fromtimestamp(_ny_epoch(cal[-1]["date"]), timezone.utc).isoformat() if cal else None}


# ------------------------------------------------------------------ models
def month_start(day):
    return str(day)[:7] + "-01"


def train_cutoff(dates, as_of):
    """The last session strictly before the month of `as_of`: the model for that month never sees a day of it."""
    d = [x for x in dates if x < month_start(as_of)]
    if not d:
        raise ValueError(f"no data before {month_start(as_of)}")
    return max(d)


class SB3Backend:
    """Study-16 SAC through finrl_env (imported lazily: the unit tests never need finrl/torch)."""

    def train(self, train_df, thr, seed, steps):
        import finrl_env
        import torch
        torch.set_num_threads(1)
        env = finrl_env.make_env(finrl_env.span(train_df, train_df["date"].min(), train_df["date"].max()), COST, None)
        model = finrl_env.make_model(ALGO, env, seed)
        model.learn(total_timesteps=steps)
        return model

    def save(self, model, path):
        model.save(str(path))

    def load(self, path):
        from stable_baselines3 import SAC
        m = SAC.load(str(path), device="cpu")
        return lambda obs: m.predict(obs, deterministic=True)[0]


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def retrain(as_of, feat, models_dir=MODELS, backend=None, seed=SEED, steps=STEPS):
    """Train on every row dated TRAIN_START .. the last session before as_of's month, save model-YYYY-MM.zip (+ a .json sidecar with
    the turbulence threshold and window). Returns the meta dict. `feat` may hold later rows; they are never used."""
    backend = backend or SB3Backend()
    models_dir = Path(models_dir)
    models_dir.mkdir(parents=True, exist_ok=True)
    cut = train_cutoff(sorted(feat["date"].unique()), as_of)
    tr = feat[(feat["date"] >= TRAIN_START) & (feat["date"] <= cut)]
    assert tr["date"].max() < month_start(as_of)
    tr_days = tr.drop_duplicates("date")
    thr = float(np.quantile(tr_days["turbulence"].to_numpy(float), TURB_Q))
    t0 = time.time()
    model = backend.train(tr, thr, seed, steps)
    month = str(as_of)[:7]
    path = models_dir / f"model-{month}.zip"
    backend.save(model, path)
    meta = {"month": month, "algo": ALGO, "seed": seed, "steps": steps, "train_start": TRAIN_START, "trained_through": cut,
            "n_train_days": int(len(tr_days)), "turbulence_threshold": thr, "model_sha256": sha256(path),
            "retrained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "train_seconds": round(time.time() - t0, 1)}
    path.with_suffix(".json").write_text(json.dumps(meta))
    return meta


def load_model(month, state_models, models_dir=MODELS, backend=None):
    """(policy, meta) for `month` if the saved model (and its sidecar or state record) exists, else None."""
    backend = backend or SB3Backend()
    path = Path(models_dir) / f"model-{month}.zip"
    side = path.with_suffix(".json")
    meta = json.loads(side.read_text()) if side.exists() else next((m for m in state_models if m["month"] == month), None)
    if not path.exists() or not meta:
        return None
    return backend.load(path), meta


# ------------------------------------------------------------------ data / features
def compute_features(stocks):
    """The study-16 feature frame (FinRL FeatureEngineer: default INDICATORS + turbulence). Causal: row d only uses days <= d."""
    import finrl_env
    cfg = finrl_env.load_finrl()
    assert list(cfg.INDICATORS) == IND
    from finrl.meta.preprocessor.preprocessors import FeatureEngineer
    fe = FeatureEngineer(use_technical_indicator=True, tech_indicator_list=cfg.INDICATORS, use_vix=False, use_turbulence=True,
                         user_defined_feature=False)
    return fe.preprocess_data(stocks).sort_values(["date", "tic"]).reset_index(drop=True)


def load_frame(asof, refresh=True):
    """Raw OHLCV (28 stocks + SPY/DIA) up to and including `asof`, dates where any of the 28 lacks a bar dropped."""
    MODELS.mkdir(parents=True, exist_ok=True)
    path = MODELS / "ohlcv.csv"
    df = finrl_data.download(path) if refresh or not path.exists() else pd.read_csv(path)
    df = df[df["date"] <= str(asof)].copy()
    ok = df[df["tic"].isin(finrl_data.TICKERS)].groupby("date")["tic"].nunique()
    df = df[df["date"].isin(ok[ok == len(finrl_data.TICKERS)].index)]
    df["day"] = pd.to_datetime(df["date"]).dt.dayofweek
    return df.sort_values(["date", "tic"]).reset_index(drop=True)


def asof_today(now=None):
    """The last session whose daily bar is final: today after 16:15 New York, else yesterday (the loader drops missing bars)."""
    from zoneinfo import ZoneInfo
    now = now or datetime.now(ZoneInfo("America/New_York"))
    return str(now.date() if now.time() >= dtime(16, 15) else now.date() - timedelta(days=1))


# ------------------------------------------------------------------ live run
def new_state():
    return {"label": LABEL, "kind": "finrl-shadow", "started": GO_LIVE, "asof": None, "start_equity": START_EQ, "built": None,
            "rule": RULE, "algo": ALGO, "seed": SEED, "steps": STEPS, "cost_per_side": COST, "execution": "lag1_close",
            "scale": f"policy trained and simulated on ${VIRTUAL:,.0f}; dollars shown x {SCALE}", "models": [], "accounts": {},
            "_book": None}


def run(feat, asof, state, models_dir=MODELS, backend=None):
    """Retrain if the month's model is missing, then step every session in (last_day, asof]. Returns the updated state."""
    backend = backend or SB3Backend()
    tics = sorted(feat["tic"].unique())
    book = Book.from_json(state["_book"]) if state.get("_book") else Book(tics)
    dates = sorted(feat["date"].unique())
    todo = [d for d in dates if GO_LIVE <= d <= asof and (book.last_day is None or d > book.last_day)]
    cache = {}

    def model_for(month):
        if month not in cache:
            got = load_model(month, state["models"], models_dir, backend)
            if got is None:
                meta = retrain(month + "-01", feat, models_dir, backend)
                state["models"] = [m for m in state["models"] if m["month"] != month] + [meta]
                got = load_model(month, state["models"], models_dir, backend)
            else:
                if not any(m["month"] == month for m in state["models"]):
                    state["models"].append(got[1])
            cache[month] = got
        return cache[month]

    last_meta = None
    for day in todo:
        policy, meta = model_for(day[:7])
        step_day(book, day, feat[feat["date"] == day], policy, meta["turbulence_threshold"])
        last_meta = meta
    if last_meta is None:    # nothing to step yet: still make sure the month about to trade has its model (first run of a month)
        policy, last_meta = model_for(max(asof, GO_LIVE)[:7])
    state["models"].sort(key=lambda m: m["month"])
    model = {k: last_meta[k] for k in ("algo", "seed", "steps", "train_start", "trained_through", "n_train_days", "model_sha256", "retrained_at",
                                       "turbulence_threshold")} | {"month": last_meta["month"], "walk_forward": "monthly, expanding window"}
    state.update({"execution": "lag1_close", "rule": RULE, "asof": book.last_day, "built": datetime.now(timezone.utc).isoformat(timespec="seconds"), "_book": book.to_json()})
    state["accounts"] = {VARIANT: build_account(book, GO_LIVE, model, asof)}
    return state


# ------------------------------------------------------------------ walk-forward replay (a backtest: labelled, never mixed into the account)
def _stats(r):
    from finrl16 import max_dd, sharpe, total
    r = np.asarray(r, float)
    return {"sharpe": sharpe(r), "total_return": total(r), "max_drawdown": max_dd(r), "days": int(len(r))}


def _train_job(a):
    feat_path, month, out = a
    feat = pd.read_csv(feat_path)
    return retrain(month + "-01", feat, out)


def replay(feat, raw, first_month="2022-01", jobs=6, out=REPLAY_DIR, backend=None, feat_path=None):
    """Retrain for every month from `first_month` to the last month in `feat` (each trained only on earlier data; models are
    independent so they train in parallel), then trade them in sequence on one continuous $25k book."""
    backend = backend or SB3Backend()
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    dates = sorted(feat["date"].unique())
    months = sorted({d[:7] for d in dates if d[:7] >= first_month})
    todo = [m for m in months if not (out / f"model-{m}.json").exists()]
    if todo:
        fp = feat_path or out / "features.csv"
        feat.to_csv(fp, index=False)
        if jobs > 1:
            import multiprocessing as mp
            with mp.get_context("spawn").Pool(jobs) as p:
                for meta in p.imap_unordered(_train_job, [(str(fp), m, str(out)) for m in todo]):
                    print("trained", meta["month"], meta["trained_through"], f"{meta['train_seconds']}s", flush=True)
        else:
            for m in todo:
                print("trained", retrain(m + "-01", feat, out, backend)["month"], flush=True)
    tics = sorted(feat["tic"].unique())
    pol = {m: load_model(m, [], out, backend) for m in months}
    metas = {m: pol[m][1] for m in months}
    books = {}
    for lag in (LAG, 0):        # the saved monthly models are reused: the lagged (live) rule and the same-close comparison
        books[lag] = Book(tics)
        for day in [d for d in dates if d[:7] >= first_month]:
            m = day[:7]
            step_day(books[lag], day, feat[feat["date"] == day], pol[m][0], metas[m]["turbulence_threshold"], lag)
    res = summarise_replay(books[LAG], metas, raw, dates)
    same = summarise_replay(books[0], metas, raw, dates)
    res["same_close_fills"] = {"note": "optimistic comparison only: decision and fill at the same close (study 16's default)", "execution": "same_close",
                               "full": same["full"], "to_study16_end": same["to_study16_end"], "total_fees": same["total_fees"], "fills": same["fills"],
                               "equity": same["equity"]["finrl"]}
    return res


def summarise_replay(book, metas, raw, dates):
    eq = np.array([e for _, e in book.equity], float)
    days = [d for d, _ in book.equity]
    r = eq[1:] / eq[:-1] - 1                      # from day 1: day 0 only pays the entry cost (the benchmarks buy at that close)
    spy = raw[raw["tic"] == "SPY"].set_index("date")["close"].reindex(days)
    sr = (spy.pct_change().iloc[1:]).to_numpy()
    st = raw[raw["tic"].isin(finrl_data.TICKERS)].pivot(index="date", columns="tic", values="close").reindex(days)
    ew = ((st / st.iloc[0]).mean(axis=1)).pct_change().iloc[1:].to_numpy()

    def win(end):
        k = len(days[1:]) if end is None else sum(1 for d in days[1:] if d <= end)
        return {"through": days[k], "finrl": _stats(r[:k]), "spy": _stats(sr[:k]), "ew28_buy_hold": _stats(ew[:k])}
    months = []
    for m in sorted(metas):
        idx = [i for i, d in enumerate(days) if d[:7] == m]
        a, b = idx[0], idx[-1]
        base = eq[a - 1] if a > 0 else START_EQ
        sb = spy.iloc[a - 1] if a > 0 else spy.iloc[0]
        months.append({"month": m, "trained_through": metas[m]["trained_through"], "n_train_days": metas[m]["n_train_days"],
                       "model_sha256": metas[m]["model_sha256"][:16], "train_seconds": metas[m].get("train_seconds"),
                       "return_pct": round((eq[b] / base - 1) * 100, 2), "spy_return_pct": round((spy.iloc[b] / sb - 1) * 100, 2)})
    return {"label": "WALK-FORWARD REPLAY, a backtest (NOT live results, not the shadow account): each month's model was trained only on "
                     "data before that month; one continuous $25,000 book; same costs and rules as the live shadow (lag-1 fills).",
            "first_session": days[0], "last_session": days[-1], "start_equity": START_EQ, "algo": ALGO, "seed": SEED, "steps": STEPS,
            "cost_per_side": COST, "execution": "lag1_close", "n_models": len(metas), "total_fees": _r2(book.fees * SCALE), "fills": book.fills,
            "full": win(None), "to_study16_end": win("2026-11-12"), "months": months,
            "avg_train_seconds": round(float(np.mean([m.get("train_seconds") or 0 for m in metas.values()])), 1),
            "equity": {"dates": days, "finrl": [round(float(x), 2) for x in eq],
                       "spy": [round(float(START_EQ * v / spy.iloc[0]), 2) for v in spy.to_numpy()]}}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--asof", help="last session to include (default: today after the close, else yesterday)")
    ap.add_argument("--replay", action="store_true", help="(re)build the walk-forward replay block instead of stepping")
    ap.add_argument("--months", type=int, default=None, help="replay only the last N months")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--no-refresh", action="store_true", help="reuse data/finrl_shadow/ohlcv.csv")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    asof = a.asof or asof_today()
    raw = load_frame(asof, refresh=not a.no_refresh)
    stocks, _ = finrl_data.split_universe(raw)
    feat = compute_features(stocks)
    feat = feat[feat["date"] <= asof]
    state = json.loads(STATE.read_text()) if STATE.exists() else new_state()
    if a.replay:
        months = sorted({d[:7] for d in feat["date"].unique() if d[:7] >= "2022-01"})
        first = months[-a.months] if a.months else "2022-01"
        state["replay"] = replay(feat, raw, first, a.jobs)
        w = state["replay"]
        print(json.dumps({k: w[k] for k in ("first_session", "last_session", "n_models", "avg_train_seconds", "total_fees")}))
        for k in ("to_study16_end", "full"):
            print(k, json.dumps(w[k]))
    else:
        replay_block = state.get("replay")
        state = run(feat, asof, state)
        if replay_block:
            state["replay"] = replay_block
        acc = state["accounts"][VARIANT]
        print(f"asof {state['asof']}  equity ${acc['equity']:,.2f}  model {acc['model']['month']} through {acc['model']['trained_through']}")
    if not a.dry_run:
        STATE.write_text(json.dumps(state, indent=1, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
