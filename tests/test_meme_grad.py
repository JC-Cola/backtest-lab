"""WATCH-ONLY graduated-coin recorder (src/meme/grad.py). Websocket and HTTP are always mocked."""
import ast
import asyncio
import gzip
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
from meme import grad, grad_live  # noqa: E402

# Real message captured from wss://pumpportal.fun/api/data after {"method": "subscribeMigration"} (2026-12-16).
MIG = {"signature": "5jM1wmxq4EwxH2N86kGGP3auJM5UwjimW367bJ69cfKJ5W3UiFTTn5rzbWMr2MeEThwS7c5qUGUkxeLhY3jWGM8y",
       "mint": "EjMNivMhyZw2s6KWiARSeaVaMg9FmiFYVRt1qAjWpump", "txType": "migrate", "pool": "pump-amm"}
ACK = {"message": "Subscribed to 'migration' events."}
G = {"sample_s": 60, "track_hours": 6, "max_tracked": 600, "batch": 30, "max_requests_per_min": 60, "give_up_no_data_min": 60}
D = {"url": "https://dex.test/tokens/v1/solana/", "timeout_s": 1.0}


def pair(mint, price="0.000000468", liq=8980.66, dex="pumpswap", addr="8HVXa1PrGb8NHkQcXXYKYEMieR1U4Gt64u1rmDyzog7t", quote="SOL"):
    """Shape of a real DexScreener tokens/v1 pair (trimmed)."""
    return {"chainId": "solana", "dexId": dex, "pairAddress": addr,
            "baseToken": {"address": mint, "name": "whalecoin", "symbol": "whale"},
            "quoteToken": {"address": "So11111111111111111111111111111111111111112", "symbol": quote},
            "priceNative": price, "priceUsd": "0.00002546",
            "txns": {"m5": {"buys": 588, "sells": 414}, "h1": {"buys": 600, "sells": 420}},
            "volume": {"h24": 17320.47, "h1": 17320.47, "m5": 1732.0},
            "priceChange": {"m5": 11.39, "h1": 20.5}, "liquidity": {"base": 193818366, "quote": 74.3465, "usd": liq},
            "fdv": 25464, "marketCap": 25464}


def mint(i):
    return f"{i:04d}" + "A" * 36 + "pump"


def tracker(tmp_path, fetch=None, **g):
    g = dict(g)
    return grad.Tracker({**G, **{k: v for k, v in g.items() if k != "run_start"}}, D, str(tmp_path / "grad"), str(tmp_path / "open.json"), str(tmp_path / "status.json"),
                        log=lambda m: None, fetch=fetch, run_start=g.pop("run_start", 0.0))


def mig(m, at):
    return {"mint": m, "signature": "sig", "pool": "pump-amm", "migrated_at": at}


def done(tr):
    """Lines finished so far this run (written to the run file at close)."""
    return [json.loads(x) for x in tr.done]


def test_parse_real_migration_and_reject_junk():
    m = grad.parse_migration(MIG)
    assert m["mint"] == MIG["mint"] and m["pool"] == "pump-amm" and m["signature"] == MIG["signature"] and m["migrated_at"] > 0
    junk = [ACK, None, "x", [], {"mint": MIG["mint"]}, {**MIG, "txType": "create"}, {**MIG, "mint": "short"},
            {**MIG, "mint": "0" * 44}, {**MIG, "mint": 123}, {"txType": "migrate"}]
    assert all(grad.parse_migration(j) is None for j in junk)


def test_feed_subscribes_and_hands_over_migrations():
    sent, got = [], []
    stop = asyncio.Event()

    class WS:
        def __init__(self):
            self.msgs = [json.dumps(ACK), "not json", json.dumps(MIG)]

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def send(self, s):
            sent.append(json.loads(s))

        async def recv(self):
            if self.msgs:
                return self.msgs.pop(0)
            stop.set()
            await asyncio.sleep(0.01)
            raise asyncio.TimeoutError

    asyncio.run(grad.run_migrations({"ws_url": "wss://x.test", "reconnect_min_s": 0.01, "reconnect_max_s": 0.02},
                                    got.append, stop, log=lambda m: None, connect=lambda *a, **k: WS()))
    assert sent == [{"method": "subscribeMigration"}] and [g["mint"] for g in got] == [MIG["mint"]]


