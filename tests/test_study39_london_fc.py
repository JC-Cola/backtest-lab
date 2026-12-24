"""Study 39 on small synthetic days: flat 100 bars with a few overridden."""
from datetime import date, datetime, timezone

import numpy as np
import pandas as pd
import pytest

import study39_london_fc as S

JAN, JUL = date(2020, 1, 15), date(2020, 7, 15)


def make(day=JAN, bars=None, drop=()):
    """bars: {minutes after 08:00 London: (open, high, low, close)}; the rest are flat at 100."""
    T, U0, E = S.day_times(day)
    t = np.array([m for m in range(U0, E + 1) if m - T not in drop])
    ohlc = np.full((len(t), 4), 100.0)
    for offset, values in (bars or {}).items():
        ohlc[t == T + offset] = values
    return (t,) + tuple(ohlc.T)


def mirror(bars):
    return {k: (200 - o, 200 - l, 200 - h, 200 - c) for k, (o, h, l, c) in bars.items()}


def trade(bars, entry="mid", stop="recent", d=1, day=JAN, drop=()):
    return S.simulate_day(make(day, bars, drop), day)[1][entry, stop, d]


def hhmm(minute):
    return datetime.fromtimestamp(minute * 60, timezone.utc).strftime("%H:%M")


# FC 99..103 (mid 101), up; recent stop 99
BASE = {-5: (100, 100, 99, 100), 0: (100, 103, 99, 102), 1: (102, 102, 102, 102),
        2: (102, 102, 100.5, 102)}
AFTER = {k: (102, 102, 102, 102) for k in range(3, 20)}


def test_dst():
    assert hhmm(S.day_times(JAN)[0]) == "08:00" and hhmm(S.day_times(JUL)[0]) == "07:00"
    assert hhmm(S.day_times(JUL)[2]) == "16:00" and hhmm(S.day_times(JUL)[1]) == "00:00"
    assert hhmm(trade({**BASE, **AFTER}, day=JUL)["entry_min"]) == "07:02"


def test_missing_fc_and_doji():
    assert S.simulate_day(make(drop={0}), JAN) is None
    assert S.simulate_day(make(), JAN)[0] == 0


def test_mid_fill_at_limit_and_gap_through_open():
    t = trade({**BASE, **AFTER})
    assert t["entry"] == 101 and t["stop"] == 99
    gap = trade({**BASE, **AFTER, 1: (100.5, 102, 100.2, 102)})
    assert gap["entry"] == 100.5 and hhmm(gap["entry_min"]) == "08:01"


def test_window_ends_0814():
    bars = {**BASE, **{k: (102, 102, 102, 102) for k in range(1, 30)}}
    assert trade({**bars, 14: (102, 102, 100.5, 102)}) is not None
    assert trade({**bars, 15: (102, 102, 100.5, 102)}) is None


def test_fvg_fills_only_after_forming_bar():
    # a = 07:59 (high 100), b = 08:00, c = 08:01 (low 101): the edge is 101
    bars = {-5: BASE[-5], 0: (100, 103, 100, 102.5), 1: (102, 103, 101, 102),
            **{k: (102, 102, 102, 102) for k in range(2, 20)}}
    assert trade(bars, "fvg") is None  # c touches its own edge; nothing later does
    t = trade({**bars, 4: (102, 102, 100.8, 102)}, "fvg")
    assert t["entry"] == 101 and hhmm(t["entry_min"]) == "08:04"
    assert trade({**bars, 4: (102, 102, 100.8, 102)}, "fvg", drop={-1}) is None  # a, b, c not consecutive


def test_stop_before_target_in_same_bar():
    t = trade({**BASE, **AFTER, 3: (102, 110, 98, 102)})
    assert (t["reason"], t["exit"]) == ("stop", 99)
    assert trade({**BASE, **AFTER, 3: (98, 110, 97, 102)})["exit"] == 98  # opened beyond the stop


