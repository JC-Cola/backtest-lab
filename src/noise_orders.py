"""Order settling for live_noise.py: wait for / cancel open orders, so a size is never computed on top of an in-flight order."""
from __future__ import annotations

import time


def open_orders(trading, sym=None):
    from alpaca.trading.enums import QueryOrderStatus
    from alpaca.trading.requests import GetOrdersRequest
    return list(trading.get_orders(GetOrdersRequest(status=QueryOrderStatus.OPEN, symbols=[sym] if sym else None)))


def wait_clear(trading, sym, timeout, every=2):
    """True once `sym` has no open order; False if one is still open after `timeout` seconds."""
    end = time.monotonic() + timeout
    while True:
        if not open_orders(trading, sym):
            return True
        if time.monotonic() >= end:
            return False
        time.sleep(every)


def settle(trading, sym, cancel, timeout=30, every=2):
    """Wait for `sym`'s open orders; then cancel them with cancel(trading, sym) and wait up to 20 s more (never longer than
    `timeout`, so timeout=0 never sleeps). Raises RuntimeError if any order is still open."""
    if wait_clear(trading, sym, timeout, every):
        return
    try:
        cancel(trading, sym)
    except Exception as e:  # it may be filling right now: the second wait decides
        print(f"{sym} cancel failed: {e}", flush=True)
    if not wait_clear(trading, sym, min(20, timeout), every):
        raise RuntimeError(f"{sym} still has an open order that could not be cancelled")


def _is_crypto(x):
    return "crypto" in str(getattr(x, "asset_class", "")).lower()


def close_crypto(trading, note, timeout=10, every=2):
    """Kill switch only: cancel open crypto orders, then close every crypto position. note(symbol, event, **row) logs.
    A coin whose order is still open is left for the next run (never a second close). Returns the symbols that failed."""
    failed = []
    try:
        pending = lambda: [o for o in open_orders(trading) if _is_crypto(o)]
        for o in pending():
            try:
                trading.cancel_order_by_id(o.id)
                note(o.symbol, "cancel open order", order_id=str(o.id), note="cancelled: kill switch")
            except Exception as e:
                print(f"{o.symbol} cancel {o.id} failed: {e}", flush=True)
        end = time.monotonic() + timeout
        while pending() and time.monotonic() < end:
            time.sleep(every)
        busy = {o.symbol.replace("/", "") for o in pending()}
        for p in trading.get_all_positions():
            if not _is_crypto(p):
                continue
            sym = p.symbol.replace("/", "")
            try:
                if sym in busy:
                    raise RuntimeError("order in flight; retry next run")
                trading.close_position(sym)
                note(sym, "risk flatten", qty_before=float(p.qty), qty_after=0, note="kill switch; crypto position closed")
            except Exception as e:
                print(f"{sym} crypto close failed: {e}", flush=True)
                failed.append(sym)
    except Exception as e:  # crypto trouble must never stop the SPY / QQQ flatten
        print(f"crypto flatten failed: {e}", flush=True)
        failed.append("crypto")
    return failed


def wait_for_fills(trading, timeout=90, every=5, symbols=("SPY", "QQQ")):
    """After the closing orders: wait (at most `timeout` s) until no SPY/QQQ order is still open, so the page snapshot
    shows the account flat instead of the closes as 'new'. Read-only; never raises (the snapshot is taken either way)."""
    end = time.time() + timeout
    while True:
        try:
            if not [o for o in open_orders(trading) if o.symbol in symbols]:
                return True
        except Exception as e:
            print(f"fill wait failed: {e}", flush=True)
            return False
        if time.time() >= end:
            print("closing orders still open after the wait; snapshot taken anyway", flush=True)
            return False
        time.sleep(every)
