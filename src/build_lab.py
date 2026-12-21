"""Builds report/lab.html (the Strategy Lab dashboard): the intraday research plus the snapshots of the three live paper
accounts (Intraday with Noise band + crypto momentum, qlib, News momentum-1d on the ex-TradingAgents account), the News trader
shadow research, the Noise band and regime shadows, and the report cards. TradingAgents (a shadow since 2026-12-16) and FinRL are
off the page. Long-term data is no longer built or embedded. BOOK/LAB_DAILY/build_market stay defined because briefing_inputs and
candidates still use them. Every number on the page is net of costs."""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

import adjustments
import data
import ftmo_lab
import intraday_strategies
import lab_research
import lab_text
from engine import extract_trades, returns_np
from run import CONFIG
from strategies import STRATEGIES, positions

ROOT = Path(__file__).resolve().parent.parent
BY_ID = {s["id"]: s for s in STRATEGIES}

# The book: (code, strategy id, market) plus the plain-language panels for each.
BOOK = [
    {"code": "MR-IBS", "id": "ibs", "market": "SPY",
     "signal": ["ibs_t = (C_t - L_t) / (H_t - L_t)      // where the close sits in the day's range",
                "", "ENTRY  ibs_t < a                     // closed near the low",
                "EXIT   ibs_t > b                     // closed near the high",
                "TRADE  decide at close t, fill at open t+1"],
     "edge": "Index ETFs that close near the day's low tend to bounce the next day. Short-term liquidity "
             "providers are paid to absorb end-of-day selling.",
     "kills": ["Earns less than just holding: in the market only about a third of the time.",
               "Since it was published (2014) it only works on big US index ETFs, not abroad.",
               "Each round trip pays about 6 bps in costs, a real share of a ~40 bp average edge."]},
    {"code": "MR-WR", "id": "williams_r", "market": "QQQ",
     "signal": ["wr_t = -100 * (HH_n - C_t) / (HH_n - LL_n)   // Williams %R over n days",
                "", "ENTRY  wr_t < -90  [and C_t > SMA200]", "EXIT   wr_t > -20",
                "TRADE  decide at close t, fill at open t+1"],
     "edge": "Same idea as IBS with a longer lookback: buy short, sharp dips in a market that drifts up.",
     "kills": ["Did not hold up on fresh data: only 4 of 13 untouched markets were convincing.",
               "Overlaps heavily with IBS, so it is not a second, independent edge.",
               "Sits out the strongest up-trends, so it trails buy-and-hold in bull markets."]},
    {"code": "CAL-JAN", "id": "qp_january_barometer", "market": "QQQ",
     "signal": ["jan5 = C(5th session of Jan) / C(last session of Dec) - 1",
                "", "HOLD   every January", "HOLD   Feb-Dec only if jan5 > 0 (rule 'first5')",
                "       or full-January return > 0 (rule 'january')"],
     "edge": "Folklore from the Stock Trader's Almanac: a weak start to the year has preceded several bear markets.",
     "kills": ["One decision a year. Most of the edge is 2000, 2001 and 2008, about three lucky calls.",
               "Januaries move together worldwide, so more markets do not add independent evidence.",
               "Often sits out rising years (1991, 1995, 2016, 2024 in the fresh-data test)."]},
    {"code": "CAL-MIX", "id": "calendar_composite", "market": "GLD",
     "signal": ["tom   = last session + first 3 sessions of the month", "hol   = session before an NYSE holiday",
                "fomc  = day before + day of a scheduled Fed statement", "",
                "HOLD   any chosen parts, optionally only Nov-Apr"],
     "edge": "Cash flows cluster around month ends, holidays and Fed days, and some of that pressure shows up in prices.",
     "kills": ["Best single result in the whole search (p = 0.0015) but it failed on the lockbox markets.",
               "Gold has no obvious reason to follow equity cash-flow calendars.",
               "In the market only a few days a month: small, lumpy returns."]},
    {"code": "TS-TREND", "id": "trend_filter", "market": "BTC-USD",
     "signal": ["ENTRY  C_t > SMA(n)", "EXIT   C_t < SMA(n)", "",
                "TRADE  decide at close t, fill at open t+1", "COST   10 bps per side (crypto)"],
     "edge": "Trends in crypto persist because new money arrives in waves and leverage forces late buyers and sellers.",
     "kills": ["Bitcoin is in the test only because it survived. That is hindsight.",
               "The ETH lockbox moves with BTC, so it is weak confirmation.",
               "Whipsaws in sideways years cost 10 bps each way."]},
    {"code": "TS-VOL", "id": "vol_target_trend", "market": "SPY",
     "signal": ["rv_t  = stdev(daily returns, 20d) * sqrt(252)", "w_t   = min(1, target / rv_t)", "",
                "HOLD   w_t of the portfolio while C_t > SMA200", "FLAT   otherwise"],
     "edge": "Volatility clusters, so cutting size when it rises should lower drawdowns for a similar return.",
     "kills": ["No better than random timing on the test years (p = 0.77).",
               "Halves exposure in the sharp rebounds that follow volatility spikes.",
               "Lower risk, but much lower return than just holding SPY."]},
]

ABOUT = {
    "MR-IBS": ("Mean reversion", "Daily, 1-3 day holds", "IBS reversal (Connors/Alvarez; Pagonidis 2014)"),
    "MR-WR": ("Mean reversion", "Daily, 1-5 day holds", "Larry Williams; TradingView built-in"),
    "CAL-JAN": ("Calendar", "Yearly decision", "Quantpedia: January barometer"),
    "CAL-MIX": ("Calendar", "A few days a month", "Ariel 1987/1990; Lucca & Moench 2015"),
    "TS-TREND": ("Trend", "Daily, weeks-long holds", "Faber (2007) trend filter"),
    "TS-VOL": ("Trend", "Daily", "Moreira & Muir (2017)"),
    "AGENT": ("Found by the agent", "Daily", "Self-improving agent, best idea so far"),
}


