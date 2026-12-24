"""FTMO mirror signal side: exposure fractions (index + crypto, shorts, unmapped), targets file format, seq, dry run,
failures publish nothing, shipped config."""
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest

import ftmo_mirror as M

NOW = datetime(2026, 12, 18, 15, 0, 5, tzinfo=timezone.utc)
CFG = M.load_config(M.CONFIG)


def alpaca(*pos, equity=25_000.0):
    return {"equity": equity, "positions": [{"symbol": s, "market_value": mv, "side": side} for s, mv, side in pos]}


def test_exposures_index_and_crypto_signed():
    a = alpaca(("SPY", 12_500, "long"), ("QQQ", -12_500, "short"), ("BTC/USD", 2_500, "long"))
    fr, notes = M.exposures(a["equity"], a["positions"], CFG["instruments"])
    assert fr == {"US500.sim": 0.5, "US100.sim": -0.5, "BTCUSD.sim": 0.1}
    assert notes == []


def test_eth_and_sol_are_ignored_with_a_note():
    a = alpaca(("ETH/USD", 5_000, "long"), ("SOLUSD", 1_000, "long"), ("BTCUSD", 2_500, "long"))
    fr, notes = M.exposures(a["equity"], a["positions"], CFG["instruments"])
    assert fr == {"US500.sim": 0.0, "US100.sim": 0.0, "BTCUSD.sim": 0.1}
    assert len(notes) == 2 and "ETHUSD" in notes[0] and "SOLUSD" in notes[1] and all("ignored" in n for n in notes)


def test_short_detected_from_negative_qty_or_enum_side():
    fr, _ = M.exposures(10_000, [{"symbol": "SPY", "market_value": 5_000, "qty": -10, "side": "long?"},
                                 {"symbol": "QQQ", "market_value": 2_000, "side": "PositionSide.SHORT"}], CFG["instruments"])
    assert fr["US500.sim"] == -0.5 and fr["US100.sim"] == -0.2


def test_unmapped_symbol_ignored_and_noted():
    fr, notes = M.exposures(10_000, [{"symbol": "AAPL", "market_value": 5_000, "side": "long"}], CFG["instruments"])
    assert all(v == 0 for v in fr.values()) and "AAPL" in notes[0]


def test_zero_equity_refused():
    with pytest.raises(M.Refuse):
        M.exposures(0, [], CFG["instruments"])


def test_targets_document_format_and_seq():
    doc, _ = M.build_targets(alpaca(("SPY", 12_500, "long")), CFG, None, NOW)
    assert set(doc) == {"generated", "seq", "source_equity", "targets"}
    assert doc["generated"] == "2026-12-18T15:00:05Z" and doc["seq"] == 1 and doc["source_equity"] == 25_000.0
    assert set(doc["targets"]) == {"US500.sim", "US100.sim", "BTCUSD.sim"}
    doc2, _ = M.build_targets(alpaca(), CFG, doc, NOW + timedelta(hours=1))
    assert doc2["seq"] == 2 and all(v == 0 for v in doc2["targets"].values())


def test_targets_are_before_size_L():
    doc, _ = M.build_targets(alpaca(("SPY", 25_000, "long")), dict(CFG, size_L=7), None, NOW)
    assert doc["targets"]["US500.sim"] == 1.0


def test_generated_is_utc_even_from_other_tz():
    ny = NOW.astimezone(timezone(timedelta(hours=-5)))
    doc, _ = M.build_targets(alpaca(), CFG, None, ny)
    assert doc["generated"] == "2026-12-18T15:00:05Z"


def test_main_writes_file_and_increments_seq(tmp_path):
    path = tmp_path / "ftmo_targets.json"
    f = lambda: alpaca(("SPY", 12_500, "long"), ("ETH/USD", 5_000, "long"))
    assert M.main([], alpaca_factory=f, targets_path=path, now=NOW) == 0
    d1 = json.loads(path.read_text())
    assert d1["seq"] == 1 and d1["targets"]["US500.sim"] == 0.5 and "ETHUSD" not in d1["targets"]
    assert M.main([], alpaca_factory=f, targets_path=path, now=NOW) == 0
    assert json.loads(path.read_text())["seq"] == 2


def test_main_reads_real_alpaca_objects(tmp_path):
    client = NS(get_account=lambda: NS(equity="20000"),
                get_all_positions=lambda: [NS(symbol="QQQ", market_value="-10000", qty="-20", side="short"),
                                           NS(symbol="BTCUSD", market_value="4000", qty="0.04", side="long")])
    path = tmp_path / "t.json"
    assert M.main([], alpaca_factory=lambda: client, targets_path=path, now=NOW) == 0
    t = json.loads(path.read_text())["targets"]
    assert t["US100.sim"] == -0.5 and t["BTCUSD.sim"] == 0.2


def test_dry_run_writes_nothing(tmp_path, capsys):
    path = tmp_path / "t.json"
    assert M.main(["--dry-run"], alpaca_factory=lambda: alpaca(("SPY", 12_500, "long")), targets_path=path, now=NOW) == 0
    assert not path.exists() and "US500.sim +0.500 (x1.5 = +0.750)" in capsys.readouterr().out


def test_failures_publish_nothing_and_keep_previous(tmp_path):
    path = tmp_path / "t.json"
    path.write_text(json.dumps({"seq": 5, "generated": "x", "source_equity": 1, "targets": {}}))
    before = path.read_text()
    assert M.main([], alpaca_factory=lambda: None, targets_path=path) == 2                  # no keys
    assert M.main([], alpaca_factory=lambda: alpaca(equity=0), targets_path=path) == 2       # bad equity

    def boom():
        raise ConnectionError("secret-ish detail")
    assert M.main([], alpaca_factory=boom, targets_path=path) == 1
    assert path.read_text() == before


def test_shipped_config():
    assert CFG["size_L"] == 1.5 and CFG["no_trade_band"] == 0.02
    assert CFG["instruments"] == M.DEFAULT_MAP
    assert CFG["guard"]["daily_guard_pct_of_initial"] == 4.0 and CFG["guard"]["overall_guard_pct_of_initial"] == 9.0
    assert "PROPOSED" in CFG["guard"]["_status"]
