"""Watch-only study of a launch's insiders: how much the creator and wallets in the launch block took, whether the creator
moved coins to another wallet instead of selling, and how much that group still held when a buy order would have gone out.

Reads public chain history after the fact, in its own process on its own machine (scripts/meme_wallets.py). The bot never
imports this module, so it cannot delay, block or size a trade. Only transactions up to the decision time are counted.
Known limits: one hop of transfers, top MAX_WALLETS wallets, launch block only. "insider" means took coins in that block;
it does not prove who owns the wallet."""
from __future__ import annotations

import hashlib
import json
import time
import urllib.error
import urllib.request

PCT = 1e7                   # 1% of the 1,000,000,000 supply
B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
ATA = "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL"
TOKEN_PROGRAMS = ("TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb", "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA")
P = 2 ** 255 - 19
MAX_PAGES, MAX_WALLETS, MAX_TX = 12, 6, 8
MIN_PCT = 0.05              # smaller amounts are dust
COLS = ["mint", "symbol", "decided_at", "status", "creator_launch_pct", "insider_n", "insider_launch_pct", "moved_pct", "moved_to_n",
        "held_pct", "creator_held_pct", "funded_by_creator", "fresh_n", "partial", "launch_slot"]


class Rpc:
    """Slow, polite JSON-RPC client: fixed spacing, waits out 429s."""

    def __init__(self, url="https://api.mainnet-beta.solana.com", spacing_s=0.35, tries=7):
        self.url, self.spacing, self.tries, self.next, self.calls = url, spacing_s, tries, 0.0, 0

    def __call__(self, method: str, params: list):
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
        err = "failed"
        for k in range(self.tries):
            time.sleep(max(0.0, self.next - time.time()))
            self.next = time.time() + self.spacing
            self.calls += 1
            try:
                with urllib.request.urlopen(urllib.request.Request(self.url, body, {"Content-Type": "application/json"}), timeout=45) as r:
                    d = json.load(r)
                if "error" not in d:
                    return d.get("result")
                err = f"rpc {d['error'].get('code')}"
            except urllib.error.HTTPError as e:
                err = f"http {e.code}"
            except (OSError, ValueError) as e:
                err = type(e).__name__
            self.next = time.time() + min(2.0 * 2 ** k, 30.0)
        raise RuntimeError(f"{method}: {err}")


def balances(tx: dict, mint: str) -> dict:
    """{owner: (before, after, token_account)} for one mint in one transaction."""
    keys = tx["transaction"].get("accountKeys") or tx["transaction"]["message"]["accountKeys"]
    out: dict = {}
    for side, name in ((0, "preTokenBalances"), (1, "postTokenBalances")):
        for a in tx["meta"].get(name) or []:
            if a["mint"] == mint and a.get("owner"):
                row = out.setdefault(a["owner"], [0.0, 0.0, keys[a["accountIndex"]]["pubkey"]])
                row[side] += float(a["uiTokenAmount"].get("uiAmount") or 0.0)
    return {o: tuple(v) for o, v in out.items()}


def signers(tx: dict) -> list[str]:
    keys = tx["transaction"].get("accountKeys") or tx["transaction"]["message"]["accountKeys"]
    return [k["pubkey"] for k in keys if k.get("signer")]


def unb58(s: str) -> bytes:
    n = 0
    for c in s:
        n = n * 58 + B58.index(c)
    return n.to_bytes(32, "big")


def b58(b: bytes) -> str:
    n, s = int.from_bytes(b, "big"), ""
    while n:
        n, k = divmod(n, 58)
        s = B58[k] + s
    return "1" * (len(b) - len(b.lstrip(b"\0"))) + s