def test_batches_and_rate_limit(tmp_path):
    assert [len(b) for b in grad.batches([mint(i) for i in range(65)], 30)] == [30, 30, 5]
    assert [len(b) for b in grad.batches([mint(i) for i in range(65)], 100)] == [30, 30, 5]     # never above 30
    rl = grad.RateLimiter(3)
    for t in (0.0, 1.0, 2.0):
        assert rl.delay(t) == 0
        rl.note(t)
    assert rl.delay(10.0) == pytest.approx(50.0) and rl.delay(60.0) == 0

    calls = []
    tr = tracker(tmp_path, fetch=lambda ms: calls.append(list(ms)) or [pair(m) for m in ms], max_requests_per_min=2)
    for i in range(70):
        tr.add(mig(mint(i), 1000.0))
    now, slept = [1000.0], []

    async def fake_sleep(s):
        slept.append(s)
        now[0] += s
    orig = asyncio.sleep
    asyncio.sleep = fake_sleep
    try:
        asyncio.run(tr.tick(clock=lambda: now[0]))
    finally:
        asyncio.sleep = orig
    assert [len(c) for c in calls] == [30, 30, 10] and slept == [pytest.approx(60.0)]
    assert tr.n["requests"] == 3 and all(len(tr.active[mint(i)].samples) == 1 for i in range(70))


def test_sample_extraction_and_pair_choice():
    m = MIG["mint"]
    pairs = [pair(m, liq=10.0, dex="pumpfun", addr="curve"), pair(m), pair(m, liq=1e9, quote="USDC"), pair("other")]
    p = grad.best_pair(pairs, m)
    assert p["dexId"] == "pumpswap"
    row = grad.extract_sample(p, 61.234)
    assert dict(zip(grad.COLS, row)) == {"t": 61.2, "pn": 4.68e-07, "pu": 2.546e-05, "liq": 8980.66, "mc": 25464.0,
                                         "v5": 1732.0, "v1h": 17320.5, "b5": 588, "s5": 414, "b1h": 600, "s1h": 420,
                                         "pc5": 11.39, "pc1h": 20.5}
    assert grad.best_pair([{"baseToken": {"address": m}}], m) is None
    assert grad.extract_sample({"priceNative": "x"}, 1)[1:] == [None] * (len(grad.COLS) - 1)


def test_unknown_coin_gets_no_sample_then_gives_up_after_60_min(tmp_path):
    tr = tracker(tmp_path)
    tr.add(mig(mint(1), 0.0))
    tr.add(mig(mint(2), 0.0))
    tr.apply([pair(mint(2))], [mint(1), mint(2)], 60.0)
    assert tr.active[mint(1)].samples == [] and len(tr.active[mint(2)].samples) == 1
    tr.expire(3599.0)
    assert set(tr.active) == {mint(1), mint(2)}
    tr.expire(3600.0)
    assert set(tr.active) == {mint(2)}
    (r,) = done(tr)
    assert r["mint"] == mint(1) and r["ended"] == "no_data" and r["samples"] == []
    assert not (tmp_path / "grad").exists()                         # nothing is written before the run ends


def test_finishes_at_6h_with_pair_changes_and_symbol(tmp_path):
    tr = tracker(tmp_path)
    tr.add(mig(mint(1), 0.0))
    tr.apply([pair(mint(1))], [mint(1)], 60.0)
    tr.apply([pair(mint(1))], [mint(1)], 120.0)
    tr.apply([pair(mint(1), addr="NEW")], [mint(1)], 180.0)
    assert not tr.add(mig(mint(1), 5.0))                                  # duplicate
    tr.expire(6 * 3600 - 1)
    assert mint(1) in tr.active
    tr.expire(6 * 3600)
    (r,) = done(tr)
    assert r["ended"] == "done" and r["symbol"] == "whale" and len(r["samples"]) == 3 and r["cols"] == grad.COLS
    assert [p[2] for p in r["pairs"]] == ["8HVXa1PrGb8NHkQcXXYKYEMieR1U4Gt64u1rmDyzog7t", "NEW"]
    assert not tr.add(mig(mint(1), 10.0)) and tr.n["finished"] == 1        # finished coins are not re-tracked


def test_cap_skips_and_counts(tmp_path):
    tr = tracker(tmp_path, max_tracked=2)
    assert [tr.add(mig(mint(i), 0.0)) for i in range(4)] == [True, True, False, False]
    assert tr.n["skipped_cap"] == 2 and tr.n["migrations_seen"] == 4


