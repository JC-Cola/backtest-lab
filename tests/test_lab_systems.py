import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
TPL = ROOT / "report" / "lab_template.html"
BUILT = ROOT / "report" / "lab.html"


def test_template_has_account_switch_by_repo_name_and_compare():
    t = TPL.read_text()
    nav = t.split('id="lfilter"')[1].split("</nav>")[0]
    for needle in ('data-f="intraday"', 'data-f="qlib"', 'data-f="ta"', 'data-f="news_shadow"', 'data-f="compare"', "<b>Intraday</b>", "<b>qlib</b>",
                   "<b>News momentum-1d</b>", "<b>News trader (shadow research)</b>", "ours · Noise band on SPY+QQQ, crypto momentum on BTC/ETH/SOL",
                   "ex-TradingAgents account, since 2026-12-17", "simulated $25k accounts, nothing traded", "Compare"):
        assert needle in nav
    assert "dts_shadow" not in t and "pelosi_shadow" not in t and nav.index('data-f="ta"') < nav.index('data-f="news_shadow"') < nav.index('data-f="compare"')
    assert not re.search(r"System [ABC]\b|Ours ·", t)   # no "System whatever" labels anywhere on the page
    assert 'data-f="longterm"' not in nav
    for needle in ('id="view-compare"', "renderCompare", 'id="cmp-cards"', 'id="cmp-plot"', "Since start", "Trades (closed)", "Open positions"):
        assert needle in t
    # same storage key as before; the old "longterm" value falls back to Ours
    assert 'localStorage.getItem("lab-lfilter")' in t and 'localStorage.setItem("lab-lfilter"' in t
    assert 'if (f === "dts") f = "qlib"; if (f === "compare" || f === "news_shadow" || ACCF[f]) lfilter = f' in t   # the old System B value now opens qlib; retired shadows (FinRL too) fall back to Intraday
    # FinRL retired 2026-12-16: no switch button, no view, never fetched live
    assert 'data-f="finrl"' not in t and 'id="view-finrl"' not in t and "renderFinrl" not in t and 'shadowFile("finrl_shadow.json")' not in t
    # 2026-12-18: the "ta" switch value is the live News momentum-1d account (Alpaca 'ta', ex-TradingAgents); TradingAgents is off the page
    assert "<b>TradingAgents</b>" not in nav and 'f: "ta", key: "ta"' in t and 'snap: "mom_account"' in t and 'snap: "system_ta"' not in t
    assert "Latest AI decision per ticker" not in t and "D.system_ta" not in t
    code = re.sub(r"(?m)(^|\s)//\s.*$", "", t)                                       # JS comments are not visible text
    assert not re.findall(r"(?<!ex-)TradingAgents", code)                                 # visible text: only "ex-TradingAgents account"
    news = t.split('id="view-news"')[1].split("</main>")[0]
    assert 'id="mompaper"' not in news and 'id="mompaper"' in t.split('id="acct"')[1].split("</section>")[0]   # the momentum orders panel lives in the account view
    assert "Paper money; it has its own account" not in t and "all four accounts" not in t


def test_template_reads_system_snapshots_and_shows_decisions():
    t = TPL.read_text()
    for needle in ('snap: "alpaca_intraday"', 'snap: "system_qlib"', 'snap: "mom_account"',
                   "Latest qlib picks", "report_cards", "Report card", "D.news_shadow", "Latest shocks",
                   "No qlib snapshot in this build.", "little stock-picking signal"):
        assert needle in t
    assert not re.search(r"D\.alpaca\b(?!_)", t)
    assert "alpaca_live('dts')" in t   # 'dts' is qlib's account