def on_curve(b: bytes) -> bool:
    y = int.from_bytes(b, "little") & (2 ** 255 - 1)
    u, v = (y * y - 1) % P, (-121665 * pow(121666, P - 2, P) * y * y + 1) % P
    x2 = u * pow(v, P - 2, P) % P
    return x2 == 0 or pow(x2, (P - 1) // 2, P) == 1


def token_account(owner: str, mint: str, program: str) -> str:
    """The wallet's standard token account address for a mint."""
    for bump in range(255, -1, -1):
        h = hashlib.sha256(unb58(owner) + unb58(program) + unb58(mint) + bytes([bump]) + unb58(ATA) + b"ProgramDerivedAddress").digest()
        if not on_curve(h):
            return b58(h)
    raise ValueError("no address")


def launch_signature(rpc, mint: str, creator: str) -> dict | None:
    """The creation transaction. Shortcut: the first transaction of the creator's own token account, when the creator bought at
    launch. Otherwise the oldest transaction that touched the mint, or None if that history is too long to walk."""
    for prog in TOKEN_PROGRAMS:
        page = rpc("getSignaturesForAddress", [token_account(creator, mint, prog), {"limit": 1000}]) or []
        if page and len(page) < 1000:
            tx = rpc("getTransaction", [page[-1]["signature"], {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 1}])
            if tx and sum(v[0] for v in balances(tx, mint).values()) == 0:      # nobody held any before it: this is the launch
                return page[-1]
            break
    before, last = None, None
    for _ in range(MAX_PAGES):
        page = rpc("getSignaturesForAddress", [mint, {"limit": 1000, **({"before": before} if before else {})}]) or []
        if page:
            last = page[-1]
            before = last["signature"]
        if len(page) < 1000:
            return last
    return None


def history(rpc, account: str, mint: str, until: float) -> tuple[list, bool]:
    """(balance changes of a token account up to `until`, oldest first; True if some were left out)."""
    sigs = [s for s in rpc("getSignaturesForAddress", [account, {"limit": 1000}]) or [] if not s["err"]]
    old = [s for s in sigs if (s.get("blockTime") or 1e18) <= until][::-1]
    use = old if len(old) <= MAX_TX else old[:MAX_TX - 1] + old[-1:]
    txs = [rpc("getTransaction", [s["signature"], {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 1}]) for s in use]
    return [balances(t, mint) for t in txs if t], len(old) > len(use) or len(sigs) >= 1000


def funder(rpc, wallet: str, before_sig: str) -> tuple[bool, str | None]:
    """(few transactions before the launch, who paid for the wallet's first one)."""
    sigs = rpc("getSignaturesForAddress", [wallet, {"limit": 1000, "before": before_sig}]) or []
    if not sigs or len(sigs) >= 1000:
        return not sigs, None
    tx = rpc("getTransaction", [sigs[-1]["signature"], {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 1}])
    return len(sigs) < 20, (signers(tx) or [None])[0] if tx else None


def analyse(rpc, mint: str, creator: str, until: float) -> dict:
    first = launch_signature(rpc, mint, creator)
    if first is None:
        return {"status": "history_too_long"}
    block = rpc("getBlock", [first["slot"], {"encoding": "json", "transactionDetails": "accounts", "rewards": False,
                                             "maxSupportedTransactionVersion": 1}])
    txs = [t for t in (block or {}).get("transactions", []) if not t["meta"]["err"] and any(
        a["mint"] == mint for a in t["meta"].get("postTokenBalances") or [])]
    make = next((t for t in txs if first["signature"] in t["transaction"]["signatures"]), None)
    if make is None:
        return {"status": "no_launch_tx"}
    paid = set(signers(make))
    pools = {o: v[1] for o, v in balances(make, mint).items() if o != creator and o not in paid}
    if not pools:
        return {"status": "no_curve"}
    curve = max(pools, key=pools.get)
    end: dict = {}                                                  # balance and token account at the end of the launch block
    for t in txs:
        for o, (_, post, acct) in balances(t, mint).items():
            end[o] = (post, acct)
    end.pop(curve)
    c_amt, c_acct = end.pop(creator, (0.0, None))
    ins = sorted(((v[0], o, v[1]) for o, v in end.items() if v[0] >= MIN_PCT * PCT), reverse=True)
    group = {o: acct for _, o, acct in ins[:MAX_WALLETS]}
    partial = len(ins) > MAX_WALLETS
    moved, to, c_held = 0.0, {}, 0.0
    if c_acct:
        c_held = c_amt
        hist, cut = history(rpc, c_acct, mint, until)
        partial |= cut
        for b in hist:
            pre, post, _ = b.get(creator, (0.0, 0.0, None))
            c_held = post
            cur = b.get(curve, (0.0, 0.0, None))
            gone = pre - post - max(cur[1] - cur[0], 0.0)           # left the creator without going back to the curve
            got = {o: (v[1] - v[0], v[2]) for o, v in b.items() if o not in (creator, curve) and v[1] - v[0] >= MIN_PCT * PCT}
            if gone >= MIN_PCT * PCT and got:
                moved += min(gone, sum(x[0] for x in got.values()))
                to.update({o: x[1] for o, x in got.items()})
    for o, acct in to.items():
        if o not in group:
            if len(group) < 2 * MAX_WALLETS:
                group[o] = acct
            else:
                partial = True
    held = c_held
    for o, acct in group.items():
        hist, cut = history(rpc, acct, mint, until)
        partial |= cut
        if hist:
            held += hist[-1].get(o, (0.0, 0.0, None))[1]
    links = [funder(rpc, o, first["signature"]) for _, o, _ in ins[:3]]
    return {"status": "ok", "creator_launch_pct": round(c_amt / PCT, 3), "insider_n": len(ins),
            "insider_launch_pct": round(sum(x[0] for x in ins) / PCT, 3), "moved_pct": round(moved / PCT, 3), "moved_to_n": len(to),
            "held_pct": round(held / PCT, 3), "creator_held_pct": round(c_held / PCT, 3),
            "funded_by_creator": sum(f == creator for _, f in links), "fresh_n": sum(x for x, _ in links),
            "partial": int(partial), "launch_slot": first["slot"]}