def test_run_file_open_state_and_resume_across_restart(tmp_path):
    tr = tracker(tmp_path, run_start=5.0 * 3600)
    for i, at in ((1, 0.0), (2, 5 * 3600.0), (3, 5.5 * 3600), (4, 5.1 * 3600)):
        tr.add(mig(mint(i), at))
        if i < 4:
            tr.apply([pair(mint(i))], [mint(i)], at + 60)
    tr.add(mig(mint(9), 0.0))
    tr.active[mint(9)].samples.append([1.0] + [None] * 12)          # fake: will finish "done" at close
    tr.active[mint(9)].last_t = 1.0
    tr.active[mint(9)].migrated_at = 5.6 * 3600 - 6 * 3600
    path = tr.close(5.6 * 3600)
    assert os.path.basename(path) == "1970-01-01T0500Z.jsonl.gz"
    recs = {r["mint"]: r for r in grad.read_grad(path)}
    assert recs[mint(9)]["ended"] == "done" and {recs[mint(i)]["ended"] for i in (1, 2, 3)} == {"continues"}
    assert mint(4) not in recs                                      # open, nothing this run: no line
    st = json.load(open(tmp_path / "open.json"))
    assert len(st["coins"]) == 4 and all("samples" not in c and "pairs" not in c for c in st["coins"])
    c2 = next(c for c in st["coins"] if c["mint"] == mint(2))
    assert c2["pair"] == ["pumpswap", "8HVXa1PrGb8NHkQcXXYKYEMieR1U4Gt64u1rmDyzog7t"] and c2["last_t"] == 60.0

    tr2 = tracker(tmp_path, run_start=6.2 * 3600)
    assert tr2.load_open(6.2 * 3600) == 4                          # coin 1 ran out during the gap; coin 4 never had data
    assert set(tr2.active) == {mint(2), mint(3)} and tr2.active[mint(2)].samples == []
    assert sorted((r["mint"], r["ended"]) for r in done(tr2)) == [(mint(1), "done"), (mint(4), "no_data")]
    tr2.apply([pair(mint(2))], [mint(2)], 6.25 * 3600)
    assert tr2.active[mint(2)].pairs == []                          # same pair as last run: not repeated
    tr2.apply([pair(mint(2), addr="NEW")], [mint(2)], 6.3 * 3600)
    path2 = tr2.close(6.3 * 3600, resume=False)                     # --no-resume: everything left goes out as run_end
    assert path2 != path and os.path.basename(path2) == "1970-01-01T0612Z.jsonl.gz"
    assert json.load(open(tmp_path / "open.json"))["coins"] == []
    assert len(grad.read_grad(path)) == 4                           # the first run's file is untouched

    merged = {c["mint"]: c for c in grad.load_dir(str(tmp_path / "grad"))}
    m2 = merged[mint(2)]                                             # split across two run files
    assert m2["ended"] == "run_end" and [r[0] for r in m2["samples"]] == [60.0, 1.25 * 3600, 1.3 * 3600]
    assert [p[2] for p in m2["pairs"]] == ["8HVXa1PrGb8NHkQcXXYKYEMieR1U4Gt64u1rmDyzog7t", "NEW"] and m2["symbol"] == "whale"
    assert merged[mint(1)]["ended"] == "done" and len(merged[mint(1)]["samples"]) == 1
    assert merged[mint(4)]["ended"] == "no_data" and merged[mint(4)]["samples"] == []
    tr2.write_status(1.0, final=True)
    st = json.load(open(tmp_path / "status.json"))
    assert st["final"] and st["finished"] == 4 and st["ended"] == {"done": 1, "no_data": 1, "run_end": 2}


def test_open_state_stays_small(tmp_path):
    tr = tracker(tmp_path)
    for i in range(600):
        tr.add(mig(mint(i), 0.0))
    for k in range(30):
        tr.apply([pair(mint(i)) for i in range(600)], [mint(i) for i in range(600)], 60.0 * (k + 1))
    tr.close(1900.0)
    assert len(json.load(open(tmp_path / "open.json"))["coins"]) == 600
    assert os.path.getsize(tmp_path / "open.json") < 200_000


def test_corrupt_open_file_is_ignored(tmp_path):
    (tmp_path / "open.json").write_text("{not json")
    assert tracker(tmp_path).load_open(0.0) == 0


