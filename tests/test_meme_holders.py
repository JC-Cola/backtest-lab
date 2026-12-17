"""Helius holder fill for RugCheck reports without holders (src/meme/holders.py). RPC is always mocked."""
import asyncio
import io
import json
import os
import sys
import urllib.error

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from meme import holders, rugcheck, wallets  # noqa: E402
from meme.common import Tok  # noqa: E402

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "config", "meme_paper.json")) as f:
    CFG = json.load(f)
RC, HC = CFG["rugcheck"], CFG["holders"]
KEY = "test-helius-key-123"
SUPPLY = 10 ** 15


def k(i: int) -> str:
    return wallets.b58(bytes([i + 1]) * 32)


MINT, CURVE, CREATOR = k(1), k(2), k(3)
CURVE_ACC = k(4)
TOK = Tok(MINT, "SYM", CURVE, CREATOR, 1e-8, 0.0)
CREATOR_ATA = wallets.token_account(CREATOR, MINT, wallets.TOKEN_PROGRAMS[0])


def rc_empty(**kw):
    """What RugCheck returns for brand-new coins since 2026-12-17."""
    rep = {"creator": "", "creatorBalance": 0, "token": {"supply": SUPPLY, "decimals": 6}, "mintAuthority": None,
           "freezeAuthority": None, "rugged": False, "risks": [{"name": "Low Liquidity"}], "score_normalised": 3,
           "totalHolders": 0, "topHolders": []}
    rep.update(kw)
    return rep


def tacc(owner, amount, mint=MINT):
    return {"data": {"parsed": {"type": "account", "info": {"mint": mint, "owner": owner,
                                                            "tokenAmount": {"amount": str(amount), "decimals": 6}}}}}


def chain(largest=None, creator_ata=None, mint_auth=None, freeze_auth=None):
    """{address: (owner, amount)} for the largest accounts; creator_ata = creator's standard-account balance or None."""
    largest = largest if largest is not None else {CURVE_ACC: (CURVE, 80 * 10 ** 13),
                                                   **{k(10 + i): (k(30 + i), 10 ** 12) for i in range(10)}}
    accts = {a: tacc(o, amt) for a, (o, amt) in largest.items()}
    if creator_ata is not None:
        accts[CREATOR_ATA] = tacc(CREATOR, creator_ata)
    mint = {"data": {"parsed": {"type": "mint", "info": {"supply": str(SUPPLY), "decimals": 6, "mintAuthority": mint_auth,
                                                         "freezeAuthority": freeze_auth}}}}

    def rpc(method, params):
        if method == "getTokenLargestAccounts":
            return [{"address": a, "amount": str(amt)} for a, (_o, amt) in largest.items()]
        if method == "getAccountInfo":
            return mint
        if method == "getMultipleAccounts":
            return [accts.get(a) for a in params[0]]
        raise AssertionError(method)
    return rpc


def client(monkeypatch, rpc=None, key=KEY, logs=None, cfg=None):
    monkeypatch.setenv("HELIUS_API_KEY", key) if key else monkeypatch.delenv("HELIUS_API_KEY", raising=False)
    c = holders.HolderClient(cfg or HC, (logs if logs is not None else []).append)
    calls = []
    if rpc:
        def fake(method, params):
            calls.append(method)
            return rpc(method, params)
        monkeypatch.setattr(c, "_rpc", fake)
    c.calls = calls
    return c


def judge(c, report):
    rep = asyncio.run(c.fill(report, TOK))
    return rugcheck.evaluate(rep, {TOK.creator}, TOK.curve_key, RC)


def test_token_account_matches_the_study():
    for o in (CREATOR, k(40)):
        for prog in wallets.TOKEN_PROGRAMS:
            assert holders.token_account(o, MINT, prog) == wallets.token_account(o, MINT, prog)
    assert holders.TOKEN_PROGRAMS == wallets.TOKEN_PROGRAMS


def test_empty_rugcheck_holders_are_filled_from_helius(monkeypatch):
    assert rugcheck.evaluate(rc_empty(), {CREATOR}, CURVE, RC)[1] == "rugcheck_incomplete"     # the bug
    c = client(monkeypatch, chain(creator_ata=0))
    ok, reason, m = judge(c, rc_empty())
    assert ok and reason == "ok", reason
    assert m["holders_from"] == "helius" and m["creator_pct"] == 0
    assert m["top10_pct"] == pytest.approx(1.0)                  # the curve's 80% is excluded
    assert sorted(c.calls) == ["getAccountInfo", "getMultipleAccounts", "getTokenLargestAccounts"]   # 3 calls
    assert c.filled == 1


def test_curve_account_excluded_and_concentration_still_judged(monkeypatch):
    big = {CURVE_ACC: (CURVE, 50 * 10 ** 13), **{k(10 + i): (k(30 + i), 4 * 10 ** 13) for i in range(10)}}
    ok, reason, m = judge(client(monkeypatch, chain(big)), rc_empty())
    assert reason == "top10_holders_gt_limit" and m["top10_pct"] == pytest.approx(40.0)
    rep = asyncio.run(client(monkeypatch, chain()).fill(rc_empty(), TOK))
    assert rep["topHolders"][0]["owner"] == CURVE                 # listed like RugCheck lists it; evaluate drops it


