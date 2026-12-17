"""Paper sell fill + booking, shared by both exit-price sources: the slow price loop (bot.close_position) and the ~1 s Helius
reads (fastwatch, strategy.exit_prices = "helius"). PAPER ONLY: nothing here signs, holds keys or places orders.

The caller must hold the position's `closing` flag; that flag is the one lock that stops a second sell of the same position.
"""
from __future__ import annotations

import time

from .broker import TRADE_COLS, append_csv, quote_sell_pool
from .chain import Curve, dex_pool
from .common import log
from .xbuzz import trade_fields

SOURCES = ("slow", "helius")


async def settle(bot, pos, c: Curve | None, reason: str, source: str) -> dict | None:
    """Fill the sell at curve `c` (DEX pool if graduated, haircut mark if unreadable) and book it: ledger, CSV, events."""
    fill = None
    if c is not None and not c.complete:
        fill = bot.broker.sell(c, pos.tokens, phantom_sol=pos.net_in)
    if fill is None and c is not None and c.complete:
        pool = await dex_pool(bot.cfg["dexscreener"], pos.mint)
        if pool:
            fill = quote_sell_pool(pool[0], pool[1], pos.tokens, bot.fcfg)
    if fill is None:      # unverified mark: account gone / graduated with no pool data / forced at shutdown
        ref = pos.last_price * (1.0 - bot.scfg["graduate_haircut_pct"] / 100.0)
        fill = bot.broker.sell(None, pos.tokens, ref, "haircut")
    if bot.ledger.positions.get(pos.mint) is not pos:      # already booked: never sell twice
        return None
    mint = pos.mint
    trade = bot.ledger.close(mint, fill, reason, time.time())
    trade.update(trade_fields(bot.xb.results.get(mint)))
    trade["exit_source"] = source
    bot.save()
    append_csv(bot.paths["trades"], TRADE_COLS, trade)
    bot.live.sold(trade, time.time())
    bot.ledger.add_equity_point(time.time(), bot.ledger.liq_equity())
    bot.ledger.bump("counters", "exits")
    log(f"SELL {trade['symbol']} {mint[:6]} {reason} [{fill.mode}/{source}] pnl={trade['pnl_sol']:+.4f} SOL ({trade['pnl_pct']:+.1f}%) "
        f"held={trade['hold_s']:.0f}s cash={bot.ledger.cash:.4f}")
    return trade