def test_build_lab_embeds_accounts_and_report_cards(tmp_path):
    import build_lab
    src = (ROOT / "src" / "build_lab.py").read_text()
    for needle in ('"system_qlib"', '"system_ta": None', '"mom_account"', "momentum_paper.json", '"report_cards"', "system_qlib.json", '"news_shadow"', "news_shadow.json", "qlib15.json"):
        assert needle in src
    for gone in ('"alpaca": alpaca', "build_crypto9(", "build_crypto10(", "alpaca_account.json", "mix_portfolio("):
        assert gone not in src
    assert build_lab._snapshot("does_not_exist.json") is None  # gracefully empty
    assert build_lab.slim_news(None) is None and build_lab.slim_qlib_backtest({}) is None
    sh = [{"id": f"S{i}|2026-11-{i:02d}", "symbol": f"S{i}", "date": f"2026-11-{i:02d}", "ret": 0.1, "mult": 3, "relvol": 2, "headlines": ["h" * 300], "score": i,
           "review": {"status": "ok", "catalyst": "earnings" if i % 2 else "macro", "direction": "continue", "confidence": 0.6, "rationale": "x" * 900}} for i in range(1, 28)]
    sh += [{"id": f"T{i}|2026-10-{i:02d}", "symbol": f"T{i}", "date": f"2026-10-{i:02d}", "ret": -0.1, "headlines": []} for i in range(1, 28)]
    tr = [{"id": "a", "symbol": "S1", "signal_date": "2026-11-01", "rule": "momentum", "hold": 1, "side": "long", "status": "closed", "entry_date": "2026-11-02", "entry_px": 10, "exit_date": "2026-11-03", "exit_px": 11, "pnl_pct": 9.9},
          {"id": "b", "symbol": "S2", "signal_date": "2026-11-02", "rule": "momentum", "hold": 1, "side": "long", "status": "closed", "entry_date": "2026-11-03", "entry_px": 10, "exit_date": "2026-11-04", "exit_px": 9, "pnl_pct": -10.1},
          {"id": "c", "symbol": "S3", "signal_date": "2026-11-03", "rule": "llm", "hold": 5, "side": "short", "status": "open", "entry_date": "2026-11-04", "entry_px": 10},
          {"id": "d", "symbol": "S4", "signal_date": "2026-11-04", "rule": "llm", "hold": 5, "side": "short", "status": "pending"}]
    n = build_lab.slim_news({"started": "2026-11-10", "shocks": sh, "trades": tr})
    assert len(n["shocks"]) == 40 and n["shocks"][0]["date"] == "2026-11-27" and len(n["shocks"][0]["headline"]) == 140 and "rationale" not in n["shocks"][0]
    assert n["n_closed"] == 2 and n["n_pending"] == 1 and [o["symbol"] for o in n["open"]] == ["S3"] and n["closed"][0] == ["2026-11-03", "momentum", 1, 9.9]
    g = n["by"]["rule"]["all shocks"]["momentum 1d"]
    assert g["n"] == 2 and g["win"] == 0.5 and g["avg"] == -0.1 and "earnings" in n["by"]["catalyst"] and "conf 0.5-0.7" in n["by"]["confidence"]
    assert build_lab.slim_qlib(None) is None
    q = build_lab.slim_qlib({"equity": 1, "picks": [{"symbol": f"S{i}", "score": 0.1, "rank": i} for i in range(50)] + ["junk"]})
    assert len(q["picks"]) == 20 and build_lab.slim_qlib({"equity": 1})["picks"] == []


def test_built_page_has_the_accounts_and_no_long_term():
    if not BUILT.exists():
        return
    m = re.search(r'<script id="lab" type="application/json">(.*?)</script>', BUILT.read_text(), re.S)
    D = json.loads(m.group(1).replace("<\\/", "</"))
    assert "system_qlib" in D and "system_ta" in D and "news_shadow" in D and "system_dts" not in D and "system_congress" not in D and "qlib_backtest" in D and "alpaca_intraday" in D and "report_cards" in D
    assert len(D["news_shadow"]["shocks"]) <= 40 and "weights" not in json.dumps(D["qlib_backtest"])
    assert "system_b" not in D and "system_c" not in D
    assert all("tearsheet" not in v for v in ((D["report_cards"] or {}).get("accounts") or {}).values())   # metrics only, no tear-sheet html
    for gone in ("alpaca", "research", "paper"):
        assert gone not in D
    assert D["book"] and all(b["family"] == "Intraday" for b in D["book"])


