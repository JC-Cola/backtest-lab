"""FinRL shadow account (src/finrl_shadow.py): month-boundary retraining, no look-ahead, costs, reconciliation, state shape.
Uses a fake backend/policy on a tiny synthetic frame: nothing is trained and finrl/torch are never imported (except the one
optional env-equivalence test, skipped unless finrl is installed)."""
import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import finrl_shadow as FS
import news_account as NA

TICS = ["AAA", "BBB", "CCC"]


def make_feat(start="2026-10-01", end="2027-02-26", seed=1):
    days = [d.strftime("%Y-%m-%d") for d in pd.bdate_range(start, end)]
    rng = np.random.default_rng(seed)
    rows = []
    px = {t: 100.0 + 20 * i for i, t in enumerate(TICS)}
    for d in days:
        turb = float(rng.uniform(0, 10))
        for t in TICS:
            px[t] *= 1 + rng.normal(0, 0.01)
            rows.append({"date": d, "tic": t, "open": px[t], "high": px[t], "low": px[t], "close": px[t], "volume": 1e6, "day": 0,
                         **{k: float(rng.normal(0, 1)) + 0.123 for k in FS.IND}, "turbulence": turb})
    return pd.DataFrame(rows)


class FakeBackend:
    """Records what each training call saw; the 'model' is a constant action vector written to the zip path."""

    def __init__(self, action=0.5):
        self.action, self.trained, self.fail_train = action, [], False

    def train(self, train_df, thr, seed, steps):
        assert not self.fail_train
        self.trained.append({"min": train_df["date"].min(), "max": train_df["date"].max(), "thr": thr, "seed": seed})
        return {"a": self.action, "n": len(self.trained)}

    def save(self, model, path):
        Path(path).write_bytes(json.dumps(model).encode())

    def load(self, path):
        m = json.loads(Path(path).read_bytes())
        return lambda obs: np.full(len(TICS), m["a"])


@pytest.fixture
def feat():
    return make_feat()


def fresh_state(monkeypatch):
    monkeypatch.setattr(FS, "GO_LIVE", "2026-12-01")
    return FS.new_state()


# ------------------------------------------------------------------ retrain rule / look-ahead
def test_retrain_trains_only_on_data_before_the_month(feat, tmp_path):
    be = FakeBackend()
    meta = FS.retrain("2026-12-15", feat, tmp_path, be)
    assert meta["month"] == "2026-12" and meta["trained_through"] == "2026-11-30"
    assert be.trained[0]["max"] == "2026-11-30" and be.trained[0]["min"] >= FS.TRAIN_START
    assert (tmp_path / "model-2026-12.zip").exists() and (tmp_path / "model-2026-12.json").exists()
    assert len(meta["model_sha256"]) == 64 and meta["algo"] == "SAC" and meta["seed"] == FS.SEED
    # a month that starts on a weekend still ends the window on the previous session (2026-10-31 is a Saturday)
    assert FS.retrain("2026-11-02", feat, tmp_path, be)["trained_through"] == "2026-10-30"
    # the future never leaks: threshold is computed on the training days only
    train = feat[feat["date"] <= "2026-11-30"].drop_duplicates("date")
    assert be.trained[0]["thr"] == pytest.approx(float(np.quantile(train["turbulence"], FS.TURB_Q)))


def test_no_data_before_month_raises(feat, tmp_path):
    with pytest.raises(ValueError):
        FS.retrain("2026-10-05", feat, tmp_path, FakeBackend())


def test_month_boundary_triggers_retrain_and_each_month_uses_its_own_model(feat, tmp_path, monkeypatch):
    be = FakeBackend()
    st = fresh_state(monkeypatch)
    st = FS.run(feat, "2026-12-31", st, tmp_path, be)              # December only
    assert [t["max"] for t in be.trained] == ["2026-11-30"]
    st = FS.run(feat, "2027-01-08", st, tmp_path, be)              # new month -> exactly one more training, nothing for Dec
    assert [t["max"] for t in be.trained] == ["2026-11-30", "2026-12-31"]
    st = FS.run(feat, "2027-01-12", st, tmp_path, be)              # same month: no retrain
    assert len(be.trained) == 2
    assert [m["month"] for m in st["models"]] == ["2026-12", "2027-01"]
    assert st["models"][1]["trained_through"] == "2026-12-31"


