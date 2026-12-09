"""News-memory backfill: historical shocks, resumable label cache, Gemini -> Groq fallback, request shapes (fake providers/HTTP, no network)."""
import json
from datetime import date, timedelta

import pytest

import news_backfill as nb
import news_memory as nm
import news_review as nr

GOOD = {"catalyst": "earnings", "company_specific": True, "is_new": True, "sentiment": 2, "bull_case": "b", "bear_case": "r",
        "direction": "continue", "confidence": 0.7, "rationale": "x"}


def days(n, start=date(2026, 6, 1)):
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(str(d))
        d += timedelta(days=1)
    return out


def inputs():
    ds = days(86)
    rows, px = [], 100.0
    for k, d in enumerate(ds):
        r = 0.05 if k == 79 else (0.01 if k % 2 else -0.01)
        rows.append((d, px, px * (1 + r)))
        px *= 1 + r
    spy = [(d, 100.0, 100.0) for d in ds]
    arts = {"X": [{"id": 1, "created_at": ds[79] + "T14:00:00Z", "headline": "X beats", "symbols": ["X"]},
                  {"id": 2, "created_at": ds[30] + "T14:00:00Z", "headline": "old, not a shock day", "symbols": ["X"]}]}
    return {"X": rows, "SPY": spy}, arts, ds


class Fake:
    def __init__(self, name, reply=GOOD, fail=False):
        self.name, self.model, self.tag, self.fail, self.reply, self.prompts = name, name + "-m", f"backfill:{name}-m", fail, reply, []

    def label(self, prompt):
        self.prompts.append(prompt)
        if self.fail:
            raise nb.ProviderError("HTTP 429")
        return self.reply


def test_historical_shocks_use_the_shadow_definition():
    bars, arts, ds = inputs()
    shocks = nb.historical_shocks(["X"], bars, arts)
    assert [(s["symbol"], s["date"]) for s in shocks] == [("X", ds[79])]
    s = shocks[0]
    assert s["headlines"] == ["X beats"] and s["mult"] > 3 and s["relvol"] is None and "abn" in s
    assert nb.historical_shocks(["X"], bars, {"X": []}) == []                   # a shock without news is not a news shock


def test_run_labels_caches_resumes_and_builds_events(tmp_path):
    bars, arts, ds = inputs()
    cache = tmp_path / "labels.jsonl"
    a, mem = Fake("a"), {"events": [], "table": {}}
    s = nb.run(["X"], bars, arts, [a], cache, mem, today="2026-12-01")
    assert s["shocks"] == 1 and s["labeled"] == 1 and s["failed"] == 0 and s["events"] == 1 and s["per_catalyst"] == {"earnings": 1}
    e = mem["events"][0]
    assert e["source"] == "backfill:a-m" and e["dir"] == "up" and set(e["out"]) == {"1", "5"}
    assert json.loads(cache.read_text())["key"] == f"X|{ds[79]}"
    assert a.prompts[0] == nr.build_prompt(nb.historical_shocks(["X"], bars, arts)[0])    # the same prompt as the live review
    b = Fake("b")
    s2 = nb.run(["X"], bars, arts, [b], cache, {"events": [], "table": {}})
    assert s2["labeled"] == 0 and s2["events"] == 1 and b.prompts == []          # resumed from the cache, no call


def test_failures_are_counted_not_cached_and_retried_next_time(tmp_path):
    bars, arts, _ = inputs()
    cache = tmp_path / "labels.jsonl"
    s = nb.run(["X"], bars, arts, [Fake("a", fail=True), Fake("b", reply={"catalyst": "nonsense"})], cache, {"events": [], "table": {}})
    assert s["failed"] == 1 and s["events"] == 0 and not cache.exists()
    assert nb.run(["X"], bars, arts, [Fake("a")], cache, {"events": [], "table": {}})["labeled"] == 1


