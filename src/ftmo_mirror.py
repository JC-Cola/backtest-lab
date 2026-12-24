"""FTMO mirror, SIGNAL side: read the live Intraday book on the Alpaca paper account "Intraday" (noise band SPY/QQQ from
live_noise.py, crypto momentum BTC/ETH/SOL from crypto_mom_paper.py) and publish its exposure as target fractions for
the FTMO MT5 account, where the Expert Advisor mql5/FtmoMirror.mq5 applies them (size L = 3 from Study 35, the no-trade
band and the guards all live in the EA). The strategy code is untouched: this only reads the Alpaca account.

The account is FTMO US (OANDA): its symbols are US500.sim, US100.sim and BTCUSD.sim, and it lists no ETH or SOL. Alpaca
ETH/SOL positions are therefore not mirrored: they are ignored with a note, like any other unmapped symbol.

    python src/ftmo_mirror.py            # write agent_memory/ftmo_targets.json
    python src/ftmo_mirror.py --dry-run  # print the targets, write nothing

Output agent_memory/ftmo_targets.json:
    {"generated": "2026-12-18T15:00:05Z", "seq": 42, "source_equity": 25123.45,
     "targets": {"US500.sim": 0.5, "US100.sim": -0.5, "BTCUSD.sim": 0.1}}
frac = signed Alpaca market value / Alpaca equity, BEFORE the size L (the EA multiplies by SizeL). Every mapped symbol is
always present (0.0 = flat). seq increases by one on every write; the EA ignores a file whose seq is not newer than the
last one it applied, so an older copy served by a cache is never applied over a newer one. If the Alpaca read fails,
nothing is written: the EA keeps its positions, and once `generated` is older than its MaxAgeMinutes it makes no new
entries (guards keep running).

Delivery and caching: the EA reads the file from raw.githubusercontent.com (after the live job commits it). That CDN
caches for up to about 5 minutes, so the EA may act up to ~5 minutes late, and may briefly see an older seq after a newer
one (it skips it). A faster option for later (NOT built): a read-only Supabase endpoint (a table row or storage object
exposed with a read-only anon key) that the EA polls instead.

Config: config/ftmo_mirror.json (symbol map Alpaca -> FTMO, size_L, no_trade_band, PROPOSED guard values). The EA's
inputs must be set to the same values by hand; the guard values need Josh's OK.

JOSH'S SETUP (MT5)
  1. Open the FTMO MT5 terminal, press F4 for MetaEditor, File > New > Expert Advisor (or open MQL5/Experts in the data
     folder), paste mql5/FtmoMirror.mq5, Compile (F7): it must report 0 errors (it was not compiled here).
  2. MT5: Tools > Options > Expert Advisors: tick "Allow WebRequest for listed URL" and add
     https://raw.githubusercontent.com
  3. Attach FtmoMirror to any one chart (e.g. US500.sim M1). Inputs: InitialBalance = the FTMO account size (required),
     leave DryRun = true, AllowReal = false. Turn on Algo Trading.
  4. Watch the Experts tab (Toolbox > Experts): each poll prints the targets, the volumes it would trade and the guard
     state. Only after that looks right and Josh OKs the guard values, set DryRun = false.
  intraday.yml and crypto_mom_paper.yml publish the targets after each run (Josh's OK, 2026-12-18).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config" / "ftmo_mirror.json"
TARGETS = ROOT / "agent_memory" / "ftmo_targets.json"
DEFAULT_MAP = {"SPY": "US500.sim", "QQQ": "US100.sim", "BTCUSD": "BTCUSD.sim"}
DIGITS = 6


class Refuse(RuntimeError):
    """Nothing is published (bad Alpaca equity, no keys...)."""


def load_config(path=CONFIG):
    try:
        cfg = json.loads(Path(path).read_text())
    except FileNotFoundError:
        cfg = {}
    cfg.setdefault("instruments", dict(DEFAULT_MAP))
    cfg.setdefault("size_L", 1.5)
    cfg.setdefault("no_trade_band", 0.02)
    return cfg


def norm(sym):
    return str(sym).replace("/", "").upper()


def is_short(p):
    side = str(p.get("side", "long")).lower()
    return side.endswith("short") or float(p.get("qty", 1) or 1) < 0


def exposures(equity, positions, instruments):
    """({ftmo symbol: signed fraction of Alpaca equity}, [notes]). Unmapped Alpaca symbols are ignored and noted."""
    if not equity or equity <= 0:
        raise Refuse(f"Alpaca equity is {equity}; nothing published")
    out, notes = {f: 0.0 for f in instruments.values()}, []
    for p in positions:
        s = norm(p["symbol"])
        if s not in instruments:
            notes.append(f"Alpaca {s} is not in the instrument map: ignored")
            continue
        mv = abs(float(p["market_value"]))
        out[instruments[s]] += (-mv if is_short(p) else mv) / equity
    return {k: round(v, DIGITS) + 0.0 for k, v in out.items()}, notes


def build_targets(alpaca, cfg, prev, now):
    """The targets document. seq = previous seq + 1 (1 when there is none)."""
    fracs, notes = exposures(alpaca["equity"], alpaca["positions"], cfg["instruments"])
    seq = int((prev or {}).get("seq", 0)) + 1
    doc = {"generated": now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "seq": seq,
           "source_equity": round(float(alpaca["equity"]), 2), "targets": fracs}
    return doc, notes


def alpaca_snapshot(client):
    acct = client.get_account()
    pos = [{"symbol": p.symbol, "market_value": float(p.market_value), "qty": float(p.qty),
            "side": str(getattr(p, "side", "long"))} for p in client.get_all_positions()]
    return {"equity": float(acct.equity), "positions": pos}


def read_json(path):
    try:
        return json.loads(Path(path).read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def write_atomic(doc, path):
    path = Path(path)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, indent=1) + "\n")
    os.replace(tmp, path)


def describe(doc, L):
    parts = [f"{s} {f:+.3f} (x{L} = {f * L:+.3f})" for s, f in doc["targets"].items()]
    return f"ftmo targets seq {doc['seq']} {doc['generated']} equity {doc['source_equity']:,.2f}: " + ", ".join(parts)


def main(argv=None, alpaca_factory=None, config_path=CONFIG, targets_path=TARGETS, now=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="print the targets, write nothing")
    a = ap.parse_args(argv)
    cfg = load_config(config_path)
    try:
        if alpaca_factory is None:
            import crypto_mom_paper   # paper-only client: paper=True and the account number must start with PA
            alpaca_factory = crypto_mom_paper.client_from_env
        client = alpaca_factory()
        if client is None:
            raise Refuse("no ALPACA_INTRADAY_* keys")
        alpaca = client if isinstance(client, dict) else alpaca_snapshot(client)
        doc, notes = build_targets(alpaca, cfg, read_json(targets_path), now or datetime.now(timezone.utc))
        print(describe(doc, cfg["size_L"]))
        for n in notes:
            print(f"  note: {n}")
        if not a.dry_run:
            write_atomic(doc, targets_path)
        return 0
    except Refuse as e:
        print(f"ftmo_mirror: {e}", file=sys.stderr)
        return 2
    except Exception as e:
        print(f"ftmo_mirror failed: {type(e).__name__}", file=sys.stderr)   # no message: it could echo a key
        return 1


if __name__ == "__main__":
    sys.exit(main())