def test_catch_up_across_months_uses_the_right_model(feat, tmp_path, monkeypatch):
    be = FakeBackend()
    st = FS.run(feat, "2027-01-29", fresh_state(monkeypatch), tmp_path, be)   # one run spanning Dec and Jan
    assert [t["max"] for t in be.trained] == ["2026-11-30", "2026-12-31"]
    assert st["asof"] == "2027-01-29"


def test_missing_cached_model_is_rebuilt(feat, tmp_path, monkeypatch):
    be = FakeBackend()
    st = FS.run(feat, "2026-12-04", fresh_state(monkeypatch), tmp_path, be)
    for f in tmp_path.glob("model-*"):
        f.unlink()                                                 # Actions cache evicted
    FS.run(feat, "2026-12-08", st, tmp_path, be)
    assert len(be.trained) == 2 and (tmp_path / "model-2026-12.zip").exists()


def test_future_rows_never_change_the_past(feat, tmp_path, monkeypatch):
    a = FS.run(feat[feat["date"] <= "2026-12-10"], "2026-12-10", fresh_state(monkeypatch), tmp_path / "a", FakeBackend())
    bad = feat.copy()
    late = bad["date"] > "2026-12-10"
    bad.loc[late, ["close", "turbulence"] + FS.IND] *= 7.0         # corrupt everything after the as-of day
    b = FS.run(bad, "2026-12-10", fresh_state(monkeypatch), tmp_path / "b", FakeBackend())
    assert a["accounts"]["finrl-sac"]["calendar"] == b["accounts"]["finrl-sac"]["calendar"]
    assert a["_book"]["shares"] == b["_book"]["shares"]


def test_policy_sees_only_that_days_close(feat, tmp_path, monkeypatch):
    seen = []

    class Spy(FakeBackend):
        def load(self, path):
            return lambda obs: (seen.append(np.array(obs)), np.zeros(len(TICS)))[1]
    FS.run(feat, "2026-12-03", fresh_state(monkeypatch), tmp_path, Spy())
    day1 = feat[feat["date"] == "2026-12-01"].sort_values("tic")
    n = len(TICS)
    assert seen[0][0] == pytest.approx(FS.VIRTUAL)
    assert np.allclose(seen[0][1:1 + n], day1["close"].to_numpy(), rtol=1e-6)
    assert np.allclose(seen[0][1 + n:1 + 2 * n], 0)                # empty book on the first day
    assert len(seen) == 3                                          # one decision per session, 12-01..12-03


def test_fills_use_the_next_sessions_close(feat, tmp_path, monkeypatch):
    seen = []

    class Buyer(FakeBackend):
        def load(self, path):
            return lambda obs: (seen.append(np.array(obs)), np.ones(len(TICS)))[1]
    st = FS.run(feat, "2026-12-03", fresh_state(monkeypatch), tmp_path, Buyer())
    px = {d: feat[feat["date"] == d].sort_values("tic")["close"].to_numpy() for d in ("2026-12-01", "2026-12-02", "2026-12-03")}
    book = FS.Book.from_json(st["_book"])
    cal = st["accounts"]["finrl-sac"]["calendar"]
    assert cal[0]["equity"] == 25000.0 and st["_book"]["equity"][0][1] == 25000.0          # day 1: decided, nothing filled yet
    assert seen[1][1 + len(TICS):1 + 2 * len(TICS)].sum() > 0                               # day 2's obs already holds the day-2 fill
    first = book.closed or []
    # replay the fills by hand: the day-1 decision (action 1.0 -> 100 sh each) fills at day-2 prices, not day-1 prices
    b = FS.Book(TICS)
    FS.apply_actions(b, "2026-12-02", px["2026-12-02"], np.zeros(3), np.ones(3), 0.0, None)
    assert seen[1][0] == pytest.approx(b.cash)                                             # cash seen on day 2 = bought at day-2 closes
    wrong = FS.Book(TICS)
    FS.apply_actions(wrong, "2026-12-01", px["2026-12-01"], np.zeros(3), np.ones(3), 0.0, None)
    assert seen[1][0] != pytest.approx(wrong.cash)
    assert st["_book"]["pending"]["decided"] == "2026-12-03"
    assert not first