def test_merge_order_and_truncated_or_corrupt_files(tmp_path):
    d = tmp_path / "grad"
    row = lambda t: [t] + [1.0] * 12
    a = {"kind": "grad", "run": "A", "mint": "m", "symbol": "", "samples": [row(60), row(120)], "pairs": [[60, "x", "P"]],
         "ended": "continues"}
    b = {"kind": "grad", "run": "B", "mint": "m", "symbol": "S", "samples": [row(400)], "pairs": [[400, "x", "P"]], "ended": "done"}
    grad.write_lines(str(d / "2026-12-17T0600Z.jsonl.gz"), [json.dumps(b), "garbage", json.dumps({"kind": "other"})])
    grad.write_lines(str(d / "2026-12-17T0000Z.jsonl.gz"), [json.dumps(a)])
    (c,) = grad.load_dir(str(d))
    assert [r[0] for r in c["samples"]] == [60, 120, 400] and c["ended"] == "done" and c["symbol"] == "S"
    assert c["pairs"] == [[60, "x", "P"]] and c["runs"] == ["A", "B"]
    p = str(d / "2026-12-17T1200Z.jsonl.gz")
    grad.write_lines(p, [json.dumps({**b, "mint": f"k{i}", "run": "C"}) for i in range(300)])
    data = open(p, "rb").read()
    open(p, "wb").write(data[:len(data) // 2])                       # killed mid-write
    part = grad.read_grad(p)
    assert 0 < len(part) < 300 and all(r["mint"].startswith("k") for r in part)
    open(p, "wb").write(b"\x1f\x8b\x08junk" + data)              # corrupt start, valid member after it
    assert len(grad.read_grad(p)) == 300
    assert grad.read_grad(str(d / "missing.gz")) == []
    with gzip.open(str(d / "2026-12-17T0000Z.jsonl.gz"), "rt") as f:  # plain gzip readers work too
        assert json.loads(f.readline())["mint"] == "m"


def test_summary_merges_runs_and_reports_horizons(tmp_path):
    import meme_grad
    out = tmp_path / "grad"
    rows = lambda pts: [[t, pn] + [None] * (len(grad.COLS) - 2) for t, pn in pts]
    base = {"kind": "grad", "mint": "a", "cols": grad.COLS, "pairs": []}
    grad.write_lines(str(out / "2026-12-17T0000Z.jsonl.gz"), [
        json.dumps({**base, "ended": "continues", "samples": rows([(60, 1.0), (3600, 2.0)])}),
        json.dumps({**base, "mint": "b", "ended": "no_data", "samples": []})])
    grad.write_lines(str(out / "2026-12-17T0600Z.jsonl.gz"), [
        json.dumps({**base, "ended": "done", "samples": rows([(10800, 0.5), (21590, 6.0)])})])
    s = meme_grad.summary(str(out))
    assert "coins recorded: 2" in s and "ended: done=1, no_data=1" in s and "reached 1h: 1  median change +100.0%" in s
    assert "reached 3h: 1  median change -50.0%" in s and "reached 6h: 1  median change +500.0%" in s


def test_bot_does_not_import_grad():
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "meme")
    tree = ast.parse(open(os.path.join(root, "bot.py")).read())
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            names.add(node.module or "")
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
    assert not any(n == "grad" or n.endswith(".grad") for n in names)
    for fn in ("grad.py", "grad_live.py"):
        src = ast.parse(open(os.path.join(root, fn)).read())
        mods = {n.module for n in ast.walk(src) if isinstance(n, ast.ImportFrom)} | \
               {a.name for n in ast.walk(src) if isinstance(n, ast.Import) for a in n.names}
        assert not mods & {"meme", "bot", "chain", "feed", "broker", "live"} and None not in mods   # nothing the bot runs
        assert mods & {"grad", "grad_live", "meme.grad", "meme.grad_live"} <= {"grad_live"}


# ---- live status ----------------------------------------------------------------------------------------------------
LIVE_ENV = {"BACKTEST_LIVE_URL": "https://x.test", "BACKTEST_LIVE_KEY": "k", "BACKTEST_LIVE_TOKEN": "t"}


def test_snapshot_shape_and_size(tmp_path):
    tr = tracker(tmp_path, run_start=0.0)
    for i in range(600):
        tr.add(mig(mint(i), float(i)))
    for k in range(360):
        price = f"{0.000000468 * (1 + k / 100):.9f}"
        tr.apply([pair(mint(i), price=price) for i in range(600)], [mint(i) for i in range(600)], 600.0 + 60.0 * k)
    tr.recorded_before = 7
    now = 600.0 + 60 * 359
    snap = tr.snapshot(now, 6 * 3600.0)
    assert len(json.dumps(snap, separators=(",", ":"))) < 200_000
    assert snap["v"] == 1 and snap["run"] == "1970-01-01T0000Z" and snap["started_at"] == "1970-01-01T00:00:00Z"
    assert snap["ends_at"] == "1970-01-01T06:00:00Z" and snap["recorded_before"] == 7
    assert snap["counts"] == {"open": 600, "migrations_seen": 600, "tracked": 600, "finished": 0, "samples": 216000,
                              "requests": 0, "dex_errors": 0, "resumed": 0, "skipped_cap": 0}
    assert snap["ended"] == {} and snap["last_hour"] == 0          # all 600 received more than an hour before `now`
    assert len(snap["coins"]) == 40 and [c["mint"] for c in snap["coins"][:2]] == [mint(599), mint(598)]
    c = snap["coins"][0]
    assert set(c) == {"mint", "symbol", "age_s", "pu", "mult", "liq", "mc", "v5", "b5", "s5", "pc5", "pc1h", "dex", "n"}
    assert c["age_s"] == int(now - 599) and c["pu"] == 2.546e-05 and c["mult"] == 1.0 and c["n"] == 360
    assert c["liq"] == 8980.66 and c["mc"] == 25464 and c["b5"] == 588 and c["s5"] == 414 and c["pc1h"] == 20.5
    assert c["dex"] == "pumpswap" and c["symbol"] == "whale" and len(snap["movers"]) == 5
    tr = tracker(tmp_path)
    tr.add(mig(mint(900), 1000.0))                                  # open, never sampled
    (v,) = tr.snapshot(1000.0, 0.0)["coins"]
    assert v["pu"] is None and v["mult"] is None and v["liq"] is None and v["dex"] == "" and v["n"] == 0


def test_mult_and_first_pu_survive_state_round_trip(tmp_path):
    tr = tracker(tmp_path, run_start=0.0)
    tr.add(mig(mint(1), 0.0))
    tr.add(mig(mint(2), 0.0))
    p = pair(mint(1))
    tr.apply([{**p, "priceUsd": "0"}], [mint(1)], 30.0)            # non-positive price: not the first price
    assert tr.active[mint(1)].first_pu is None
    for k, usd in enumerate(("0.00002", "0.00003", "0.00004")):
        tr.apply([{**p, "priceUsd": usd}, {**pair(mint(2)), "priceUsd": "0.00001"}], [mint(1), mint(2)], 60.0 * (k + 1))
    snap = tr.snapshot(200.0, 0.0)
    m1 = next(c for c in snap["coins"] if c["mint"] == mint(1))
    assert tr.active[mint(1)].first_pu == 2e-05 and m1["mult"] == 2.0 and m1["n"] == 4
    assert [c["mint"] for c in snap["movers"]] == [mint(1), mint(2)]
    tr.close(200.0)
    tr2 = tracker(tmp_path, run_start=300.0)
    tr2.load_open(300.0)
    assert tr2.active[mint(1)].first_pu == 2e-05
    tr2.apply([{**p, "priceUsd": "0.00005"}], [mint(1)], 360.0)
    m1 = next(c for c in tr2.snapshot(360.0, 0.0)["coins"] if c["mint"] == mint(1))
    assert m1["mult"] == 2.5 and m1["n"] == 1
    assert tr2.snapshot(360.0, 0.0)["movers"] == []                # fewer than 3 samples this run


def test_old_open_state_without_first_pu_loads(tmp_path):
    old = {"mint": mint(1), "migrated_at": 0.0, "symbol": "x", "signature": "s", "pool": "p", "pair": ["d", "a"], "last_t": 60.0}
    (tmp_path / "open.json").write_text(json.dumps({"saved_at": 1.0, "run": "r", "coins": [old, {**old, "mint": mint(2), "first_pu": "junk"}]}))
    tr = tracker(tmp_path)
    assert tr.load_open(100.0) == 2
    assert tr.active[mint(1)].first_pu is None and tr.active[mint(2)].first_pu is None
    tr.apply([pair(mint(1))], [mint(1)], 120.0)
    assert tr.active[mint(1)].first_pu == 2.546e-05


def test_last_hour_counts_receipts_and_recorded_before(tmp_path):
    tr = tracker(tmp_path)
    for i, at in enumerate((0.0, 100.0, 3000.0, 3650.0, 3650.0)):  # the last is a duplicate: still a received migration
        tr.add(mig(mint(min(i, 3)), at))
    assert tr.snapshot(3650.0, 0.0)["last_hour"] == 4
    assert tr.snapshot(3700.0, 0.0)["last_hour"] == 3
    assert tr.snapshot(7300.0, 0.0)["last_hour"] == 0 and len(tr.received) == 0
    assert tr.count_before() == 0
    d = tmp_path / "grad"
    grad.write_lines(str(d / "2026-12-17T0000Z.jsonl.gz"), [tr.active[mint(1)].line("A", "continues")] * 3)
    grad.write_lines(str(d / "2026-12-17T0600Z.jsonl.gz"), [tr.active[mint(2)].line("B", "done")] * 2)
    data = open(d / "2026-12-17T0600Z.jsonl.gz", "rb").read()
    open(d / "2026-12-17T1200Z.jsonl.gz", "wb").write(data[:len(data) - 4])      # truncated: tolerant reader
    assert tr.count_before() == 2 and tr.snapshot(0.0, 0.0)["recorded_before"] == 2   # distinct coins


def test_push_is_noop_without_env(tmp_path, monkeypatch):
    for v in grad_live.VARS:
        monkeypatch.delenv(v, raising=False)
    calls = []
    monkeypatch.setattr(grad_live.urllib.request, "urlopen", lambda *a, **k: calls.append(a))
    tr = tracker(tmp_path)
    assert grad_live.put("running", {}, None, None) is False
    assert asyncio.run(grad_live.push(tr, "idle", 0.0, 0.0)) is False
    asyncio.run(asyncio.wait_for(grad_live.publish_loop(tr, 0.0, asyncio.Event(), 0.01), 1.0))   # returns at once
    assert calls == []


def test_push_posts_snapshot_and_swallows_http_errors(tmp_path, monkeypatch, capsys):
    for k, v in LIVE_ENV.items():
        monkeypatch.setenv(k, v)
    sent = []

    class Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b'{"ok":true}'

    def ok(req, timeout):
        sent.append((req.full_url, dict(req.header_items()), json.loads(req.data), timeout))
        return Resp()
    monkeypatch.setattr(grad_live.urllib.request, "urlopen", ok)
    tr = tracker(tmp_path, run_start=0.0)
    tr.add(mig(mint(1), 0.0))
    assert asyncio.run(grad_live.push(tr, "running", 60.0, 3600.0)) is True
    url, headers, body, timeout = sent[0]
    assert url == "https://x.test/rest/v1/rpc/grad_put" and headers["Apikey"] == "k" and timeout == 5
    assert body["p_token"] == "t" and body["p_status"] == "running" and body["p_snapshot"]["counts"]["open"] == 1
    assert body["p_started_at"] == "1970-01-01T00:00:00Z" and body["p_ends_at"] == "1970-01-01T01:00:00Z"

    def boom(req, timeout):
        raise grad_live.urllib.error.HTTPError(req.full_url, 500, "err", {}, None)
    monkeypatch.setattr(grad_live.urllib.request, "urlopen", boom)
    grad_live._last_warn[0] = None
    logs = []
    assert asyncio.run(grad_live.push(tr, "idle", 60.0, 3600.0, logs.append)) is False
    assert asyncio.run(grad_live.push(tr, "idle", 60.0, 3600.0, logs.append)) is False
    assert logs == ["grad live: grad_put failed (HTTPError500)"]   # at most once a minute, no secrets
    tr.snapshot = lambda *a: 1 / 0                                  # even a broken snapshot never raises
    assert asyncio.run(grad_live.push(tr, "idle", 60.0, 3600.0, logs.append)) is False
    assert not any(s in "".join(logs) + capsys.readouterr().out for s in ("x.test", "=k", "t\"", "k\""))


def test_publish_loop_pushes_running_until_stop(tmp_path, monkeypatch):
    for k, v in LIVE_ENV.items():
        monkeypatch.setenv(k, v)
    statuses = []
    monkeypatch.setattr(grad_live, "put", lambda status, *a, **k: statuses.append(status) or True)

    async def go():
        stop = asyncio.Event()
        task = asyncio.create_task(grad_live.publish_loop(tracker(tmp_path), 0.0, stop, 1.0))
        await asyncio.sleep(0.05)
        stop.set()
        await asyncio.wait_for(task, 1.0)
    asyncio.run(go())
    assert statuses == ["running"]