PLAIN = {'MR-IBS': ("Buys the S&P 500 fund (SPY) on days it closes near the bottom of that day's price range, and sells once it closes near the top.", {'a': ('Buy when it closes in the…', 'Lower waits for deeper dips, so it trades less often.', {0.1: "bottom 10% of the day's range", 0.2: "bottom 20% of the day's range", 0.3: "bottom 30% of the day's range"}), 'b': ('Sell when it closes above…', 'Higher holds on longer, waiting for a stronger bounce.', {0.5: "the middle of the day's range", 0.7: "70% of the day's range", 0.8: "80% of the day's range"})}), 'MR-WR': ('Buys the Nasdaq 100 fund (QQQ) right after a short, sharp drop, and sells once it bounces back.', {'n': ('How far back to look', 'Shorter reacts to smaller, quicker dips.', {2: 'last 2 days', 5: 'last 5 days', 10: 'last 10 days'}), 'trend': ('Only buy in an uptrend?', 'Yes skips dips that happen during a falling market.', {True: 'yes, only when above its 200-day average', False: 'no, buy any dip'})}), 'CAL-JAN': ('Always holds the Nasdaq 100 fund (QQQ) in January, then stays in for the rest of the year only if January started well.', {'rule': ('What counts as a good January', 'Decides whether to stay invested from February to December.', {'first5': 'the first 5 trading days were up', 'january': 'the whole month was up'})}), 'CAL-MIX': ('Holds gold (GLD) only on a few calendar days: around month-ends, before holidays and around Federal Reserve meetings. Otherwise it sits in cash.', {'parts': ('Which days to hold', 'More kinds of days means more time in the market.', {('tom', 'fomc'): 'month-ends and Fed days', ('tom', 'holiday'): 'month-ends and pre-holiday days', ('holiday', 'fomc'): 'pre-holiday days and Fed days', ('tom', 'holiday', 'fomc'): 'all three'}), 'halloween_gate': ('Only November to April?', 'Yes skips the summer months, which history says are weaker.', {True: 'yes, skip May to October', False: 'no, all year'})}), 'TS-TREND': ('Holds Bitcoin while its price is above its average price of recent months, and sells when it drops below.', {'n': ('Length of the average', 'Longer reacts more slowly but gives fewer false alarms.', {50: '50 days', 100: '100 days', 150: '150 days', 200: '200 days', 250: '250 days'})}), 'TS-VOL': ('Holds the S&P 500 fund (SPY) while it is in an uptrend, and holds less of it when the market gets jumpy.', {'target': ('How much risk to allow', 'Higher means it holds more SPY most of the time.', {0.1: 'low (10% swings a year)', 0.15: 'medium (15% a year)', 0.2: 'high (20% a year)'})})}


def _plain_params(code, combos):
    """Plain-language label, help and value names for each setting, keyed like the page's axes."""
    if code not in PLAIN:
        return {}
    out = {}
    for k, (label, help_, vals) in PLAIN[code][1].items():
        out[k] = {"label": label, "help": help_,
                  "values": {_js(list(v) if isinstance(v, tuple) else v): t for v, t in vals.items()}}
    return out


# Daily strategies still defined for briefing_inputs.intraday_backtest (its equal-weight daily mix); the lab page itself no longer shows them.
LAB_DAILY = {"MR-IBS", "TS-VOL", "MR-WR", "CAL-JAN", "TS-TREND"}