def test_same_close_mode_still_fills_immediately(feat):
    b = FS.Book(TICS)
    rows = feat[feat["date"] == "2026-12-01"]
    FS.step_day(b, "2026-12-01", rows, lambda o: np.ones(3), None, lag=0)
    assert b.shares.sum() > 0 and b.pending is None


# ------------------------------------------------------------------ trade mechanics and costs
def test_buy_costs_and_whole_shares():
    b = FS.Book(TICS)
    px = np.array([100.0, 200.0, 50.0])
    FS.apply_actions(b, "d", px, np.zeros(3), np.array([0.5, 0.0, 1.0]), 0.0, None)
    assert list(b.shares) == [50, 0, 100]                          # int(action * 100)
    assert b.cash == pytest.approx(FS.VIRTUAL - 50 * 100 * 1.001 - 100 * 50 * 1.001)
    assert b.fees == pytest.approx(0.001 * (5000 + 5000))
    assert b.avg[0] == pytest.approx(100 * 1.001)                  # average cost carries the buy fee


def test_buys_limited_by_cash_and_no_leverage():
    b = FS.Book(TICS, cash=1000.0)
    FS.apply_actions(b, "d", np.array([100.0, 100.0, 100.0]), np.zeros(3), np.ones(3), 0.0, None)
    assert b.cash >= 0 and b.shares.sum() == 9                     # 1000 // 100.1 = 9 shares in total, never borrowed


def test_sell_pays_cost_and_pl_is_net():
    b = FS.Book(TICS)
    FS.apply_actions(b, "d1", np.array([100.0, 100.0, 100.0]), np.zeros(3), np.array([1.0, 0, 0]), 0.0, None)
    FS.apply_actions(b, "d2", np.array([110.0, 100.0, 100.0]), np.zeros(3), np.array([-0.4, 0, 0]), 0.0, None)
    assert b.shares[0] == 60
    c = b.closed[0]
    assert c["shares"] == 40 and c["pl"] == pytest.approx(40 * (110 * 0.999 - 100.1))
    assert b.fees == pytest.approx(100 * 100 * 0.001 + 40 * 110 * 0.001)


def test_turbulence_sells_everything_and_blocks_buys():
    b = FS.Book(TICS)
    FS.apply_actions(b, "d1", np.full(3, 100.0), np.zeros(3), np.array([0.3, 0.3, 0.3]), 0.0, 5.0)
    assert b.shares.sum() == 90
    FS.apply_actions(b, "d2", np.full(3, 100.0), np.zeros(3), np.ones(3), 6.0, 5.0)    # crisis day, policy says buy
    assert b.shares.sum() == 0 and len(b.closed) == 3


