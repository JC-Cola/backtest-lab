"""One-off: recompute the random-days p (nulls.random_days_p) of the held-out shots spent under the old coin-flip null, on the
same held-out bars, and write them to agent_memory/intraday/heldout_rescore.json (the journal files are NOT rewritten;
IMemory.holdout_p reads the sidecar). Run from src/: python -m iagent.rescore_heldout  (needs the local data/ bar caches; no network)."""
from __future__ import annotations

import json
from pathlib import Path

from agent.memory import journal_files        
from iagent import nulls                      
from iagent import platform as P              
from iagent import spec as S                  
from iagent.memory import RESCORE_FILE, ROOT  


def shots(root: Path = ROOT) -> list[dict]:
    out = []
    for f in journal_files(root):
        for line in f.read_text().splitlines():
            r = json.loads(line) if line.strip() else {}
            h = r.get("holdout")
            if h and h.get("p_value") is not None and h.get("null") != nulls.NULL_NAME:
                out.append(r)
    return out


def main(root: Path = ROOT) -> dict:
    """exact = the local bars reproduce the recorded trade count; otherwise the p is APPROXIMATE (local bars end before the
    shot's window did) and flagged. No local bars at all -> p_random_days None (verdicts then fail closed, p = 1)."""
    res, markets = {}, {}
    for r in shots(root):
        s, h = r["spec"], r["holdout"]
        row = {"n": r["n"], "market": s["market"], "null": nulls.NULL_NAME, "p_coin_flip_old": h["p_value"], "trades": h["trades"],
               "window_recorded": h.get("window")}
        try:
            mk = markets.get(s["market"]) or markets.setdefault(s["market"], P.Market(s["market"]))
        except FileNotFoundError:
            res[r["hash"]] = row | {"p_random_days": None, "exact": False, "note": "no local bars for this market"}
            print(f"n={r['n']} {s['market']} {r['hash']}  NO LOCAL DATA (old coin-flip p={h['p_value']:.4f})", flush=True)
            continue
        t = S.trades(s, mk.D, mk.cube, mk.th, mk.holdout)
        p = nulls.random_days_p(mk, s, t, P.HOLDOUT_SIMS, nulls.seed_for(r["hash"]))
        exact = len(t["ret"]) == h["trades"]
        res[r["hash"]] = row | {"p_random_days": p, "exact": exact, "trades_local": int(len(t["ret"])),
                                "window_local": [str(mk.D.dates[mk.holdout.start].date()), str(mk.D.dates[mk.holdout.stop - 1].date())]}
        print(f"n={r['n']} {s['market']} {r['hash']}  p_random_days={p:.4f}  exact={exact} ({len(t['ret'])}/{h['trades']} trades)"
              f"  (old coin-flip p={h['p_value']:.4f})", flush=True)
    (root / RESCORE_FILE).write_text(json.dumps(res, indent=1, sort_keys=True) + "\n")
    return res


if __name__ == "__main__":
    main()
