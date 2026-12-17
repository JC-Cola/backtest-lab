"""Ember strategy lab: replay recorded pump.fun price tracks (data/meme/tracks) under many entry/exit rules.

Same paper fill model as the bots (curve impact, fees, slippage, priority fee, latency). Results are per trade (no
portfolio limits), so strategies compare on expectancy per trade. Both time halves are reported: a rule is only
interesting if it holds in both. Everything here is in-sample on a small dataset: treat winners as hypotheses.

  python scripts/meme_strategy_lab.py [--tracks data/meme/tracks] [--json out.json] [--summary agent_memory/meme_lab.json]

The session workflow runs this every 10 min next to the live bot; the bot only displays the summary, it never trades on it.
"""
from __future__ import annotations

import argparse
import csv
import glob
import itertools
import json
import os
import sys
import time
from bisect import bisect_left, bisect_right

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "src"))

from meme import fastwatch, replay, watch  # noqa: E402
from meme.broker import PaperBroker, quote_sell_at_price  # noqa: E402
from meme.recorder import read_tracks  # noqa: E402

CFG = json.load(open(os.path.join(ROOT, "config", "meme_paper.json")))
F, CH, RC = CFG["fill"], CFG["chain"], CFG["rugcheck"]
BROKER = PaperBroker(F)
LAT = F["latency_s"]
USD = 57.8
SIZE = CFG["account"]["start_bankroll_usd"] / USD * CFG["account"]["position_pct_of_start"] / 100     # SOL per trade
MIN_N = 30                  # fewer trades than this is never shown as a leading strategy


def load(tracks_dir: str):
    alltr = []
    for fp in sorted(glob.glob(os.path.join(tracks_dir, "*.jsonl.gz"))):
        head, tracks = read_tracks(fp)
        if head:
            alltr += replay.prepare(tracks, head)
    alltr.sort(key=lambda p: p.created)
    return alltr, [p for p in alltr if p.cand and p.has_metrics]


def trade(p, t_dec: float, size: float, ex: dict):
    """Order sent at track time t_dec (seconds since launch), fills at the first sample >= t_dec + latency; then walk exits.
    Returns (pnl_pct, reason) or None if it could not fill or the recording stopped mid-trade."""
    ts, px, cmp = p.ts, p.px, p.cmp
    n = len(ts)
    e = bisect_left(ts, t_dec + LAT)
    if e >= n or cmp[e]:
        return None
    buy = BROKER.buy(replay.curve_at(p, e, CH), size)
    if buy is None:
        return None
    cost = buy.sol + buy.priority_sol
    phantom, left, entry = buy.sol - buy.fee_sol, buy.tokens, buy.price
    trail, part = ex.get("trail"), ex.get("partial")      # trail: % off the peak; partial: (gain %, fraction sold)
    peak, proceeds, took = entry, 0.0, False
    why, j = None, n - 1
    for j in range(e + 1, n):
        if cmp[j]:
            why = "graduated"
            break
        pnl = (px[j] / entry - 1) * 100
        peak = max(peak, px[j])
        if part and not took and pnl >= part[0]:
            s = min(bisect_left(ts, ts[j] + LAT), n - 1)
            q = BROKER.sell(replay.curve_at(p, s, CH), left * part[1], phantom_sol=phantom) if not cmp[s] else None
            if q:
                proceeds += q.sol - q.priority_sol
                phantom *= 1 - part[1]
                left *= 1 - part[1]
                took = True
            continue
        if pnl <= ex["sl"]:
            why = "stop"
            break
        if pnl >= ex["tp"]:
            why = "tp"
            break
        if trail and peak > entry * 1.05 and px[j] <= peak * (1 - trail / 100):
            why = "trail"
            break
        if ts[j] - ts[e] >= ex["hold"]:
            why = "time"
            break
    if why is None:
        if p.truncated or p.created + ts[-1] < p.end - replay.SESSION_END_TOL_S:
            return None
        why, j = "session_end", n - 1
    s = min(bisect_left(ts, ts[j] + LAT), n - 1)
    q = BROKER.sell(replay.curve_at(p, s, CH), left, phantom_sol=phantom) if not cmp[s] else None
    if q is None:
        q = quote_sell_at_price(px[j] * 0.85, left, F, "haircut")
    proceeds += q.sol - q.priority_sol
    return (proceeds - cost) / cost * 100, why