# ------------------------------------------------------------------ reconciliation and state shape
def test_calendar_reconciles_and_trades_sum_to_realized(feat, tmp_path, monkeypatch):
    class Wobble(FakeBackend):
        def load(self, path):
            rng = np.random.default_rng(3)
            return lambda obs: rng.uniform(-1, 1, len(TICS))
    st = FS.run(feat, "2027-01-29", fresh_state(monkeypatch), tmp_path, Wobble())
    acc = st["accounts"]["finrl-sac"]
    cal = acc["calendar"]
    assert acc["start_equity"] + sum(c["pl"] for c in cal) == pytest.approx(acc["equity"], abs=1e-6)
    assert all(abs(c["pl"] - (c["equity"] - (cal[i - 1]["equity"] if i else 25000.0))) < 0.0051 for i, c in enumerate(cal))
    book = FS.Book.from_json(st["_book"])
    assert book.closed, "the wobbling policy must have traded"
    realized = sum(c["pl"] for c in book.closed) * FS.SCALE
    assert acc["realized"] == pytest.approx(realized, abs=0.01)
    assert acc["realized"] + acc["unrealized"] == pytest.approx(acc["equity"] - 25000.0, abs=0.02)   # equity = start + realized + unrealized
    assert acc["cash"] + acc["invested"] == pytest.approx(acc["equity"], abs=0.02)                  # long-only, no leverage
    assert acc["cash"] >= 0
    shown = [t for t in acc["trades"] if t["status"] == "closed"]
    assert sum(t["pl"] for t in shown) == pytest.approx(sum(r["realized_pnl"] for r in acc["balance_history"]["rows"]), abs=0.01)
    assert acc["n_open"] == len(acc["positions"]) == sum(1 for t in acc["trades"] if t["status"] == "open")
    assert acc["total_fees"] == pytest.approx(book.fees * FS.SCALE, abs=0.01)


def test_state_shape_matches_news_account(feat, tmp_path, monkeypatch):
    st = FS.run(feat, "2026-12-09", fresh_state(monkeypatch), tmp_path, FakeBackend())
    news = json.loads((Path(__file__).resolve().parent.parent / "agent_memory" / "news_account.json").read_text())
    ref = next(iter(news["accounts"].values()))
    acc = st["accounts"]["finrl-sac"]
    assert set(ref) <= set(acc)                                      # every key the Lab reads on a simulated account
    assert {"label", "started", "asof", "start_equity", "built", "accounts"} <= set(st) and set(news) <= set(st)
    for k in ("calendar", "history", "balance_history"):
        assert type(acc[k]) is type(ref[k])
    assert set(ref["calendar"][0]) == set(acc["calendar"][0])
    assert set(ref["history"]) == set(acc["history"])
    assert set(ref["balance_history"]) == set(acc["balance_history"])
    assert set(ref["trades"][0]) == set(acc["trades"][0])
    assert set(ref["positions"][0]) <= set(acc["positions"][0])
    assert acc["label"] == NA.LABEL and acc["mode"] == "shadow" and acc["start_equity"] == 25000.0
    assert {"trained_through", "retrained_at", "algo", "seed", "model_sha256"} <= set(acc["model"])
    json.dumps(st)                                                  # serialisable


def test_zero_days_state_and_resume_is_idempotent(feat, tmp_path, monkeypatch):
    st = FS.run(feat[feat["date"] <= "2026-11-30"], "2026-11-30", fresh_state(monkeypatch), tmp_path, be := FakeBackend())
    acc = st["accounts"]["finrl-sac"]
    assert acc["calendar"] == [] and acc["equity"] == 25000.0 and acc["model"]["trained_through"] == "2026-11-30" and st["asof"] is None
    s1 = FS.run(feat, "2026-12-07", st, tmp_path, be)
    s2 = FS.run(feat, "2026-12-07", json.loads(json.dumps(s1)), tmp_path, be)      # a second run the same day changes nothing
    assert s1["accounts"]["finrl-sac"]["calendar"] == s2["accounts"]["finrl-sac"]["calendar"]
    assert len(be.trained) == 1
    assert s1["accounts"]["finrl-sac"]["calendar"][0]["date"] == "2026-12-01"      # nothing before go-live is back-filled


def test_replay_block_is_labelled_and_walk_forward(feat, tmp_path):
    raw = feat.copy()
    raw = pd.concat([raw[["date", "tic", "close"]], raw[raw["tic"] == "AAA"][["date", "close"]].assign(tic="SPY")])
    be = FakeBackend(0.4)
    monkey = pytest.MonkeyPatch()
    monkey.setattr(FS.finrl_data, "TICKERS", TICS)
    try:
        out = FS.replay(feat, raw, first_month="2026-11", jobs=1, out=tmp_path, backend=be)
    finally:
        monkey.undo()
    assert out["label"].startswith("WALK-FORWARD REPLAY") and out["n_models"] == len(be.trained)
    for m in out["months"]:                                          # each month's model ends before that month began
        assert m["trained_through"] < m["month"] + "-01"
    assert out["first_session"] == "2026-11-02" and out["equity"]["finrl"][0] == 25000.0   # lag 1: nothing fills on day 0
    assert out["execution"] == "lag1_close" and out["same_close_fills"]["equity"][0] < 25000.0