def test_creator_pct_from_creator_account_and_from_list(monkeypatch):
    ok, reason, m = judge(client(monkeypatch, chain(creator_ata=5 * 10 ** 12)), rc_empty())
    assert reason == "creator_holds_gt_limit" and m["creator_pct"] == pytest.approx(0.5)
    in_list = {CURVE_ACC: (CURVE, 80 * 10 ** 13), k(50): (CREATOR, 2 * 10 ** 12), k(51): (k(70), 10 ** 12)}
    ok, reason, m = judge(client(monkeypatch, chain(in_list)), rc_empty())
    assert reason == "creator_holds_gt_limit" and m["creator_pct"] == pytest.approx(0.2)
    two = {CURVE_ACC: (CURVE, 80 * 10 ** 13), k(52): (k(71), 10 ** 12), k(53): (k(71), 10 ** 12)}
    rep = asyncio.run(client(monkeypatch, chain(two)).fill(rc_empty(), TOK))
    assert [h["amount"] for h in rep["topHolders"] if h["owner"] == k(71)] == [2 * 10 ** 12]    # summed per owner


def test_authorities_and_rugcheck_risks_still_apply(monkeypatch):
    assert judge(client(monkeypatch, chain(mint_auth=k(60))), rc_empty())[1] == "mint_authority"
    assert judge(client(monkeypatch, chain(freeze_auth=k(60))), rc_empty())[1] == "freeze_authority"
    assert judge(client(monkeypatch, chain()), rc_empty(freezeAuthority=k(61)))[1] == "freeze_authority"   # either source
    bad = rc_empty(risks=[{"name": "Copycat token"}])
    assert judge(client(monkeypatch, chain()), bad)[1] == "risk:copycat token"


def test_helius_failure_or_bad_data_keeps_the_reject(monkeypatch):
    def boom(method, params):
        raise holders.HolderError("429")
    c = client(monkeypatch, boom)
    assert judge(c, rc_empty())[1] == "rugcheck_incomplete" and c.failed == 1
    closed = chain()
    def missing(method, params):                                  # one listed account vanished between calls
        v = closed(method, params)
        return [None] + v[1:] if method == "getMultipleAccounts" else v
    assert judge(client(monkeypatch, missing), rc_empty())[1] == "rugcheck_incomplete"
    def other_mint(method, params):
        v = closed(method, params)
        return [tacc(CURVE, 1, mint=k(99))] + v[1:] if method == "getMultipleAccounts" else v
    assert judge(client(monkeypatch, other_mint), rc_empty())[1] == "rugcheck_incomplete"
    def slow(method, params):
        import time
        time.sleep(0.5)
        return closed(method, params)
    c = client(monkeypatch, slow, cfg={**HC, "timeout_s": 0.1})
    assert judge(c, rc_empty())[1] == "rugcheck_incomplete" and c.failed == 1
    no_creator = Tok(MINT, "SYM", CURVE, "", 1e-8, 0.0)          # can't judge the creator: no fill
    c = client(monkeypatch, chain())
    assert asyncio.run(c.fill(rc_empty(), no_creator)) == rc_empty() and c.calls == []


def test_no_rugcheck_answer_is_never_filled(monkeypatch):
    c = client(monkeypatch, chain())
    assert asyncio.run(c.fill(None, TOK)) is None                 # 400 / error: risks unknown -> rugcheck_error
    no_risks = rc_empty(); del no_risks["risks"]
    assert asyncio.run(c.fill(no_risks, TOK)) is no_risks
    full = rc_empty(topHolders=[{"owner": CURVE, "pct": 60.0}, {"owner": k(70), "pct": 1.0}])
    assert asyncio.run(c.fill(full, TOK)) is full                 # RugCheck's own holders win
    assert c.calls == []
    assert rugcheck.evaluate(full, {CREATOR}, CURVE, RC)[2]["holders_from"] == "rugcheck"


def test_no_key_is_unchanged_behaviour(monkeypatch):
    c = client(monkeypatch, chain(), key="")
    assert not c.enabled
    rep = rc_empty()
    assert asyncio.run(c.fill(rep, TOK)) is rep and c.calls == []
    assert judge(c, rc_empty())[1] == "rugcheck_incomplete"


def test_key_never_appears_in_logs_or_errors(monkeypatch, capsys):
    logs = []
    c = client(monkeypatch, logs=logs, cfg={**HC, "base_url": "https://rpc.invalid"})
    seen = []

    def fake_urlopen(req, timeout=None):
        seen.append(req.full_url)
        if len(seen) == 1:
            raise urllib.error.HTTPError(req.full_url, 401, f"bad key for {req.full_url}", {}, io.BytesIO(b""))
        raise urllib.error.URLError(f"failed {req.full_url}")
    monkeypatch.setattr(holders.urllib.request, "urlopen", fake_urlopen)
    for _ in range(2):
        assert judge(c, rc_empty())[1] == "rugcheck_incomplete"
    assert seen and all(KEY in u for u in seen)                  # the key is really in the URL...
    with pytest.raises(holders.HolderError) as e:
        c._rpc("getAccountInfo", [MINT])
    out = capsys.readouterr()
    text = "\n".join(logs) + str(e.value) + repr(e.value) + str(e.value.__cause__) + out.out + out.err
    assert logs and KEY not in text and "api-key" not in text   # ...but never in what we log or raise
