"""News-impact memory for the News trader shadow test (self-learning layer). SIMULATED: nothing here places an order.

    python news_memory.py --table                 # print the current table
    python news_memory.py --backfill [options]    # one-off, run locally by the maintainer (see news_backfill.py)

An EVENT is a news shock with its review labels (catalyst, company_specific, is_new, sentiment), the shock direction (up/down),
a |abnormal move| bucket and a relative-volume bucket, plus OUTCOMES: the abnormal return (stock minus beta x SPY, beta as
news_scan.features uses it) in the shock's direction ("follow-through": positive = the move kept going) from the next session's
open to the open h sessions later, h in {1, 5}. Costs are NOT netted here (they are applied when a rule decides).

Walk-forward: an event's outcome for hold h may only inform a decision made on a date STRICTLY AFTER that outcome's exit date
(usable()). The table is rebuilt from all events (live + backfill) as of the decision date.

TABLE: per (catalyst, direction) and per catalyst alone, for each h: n, mean, sd, hit rate and an empirical-Bayes shrunk mean
(n*mean + K*grand_mean) / (n + K), K = 20, grand_mean over all usable events for that h. State: agent_memory/news_impact.json.
Spillover between related stocks is not modelled: the repo has no sector map.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys

import news_review
from report import MEM

PATH = MEM / "news_impact.json"
MARKET = "SPY"
HOLDS = (1, 5)
K = 20                      # shrinkage strength (pseudo-observations at the grand mean)
PAIR_MIN = 10               # the (catalyst, direction) cell needs this many usable events, else the catalyst cell is used
MIN_N = 15                  # learned rule: minimum usable events behind the cell
COST = 0.0005               # per side (same as news_shadow)
MARGIN = 0.0010
THRESH = 2 * COST + MARGIN  # learned rule trades only when |shrunk mean| exceeds this (0.20%)
PROMPT_MIN_N = 5            # llm_mem prompt lists only rows with at least this many events
NEVER = "unrelated_headline"


def clamp_beta(beta):
    """Beta the way news_scan.features applies it: 1.0 when unknown, clipped to [-1, 3]."""
    return 1.0 if beta is None else max(-1.0, min(3.0, float(beta)))


def abn_bucket(abn):
    a = abs(abn or 0.0)
    return "abn<4%" if a < 0.04 else "abn 4-8%" if a < 0.08 else "abn>=8%"


def relvol_bucket(rv):
    return "n/a" if not rv else "relvol<1.5" if rv < 1.5 else "relvol 1.5-3" if rv < 3 else "relvol>=3"


def make_event(sh, source="live"):
    """Event for a shock record that carries an ok review; None otherwise (failed / missing reviews teach nothing)."""
    rv = sh.get("review") or {}
    if rv.get("status") != "ok":
        return None
    return {"id": sh["id"], "symbol": sh["symbol"], "date": sh["date"], "source": source, "catalyst": rv["catalyst"],
            "company_specific": bool(rv.get("company_specific")), "is_new": bool(rv.get("is_new")), "sentiment": rv.get("sentiment"),
            "dir": "up" if sh["ret"] > 0 else "down", "abn_bucket": abn_bucket(sh.get("abn", sh["ret"])),
            "relvol_bucket": relvol_bucket(sh.get("relvol")), "beta": clamp_beta(sh.get("beta")), "out": {}}


def follow_through(ev, h, bars):
    """{'exit_date', 'ft'} once the h-session outcome has matured in `bars`, else None. Reuses news_shadow.settle, so entry/exit are
    the same opens the shadow trades use; the SPY leg must settle on the same dates."""
    import news_shadow as ns
    t = {"symbol": ev["symbol"], "signal_date": ev["date"], "hold": h, "side": "long"}   # side only feeds settle's own pnl field, unused here
    m = {"symbol": MARKET, "signal_date": ev["date"], "hold": h, "side": "long"}
    ns.settle(t, bars)
    ns.settle(m, bars)
    if t.get("status") != "closed" or m.get("status") != "closed" or (t["entry_date"], t["exit_date"]) != (m["entry_date"], m["exit_date"]):
        return None
    stock, mkt = t["exit_px"] / t["entry_px"] - 1, m["exit_px"] / m["entry_px"] - 1
    sign = 1.0 if ev["dir"] == "up" else -1.0
    return {"exit_date": t["exit_date"], "ft": round(sign * (stock - ev["beta"] * mkt), 6)}


def fill_outcomes(events, bars):
    """Fill every matured, still-missing outcome; returns how many were filled."""
    n = 0
    for ev in events:
        for h in HOLDS:
            if str(h) not in ev["out"]:
                o = follow_through(ev, h, bars)
                if o:
                    ev["out"][str(h)] = o
                    n += 1
    return n


def usable(ev, h, asof):
    """The outcome for hold h, only when its exit date is strictly before `asof` (walk-forward); else None."""
    o = (ev.get("out") or {}).get(str(h))
    return o["ft"] if o and o["exit_date"] < str(asof) else None


def _cell(xs, grand, k):
    n = len(xs)
    mean = sum(xs) / n
    return {"n": n, "mean": round(mean, 8), "sd": round(statistics.stdev(xs), 8) if n > 1 else None,
            "hit": round(sum(1 for x in xs if x > 0) / n, 4), "shrunk": round((n * mean + k * grand) / (n + k), 8)}


def build_table(events, asof, k=K):
    """{'asof','k','grand': {h: {n, mean}}, 'cells': {'catalyst|dir' or 'catalyst': {h: cell}}} from events usable on `asof`."""
    cells, grand = {}, {}
    for h in HOLDS:
        groups, allx = {}, []
        for ev in events:
            x = usable(ev, h, asof)
            if x is None:
                continue
            allx.append(x)
            for key in (f"{ev['catalyst']}|{ev['dir']}", ev["catalyst"]):
                groups.setdefault(key, []).append(x)
        g = sum(allx) / len(allx) if allx else 0.0
        grand[str(h)] = {"n": len(allx), "mean": round(g, 8)}
        for key, xs in groups.items():
            cells.setdefault(key, {})[str(h)] = _cell(xs, g, k)
    return {"asof": str(asof), "k": k, "grand": grand, "cells": cells}


def lookup(table, catalyst, direction, h):
    """(cell, 'pair'|'catalyst') for hold h: the (catalyst, direction) cell when it has n >= PAIR_MIN, else the catalyst cell; (None, None) if empty."""
    cells = (table or {}).get("cells") or {}
    pair = (cells.get(f"{catalyst}|{direction}") or {}).get(str(h))
    if pair and pair["n"] >= PAIR_MIN:
        return pair, "pair"
    one = (cells.get(catalyst) or {}).get(str(h))
    return (one, "catalyst") if one else (None, None)


def learned_decision(review, ret, table):
    """The 'learned' rule for one new shock. None = no trade. Otherwise {'rule': momentum|reversal, 'hold', 'n', 'mean', 'shrunk', 'cell', 'src'}:
    needs an ok review whose catalyst is not unrelated_headline, usable n >= MIN_N and |shrunk| > THRESH for some h; of the eligible
    holds the larger |shrunk| wins (1d on a tie). Positive shrunk = follow the move (momentum), negative = fade it (reversal)."""
    if not review or review.get("status") != "ok" or review.get("catalyst") == NEVER:
        return None
    direction = "up" if ret > 0 else "down"
    best = None
    for h in HOLDS:
        cell, src = lookup(table, review["catalyst"], direction, h)
        if not cell or cell["n"] < MIN_N or abs(cell["shrunk"]) <= THRESH:
            continue
        if best is None or abs(cell["shrunk"]) > abs(best["shrunk"]):
            best = {"rule": "momentum" if cell["shrunk"] > 0 else "reversal", "hold": h, "n": cell["n"], "mean": cell["mean"],
                    "shrunk": cell["shrunk"], "cell": f"{review['catalyst']}|{direction}" if src == "pair" else review["catalyst"], "src": src}
    return best


def _p(x):
    return f"{x * 100:+.2f}%"


def memory_block(table, catalyst, min_n=PROMPT_MIN_N):
    """Text block 'What past news like this did' with the catalyst's table rows that have n >= min_n."""
    cells = (table or {}).get("cells") or {}
    lines = []
    for key, label in ((f"{catalyst}|up", "after a big up move"), (f"{catalyst}|down", "after a big down move"), (catalyst, "all moves")):
        for h in HOLDS:
            c = (cells.get(key) or {}).get(str(h))
            if c and c["n"] >= min_n:
                lines.append(f"- {catalyst.replace('_', ' ')}, {label}, {h}d: n={c['n']}, hit rate {c['hit'] * 100:.0f}%, "
                             f"mean follow-through {_p(c['mean'])}, shrunk {_p(c['shrunk'])}")
    body = "\n".join(lines) or "- not enough past events of this catalyst yet"
    return ("What past news like this did (follow-through = the stock's move beyond beta x market from the next open to the open 1 or 5 "
            "sessions later, counted in the direction of the shock, so positive means the move kept going; hit rate = share of events with "
            "positive follow-through; shrunk = mean pulled toward the all-news average). Treat it as a base rate, not an order:\n" + body)