def test_provider_fallback_and_max_new(tmp_path):
    bars, arts, _ = inputs()
    sh = nb.historical_shocks(["X"], bars, arts)[0]
    dead, live = Fake("gem", fail=True), Fake("groq")
    r, tag = nb.label_one(sh, [dead, live])
    assert r["status"] == "ok" and tag == "backfill:groq-m" and len(dead.prompts) == 1
    assert nb.label_one(sh, [dead]) == (None, None)
    s = nb.run(["X"], bars, arts, [live], tmp_path / "c.jsonl", None, max_new=0)
    assert s["labeled"] == 0 and s["not_attempted"] == 1


def test_live_events_survive_a_backfill_and_replace_same_id(tmp_path):
    bars, arts, ds = inputs()
    live = {"id": f"X|{ds[79]}", "source": "live", "catalyst": "m_and_a", "dir": "up", "out": {}}
    other = {"id": "Y|2026-01-01", "source": "live", "catalyst": "product", "dir": "down", "out": {}}
    mem = {"events": [live, other], "table": {}}
    nb.run(["X"], bars, arts, [Fake("a")], tmp_path / "c.jsonl", mem)
    assert {e["id"]: e["catalyst"] for e in mem["events"]} == {live["id"]: "m_and_a", other["id"]: "product"}


def test_gemini_and_groq_request_shapes_and_retry_pacing():
    sent, naps = [], []
    reply_g = {"candidates": [{"content": {"parts": [{"text": json.dumps(GOOD)}]}}]}
    g = nb.gemini("KEY-G", post=lambda url, headers, body, **k: sent.append((url, headers, body)) or reply_g, sleep=naps.append, clock=lambda: 0.0)
    assert g.label("PROMPT") == GOOD and g.tag == "backfill:gemini-3.5-flash-lite"
    url, headers, body = sent[0]
    assert "gemini-3.5-flash-lite:generateContent" in url and "KEY-G" not in url and headers["x-goog-api-key"] == "KEY-G"
    assert body["contents"][0]["parts"][0]["text"] == "PROMPT" and body["generationConfig"]["responseMimeType"] == "application/json"
    assert "maximum" not in json.dumps(body["generationConfig"]["responseSchema"])
    reply_q = {"choices": [{"message": {"content": json.dumps(GOOD)}}]}
    q = nb.groq("KEY-Q", post=lambda url, headers, body, **k: sent.append((url, headers, body)) or reply_q, sleep=naps.append, clock=lambda: 0.0)
    assert q.label("PROMPT") == GOOD and q.tag == "backfill:llama-3.3-70b-versatile"
    url, headers, body = sent[1]
    assert url.endswith("/chat/completions") and headers["Authorization"] == "Bearer KEY-Q" and body["response_format"] == {"type": "json_object"}
    assert body["messages"][1] == {"role": "user", "content": "PROMPT"}
    # 429 is retried with a pause, other errors are not; a provider that keeps failing is switched off
    n = []

    def flaky(url, headers, body, **k):
        n.append(1)
        if len(n) < 3:
            raise nb.ProviderError("HTTP 429")
        return reply_g
    g2 = nb.gemini("K", post=flaky, sleep=naps.append, clock=lambda: 0.0)
    assert g2.label("p") == GOOD and len(n) == 3 and naps
    bad = nb.gemini("K", post=lambda *a, **k: (_ for _ in ()).throw(nb.ProviderError("HTTP 400")), sleep=lambda s: None, clock=lambda: 0.0)
    for _ in range(nb.DEAD_AFTER):
        with pytest.raises(nb.ProviderError):
            bad.label("p")
    with pytest.raises(nb.ProviderError, match="disabled"):
        bad.label("p")


def test_providers_from_env_order_and_no_keys():
    assert nb.providers_from_env({}) == []
    p = nb.providers_from_env({"GROQ_API_KEY": "x", "GOOGLE_API_KEY": "y"})
    assert [x.name for x in p] == ["gemini", "groq"]