# ------------------------------------------------------------------ equivalence with the real FinRL env (.venv-finrl only)
def test_apply_actions_matches_finrl_env():
    if "finrl" not in sys.modules and importlib.util.find_spec("finrl") is None:
        pytest.skip("finrl not installed (run in .venv-finrl)")
    import finrl_env
    f = make_feat(end="2026-11-20")
    f.loc[:, "volume"] = 1e6
    d = finrl_env.span(f, "2026-10-01", "2026-11-20")
    env = finrl_env.make_env(d, FS.COST, 8.0)
    obs, _ = env.reset()
    book = FS.Book(TICS, cash=1_000_000)
    rng = np.random.default_rng(7)
    days = sorted(f["date"].unique())
    for i, day in enumerate(days[:-1]):
        rows = f[f["date"] == day].sort_values("tic")
        a = rng.uniform(-1, 1, len(TICS)).astype(np.float32)
        px = rows["close"].to_numpy(float)
        ind0 = rows[FS.IND[0]].to_numpy(float)
        turb = 0.0 if i == 0 else float(rows["turbulence"].iloc[0])   # the env's turbulence is 0 on its first day
        assert np.allclose(np.asarray(obs, float), FS.observation(book, px, [rows[k] for k in FS.IND]), rtol=1e-4)
        FS.apply_actions(book, day, px, ind0, a, turb, 8.0)
        obs, _, done, _, _ = env.step(a)
        nxt = f[f["date"] == days[i + 1]].sort_values("tic")["close"].to_numpy(float)
        assert book.cash == pytest.approx(env.state[0], rel=1e-9)
        assert np.allclose(book.shares, env.state[1 + len(TICS):1 + 2 * len(TICS)])
        assert book.value(nxt) == pytest.approx(env.asset_memory[-1], rel=1e-9)


# ------------------------------------------------------------------ Lab page data and the daily report row
def test_slim_finrl_for_the_lab(feat, tmp_path, monkeypatch):
    import build_lab
    st = FS.run(feat, "2026-12-09", fresh_state(monkeypatch), tmp_path, FakeBackend())
    st["replay"] = {"label": "WALK-FORWARD REPLAY", "equity": {"dates": ["x"]}, "same_close_fills": {"equity": [1], "full": {}}, "months": []}
    out = build_lab.slim_finrl(st)
    assert "_book" not in out and "models" not in out and "equity" not in out["replay"] and "equity" not in out["replay"]["same_close_fills"]
    a = out["accounts"]["finrl-sac"]
    assert a["generated"] and a["calendar"] == st["accounts"]["finrl-sac"]["calendar"] and out["replay"]["label"].startswith("WALK-FORWARD")
    assert build_lab.slim_finrl(None) is None and build_lab.slim_finrl({"accounts": {}}) is None


def test_report_row_is_outside_the_total(feat, tmp_path, monkeypatch):
    import report
    st = FS.run(feat, "2026-12-09", fresh_state(monkeypatch), tmp_path, FakeBackend())
    row = report.shadow_row(st, "2026-12-09", "finrl-sac", "FinRL (shadow)")
    assert row[0] == "FinRL (shadow)" and row[1].startswith("$")
    assert report.shadow_row(None, "2026-12-09", "finrl-sac", "FinRL (shadow)") is None
    t = report.all_table([("Intraday", 25000.0, 0.0, 25000.0), ("qlib", 26000.0, 0.0, 26000.0)], [None, row])
    assert "FinRL (shadow)" in t and t.index("Total") < t.index("FinRL (shadow)")
    assert "$51,000" in t                                            # the Total counts only the two live accounts