INTRA = {
    "id_overnight": ("ID-NIGHT", "Buys the fund at the close and sells at the next morning's open, so it only owns the night.",
        ["ENTRY  buy at the session close", "EXIT   sell at the next session's open", "COST   1 bp per side"],
        "Studies find most of the stock market's long-run gain arrived overnight, while it was closed.",
        ["Pays costs every single day: 2 bp a night adds up to about 5% a year.", "Holds through weekends, which FTMO's Standard account forbids on the funded stage.", "The overnight edge has shrunk in recent years."], {}),
    "id_intraday_only": ("ID-DAY", "Buys the fund at the open and sells at the close, every trading day.",
        ["ENTRY  buy at the session open", "EXIT   sell at the session close", "COST   1 bp per side"],
        "The contrast to the overnight hold: it shows how little of the market's gain comes during trading hours.",
        ["Historically earns close to nothing before costs.", "Pays costs every day.", "Mainly a benchmark, not a strategy."], {}),
    "id_intraday_momentum": ("ID-MOM", "Looks at the move from yesterday's close to 10:00 (or 10:30). If it was up, buys for the last part of the day; if down, sells short.",
        ["r     = price(10:00 or 10:30) / yesterday's close - 1", "ENTRY  last 30 or 60 minutes: long if r > 0, short if r < 0", "EXIT   at the close"],
        "Gao, Han, Li & Zhou (2018) found the first half hour predicts the last half hour, as late traders and hedgers repeat the morning's direction.",
        ["The effect was found on 1993-2013 data and has weakened since publication.", "Only about one trade a day, so costs are a large share of a small edge.", "Works mainly on big-news days; most days it is noise."],
        {"sig_min": ("Signal measured until", "Later gives a better read on the day but leaves less time to trade.", {30: "10:00 (first 30 minutes)", 60: "10:30 (first hour)"}),
         "hold": ("Trade the last", "Longer holds catch more of the move but more noise too.", {30: "30 minutes", 60: "60 minutes"})}),
    "id_orb": ("ID-ORB", "Waits for the first 5 to 30 minutes of the day, then trades in that range's direction, with a stop at the other end of the range.",
        ["range  = first N minutes (high, low, direction)", "ENTRY  next bar, in the range's direction", "STOP   other end of the range", "EXIT   10x the risk (10R) or the close"],
        "Zarattini, Barbon & Aziz (2023): strong opens often keep going, and a tight stop keeps losers small.",
        ["Wins only about 1 trade in 4, so long losing streaks are normal.", "An independent replication found the profit vanishes after costs.", "The paper had no out-of-sample test."],
        {"or_min": ("Opening range length", "Shorter reacts faster but is noisier.", {5: "first 5 minutes", 15: "first 15 minutes", 30: "first 30 minutes"}),
         "target": ("Take profit", "10R takes big wins early; none holds to the close.", {10.0: "at 10x the risk (10R)", 0.0: "none, hold to the close"})}),
    "id_vwap_trend": ("ID-VWAP", "Long while the price is above the day's volume-weighted average price (VWAP), short while below, flipping every time it crosses.",
        ["vwap   = cumulative (price x volume) / cumulative volume, from 09:30", "SIDE   long if close > vwap, short if close < vwap", "CHECK  every 1, 5 or 15 minutes; flat at the close"],
        "Zarattini & Aziz (2023): big institutions benchmark against VWAP, so moves away from it can persist.",
        ["Flips many times a day, so costs pile up fast.", "Choppy days are death by a thousand small losses.", "The paper's results used leveraged QQQ and no slippage."],
        {"bar": ("Check the price every", "Less often means fewer flips and lower costs.", {1: "1 minute", 5: "5 minutes", 15: "15 minutes"})}),
    "id_noise_breakout": ("ID-NOISE", "Only trades when the price leaves its usual daily range, measured from the last 10 or 14 days, and is on the right side of VWAP.",
        ["band   = open x (1 +/- average move at this time over the last N days)", "LONG   if price > max(upper band, vwap)", "SHORT  if price < min(lower band, vwap)", "CHECK  every 30 or 60 minutes; flat at the close"],
        "Zarattini, Aziz & Barbon (2024): moves beyond the normal noise of the day signal real buying or selling pressure.",
        ["Many days it never trades; when it does, it can be stopped out at the next check.", "The paper reports results with leverage up to 4x.", "Weak after double costs in this test."],
        {"lookback": ("Normal range measured over", "Longer gives a steadier band.", {10: "last 10 days", 14: "last 14 days"}),
         "check": ("Check the price every", "Less often means fewer trades.", {30: "30 minutes", 60: "60 minutes"})}),
    "id_gap_fade": ("ID-GAP", "When the market opens far from yesterday's close, bets it moves back towards that close.",
        ["gap    = open / yesterday's close - 1", "ENTRY  09:31, against the gap, if |gap| > threshold", "EXIT   when the gap fills, or at the close"],
        "Big gaps are often overreactions to overnight news that partly reverse once regular trading starts.",
        ["Big gaps are rare, so there are few trades.", "When a gap keeps running it can lose all day.", "Trader folklore, not a peer-reviewed result."],
        {"gap": ("Minimum gap", "Bigger gaps are rarer but more stretched.", {0.0025: "0.25%", 0.005: "0.5%", 0.01: "1%"}),
         "exit_": ("Take profit", "'When it fills' banks the win early.", {"fill": "when the gap fills", "close": "hold to the close"})}),
    "id_halfhour_periodicity": ("ID-HALF", "Each half hour of the day, bets the same way that half hour went on average over recent days.",
        ["slot   = one of the 13 half hours of the session", "SIGNAL = average return of this slot over the last N days", "SIDE   long if > 0 (short if < 0, or flat in long-only)"],
        "Heston, Korajczyk & Sadka (2010) found the same half hour tends to repeat its performance on later days.",
        ["The paper found it unprofitable after trading costs.", "It was a cross-section of stocks; one index fund is a weaker test.", "Trades up to 13 times a day."],
        {"lookback": ("Average over", "Longer is steadier but slower to adapt.", {10: "last 10 days", 20: "last 20 days", 40: "last 40 days"}),
         "mode": ("Direction", "Long-only never goes short.", {"ls": "long and short", "long": "long only"})}),
    # study 3 (INTRADAY_PLAN_3.md)
    "id_vol_breakout": ("ID-WILL", "Sets bands at today's open plus and minus part of yesterday's high-low range, and trades the first break of either band until the close.",
        ["range  = yesterday's high - yesterday's low", "bands  = today's open +/- k x range", "ENTRY  first close beyond a band, in that direction", "EXIT   at the close"],
        "Larry Williams (1999): a move bigger than a slice of yesterday's range shows today's real direction.",
        ["Built for 1980s-90s futures; markets have changed since.", "Late breaks leave little time to profit.", "One trade a day, so a small edge is eaten by costs."],
        {"k": ("Band width", "Wider bands trade less often, on bigger moves.", {0.25: "0.25 x yesterday's range", 0.5: "0.5 x", 0.75: "0.75 x"}),
         "mode": ("Direction", "Long-only never goes short.", {"ls": "long and short", "long": "long only"})}),
    "id_prev_day_breakout": ("ID-PDB", "Buys when the price breaks above yesterday's high, sells short when it breaks below yesterday's low, and holds to the close.",
        ["levels = yesterday's high and low", "ENTRY  first close beyond a level", "STOP   optional: back through the level", "EXIT   at the close"],
        "Yesterday's high and low are levels many traders watch, so breaking them can bring in more buyers or sellers.",
        ["Many breaks fail and snap back.", "Gap days trigger at the open, often at the worst price.", "Practitioner lore, no peer-reviewed evidence."],
        {"start": ("Start checking at", "Waiting skips the noisy first half hour.", {0: "09:30", 30: "10:00"}),
         "stop": ("Stop", "A stop cuts failed breaks short.", {"none": "none, hold to the close", "level": "back through the broken level"})}),
    "id_vwap_reversion": ("ID-VREV", "When the price is stretched far from the day's VWAP, bets it comes back to it.",
        ["dev    = price / vwap - 1, checked 10:00-15:30", "ENTRY  against the move if |dev| > threshold", "EXIT   when the price crosses VWAP, or at the close"],
        "The mirror image of VWAP Trend: big intraday stretches are often liquidity shocks that fade.",
        ["Trend days run away from VWAP and never come back.", "Practitioner idea, not a published result.", "The opposite rule (VWAP Trend) is also on this page; both cannot be right."],
        {"thr": ("Minimum stretch", "Bigger stretches are rarer but more extreme.", {0.003: "0.3% from VWAP", 0.005: "0.5%", 0.008: "0.8%"}),
         "exit_": ("Take profit", "'At VWAP' banks the win early.", {"vwap": "when it reaches VWAP", "close": "hold to the close"})}),
    "id_bollinger_5m": ("ID-BB", "On 5-minute bars, buys closes below the lower Bollinger Band and sells closes above the upper one, until the price is back at the average.",
        ["mid    = average of the last n 5-minute closes", "bands  = mid +/- k standard deviations", "ENTRY  fade a close outside a band", "EXIT   close crosses mid, or at the close"],
        "Bollinger (2001): prices outside the bands are statistically stretched and tend to revert.",
        ["Bollinger himself warned bands are not buy and sell signals on their own.", "Strong trends ride the band for hours.", "Many small trades, so costs matter."],
        {"n": ("Average over", "More bars make steadier bands.", {20: "20 bars (100 minutes)", 40: "40 bars (200 minutes)"}),
         "k": ("Band width", "Wider bands trade only bigger stretches.", {2.0: "2 standard deviations", 2.5: "2.5 standard deviations"})}),
    "id_donchian": ("ID-DON", "Goes long when the price beats the high of the last 30 to 120 minutes and short when it breaks the low, always in the market after the first break.",
        ["hh, ll = high and low of the previous N minutes", "LONG   close > hh;  SHORT  close < ll", "EXIT   the opposite break, or at the close"],
        "The Turtle traders' channel breakout, moved from daily to minute bars: ride whichever way the price escapes.",
        ["Built for long trends on daily bars; intraday trends are short.", "Choppy days whipsaw it back and forth.", "Always exposed after the first break."],
        {"N": ("Channel length", "Longer channels break less often.", {30: "30 minutes", 60: "60 minutes", 120: "120 minutes"})}),
    "id_late_momentum": ("ID-LATE", "If the market is up on the day by 15:00 or 15:30 it buys into the close; if down, it sells short.",
        ["r     = price(15:00 or 15:30) / reference - 1", "REF   yesterday's close or today's open", "ENTRY  long if r > 0, short if r < 0", "EXIT   at the close"],
        "Baltussen, Da, Lammers & Martens (2021): option dealers' hedging pushes late-day prices in the day's direction.",
        ["The hedging flow depends on dealer positioning, which changes.", "One short trade a day, so costs are a big share.", "Overlaps with Market Intraday Momentum."],
        {"ref": ("Measure from", "Yesterday's close includes the overnight gap.", {"close": "yesterday's close", "open": "today's open"}),
         "sig_end": ("Signal until", "Later reads more of the day but leaves less to trade.", {330: "15:00 (hold 60 minutes)", 360: "15:30 (hold 30 minutes)"})}),
    "id_fomc_drift": ("ID-FOMC", "On the eight Fed announcement days a year, buys in the morning and sells at 14:00, just before the statement.",
        ["DAYS   FOMC announcement days only", "ENTRY  09:30 or 10:00, long", "EXIT   14:00"],
        "Lucca & Moench (2015): stocks rose before Fed announcements from 1994 to 2011, a large share of the equity premium.",
        ["Only about 8 trades a year, so results are very noisy.", "Later studies found the drift faded after it was published.", "The coin-flip test here only checks the timing within those days."],
        {"entry": ("Buy at", "Later skips the opening noise.", {0: "09:30", 30: "10:00"})}),
}
INTRA.update(lab_text.INTRA_456)


