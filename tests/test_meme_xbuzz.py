"""X buzz shadow check (src/meme/xbuzz.py): parsing, budget, back-off, no-key no-op. HTTP is always mocked."""
import asyncio
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from meme import xbuzz  # noqa: E402
from meme.broker import Ledger, append_csv  # noqa: E402

NOW = 1_800_000_000.0
MINT = "8Lz5M4HrAmnSH8xxCJpgPHpfVwLK4Vp7vcyTAnQwpump"


def iso(t):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def make(search, daily=None, key="xflux_test", **cfg):
    got = []
    xb = xbuzz.XBuzz({"min_interval_s": 65, **cfg}, {} if daily is None else daily, lambda m, r: got.append((m, dict(r))),
                     lambda *_: None, key=key, search=search)
    return xb, got


def drive(xb, clock):
    """Run the worker until its queue is drained, with a fake clock that sleep() advances."""
    async def go():
        slept = []

        async def fake_sleep(s):
            slept.append(s)
            clock[0] += s
        t = asyncio.create_task(xb.run(sleep=fake_sleep, clock=lambda: clock[0]))
        for _ in range(200):
            await asyncio.sleep(0.01)
            if xb.q.empty() and all(r.get("status") != "pending" for r in xb.results.values()):
                break
        t.cancel()
        return slept
    return asyncio.run(go())


def test_query_building():
    assert xbuzz.build_query(MINT, "MII") == f'"{MINT}" OR $MII'
    assert xbuzz.build_query(MINT, "GTA6 Coin") == f'"{MINT}"'
    assert xbuzz.build_query(MINT, "🔥DOG") == f'"{MINT}"'
    assert xbuzz.build_query(MINT, "A") == f'"{MINT}"'


def test_summarize_counts_and_missing_fields():
    body = {"data": [{"id": "1", "author_id": "a", "created_at": iso(NOW - 30)},
                     {"id": "2", "author_id": "a", "created_at": iso(NOW - 3000)},
                     {"id": "3", "author_id": "b", "created_at": "Fri Dec 11 23:00:00 +0000 2026"},
                     {"id": "4"}, "junk"]}
    r = xbuzz.summarize(body, NOW)
    assert r["status"] == "ok" and r["posts"] == 4 and r["authors"] == 2
    assert r["posts_10m"] == 1 and r["newest_age_s"] == 30.0
    assert xbuzz.summarize({}, NOW) == {"status": "ok", "posts": 0, "authors": 0, "posts_10m": 0, "newest_age_s": None}
    assert xbuzz.summarize({"data": None}, NOW)["posts"] == 0


def test_no_key_is_noop():
    calls = []
    xb, got = make(lambda *a: calls.append(a), key="")
    assert not xb.enabled
    xb.submit(MINT, "MII")
    asyncio.run(xb.run())            # returns immediately when disabled
    assert calls == [] and got == [] and xb.results == {}


def test_ok_result_and_daily_count_persists_via_ledger():
    led = Ledger(8.0, 8.0)
    xb, got = make(lambda *a: {"data": [{"id": "1", "author_id": "z", "created_at": iso(NOW - 5)}]}, daily=led.xbuzz_daily)
    clock = [NOW]
    xb.submit(MINT, "MII")
    drive(xb, clock)
    assert got[0][1]["status"] == "pending" and got[-1][1]["status"] == "ok" and got[-1][1]["posts"] == 1
    assert led.xbuzz_daily == {xb.today(NOW): 1}
    assert Ledger.from_json(led.to_json(), 8.0).xbuzz_daily == {xb.today(NOW): 1}


def test_daily_budget_blocks():
    import time as _t
    day = xbuzz.XBuzz.today(_t.time())
    calls = []
    xb, got = make(lambda *a: calls.append(a) or {"data": []}, daily={day: 28}, max_per_day=28)
    xb.submit(MINT, "MII")
    assert calls == [] and got[-1][1]["status"] == "skipped_budget"


def test_min_interval_between_calls():
    xb, _ = make(lambda *a: {"data": []}, max_per_day=100)
    clock = [NOW]
    xb.submit("M1", "AA")
    xb.submit("M2", "BB")
    slept = drive(xb, clock)
    assert len(slept) == 1 and abs(slept[0] - 65) < 1e-6


def test_401_disables_and_settles_queue():
    def bad(*a):
        raise xbuzz.HttpError(401, "UNAUTHORIZED", None)
    xb, _ = make(bad)
    clock = [NOW]
    xb.submit("M1", "AA")
    xb.submit("M2", "BB")
    drive(xb, clock)
    assert not xb.enabled
    assert xb.results["M1"]["status"] == "unauthorized" and xb.results["M2"]["status"] == "unauthorized"


def test_429_backs_off_with_retry_after():
    seq = [xbuzz.HttpError(429, "SEARCH_RATE_LIMITED", 120.0), {"data": []}]

    def flaky(*a):
        v = seq.pop(0)
        if isinstance(v, Exception):
            raise v
        return v
    xb, _ = make(flaky, min_interval_s=0, max_per_day=100)
    clock = [NOW]
    xb.submit("M1", "AA")
    xb.submit("M2", "BB")
    slept = drive(xb, clock)
    assert xb.results["M1"]["status"] == "search_rate_limited" and xb.results["M2"]["status"] == "ok"
    assert slept and abs(slept[0] - 120.0) < 1e-6


def test_chip_and_trade_fields():
    assert xbuzz.chip(None) is None
    assert xbuzz.chip({"status": "pending"})["text"] == "X checking…"
    assert xbuzz.chip({"status": "ok", "posts": 1})["text"] == "X 1 post"
    assert xbuzz.chip({"status": "ok", "posts": 12}) == {"text": "X 12 posts", "ok": True}
    assert xbuzz.chip({"status": "error"}) == {"text": "X n/a", "ok": True}
    assert xbuzz.trade_fields(None)["x_status"] == "off"
    assert xbuzz.trade_fields({"status": "ok", "posts": 3, "authors": 2, "posts_10m": 1}) == \
        {"x_posts": 3, "x_authors": 2, "x_posts_10m": 1, "x_status": "ok"}


def test_csv_header_upgrade_keeps_old_rows(tmp_path):
    p = str(tmp_path / "t.csv")
    append_csv(p, ["a", "b"], {"a": 1, "b": 2})
    append_csv(p, ["a", "b", "x_posts"], {"a": 3, "b": 4, "x_posts": 5})
    rows = list(csv.DictReader(open(p)))
    assert [r["a"] for r in rows] == ["1", "3"] and rows[0]["x_posts"] == "" and rows[1]["x_posts"] == "5"
