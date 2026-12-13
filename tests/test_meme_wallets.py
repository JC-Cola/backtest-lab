"""Watch-only launch-insider study (src/meme/wallets.py). RPC is always faked."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from meme import wallets as w  # noqa: E402

M, CR, CURVE, PAL, INS = "So11111111111111111111111111111111111111112", w.ATA, "curve", "pal", "ins"
ACCT = {CR: w.token_account(CR, M, w.TOKEN_PROGRAMS[0]), CURVE: "a_curve", PAL: "a_pal", INS: "a_ins"}


def tx(sig, signer, **bal):
    """bal: owner name -> (before %, after %)."""
    names = {"cr": CR, "curve": CURVE, "pal": PAL, "ins": INS}
    keys, pre, post = [{"pubkey": signer, "signer": True}], [], []
    for n, (a, b) in bal.items():
        o = names[n]
        keys.append({"pubkey": ACCT[o], "signer": False})
        for lst, v in ((pre, a), (post, b)):
            if v:
                lst.append({"accountIndex": len(keys) - 1, "mint": M, "owner": o, "uiTokenAmount": {"uiAmount": v * w.PCT}})
    return {"transaction": {"signatures": [sig], "accountKeys": keys}, "meta": {"err": None, "preTokenBalances": pre, "postTokenBalances": post}}


TXS = {"make": (100, tx("make", CR, curve=(0, 80), cr=(0, 20))), "snipe": (100, tx("snipe", INS, curve=(80, 75), ins=(0, 5))),
       "move": (110, tx("move", CR, cr=(20, 12), pal=(0, 8))), "sell": (120, tx("sell", CR, curve=(75, 87), cr=(12, 0))),
       "late": (200, tx("late", PAL, curve=(87, 95), pal=(8, 0))), "fund": (5, tx("fund", CR))}
OF = {M: ["late", "sell", "move", "snipe", "make"], ACCT[CR]: ["sell", "move", "make"], "a_pal": ["late", "move"], "a_ins": ["snipe"], INS: ["fund"]}


def rpc(method, params):
    if method == "getSignaturesForAddress":
        return [{"signature": s, "slot": 7, "blockTime": TXS[s][0], "err": None} for s in OF.get(params[0], [])]
    if method == "getBlock":
        return {"transactions": [TXS["make"][1], TXS["snipe"][1]]}
    return TXS[params[0]][1]


def test_finds_moved_coins_launch_buyers_and_what_they_still_hold():
    r = w.analyse(rpc, M, CR, until=150)
    assert r["status"] == "ok" and (r["creator_launch_pct"], r["insider_n"], r["insider_launch_pct"]) == (20.0, 1, 5.0)
    assert (r["moved_pct"], r["moved_to_n"], r["creator_held_pct"], r["held_pct"]) == (8.0, 1, 0.0, 13.0)
    assert r["funded_by_creator"] == 1 and r["fresh_n"] == 1


def test_only_counts_what_was_known_at_the_decision():
    assert w.analyse(rpc, M, CR, until=105)["moved_pct"] == 0.0             # the transfer had not happened yet
    assert w.analyse(rpc, M, CR, until=105)["creator_held_pct"] == 20.0
    assert w.analyse(rpc, M, CR, until=250)["held_pct"] == 5.0              # the second wallet has sold by then


def test_token_account_matches_chain():
    # wrapped SOL account of a known wallet layout: round trip and off-curve property
    assert w.b58(w.unb58(w.ATA)) == w.ATA and not w.on_curve(w.unb58(ACCT[CR]))


def test_bot_never_imports_the_study():
    for f in (ROOT / "src" / "meme").glob("*.py"):
        if f.name != "wallets.py":
            assert "wallets" not in f.read_text(), f.name