def build_intraday(book, markets):
    """Add the intraday studies' strategies (results/intraday.json and intraday3.json) to the book, with every
    grid setting recomputed so the page's sliders work, plus each strategy's FTMO 2-Step challenge table."""
    import intraday as I
    import intraday3
    import intraday4
    import intraday5
    import intraday6
    import intraday7
    import intraday8
    by_id = {s["id"]: s for s in I.STRATEGIES + intraday3.STRATEGIES + intraday4.STRATEGIES + intraday5.STRATEGIES + intraday6.STRATEGIES + intraday7.STRATEGIES + intraday8.STRATEGIES}
    days = {}
    for fname in ("intraday.json", "intraday3.json", "intraday4.json", "intraday5.json", "intraday6.json", "intraday7.json", "intraday8.json"):
        path = ROOT / "results" / fname
        if path.exists():
            _add_intraday(book, markets, json.loads(path.read_text()), by_id, days)


def _add_intraday(book, markets, res, by_id, days):
    import intraday as I
    pool = sum(1 for r in res["results"] if r.get("coin_flip"))
    for row in res["results"]:
        sym, st = row["asset"], by_id[row["strategy"]]
        if sym not in days:
            days[sym] = I.Days(sym)
            D = days[sym]
            markets[f"{sym}-1m"] = {"dates": [str(d.date()) for d in D.dates],
                                    "bench": r5(np.r_[0.0, D.close[1:] / D.close[:-1] - 1]),
                                    "oos_start": I.OOS_START, "is_end": I.IS_END, "ann": 252, "cost_bps": 1}
        D = days[sym]
        combos = []
        for p in st["grid"]:
            t = st["fn"](D, **p)
            r = np.zeros(D.n)
            np.add.at(r, t["day"], t["ret"])
            traded = np.zeros(D.n, int)
            traded[t["day"]] = 100
            # trades packed as [day deltas, returns in 1e-5 units]; the page unpacks them into [[day, ret], ...]
            days_ = t["day"].astype(int)
            combos.append({"params": p, "r": r5(r), "tr": [np.diff(days_, prepend=0).tolist(), np.round(t["ret"] * 1e5).astype(int).tolist()],
                           "pos": traded.tolist()})
        chosen = next(i for i, c in enumerate(combos) if _js(c["params"]) == _js(row["params"]))
        code, plain, signal, edge, kills, pp = INTRA[st["id"]]
        cf, lb = row.get("coin_flip"), row.get("lockbox")
        if cf is None:
            verdict = "NOTEST"
        elif row.get("candidate") and lb and lb.get("confirmed"):
            verdict = "PASS"
        elif cf["p_value"] < 0.05:
            verdict = "WEAK"
        else:
            verdict = "FAIL"
        oos_years = (D.n - int(D.dates.searchsorted(np.datetime64(I.OOS_START)))) / 252
        per_year = row["oos"]["trades"] / oos_years if oos_years > 0 else 0.0
        beat = 1 - cf["p_value"] if cf else 0.0
        lock = bool(lb and lb.get("confirmed"))
        cand = bool(row.get("candidate"))
        book.append({"code": f"{code}", "id": f"{st['id']}_{sym}", "name": st["name"], "market": f"{sym}-1m",
                     "desc": st["plain"], "family": "Intraday", "freq": "Minute bars, flat every night" if st["id"] != "id_overnight" else "Holds overnight only",
                     "source": st["source"], "signal": signal, "edge": edge, "kills": kills, "plain": plain,
                     "pparams": {k: {"label": a, "help": h, "values": {_js(v): txt for v, txt in vals.items()}} for k, (a, h, vals) in pp.items()},
                     "axes": {k: sorted({_js(c["params"][k]) for c in combos}, key=_axis_key) for k in st["grid"][0]},
                     "combos": combos, "chosen": chosen, "ftmo": row.get("ftmo"),
                     "verdict": {"verdict": verdict, "p": cf["p_value"] if cf else None, "q": cf.get("q_value") if cf else None,
                                 "lockbox": lock if cand else None, "pool": pool, "params": row["params"],
                                 "cost2x": row["oos_cost2x_sharpe"]},
                     "evidence": {"fresh": lock, "lockbox": cand, "beat": round(beat, 4), "per_year": round(per_year, 1),
                                  "few": bool(per_year < 5), "tested": cf is not None,
                                  "score": (2 if lock else 0) + (1 if cand else 0) - (1 if per_year < 5 else 0) - (0 if cf else 2)}})