def build_mem_prompt(sh, table):
    """The existing review prompt plus the memory block for the catalyst the first review chose."""
    cat = (sh.get("review") or {}).get("catalyst")
    return news_review.build_prompt(sh) + "\n\n" + memory_block(table, cat)


# ---------- state ----------
def load(path=PATH):
    try:
        d = json.loads(open(path).read())
        if isinstance(d, dict) and isinstance(d.get("events"), list):
            return d
    except (OSError, ValueError):
        pass
    return {"k": K, "events": [], "table": {}, "asof": None}


def save(mem, path=PATH):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(mem, separators=(",", ":"), ensure_ascii=False) + "\n")


def sync_live(mem, shocks, bars):
    """Add an event for every shock with an ok review (a live event replaces a backfilled one with the same id), then fill matured outcomes."""
    by = {e["id"]: i for i, e in enumerate(mem["events"])}
    for sh in shocks:
        ev = make_event(sh)
        if not ev:
            continue
        if ev["id"] not in by:
            by[ev["id"]] = len(mem["events"])
            mem["events"].append(ev)
        elif str(mem["events"][by[ev["id"]]].get("source", "")).startswith("backfill"):
            mem["events"][by[ev["id"]]] = ev
    return fill_outcomes(mem["events"], bars)


def update(mem, shocks, bars, day):
    """Nightly: sync events from the recorded shocks, fill outcomes, rebuild the table as of the decision date `day`. Returns the table."""
    sync_live(mem, shocks, bars)
    mem["table"] = build_table(mem["events"], day)
    mem["asof"], mem["k"] = str(day), K
    return mem["table"]


def summary_text(table):
    rows = sorted(((k, c) for k, c in (table.get("cells") or {}).items() if "|" not in k), key=lambda kc: -(kc[1].get("1") or kc[1].get("5") or {"n": 0})["n"])
    out = [f"news impact table as of {table.get('asof')} (K={table.get('k')}); grand mean " +
           ", ".join(f"{h}d n={g['n']} {_p(g['mean'])}" for h, g in (table.get("grand") or {}).items())]
    for k, c in rows:
        out.append(f"  {k:20s} " + "  ".join(f"{h}d n={v['n']} hit {v['hit'] * 100:.0f}% shrunk {_p(v['shrunk'])}" for h, v in sorted(c.items())))
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--table", action="store_true", help="print the stored table and exit")
    ap.add_argument("--backfill", action="store_true", help="rebuild study 12's historical events (needs GOOGLE_API_KEY or GROQ_API_KEY in the environment)")
    a, rest = ap.parse_known_args(argv)
    if a.backfill:
        import news_backfill
        return news_backfill.main(rest)
    print(summary_text(load().get("table") or {}) if a.table else __doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main())
