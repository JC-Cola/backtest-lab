"""One-time account resize (src/meme/rescale.py)."""
import csv
import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from meme import broker, rescale  # noqa: E402

ROW = {"mint": "M", "tokens": "100.5", "entry_price": "1e-07", "cost_sol": "0.4", "proceeds_sol": "0.5", "pnl_sol": "0.1", "pnl_pct": "25.0", "hold_s": "9"}


def setup(tmp_path):
    led = broker.Ledger(8.0, 7.5)
    led.n_trades, led.n_wins, led.gross_win, led.total_pnl, led.best_pnl = 1, 1, 0.1, 0.1, 0.1
    led.max_dd_sol, led.max_dd_pct, led.equity_peak, led.equity_curve = 0.4, 5.0, 8.2, [[1, 8.0], [2, 8.1]]
    led.recent = [{"kind": "trade", "pnl_sol": 0.1, "pnl_pct": 25.0}, {"kind": "reject"}]
    led.positions["P"] = broker.Position("P", "S", "C", 1000.0, 2e-7, 0.4, 5.0, 2.0, 2e-7, net_in=0.39, liq_value=0.38)
    s, t = str(tmp_path / "s.json"), str(tmp_path / "t.csv")
    broker.save_state(s, led)
    with open(s) as f:
        d = json.load(f)
    del d["account"]["start_usd"]                       # an account saved by the older version
    Path(s).write_text(json.dumps(d))
    with open(t, "w", newline="") as f:
        w = csv.DictWriter(f, list(ROW))
        w.writeheader()
        w.writerow(ROW)
    return s, t


def test_doubles_sol_amounts_once_and_leaves_percentages(tmp_path):
    s, t = setup(tmp_path)
    assert rescale.rescale_account(s, t, 1000.0, lambda m: None)
    led = broker.load_state(s, 1.0)
    assert (led.start_bankroll, led.cash, led.start_usd, led.total_pnl, led.best_pnl) == (16.0, 15.0, 1000.0, 0.2, 0.2)
    assert (led.equity_peak, led.max_dd_sol, led.max_dd_pct, led.n_trades) == (pytest.approx(16.4), 0.8, 5.0, 1)
    assert led.equity_curve == [[1, 16.0], [2, 16.2]] and led.recent[0] == {"kind": "trade", "pnl_sol": 0.2, "pnl_pct": 25.0}
    p = led.positions["P"]
    assert (p.tokens, p.cost_sol, p.net_in, p.liq_value, p.entry_price) == (2000.0, 0.8, 0.78, 0.76, 2e-7)
    row = next(csv.DictReader(open(t)))
    assert (row["tokens"], row["cost_sol"], row["pnl_sol"], row["pnl_pct"], row["entry_price"]) == ("201.0", "0.8", "0.2", "25.0", "1e-07")
    broker.save_state(s, led)                           # a saved session keeps the marker, so it never doubles again
    assert not rescale.rescale_account(s, t, 1000.0, lambda m: None) and broker.load_state(s, 1.0).cash == 15.0


def test_missing_or_broken_state_is_left_for_load_state(tmp_path):
    p = tmp_path / "s.json"
    assert not rescale.rescale_account(str(p), "x", 1000.0, print)
    p.write_text("{bad")
    assert not rescale.rescale_account(str(p), "x", 1000.0, print) and p.read_text() == "{bad"


def test_saved_trades_and_balance_still_agree_after_resize(tmp_path):
    src = ROOT / "agent_memory"
    if not (src / "meme_paper.json").exists():
        pytest.skip("no saved account")
    s, t = str(shutil.copy(src / "meme_paper.json", tmp_path)), str(shutil.copy(src / "meme_trades.csv", tmp_path))
    old = json.load(open(s))
    k = 4000.0 / (old["account"].get("start_usd") or 500.0)
    assert rescale.rescale_account(s, t, 4000.0, lambda m: None)
    led = broker.load_state(s, 1.0)
    assert led.cash == pytest.approx(old["account"]["cash"] * k) and led.n_trades == old["internal"]["n_trades"]
    rows = list(csv.DictReader(open(t)))[:led.n_trades]
    assert sum(float(r["pnl_sol"]) for r in rows) == pytest.approx(led.total_pnl, abs=0.01)


def test_reset_keeps_old_trade_rows_as_history(tmp_path):
    """After a reset (n_trades back to 0) the trade log's older rows are history: reconcile must not trim them."""
    path, s = str(tmp_path / "trades.csv"), str(tmp_path / "s.json")
    for i in range(4):
        broker.append_csv(path, ["symbol", "pnl_sol"], {"symbol": f"T{i}", "pnl_sol": i})
    led = broker.Ledger(8.0, 8.0)
    led.trades_before_reset, led.reset_at = 3, "2026-12-17T00:00:00Z"
    broker.save_state(s, led)
    back = broker.load_state(s, 1.0)
    assert (back.trades_before_reset, back.reset_at, back.n_trades, back.cash) == (3, "2026-12-17T00:00:00Z", 0, 8.0)
    msgs = []
    broker.reconcile_trades(path, back, msgs.append)                  # one row the ledger never booked (T3): trimmed
    assert [r["symbol"] for r in csv.DictReader(open(path))] == ["T0", "T1", "T2"] and "T3" in msgs[0]
    back.n_trades = 1
    broker.append_csv(path, ["symbol", "pnl_sol"], {"symbol": "N0", "pnl_sol": 1})
    broker.reconcile_trades(path, back, msgs.append)
    assert [r["symbol"] for r in csv.DictReader(open(path))] == ["T0", "T1", "T2", "N0"] and len(msgs) == 1