def _js(v):
    """Same text as the browser's JSON.stringify, so settings match on the page."""
    return json.dumps(list(v) if isinstance(v, tuple) else v, separators=(",", ":"))


def _axis_key(x):
    v = json.loads(x)
    return (0, float(v), "") if isinstance(v, (int, float)) and not isinstance(v, bool) else (1, 0.0, x)


def r5(a):
    return [None if not math.isfinite(x) else round(float(x), 5) for x in a]


def verdict_for(sid, market, results, conf):
    row = next((r for r in results if r["strategy"] == sid and r["asset"] == market), None)
    if row is None:
        return None
    cf, lb = row.get("coin_flip") or {}, row.get("lockbox") or {}
    v = {"verdict": row["verdict"], "p": cf.get("p_value"), "q": cf.get("q_value"),
         "lockbox": lb.get("confirmed"), "lockbox_p": lb.get("fisher_p"), "params": row["params"]}
    c = (conf or {}).get("candidates", {}).get(sid)
    if c:
        v["fresh"] = {"confirmed": c["confirmed"], "fisher_p": c["fisher_p"],
                      "hits": c["markets_p_below_0.10"], "n": c["n_markets"]}
    return v


def build_market(ticker, ctx_raw, cache):
    if ticker not in cache:
        cfg = CONFIG[ticker]
        df = data.load(ticker).loc[cfg["is_start"]:]
        cache[ticker] = (df, data.align_ctx(ctx_raw, df.index), cfg)
    return cache[ticker]


def series(df, pos, cost):
    o, c = df.Open.values, df.Close.values
    r = returns_np(o, c, pos, cost)
    tr = extract_trades(o, c, pos, cost)
    return {"r": r5(r), "trades": [[int(e), round(float(x), 5)] for e, x in zip(tr["entry"], tr["ret"])],
            "pos": [int(round(p * 100)) for p in pos]}


def rank_book(book):
    """Order the book by strength of evidence (rule shown on the page): every entry is an intraday study row and carries
    its own evidence: +2 held up on IWM/DIA, +1 passed after allowing for every test, -1 if fewer than 5 decisions a year;
    ties broken by the share of random traders beaten."""
    book.sort(key=lambda b: (-b["evidence"]["score"], -b["evidence"]["beat"]))
    for i, b in enumerate(book, 1):
        b["rank"] = i


def _snapshot(name):
    """An account snapshot kept up to date by its workflow (agent_memory/<name>); None if missing or unreadable."""
    p = ROOT / "agent_memory" / name
    try:
        return json.loads(p.read_text()) if p.exists() else None
    except ValueError:
        return None


def slim_qlib(d):
    """qlib's snapshot (agent_memory/system_qlib.json) with the picks list capped; None when it does not exist yet."""
    if not d:
        return None
    d = dict(d)
    d["picks"] = [p for p in (d.get("picks") or []) if isinstance(p, dict)][:20]
    return d


def _conf_bucket(rv):  # same buckets as news_shadow.conf_bucket (not imported: that module pulls in the news feeds and Telegram)
    if not rv or rv.get("status") != "ok":
        return "no review"
    c = rv["confidence"]
    return "conf <0.5" if c < 0.5 else "conf 0.5-0.7" if c < 0.7 else "conf >=0.7"


def _agg(xs):
    return {"n": len(xs), "avg": round(sum(xs) / len(xs), 3), "win": round(sum(1 for x in xs if x > 0) / len(xs), 3)}