def test_news_tiles_follow_the_selected_account_and_retired_dates():
    t = TPL.read_text()
    news = t.split("function renderNews()")[1].split("function renderNvar()")[0]
    assert "NA.accounts[newsVar]" in news and "A.win_rate" in news and "A.avg_pct" in news and "A.n_closed" in news
    assert 'id="news-sum-all"' in t and "All rules pooled" in t            # the pooled shadow-log figures stay, labelled as such
    assert "NVARS.includes(v)" in t                                          # a stored retired variant (e.g. learned) falls back to momentum-1d
    nvar = t.split("function renderNvar()")[1].split("function renderNewsTrades()")[0]
    assert "a.retired || NA.retired.retired" in nvar                       # learned was retired 2026-12-16, the batch 2026-12-09
    assert 'NA.accounts["momentum-5d"]' not in t and "The six simulated" not in t


def test_slim_news_account_stats_from_every_closed_trade():
    import build_lab
    tr = [{"status": "open", "pl": 5.0, "pct": 1.0}] + [{"status": "closed", "pl": p, "pct": p / 10} for p in (10.0, -20.0, 30.0, 0.0)]
    d = {"started": "2026-11-12", "accounts": {"momentum-1d": {"n_closed": 4, "win_rate": 0.5, "trades": tr, "balance_history": {"rows": []}},
                                               "llm_mem-5d": {"n_closed": 0, "win_rate": None, "trades": tr[:1]}}}
    s = build_lab.slim_news_account(d, max_closed=1)
    a = s["accounts"]["momentum-1d"]
    assert a["avg_pct"] == 0.5 and a["n_wins"] == 2 and len(a["trades"]) == 2          # stats over all 4 closed trades, list capped
    assert s["accounts"]["llm_mem-5d"]["avg_pct"] is None and s["accounts"]["llm_mem-5d"]["n_wins"] == 0


def test_slim_ta_shadow_mode_drops_paper_leftovers():
    import build_lab
    assert build_lab.slim_ta(None) is None
    paper = {"mode": "paper", "orders": [1], "history": {"1D": [[1, 2]]}, "last_equity": 9}
    assert build_lab.slim_ta(paper) == paper                                            # a pre-switch paper snapshot passes through
    cal = [{"date": "2026-12-16", "pl": 10.0, "pct": 0.04, "equity": 25010.0}, {"date": "2026-12-17", "pl": -5.0, "pct": -0.02, "equity": 25005.0}]
    st = {"mode": "shadow", "start_equity": 25000.0, "equity": 25005.0, "cash": 20000.0, "last_equity": 23118.33, "orders": [{"symbol": "SPY"}],
          "order_cids": {"a": "b"}, "history": {"1D": [[1797325200, 23055.82]]}, "calendar": cal,
          "positions": [{"symbol": "SPY", "value": -1000.0, "pl": 3.0}, {"symbol": "NVDA", "value": 2000.0, "pl": -1.5}],
          "balance_history": {"rows": [{"realized_pnl": 3.5}], "realized": 3.5, "start_balance": 25000.0}}
    s = build_lab.slim_ta(st)
    assert "orders" not in s and "order_cids" not in s and s["last_equity"] == 25010.0          # stale paper fields gone; day P&L from the ledger
    assert [p[1] for p in s["history"]["ALL"]] == [25010.0, 25005.0] and s["history"]["1D"] == s["history"]["ALL"][-2:]
    assert s["history"]["ALL"][0][0] == 1797454800                                         # 2026-12-16 16:00 New York
    bh = s["balance_history"]
    assert bh["equity"] == 25005.0 and bh["unrealized"] == 1.5 and bh["available"] == 20000.0 and bh["realized"] == 3.5 and len(bh["rows"]) == 1
    assert build_lab.slim_ta({"mode": "shadow", "equity": 25000.0, "calendar": []})["last_equity"] == 25000.0


def test_book_ranks_are_renumbered_after_hiding_losers():
    import build_lab
    book = [{"evidence": {"score": 3 - i // 2, "beat": 0.9 - i / 100}} for i in range(6)]
    build_lab.rank_book(book)
    shown = [b for i, b in enumerate(book) if i not in (1, 4)]                             # keep_positive hid two
    build_lab.rank_book(shown)
    assert [b["rank"] for b in shown] == [1, 2, 3, 4]
    src = (ROOT / "src" / "build_lab.py").read_text().split("def main():")[1]
    assert src.index("keep_positive(") < src.index("rank_book(book)  # number the shown")
