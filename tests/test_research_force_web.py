import time

import research as R


def test_force_web_makes_the_web_round_due_once(monkeypatch):
    monkeypatch.setattr(R.claude_cli, "binary", lambda: "/bin/claude")
    monkeypatch.setattr(R, "last_ts", lambda root, kind: time.time())          # both ran just now
    ag = {"name": "intraday", "root": None}
    assert R.pick(ag, set(), 1200) == "evolution"
    assert R.pick(ag, set(), 1200, force_web=True) == "web"
    assert R.pick(ag, {("intraday", "web")}, 1200, force_web=True) == "evolution"   # once per run
    assert R.pick(ag, set(), 100, force_web=True) == "evolution"                    # no time left for a web round


def test_web_round_is_due_every_run():
    assert R.WEB_EVERY < 30 * 60