def slim_news(d):
    """The News trader (shadow) test (agent_memory/news_shadow.json) cut to what the page shows: results by rule x hold, by catalyst and by LLM
    confidence (closed trades, computed here because the shocks are capped), the latest 40 shocks, open trades, and the closed trades as
    [exit_date, rule, hold, pnl %] for the running-average chart. None when the file does not exist."""
    if not isinstance(d, dict):
        return None
    shocks = {s.get("id"): s for s in d.get("shocks") or [] if isinstance(s, dict)}
    trades = [t for t in d.get("trades") or [] if isinstance(t, dict)]
    closed = sorted((t for t in trades if t.get("status") == "closed" and t.get("pnl_pct") is not None), key=lambda t: (t["exit_date"], t["id"]))
    groups = {"rule": {}, "catalyst": {}, "confidence": {}}
    for t in closed:
        rv = (shocks.get(f"{t['symbol']}|{t['signal_date']}") or {}).get("review") or {}
        keys = [("rule", "all shocks"), ("confidence", _conf_bucket(rv))] + ([("catalyst", rv["catalyst"])] if rv.get("status") == "ok" else [])
        for kind, g in keys:
            groups[kind].setdefault(g, {}).setdefault(f"{t['rule']} {t['hold']}d", []).append(t["pnl_pct"])
    by = {k: {g: {lab: _agg(v) for lab, v in sorted(dd.items())} for g, dd in sorted(gs.items())} for k, gs in groups.items()}
    latest = sorted(shocks.values(), key=lambda s: (s.get("date") or "", s.get("score") or 0), reverse=True)[:40]
    def shock(s):
        rv = s.get("review") or {}
        return {"date": s.get("date"), "symbol": s.get("symbol"), "ret": s.get("ret"), "mult": s.get("mult"), "relvol": s.get("relvol"),
                "headline": ((s.get("headlines") or [""])[0] or "")[:140],
                "catalyst": rv.get("catalyst") if rv.get("status") == "ok" else None, "direction": rv.get("direction") if rv.get("status") == "ok" else None,
                "confidence": rv.get("confidence") if rv.get("status") == "ok" else None}
    keep = ("symbol", "rule", "hold", "side", "signal_date", "entry_date", "entry_px")
    return {"started": d.get("started"), "n_shocks": len(shocks), "n_closed": len(closed),
            "n_pending": sum(1 for t in trades if t.get("status") == "pending"), "by": by, "shocks": [shock(s) for s in latest],
            "open": [{k: t.get(k) for k in keep} for t in trades if t.get("status") == "open"],
            "closed": [[t["exit_date"], t["rule"], t["hold"], t["pnl_pct"]] for t in closed], "cost_per_side": 0.0005}


def slim_news_impact(d, top=12):
    """The news-impact memory (agent_memory/news_impact.json) cut to the "What news does" table: the `top` catalysts by number of usable events
    with n, shrunk follow-through and hit rate for 1d and 5d. None when the file is missing or has no table."""
    t = (d or {}).get("table") if isinstance(d, dict) else None
    if not isinstance(t, dict) or not t.get("cells"):
        return None
    rows = []
    for k, c in t["cells"].items():
        if "|" in k:
            continue
        one, five = c.get("1") or {}, c.get("5") or {}
        rows.append({"catalyst": k, "n1": one.get("n", 0), "n5": five.get("n", 0), "s1": one.get("shrunk"), "s5": five.get("shrunk"),
                     "hit1": one.get("hit"), "hit5": five.get("hit")})
    rows.sort(key=lambda r: (-max(r["n1"], r["n5"]), r["catalyst"]))
    return {"asof": t.get("asof"), "k": t.get("k"), "n_events": len(d.get("events") or []), "rows": rows[:top]}


def slim_news_account(d, max_closed=150, max_rows=40):
    """The simulated $25k News trader accounts (agent_memory/news_account.json; active ones plus the small "retired" section) with the trade lists capped (every open trade, the newest
    `max_closed` closed ones, headlines cut) and the balance ledger capped; None when the file does not exist."""
    if not isinstance(d, dict) or not isinstance(d.get("accounts"), dict):
        return None
    out = dict(d, accounts={})
    for k, a in d["accounts"].items():
        a = dict(a)
        tr = a.get("trades") or []
        closed = [t for t in tr if t.get("status") == "closed" and t.get("pct") is not None]
        # the page's per-account tiles: computed here from EVERY closed trade (the list below is capped)
        a["avg_pct"] = round(sum(t["pct"] for t in closed) / len(closed), 3) if closed else None
        a["n_wins"] = sum(1 for t in closed if (t.get("pl") or 0) > 0)
        a["trades"] = [dict(t, headline=(t.get("headline") or "")[:110]) for t in tr if t.get("status") == "open"] + \
                      [dict(t, headline=(t.get("headline") or "")[:110]) for t in tr if t.get("status") != "open"][:max_closed]
        bh = dict(a.get("balance_history") or {})
        bh["rows"] = (bh.get("rows") or [])[:max_rows]
        a["balance_history"] = bh
        out["accounts"][k] = a
    return out


def _ny_close_epoch(day):
    from datetime import time
    from zoneinfo import ZoneInfo
    return int(datetime.combine(datetime.fromisoformat(day).date(), time(16), ZoneInfo("America/New_York")).astimezone(timezone.utc).timestamp())


NEWS_BASE = 25000.0   # the News momentum-1d account (Alpaca 'ta') is shown as if it had started from $25,000