def summarize(name, entry, res, size, half_t):
    r = [(t, x) for t, x in res if x is not None]
    if not r:
        return {"name": name, "entry": entry, "n": 0}
    pct = [x[0] for _, x in r]
    wins, loss = [v for v in pct if v > 0], [v for v in pct if v <= 0]
    usd = lambda vs: round(sum(vs) / 100 * size * USD, 2)
    return {"name": name, "entry": entry, "n": len(r), "win": round(len(wins) / len(r) * 100),
            "exp_pct": round(sum(pct) / len(r), 2), "avg_win": round(sum(wins) / len(wins), 1) if wins else 0,
            "avg_loss": round(sum(loss) / len(loss), 1) if loss else 0, "worst": round(min(pct), 1), "usd": usd(pct),
            "h1_usd": usd([x[0] for t, x in r if t < half_t]), "h2_usd": usd([x[0] for t, x in r if t >= half_t]),
            "no_fill_or_censored": len(res) - len(r)}


def label(ex):
    if ex.get("partial"):
        return f"sell half at +{ex['partial'][0]}%, trail rest {ex['trail']}% · SL {ex['sl']} · max {ex['hold']}s"
    return f"TP +{ex['tp']} · SL {ex['sl']} · max {ex['hold']}s" + (f" · trail {ex['trail']}%" if ex.get("trail") else "")


# ---- Ember: rug-checked candidates -------------------------------------------------------------------------------
S = CFG["strategy"]
dev_rule = lambda pct: "dev holds nothing" if pct <= 0.01 else f"dev up to {pct:g}%"
CUR_ENTRY = f"buy at {S['min_mcap_multiple']:g}-{S['max_mcap_multiple']:g}x, {dev_rule(RC['max_creator_pct'])}" + (f", {S['min_sol_at_buy']:g}+ SOL in the coin" if S.get("min_sol_at_buy") else "") \
    + (f", under {S['max_mult_at_buy']:g}x when buying" if S.get("max_mult_at_buy") else "") + (", hot market only" if S.get("hot_market_only") else "")
CUR_EXIT = {"tp": round(S["take_profit_pct"]), "sl": round(S["stop_loss_pct"]), "hold": round(S["time_stop_min"] * 60), "trail": round(S.get("trailing_stop_pct", 0)) or None}
MAX_DEV = 10.0              # dev limit for entry rules that do not set their own
EMBER_ENTRIES = {
    CUR_ENTRY: {"mult": S["min_mcap_multiple"], "max_mult": S["max_mcap_multiple"], "max_creator": RC["max_creator_pct"], "min_sol": S.get("min_sol_at_buy", 0), "max_buy": S.get("max_mult_at_buy"),
                "hot": S.get("hot_market_only", False)},
    "buy at 2-4x, dev holds nothing, 22+ SOL in the coin, under 2.5x when buying": {"mult": 2.0, "max_mult": 4.0, "max_creator": 0.01, "min_sol": 22.0, "max_buy": 2.5},
    "buy at 2-4x, dev holds nothing, 22+ SOL in the coin": {"mult": 2.0, "max_mult": 4.0, "max_creator": 0.01, "min_sol": 22.0},
    "buy at 2-4x, dev up to 10%": {"mult": 2.0, "max_mult": 4.0},
    "buy at 1.3x+": {"mult": 1.3},
    "buy at 2x+": {"mult": 2.0},
    "buy at 2-4x, dev holds nothing": {"mult": 2.0, "max_mult": 4.0, "max_creator": 0.01},
    "buy at 2-3x, dev holds nothing": {"mult": 2.0, "max_mult": 3.0, "max_creator": 0.01},
    "buy at 2-4x after a 10s pause": {"mult": 2.0, "max_mult": 4.0, "pause": (10, 8)},
    "buy at 2-4x after a 10s pause, dev holds nothing": {"mult": 2.0, "max_mult": 4.0, "pause": (10, 8), "max_creator": 0.01},
    "buy at 2-4x while still being bought": {"mult": 2.0, "max_mult": 4.0, "net_buy": 0.5},
    "buy at 1.3x+ after a 10s pause": {"mult": 1.3, "pause": (10, 8)},
}


