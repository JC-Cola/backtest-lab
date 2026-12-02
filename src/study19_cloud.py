"""Study 19 on GitHub Actions (.github/workflows/study19.yml): resumable download, then freeze checks, verdict, plan sections.

Each hourly run restores data/global, downloads newest-first until ~5 h are used, and exits. When the held-out window
(2023-01-01..2026-11-30) is complete for all six instruments it writes the plan's data-freeze section, runs src/study19.py and
fills the plan's Results section. If the window is still incomplete 24 h after the first run it applies the plan's option 2
(held-out = the contiguous span complete for ALL six, at least 2024-12-01..2026-11-30), writing the dated amendment BEFORE any
rule runs. Search-year columns are refreshed once, when the older files have arrived (results `final: true`); after that the
script exits at once. Prints `done=true|false` to $GITHUB_OUTPUT so the workflow can skip its later steps.

    cd src && python study19_cloud.py
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import global_data

ROOT = Path(__file__).resolve().parent.parent
PLAN = ROOT / "STUDY19_PLAN.md"
RESULTS = ROOT / "results" / "study19.json"
STATE = global_data.DIR / "state.json"
END = date(2026, 11, 30)
HELD_START = date(2023, 1, 1)
FALLBACK_AFTER_H = 24
FALLBACK_MIN_SPAN_START = date(2024, 12, 1)       # the amended held-out window must reach back at least this far
BUDGET_S = int(os.environ.get("STUDY19_BUDGET_MIN", 300)) * 60
PLACEHOLDER = "*(to be filled in)*"


# ------------------------------------------------------------------ pure pieces
def replace_section(text: str, name: str, body: str) -> str:
    """Put `body` between <!-- NAME --> and <!-- /NAME --> (markers are kept); the first marker pair must exist."""
    pat = re.compile(rf"(<!-- {name} -->)(.*?)(<!-- /{name} -->)", re.S)
    if not pat.search(text):
        raise ValueError(f"marker {name} not found")
    return pat.sub(lambda m: f"{m.group(1)}\n{body.strip()}\n{m.group(3)}", text, count=1)


def section_filled(text: str, name: str) -> bool:
    m = re.search(rf"<!-- {name} -->(.*?)<!-- /{name} -->", text, re.S)
    return bool(m) and PLACEHOLDER not in m.group(1) and bool(m.group(1).strip())


def decide(held_complete: bool, hours_since_first: float, span_start: date | None):
    """('full' | 'amend' | 'wait', held_start). Option 2 only after FALLBACK_AFTER_H hours and a span reaching back to 2024-12-01."""
    if held_complete:
        return "full", HELD_START
    if hours_since_first >= FALLBACK_AFTER_H and span_start is not None and span_start <= FALLBACK_MIN_SPAN_START:
        return "amend", span_start
    return "wait", None


# ------------------------------------------------------------------ text for the plan
def freeze_text(mode: str, held_start: date, checks: dict, n_files: int) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    held = f"{held_start} .. {END}"
    lines = [f"Frozen {now}, by `src/study19_cloud.py` on GitHub Actions, **before any rule was run**. {n_files} raw files cached."]
    if mode == "amend":
        lines += ["", f"**Amendment (option 2 of the plan, dated {now}).** The full held-out window 2023-01-01..2026-11-30 was still incomplete "
                  f"{FALLBACK_AFTER_H} h after the first cloud run (the Dukascopy server throttles to well under 1 file/s). The held-out window is "
                  f"therefore **{held}**, the contiguous span present for all six instruments (at least 2024-12-01..2026-11-30, as pre-agreed); "
                  f"the search window is 2021-01-01 to the day before it, where files exist. Rules, costs, gates and the pass rule are unchanged. "
                  f"**Statistical power is lower:** about {max(1, (END - held_start).days // 365)} years of sessions instead of 3.9, so Sharpe "
                  "estimates carry a standard error near 0.7 and only large effects can pass."]
    else:
        lines += ["", f"Held-out window complete for all six instruments: **{held}**."]
    lines += ["", "**Run order.** Parameters are fixed, so the held-out verdict is run as soon as its window is complete; the search-year "
              "columns are filled in afterwards, when the older files (2021-2022) have arrived (`final: true` in `results/study19.json`). "
              "The search columns are descriptive and never feed a gate.",
              "", "**Download.** Newest first, `STUDY19_WORKERS=16`, 40 s timeout, at most 5 attempts per file with exponential backoff + jitter; "
              "drops to 4 workers if more than 10% of a batch exhausts its retries. Sunday files are fetched for EURUSD/GBPUSD (Monday's "
              "00:00 London is Sunday 23:00 UTC in summer).",
              "", "| Market | first..last valid session | weekdays | valid | dropped | held-out sessions | search sessions | spread bp (search / held-out) | ASK-sample minutes (search / held-out) |",
              "|---|---|---|---|---|---|---|---|---|"]
    for mid, c in checks.items():
        cv, sp = c["coverage"], c["spread_bp"]
        lines.append(f"| {mid} | {cv['first']}..{cv['last']} | {cv['weekdays_in_range']} | {cv['valid_sessions']} | {cv['dropped']} | "
                     f"{cv['held_sessions']} | {cv['search_sessions']} | {sp['search']:.2f} / {sp['held']:.2f} | "
                     f"{sp['observations']['search']} / {sp['observations']['held']}"
                     f"{' (fallback: ' + ','.join(sp['fallback_used']) + ')' if sp['fallback_used'] else ''} |")
    return "\n".join(lines)


def results_text(res: dict) -> str:
    rows = res["verdict_table"]
    L = [f"Generated {res['generated']} by `src/study19.py`. Windows: search {res['windows']['search'][0]}..{res['windows']['search'][1]}"
         f"{'' if res.get('search_complete') else ' (**incomplete**: older files still downloading, search columns will be refreshed)'}, "
         f"held-out {res['windows']['held_out'][0]}..{res['windows']['held_out'][1]}.", ""]
    L += [f"- {x}" for x in res["summary"]]
    L += ["", "| Market | Rule | Search Sh 1x / 2x | Held-out Sh 1x / 2x | B&H gross Sh | Trades | Spread bp | Coin-flip p | BH q | Verdict |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        s, h = r["search"], r["held"]
        sp = r["spread_bp"]["held"]
        p = h["coin_flip_p_2x"]
        L.append(f"| {r['market']} | {r['rule']} | {s['sharpe_1x']:.2f} / {s['sharpe_2x']:.2f} | {h['sharpe_1x']:.2f} / {h['sharpe_2x']:.2f} | "
                 f"{h['bh_gross_sharpe']:.2f} | {h['trades']} | {sp:.2f} | {'-' if p is None else format(p, '.3f')} | {h['coin_flip_q']:.3f} | {r['verdict']} |")
    L += ["", "US reference (live Noise rule, context only): " + json.dumps(res["us_noise_reference"])[:900],
          "", "Alpaca cannot trade these instruments; anything that passed would need another paper broker (e.g. Interactive Brokers paper)."]
    return "\n".join(L)


# ------------------------------------------------------------------ orchestration
def out(**kw):
    p = os.environ.get("GITHUB_OUTPUT")
    for k, v in kw.items():
        print(f"{k}={v}", flush=True)
        if p:
            with open(p, "a") as f:
                f.write(f"{k}={v}\n")


def load_state():
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def main():
    if RESULTS.exists() and json.loads(RESULTS.read_text()).get("final"):
        print("results/study19.json is final: nothing to do")
        return out(done="true", changed="false")
    t0 = time.time()
    global_data.DIR.mkdir(parents=True, exist_ok=True)
    st = load_state()
    st.setdefault("first_run", datetime.now(timezone.utc).isoformat())
    STATE.write_text(json.dumps(st))
    hours = (datetime.now(timezone.utc) - datetime.fromisoformat(st["first_run"])).total_seconds() / 3600

    global_data.download(end=END, deadline=t0 + BUDGET_S, start=global_data.START)
    held_complete = not global_data.missing(HELD_START, END)
    span = None if held_complete else global_data.complete_span(END)
    mode, held_start = decide(held_complete, hours, span)
    print(f"held-out complete={held_complete} span_start={span} hours_since_first={hours:.1f} -> {mode}", flush=True)
    if mode == "wait":
        return out(done="false", changed="false")

    if RESULTS.exists():                  # verdict already written; wait for the search years, then refresh once
        w = json.loads(RESULTS.read_text())["windows"]["search"]
        if global_data.missing(date.fromisoformat(w[0]), date.fromisoformat(w[1])):
            print("verdict written; search years still downloading", flush=True)
            return out(done="false", changed="false")
        held_start = date.fromisoformat(json.loads(RESULTS.read_text())["windows"]["held_out"][0])
    for inst in global_data.INSTRUMENTS:
        for side in ("BID", "ASK"):
            global_data.build(inst, side)
    os.environ["STUDY19_HELD_START"] = str(held_start)
    import study19
    study19.configure(str(held_start), str(END))
    plan = PLAN.read_text()
    if not section_filled(plan, "FREEZE"):
        n_files = sum(1 for _ in global_data.RAW.rglob("*.bi5"))
        plan = replace_section(plan, "FREEZE", freeze_text(mode, held_start, study19.data_freeze(), n_files))
        PLAN.write_text(plan)                              # the freeze is on disk before any rule runs
    res = study19.main()
    PLAN.write_text(replace_section(PLAN.read_text(), "RESULTS", results_text(res)))
    print("verdict:", res["summary"][1], flush=True)
    out(done="true" if res["final"] else "false", changed="true")


if __name__ == "__main__":
    main()
    sys.exit(0)