def slim_ta(d):
    """TradingAgents (agent_memory/system_ta.json). A SHADOW since 2026-12-16 (no orders). In "shadow" mode the top level is the simulated
    ledger, but the old paper account's orders / order tags / intraday history / last_equity are still in the file: they are dropped here and
    last_equity, history (daily closes) and the balance-history totals are derived from the ledger itself. A "paper" snapshot (written before
    the switch) is passed through unchanged. None when the file does not exist."""
    if not isinstance(d, dict):
        return None
    if d.get("mode") != "shadow":
        return d
    d = {k: v for k, v in d.items() if k not in ("orders", "order_cids", "history", "plan_events", "orders_log")}
    start = d.get("start_equity") or 25000.0
    cal = [c for c in d.get("calendar") or [] if isinstance(c, dict) and c.get("equity") is not None]
    d["last_equity"] = cal[-2]["equity"] if len(cal) > 1 else start
    hist = [[_ny_close_epoch(c["date"]), c["equity"]] for c in cal]
    d["history"] = {"ALL": hist, "1M": hist[-23:], "1W": hist[-6:], "1D": hist[-2:]}
    bh = dict(d.get("balance_history") or {})
    pos = [p for p in d.get("positions") or [] if isinstance(p, dict)]
    bh.update(equity=d.get("equity"), unrealized=round(sum(p.get("pl") or 0 for p in pos), 2), available=d.get("cash"), margin=None,
              start_balance=bh.get("start_balance") or start, rows=bh.get("rows") or [], realized=bh.get("realized") or 0.0)
    d["balance_history"] = bh
    return d


def slim_mom_account(d, max_orders=60):
    """The live "News momentum-1d" account for the page (Alpaca paper account 'ta', ex-TradingAgents; agent_memory/momentum_paper.json),
    in the shape the page expects of a live account snapshot (like alpaca_intraday / system_qlib): generated, start_equity, equity, cash,
    last_equity, positions, orders, calendar, history, balance_history. Only the days since the rule took the account over (`started`,
    2026-12-17) are kept: before that the same account was TradingAgents. Orders carry their date only (the state file has no time) and
    the order's purpose (open / close / resize / close-flip). cash = equity - market value of the positions; realized = total P&L since
    the start - unrealized (no closed-trade rows: those only come from the live fills). None without the file."""
    if not isinstance(d, dict) or d.get("equity") is None:
        return None
    since = str(d.get("started") or "")
    # Every dollar figure is rebased to a NEWS_BASE start (the owner: "what it would be at if we started from 25,000"), not the equity
    # TradingAgents left: k = NEWS_BASE / start_equity. Percentages are unchanged by construction; share qty and prices stay real.
    real_start = float(d.get("start_equity") or d["equity"])
    k = NEWS_BASE / real_start if real_start else 1.0
    equity = float(d["equity"]) * k
    start = NEWS_BASE
    lr = d.get("last_run") or {}
    asof = str(lr.get("asof") or since)
    cal = [{"date": c["date"], "pl": c["pl"] * k if c.get("pl") is not None else None, "pct": c.get("pct"), "equity": c["equity"] * k}
           for c in d.get("calendar") or [] if isinstance(c, dict) and c.get("equity") is not None and str(c.get("date") or "") >= since]
    before = [c for c in cal if c["date"] < asof]
    pos = [{**p, **{f: p[f] * k for f in ("pl", "value") if isinstance(p.get(f), (int, float))}} for p in d.get("positions") or [] if isinstance(p, dict)]
    unreal = round(sum(p.get("pl") or 0 for p in pos), 2)
    cash = round(equity - sum(p.get("value") or 0 for p in pos), 2)
    hist = [[_ny_close_epoch(c["date"]), c["equity"]] for c in cal]
    orders = [{"date": o.get("date"), "symbol": o.get("symbol"), "side": o.get("side"), "qty": o.get("qty"), "status": o.get("status"),
               "price": None, "purpose": o.get("purpose")} for o in (d.get("orders") or [])[-max_orders:][::-1] if isinstance(o, dict)]
    return {"label": d.get("label"), "since": since, "mode": "paper", "source": "momentum_paper.json",
            "generated": lr.get("at") or (since + "T21:00:00+00:00"), "last_run": lr, "rebase": {"k": k, "real_start": real_start},
            "start_equity": start, "equity": equity, "cash": cash, "last_equity": before[-1]["equity"] if before else start,
            "positions": pos, "orders": orders, "skips": [s for s in d.get("skips") or [] if isinstance(s, dict) and s.get("date") == asof][:20],
            "calendar": cal, "history": {"ALL": hist, "1M": hist[-23:], "1W": hist[-6:], "1D": hist[-2:]},
            "balance_history": {"rows": [], "start_balance": start, "realized": round(equity - start - unreal, 2), "equity": equity,
                                "unrealized": unreal, "available": cash, "margin": None}}


def slim_crypto_paper(d, max_orders=60, max_hist=120):
    """Crypto momentum on the Intraday account (agent_memory/crypto_mom_paper.json): per-coin signal, target, holding and unrealized
    P&L, the newest orders and a short equity history (whole account); None without the file."""
    if not isinstance(d, dict) or d.get("equity") is None:
        return None
    t, n, h, pl = d.get("targets") or {}, d.get("notes") or {}, d.get("held") or {}, d.get("held_pl") or {}
    coins = [{"coin": c, "target": t.get(c, 0.0), "note": n.get(c, ""), "held": h.get(c, 0.0), "pl": pl.get(c, 0.0)} for c in sorted(set(t) | set(h))]
    return {"label": d.get("label"), "started": d.get("started"), "start_equity": d.get("start_equity"), "equity": d.get("equity"),
            "last_run": d.get("last_run"), "coins": coins, "orders": (d.get("orders") or [])[-max_orders:][::-1],
            "equity_history": (d.get("equity_history") or [])[-max_hist:]}


def slim_noise_shadow(d, max_daily=90, max_trades=20):
    """The Noise band shadows (agent_memory/noise_shadow.json) for the page: per track equity / return / position / last decisions, the newest
    daily equity points and trades only, plus the real Intraday account's equity for context. None when the file is missing."""
    if not isinstance(d, dict) or not d.get("tracks"):
        return None
    keep = ("started", "start_equity", "equity", "return", "position", "last", "day")
    tracks = {k: {**{f: v.get(f) for f in keep}, "daily": (v.get("daily") or [])[-max_daily:], "trades": (v.get("trades") or [])[-max_trades:]}
              for k, v in d["tracks"].items() if isinstance(v, dict)}
    return {"label": d.get("label"), "asof": d.get("asof"), "rule": d.get("rule"), "order": d.get("tracks_order") or list(tracks),
            "intraday_account": d.get("intraday_account"), "tracks": tracks}


