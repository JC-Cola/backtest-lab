"""Live check (read-only): decode pump.fun bonding-curve accounts and compare with PumpPortal create messages.

Findings encoded here: layout = 8B discriminator, 5 x u64 LE (vTok, vSol, rTok, rSol, supply), bool complete @48,
creator pubkey @49..81, bool is_mayhem_mode @81 (account length 206). For normal curves vSol - rSol == 30 SOL exactly;
for is_mayhem_mode curves the on-chain virtual reserves are NOT a constant-product price (vSol 0.02..260 SOL), so
vSol/vTok is meaningless for them.   Run: python scripts/meme_check_curve.py
"""
import asyncio, base64, json, os, struct, sys, urllib.request
import websockets

RPC = os.environ.get("SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")


def rpc(method, params):
    req = urllib.request.Request(RPC, json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.load(r)["result"]


async def collect(n):
    out = []
    async with websockets.connect("wss://pumpportal.fun/api/data") as ws:
        await ws.send(json.dumps({"method": "subscribeNewToken"}))
        while len(out) < n:
            m = json.loads(await asyncio.wait_for(ws.recv(), 120))
            if m.get("txType") == "create" and m.get("bondingCurveKey"):
                out.append(m)
    return out


def main(n=10):
    msgs = asyncio.run(collect(n))
    res = rpc("getMultipleAccounts", [[m["bondingCurveKey"] for m in msgs], {"encoding": "base64", "commitment": "confirmed"}])["value"]
    for m, acc in zip(msgs, res):
        raw = base64.b64decode(acc["data"][0]) if acc else b""
        if len(raw) < 82:
            print(m["mint"][:8], "account missing/empty at read time (len %d)" % len(raw)); continue
        vt, vs, rt, rs, ts = struct.unpack_from("<5Q", raw, 8)
        ok = abs((vs - rs) / 1e9 - 30) < 0.01
        print(f"{m['mint'][:8]} len={len(raw)} complete={raw[48]} mayhem(chain)={raw[81]} mayhem(msg)={m.get('is_mayhem_mode')} "
              f"chain vSol={vs/1e9:.4f} vTok={vt/1e6:.1f} rSol={rs/1e9:.4f} | msg vSol={m['vSolInBondingCurve']:.4f} "
              f"vTok={m['vTokensInBondingCurve']:.1f} mcap={m['marketCapSol']:.2f} chainMcap={vs/vt*ts/1e9:.2f} | vSol-rSol==30: {ok}")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 10)