def ember_entry(p, rule):
    if not replay.rug_ok(p.cand, {"max_creator_pct": rule.get("max_creator", MAX_DEV), "max_top10_pct_ex_curve": RC["max_top10_pct_ex_curve"]}):
        return None
    ts, px, rs = p.ts, p.px, p.rs
    lo, hi = CFG["strategy"]["candidate_min_age_s"], CFG["strategy"]["candidate_max_age_s"]
    i = None
    for k in range(bisect_left(ts, lo), len(ts)):
        if ts[k] > hi:
            return None
        if not p.cmp[k] and px[k] / p.cp >= rule["mult"] and rs[k] >= CFG["strategy"]["min_real_sol"]:
            i = k
            break
    if i is None or (rule.get("max_mult") and px[i] / p.cp > rule["max_mult"]):
        return None
    if rule.get("pause"):
        n_s, band = rule["pause"]
        for k in range(i + 1, len(ts)):
            if ts[k] - ts[i] > 60:
                return None
            w = px[bisect_left(ts, ts[k] - n_s):k + 1]
            if ts[k] - ts[i] >= n_s and min(w) > 0 and max(w) / min(w) - 1 <= band / 100:
                i = k
                break
        else:
            return None
    if rule.get("net_buy") and rs[i] - rs[bisect_left(ts, ts[i] - 10)] < rule["net_buy"]:
        return None
    d = ts[i] + max(p.rug_delay, 0)                   # order goes out after the rug check
    vt = p.verdict_t                                  # rug report must be from that moment (no look-ahead)
    if vt is None or not (d - replay.REPORT_MAX_AGE_S <= vt <= d + replay.REPORT_FUTURE_TOL_S):
        return None
    if rule.get("min_sol") and rs[bisect_right(ts, d) - 1] < rule["min_sol"]:
        return None
    if rule.get("max_buy") and px[bisect_right(ts, d) - 1] / p.cp >= rule["max_buy"]:
        return None
    if rule.get("hot") and not (p.hot and p.hot.hot(p.created + d) is True):    # same session's coins only, as the live bot
        return None
    return d if d < ts[-1] else None                  # the decision time itself (not rounded up to the next sample)