def slim_regime_shadow(d, max_closed=150, max_rows=40, max_cal=120):
    """The regime shadows (agent_memory/regime_shadow.json) for the page: per account no engine state, the trade list capped (every open
    position, the newest `max_closed`), the ledger / calendar capped, and the replay blocks without their equity series. None when missing."""
    if not isinstance(d, dict) or not d.get("accounts"):
        return None
    accs = {}
    for k, acc in d["accounts"].items():
        if not isinstance(acc, dict):
            continue
        a = {f: v for f, v in acc.items() if f not in ("_engine", "history", "pending")}
        tr = a.get("trades") or []
        a["trades"] = [t for t in tr if t.get("status") == "open"] + [t for t in tr if t.get("status") != "open"][:max_closed]
        a["calendar"] = (a.get("calendar") or [])[-max_cal:]
        bh = dict(a.get("balance_history") or {})
        bh["rows"] = (bh.get("rows") or [])[:max_rows]
        a["balance_history"] = bh
        accs[k] = a
    rp = {k: {f: v for f, v in r.items() if f != "equity_month_end"} for k, r in (d.get("replay") or {}).items() if isinstance(r, dict)}
    return {**{k: d.get(k) for k in ("label", "go_live", "asof", "built", "execution")}, "accounts": accs, "replay": rp}


def slim_qlib_backtest(q):
    """The small 'Backtest' box for qlib: test-years numbers at 0.10%/side from results/qlib15.json (no daily series or weights)."""
    try:
        t = q["tables"]["P@0.10%"]["pooled"]
        spy = q["benchmarks"]["SPY"]["pooled"]
        cfg = q["config"]["test"]
        return {"test": cfg, "days": t["days"], "annual_return": t["annual_return"], "sharpe": t["sharpe"], "max_dd": t["max_drawdown"],
                "spy_annual_return": spy["annual_return"], "spy_sharpe": spy["sharpe"], "coin_flip_p": q["coin_flip"]["p_value"],
                "test_ic": q["ic"]["P_test"]["rank_ic"]}
    except (KeyError, TypeError):
        return None


def report_cards():
    """Metrics of agent_memory/report_cards.json (written by report_cards.py) without the tear-sheet paths; None when missing."""
    d = _snapshot("report_cards.json")
    if not isinstance(d, dict):
        return None
    return {"generated": d.get("generated"), "benchmark": d.get("benchmark"), "min_days": d.get("min_days"),
            "accounts": {k: {f: v.get(f) for f in ("name", "days", "start", "end", "ok", "note", "metrics")}
                         for k, v in (d.get("accounts") or {}).items() if isinstance(v, dict)}}


def main():
    results_meta = json.loads((ROOT / "results" / "results.json").read_text())
    markets, book = {}, []
    build_intraday(book, markets)  # the lab is about the three live systems: only intraday research is built (no long-term data)
    rank_book(book)
    ip = ROOT / "results" / "intraday.json"
    portfolios = json.loads(ip.read_text()).get("portfolios", []) if ip.exists() else []
    portfolios = [pf for pf in portfolios if pf["oos"]["total"] > 0]  # money-makers only
    book, hidden = ftmo_lab.keep_positive(book, markets)
    rank_book(book)  # number the shown strategies 1..n again (the hidden losers left gaps in the book's #ranks)
    qp = ROOT / "results" / "qlib15.json"
    qbt = slim_qlib_backtest(json.loads(qp.read_text())) if qp.exists() else None
    # the account / shadow snapshots (agent_memory/*.json, slimmed); a missing one is embedded as null and the page shows its empty state
    snaps = {"alpaca_intraday": _snapshot("alpaca_intraday.json"),
             "system_qlib": slim_qlib(_snapshot("system_qlib.json")),
             "mom_account": slim_mom_account(_snapshot("momentum_paper.json")),   # the live "News momentum-1d" account (Alpaca 'ta')
             "crypto_paper": slim_crypto_paper(_snapshot("crypto_mom_paper.json")),
             "news_shadow": slim_news(_snapshot("news_shadow.json")),
             "news_account": slim_news_account(_snapshot("news_account.json")),
             "news_impact": slim_news_impact(_snapshot("news_impact.json")),
             "noise_shadow": slim_noise_shadow(_snapshot("noise_shadow.json")),
             "regime_shadow": slim_regime_shadow(_snapshot("regime_shadow.json")),
             "report_cards": report_cards()}
    for k, v in snaps.items():
        if v is None:
            print(f"warning: no {k} snapshot in this build (missing or unreadable file); the page shows its empty state")
    # TradingAgents retired from the page 2026-12-18 (its shadow keeps running; slim_ta(_snapshot("system_ta.json")) if it comes back).
    # FinRL retired 2026-12-16 (state file kept, not shown).
    blob = json.dumps({"portfolios": portfolios, "hidden": hidden, "book": book, "markets": markets, **lab_research.page_data(),
                       "intraday_strategies": intraday_strategies.load_registry(), **snaps, "system_ta": None, "qlib_backtest": qbt,
                       "adjustments": adjustments.load(), "generated": results_meta["generated"],
                       "built": datetime.now(timezone.utc).isoformat(timespec="minutes")},
                      separators=(",", ":")).replace("</", "<\\/")
    html = (ROOT / "report" / "lab_template.html").read_text().replace("/*LAB*/", blob)
    out = ROOT / "report" / "lab.html"
    out.write_text(html)
    print(f"wrote {out} ({len(html) / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
