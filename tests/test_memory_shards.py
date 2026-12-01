import json
from datetime import datetime, timezone

import pytest

import briefing_inputs as bi
import research
from agent import memory as M
from agent.memory import Memory, iter_records, journal_files
from iagent import universe
from iagent.memory import IMemory

SPEC = {"market": "SPY", "entry": [{"feature": "ibs", "op": "<", "q": 10}], "filter": None,
        "exit": {"type": "hold", "n": 3}}


def fill(mem, n, **kw):
    for i in range(n):
        mem.add({"hash": f"h{len(mem.trials)}", "spec": {**SPEC, "market": "QQQ" if i % 2 else "SPY"},
                 "status": "scored", "reward": 0.1, "pad": "x" * 60, **kw})


def sizes(root):
    return [f.stat().st_size for f in journal_files(root)]


@pytest.fixture
def small(monkeypatch):
    monkeypatch.setattr(M, "PART_MAX", 2000)


def test_rotation_limits_order_and_reload(tmp_path, small):
    mem = Memory(tmp_path)
    fill(mem, 60)
    names = [f.name for f in journal_files(tmp_path)]
    assert names[0] == "journal.part-0001.jsonl" and names[-1] == "journal.jsonl" and len(names) > 3
    assert all(s <= 2000 for s in sizes(tmp_path))
    assert [r["n"] for r in iter_records(tmp_path)] == list(range(1, 61))
    again = Memory(tmp_path)
    assert [t["n"] for t in again.trials] == list(range(1, 61)) and len(again.seen) == 60
    mem.add({"hash": "new", "spec": SPEC, "status": "rejected"})
    assert mem.trials[-1]["n"] == 61 and Memory(tmp_path).trials[-1]["n"] == 61


def test_update_rewrites_only_its_part(tmp_path, small):
    mem = Memory(tmp_path)
    fill(mem, 60)
    parts = journal_files(tmp_path)
    before = {f: f.read_bytes() for f in parts}
    mem.update(3, status="promoted")
    changed = [f for f in parts if f.read_bytes() != before[f]]
    assert changed == [parts[0]]
    assert Memory(tmp_path).trials[2]["status"] == "promoted"
    mem.update_many({1: {"x": 1}, len(mem.trials): {"x": 2}})
    r = list(iter_records(tmp_path))
    assert r[0]["x"] == 1 and r[-1]["x"] == 2 and len(r) == 60
    assert not list(tmp_path.glob("*.tmp"))


def test_big_existing_journal_splits_on_first_add(tmp_path, small):
    j = tmp_path / "journal.jsonl"
    j.write_text("".join(json.dumps({"n": i + 1, "pad": "y" * 80}) + "\n" for i in range(100)))
    assert j.stat().st_size > 2000
    mem = Memory(tmp_path)
    assert len(mem.trials) == 100
    mem.add({"hash": "z", "spec": SPEC})
    assert all(s <= 2000 for s in sizes(tmp_path))
    assert len(list(iter_records(tmp_path))) == 101
    assert len(Memory(tmp_path).trials) == 101
    mem.update(5, k=1)
    assert Memory(tmp_path).trials[4]["k"] == 1


def test_rotate_cli_function(tmp_path, small):
    (tmp_path / "journal.jsonl").write_text("".join(json.dumps({"n": i, "p": "q" * 50}) + "\n" for i in range(80)))
    parts = M.rotate_journal(tmp_path)
    assert sum(c for _, c in parts) == 80 and (tmp_path / "journal.jsonl").read_text() == ""
    assert M.rotate_journal(tmp_path) == []


def test_readers_see_rotated_records(tmp_path, small):
    mem = IMemory(tmp_path)
    ts = datetime(2026, 11, 4, 18, 0, tzinfo=timezone.utc)
    mem.add({"hash": "a", "spec": {**SPEC, "market": "IWM"}, "status": "scored", "reward": 0.3,
             "proposer": "web", "pad": "x" * 100})
    fill(mem, 40, proposer="other")
    assert (tmp_path / "journal.part-0001.jsonl").exists()
    first = json.loads((tmp_path / "journal.part-0001.jsonl").read_text().splitlines()[0])
    assert first["spec"]["market"] == "IWM"
    # research.last_ts finds the proposer whose only records are in a part
    assert research.last_ts(tmp_path, "web") == datetime.fromisoformat(first["ts"]).timestamp()
    assert research.last_ts(tmp_path, "nobody") is None
    # universe's ever-searched set: IWM lives only in a rotated part and must be excluded from the new search list
    from datetime import date
    liq = {f"S{i}": {"price": 50.0, "median_dollar_volume": 1e9 - i, "sessions": 20} for i in range(60)}
    liq["IWM"] = {"price": 50.0, "median_dollar_volume": 2e9, "sessions": 20}
    captured = {}
    orig = universe.select
    universe.select = lambda liq, today, cur, ever: captured.update(ever=set(ever)) or orig(liq, today, cur, ever)
    try:
        universe.ensure(tmp_path, date(2026, 11, 30), candidates=list(liq), fetch=lambda syms: liq)
    finally:
        universe.select = orig
    assert {"IWM", "SPY", "QQQ"} <= captured["ever"]
    # briefing counts records in parts and the live file
    day = datetime.now(timezone.utc).astimezone(bi.NY).date()
    s = bi.research_today(tmp_path / "journal.jsonl", day)
    assert s["tested"] == 41
