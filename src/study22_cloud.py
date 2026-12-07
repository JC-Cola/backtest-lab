"""Study 22 on GitHub Actions (.github/workflows/study22.yml): resumable Dukascopy download, then the study and the freeze.

Mirrors study19_cloud.py. One job (Dukascopy throttles per IP). Phase 1 (default): on the first run it fixes END (the last complete UTC
day) and checks each instrument on its newest day with data (probe: a gap in the scale / availability is decided there, before the
bulk download); then downloads BID and ASK of every weekday 2016-01-01..END newest-first for up to ~5 h and exits; the next hourly run
resumes. An instrument that Dukascopy does not have, or whose integer price scale does not put its mid in the SPX (1500-10000) /
NDX (3000-40000) range, is marked unavailable: the study reports "no data" for it and nothing is substituted. Prints `complete=true|false`.
Phase 2 (`--finish`, run by the workflow only when complete): builds the pickles, runs src/study22.py (needs the SPY/QQQ regular-session
cache in data/intraday), freezes data/global_sessions/US500-N.pkl.gz and USTECH-N.pkl.gz for the self-learning search and writes
results/study22.{json,md} with `final: true`. Once final, every later run exits at once. No orders are placed by this study.

    cd src && python study22_cloud.py            # download phase
    cd src && python study22_cloud.py --finish   # study + freeze (after complete=true)
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import global_data

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results" / "study22.json"
STATE = global_data.DIR / "state22.json"
START = date(2016, 1, 1)
BUDGET_S = int(os.environ.get("STUDY22_BUDGET_MIN", 300)) * 60
PROBE_DAYS = 10                         # weekdays tried (newest first) to find a day with data for the scale check
FREEZE = {"USA500IDXUSD": "US500-N", "USATECHIDXUSD": "USTECH-N"}


def out(**kw):
    p = os.environ.get("GITHUB_OUTPUT")
    for k, v in kw.items():
        print(f"{k}={v}", flush=True)
        if p:
            with open(p, "a") as f:
                f.write(f"{k}={v}\n")


def load_state() -> dict:
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def save_state(st: dict):
    global_data.DIR.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(st, indent=1))


def last_complete_day(today: date | None = None) -> date:
    return (today or datetime.now(timezone.utc).date()) - timedelta(days=1)


def probe(inst: str, end: date, fetch=global_data.fetch, days: int = PROBE_DAYS):
    """Scale check on the newest day with data: ('ok', scale, day) | ('unavailable', reason, None) | ('retry', reason, None).
    A day the server has no file for (0 bytes) is skipped; a download that keeps failing is 'retry' (never decided on a network error)."""
    d, tried = end, 0
    while tried < days:
        if d.weekday() < 5:
            tried += 1
            sizes = [fetch(inst, d, side)[0] for side in ("BID", "ASK")]
            if any(s < 0 for s in sizes):
                return "retry", f"download of {inst} {d} failed", None
            if all(s > 0 for s in sizes):
                try:
                    blobs = [global_data.raw_path(inst, d, side).read_bytes() for side in ("BID", "ASK")]
                    return "ok", global_data.detect_scale(inst, *blobs, d=d), d
                except global_data.ScaleError as e:
                    return "unavailable", str(e), None
        d -= timedelta(days=1)
    return "unavailable", f"no data in the newest {days} weekdays up to {end}", None


def decide_probes(st: dict, end: date, fetch=global_data.fetch) -> bool:
    """Run the scale check for every instrument not yet decided; records the scale (global_data.record_scale) or the reason it is
    unavailable in the state. True = every instrument is decided (False: a download failed, try again next run)."""
    st.setdefault("unavailable", {})
    for inst in global_data.INSTRUMENTS22:
        if inst in st["unavailable"] or inst in st.setdefault("scales", {}):
            continue
        status, val, day = probe(inst, end, fetch)
        if status == "retry":
            print(f"probe {inst}: {val}; will retry", flush=True)
            return False
        if status == "ok":
            st["scales"][inst] = val
            global_data.record_scale(inst, val)
            print(f"probe {inst}: scale {val} (day {day})", flush=True)
        else:
            st["unavailable"][inst] = val
            print(f"probe {inst}: UNAVAILABLE: {val}", flush=True)
    return True


def active(st: dict) -> list[str]:
    return [i for i in global_data.INSTRUMENTS22 if i not in st.get("unavailable", {})]


def is_complete(st: dict, end: date) -> bool:
    insts = active(st)
    return not global_data.missing(START, end, insts, jobs=global_data.job_list22(START, end, insts)) if insts else True


def download_phase(t0: float | None = None) -> bool:
    t0 = t0 or time.time()
    global_data.DIR.mkdir(parents=True, exist_ok=True)
    st = load_state()
    st.setdefault("first_run", datetime.now(timezone.utc).isoformat())
    st.setdefault("end", str(last_complete_day()))
    save_state(st)
    end = date.fromisoformat(st["end"])
    decided = decide_probes(st, end)
    for inst, sc in st.get("scales", {}).items():     # the cache may be restored without scales.json: keep it in step with the state
        global_data.record_scale(inst, sc)
    save_state(st)
    if not decided:
        return False
    insts = active(st)
    if insts:
        global_data.download(end=end, deadline=t0 + BUDGET_S, start=START, insts=insts, jobs_fn=global_data.job_list22)
    done = is_complete(st, end)
    print(f"study 22 download: end {end}, instruments {insts}, unavailable {st['unavailable']}, complete={done}", flush=True)
    return done


def finish():
    """Build the pickles, run the study, freeze the overnight session files. Fails loudly (non-zero) if anything is missing."""
    import study22
    from iagent import global_sessions as G
    st = load_state()
    end = date.fromisoformat(st["end"])
    if not is_complete(st, end):
        raise SystemExit("study 22: download not complete, nothing to finish")
    for inst in active(st):
        for side in ("BID", "ASK"):
            global_data.build(inst, side)
    res = study22.main(final=True)
    res["unavailable"] = st.get("unavailable", {})
    res["end"] = st["end"]
    res["scales"] = st.get("scales", {})
    RESULTS.write_text(json.dumps(res, default=float, indent=1))
    frozen = {}
    for inst in active(st):
        fid = FREEZE[inst]
        frozen[fid] = G.build_overnight(fid, global_data.load(inst, "bid"), global_data.load(inst, "ask"))
        print("frozen", frozen[fid], flush=True)
    print("verdict:", res["summary"][1], flush=True)
    out(done="true", changed="true")


def main(argv=None) -> int:
    a = list(sys.argv[1:] if argv is None else argv)
    if RESULTS.exists() and json.loads(RESULTS.read_text()).get("final"):
        print("results/study22.json is final: nothing to do")
        out(complete="true", done="true", changed="false")
        return 0
    if "--finish" in a:
        finish()
        return 0
    out(complete="true" if download_phase() else "false", changed="false")
    return 0


if __name__ == "__main__":
    sys.exit(main())