def run_ember(cands):
    half_t = cands[len(cands) // 2].created
    exits = [{"tp": tp, "sl": sl, "hold": h, "trail": tr} for tp, sl, h, tr in
             itertools.product([30, 50, 100], [-15, -25, -40], [60, 120, 300], [None, 25])]
    exits += [{"tp": 1e9, "sl": sl, "hold": h, "partial": (g, 0.5), "trail": 25}
              for sl, h, g in itertools.product([-25, -40], [120, 300], [30, 50])]
    if CUR_EXIT not in exits:
        exits.append(CUR_EXIT)
    out = []
    for (en, rule), ex in itertools.product(EMBER_ENTRIES.items(), exits):
        res = []
        for p in cands:
            i = ember_entry(p, rule)
            if i is not None:
                res.append((p.created, trade(p, i, SIZE, ex)))   # i = decision time
        out.append(summarize(f"{en} | {label(ex)}", en, res, SIZE, half_t))
    return out


def watch_checks(alltr, trades_csv, wallets_csv="") -> dict | None:
    """Real paper trades split by the watch-only entry checks (meme/watch.py); None if there is nothing to read."""
    try:
        wal = []
        if os.path.exists(wallets_csv):
            with open(wallets_csv, newline="") as f:
                wal = list(csv.DictReader(f))
        with open(trades_csv, newline="") as f:
            return watch.score2(list(csv.DictReader(f)), alltr, wal, LAT)
    except (OSError, KeyError, ValueError) as e:
        print(f"watch checks skipped: {type(e).__name__}: {e}")
        return None


def show(title, rows, current, k=8):
    rows = [r for r in rows if r.get("n", 0) >= 8]
    fmt = lambda r: (f"{r['name'][:92]:92} {r['n']:4} {r['win']:4}% {r['exp_pct']:+7.2f}% {r['usd']:+8.2f} "
                     f"{r['h1_usd']:+7.2f} {r['h2_usd']:+7.2f} {r['worst']:+7.1f}")
    print(f"\n=== {title} ===  {len(rows)} combinations with >= 8 trades")
    print(f"{'strategy':92} {'n':>4} {'win':>5} {'per-trade':>8} {'$ total':>8} {'$ 1st':>7} {'$ 2nd':>7} {'worst':>7}")
    for r in rows:
        if r["name"] == current:
            print(fmt(r) + "  <- current")
    robust = sorted([r for r in rows if r["h1_usd"] > 0 and r["h2_usd"] > 0], key=lambda r: -r["usd"])
    print(f"-- profitable in BOTH halves: {len(robust)}")
    for r in robust[:k]:
        print(fmt(r))
    print("-- best overall:")
    for r in sorted(rows, key=lambda r: -r["usd"])[:k]:
        print(fmt(r))
    by = {}
    for r in rows:
        by.setdefault(r["entry"], []).append(r)
    print("-- each entry rule: median / best per-trade result over all its exit rules")
    for e, v in sorted(by.items(), key=lambda kv: -sorted(x["exp_pct"] for x in kv[1])[len(kv[1]) // 2]):
        x = sorted(r["exp_pct"] for r in v)
        print(f"   {e:44} median {x[len(x) // 2]:+6.2f}%   best {x[-1]:+6.2f}%   trades {max(r['n'] for r in v)}")


def summary(alltr, cands, rows) -> dict:
    """Small JSON for the dashboard: how the live rules replay, and the leaders. In-sample: leaders are ideas to test."""
    keep = ("name", "n", "win", "exp_pct", "h1_usd", "h2_usd")
    pick = lambda r: {k: r[k] for k in keep}
    ok = [r for r in rows if r.get("n", 0) >= MIN_N]
    cur = next((r for r in rows if r["name"] == CURRENT and r.get("n")), None)
    best = {}                                            # one line per entry rule, else the list is five near-copies
    for r in sorted(ok, key=lambda r: -r["exp_pct"]):
        best.setdefault(r["entry"], r)
    return {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "launches": len(alltr), "candidates": len(cands),
            "tested": len(ok), "profitable_both": sum(r["h1_usd"] > 0 and r["h2_usd"] > 0 for r in ok),
            "current": pick(cur) if cur else None, "top": [pick(r) for r in list(best.values())[:5]]}


CURRENT = f"{CUR_ENTRY} | {label(CUR_EXIT)}"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--tracks", default=os.path.join(ROOT, "data", "meme", "tracks"))
    ap.add_argument("--trades", default=os.path.join(ROOT, CFG["paths"]["trades"]))
    ap.add_argument("--fast", default=os.path.join(ROOT, CFG["paths"]["fast"]))
    ap.add_argument("--wallets", default=os.path.join(ROOT, "agent_memory", "meme_wallets.csv"))
    ap.add_argument("--json")
    ap.add_argument("--summary", help="write the small dashboard summary here")
    a = ap.parse_args(argv)
    alltr, cands = load(a.tracks)
    print(f"{len(alltr)} launches recorded, {len(cands)} rug-checked candidates")
    if not cands:
        return
    e = run_ember(cands)
    show("EMBER (rug-checked candidates, $25 per trade)", e, CURRENT)
    if a.json:
        json.dump({"ember": e}, open(a.json, "w"), indent=1)

    checks = watch_checks(alltr, a.trades, a.wallets)
    if checks:
        print(f"\n=== WATCH-ONLY CHECKS on {checks['trades']} real paper trades since {checks['since']} ===")
        for r in checks["rows"]:
            print(f"{r['label']:44} would keep {r['keep']}   would skip {r['skip']}")
    fast = fastwatch.score_files(a.trades, a.fast, "live" if CFG["strategy"].get("exit_prices") == "helius" else "watch")
    if fast:
        print(f"\n=== FASTER PRICE CHECKS, mode {fast['mode']} (same trades; live = slow checks, fast = ~1 s Helius) === all {fast['all']}   stop-losses {fast['stops']}   unscored {fast['unscored']}")
    if a.summary:
        tmp = a.summary + ".tmp"
        with open(tmp, "w") as f:
            json.dump({**summary(alltr, cands, e), "checks": checks, "fast": fast}, f, indent=1)
        os.replace(tmp, a.summary)                       # atomic: the bot reads this file while we write


if __name__ == "__main__":
    main()