def test_no_target_in_entry_bar():
    t = trade({**BASE, **AFTER, 2: (102, 120, 100.5, 102)})
    assert t["reason"] == "time"
    hit = trade({**BASE, **AFTER, 3: (102, 120, 102, 102)})
    assert (hit["reason"], hit["exit"]) == ("target", 107)


def test_time_exit_at_1700():
    bars = {**BASE, **AFTER, **{k: (102, 102, 102, 102) for k in range(20, 540)},
            540: (104, 130, 50, 104)}
    t = trade(bars)
    assert (t["reason"], t["exit"], hhmm(t["exit_min"])) == ("time", 104, "17:00")
    assert hhmm(trade(bars, drop={540})["exit_min"]) == "16:59"


def test_sell_mirrored():
    bars = {**BASE, **AFTER, 3: (102, 110, 102, 102)}
    buy, sell = trade(bars), trade(mirror(bars), d=-1)
    assert S.simulate_day(make(bars=mirror(bars)), JAN)[0] == -1
    assert (sell["entry"], sell["stop"], sell["exit"], sell["reason"]) == (99, 101, 93, "target")
    assert sell["gross_r"] == pytest.approx(buy["gross_r"])


def test_asian_stop_and_fallback_to_recent():
    bars = {**BASE, **AFTER}
    assert trade({**bars, -200: (100, 100, 97, 100)}, stop="asian")["stop"] == 97
    # a low after 08:00 is in the recent window only, and further than the asian 99
    later = {**bars, 1: (102, 102, 101.5, 102), 2: (102, 102, 101.5, 102),
             3: (102, 102, 98, 102), 4: (102, 102, 100.5, 102)}
    later[3] = (102, 102, 101.2, 102)
    later[-200] = (100, 100, 99.5, 100)
    assert trade(later, stop="asian")["stop"] == 99  # recent (99 at 07:55) beats asian (99 too)
    deeper = {**bars, -200: (100, 100, 99.5, 100), -5: (100, 100, 99.5, 100),
              1: (102, 102, 101.5, 102), 0: (100, 103, 99, 102)}
    assert trade(deeper, stop="asian")["stop"] == 99  # the 08:00 low is recent, not asian


def test_cost_arithmetic():
    out = S.costed({"gross": 0.01, "risk_frac": 0.02})
    assert out["net_1x"] == pytest.approx(0.009) and out["net_2x"] == pytest.approx(0.008)
    assert out["net_r_1x"] == pytest.approx(0.45) and out["net_r_2x"] == pytest.approx(0.4)


def test_bh_q_and_run():
    assert S.bh_q([0.01, 0.04, 0.03, 0.5]).tolist() == pytest.approx([0.04, 0.16 / 3, 0.16 / 3, 0.5])
    arrays = make(bars={**BASE, **AFTER})
    result = S.run(arrays, JAN, date(2020, 1, 16))
    assert result["weekdays"] == 2 and result["skipped_missing_fc"] == 1
    v = result["variants"]["mid_recent"]
    assert v["trades"] == 1 and v["mean_net_bp_1x"] == pytest.approx(v["mean_gross_bp"] - 10)
    assert "mid_recent" in S.table(result)


def test_load(tmp_path):
    for y in (2018, 2019, 2020):
        for m in range(1, 13):
            ms = int(pd.Timestamp(year=y, month=m, day=1, tz="UTC").timestamp() * 1000)
            row = pd.DataFrame([[ms, 1, 2, 0.5, 1.5, 9]] * 2)
            row.to_csv(tmp_path / f"BTCUSDT-1m-{y}-{m:02d}.zip", header=False, index=False,
                       compression="zip")
    df = S.load(tmp_path)
    assert len(df) == 36 and str(df.index.tz) == "UTC"
    assert S.to_arrays(df)[0][0] == df.index[0].timestamp() / 60
