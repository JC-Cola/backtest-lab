"""Study 36 guard trigger: 4% of initial below the day's start, 91% overall stop, 0.25% slippage, and the gap case."""
import numpy as np
import pytest

import study35_stop as ST
import study36_guard as G


def toy(n=20, noise_worst=None, crypto_low=0.0, crypto_final=0.001):
    nz = {"final": np.full(n, 0.002), "low": np.full(n, -0.001), "stop_final": np.full((n, ST.K), 0.002),
          "stop_low": np.full((n, ST.K), -0.001), "frac": np.full((n, ST.K), 0.5), "nyse": np.ones(n, bool)}
    env = np.zeros((n, 391))
    env[:, 100:] = -0.001
    nz["env"] = env
    if noise_worst is not None:                      # day 0: noise slides linearly to `noise_worst` by minute 300, ends there
        nz["env"][0] = np.minimum.accumulate(np.r_[np.linspace(0, noise_worst, 301), np.full(90, noise_worst)])
        nz["low"][0] = nz["final"][0] = noise_worst
        nz["stop_final"][0] = nz["stop_low"][0] = 0.0     # keep the live stop from firing first (its marks stay flat)
    cf, cl = np.full(n, crypto_final), np.zeros(n)
    cl[0] = crypto_low
    return nz, cf, cl, np.full(n, 0.05)


def slide(nz, d, worst):
    """Day d: noise slides linearly to `worst` by minute 300 and ends there; live-stop marks kept flat so only the guard can act."""
    nz["env"][d] = np.minimum.accumulate(np.r_[np.linspace(0, worst, 301), np.full(90, worst)])
    nz["low"][d] = nz["final"][d] = worst
    nz["stop_final"][d] = nz["stop_low"][d] = 0.0


def test_daily_guard_threshold_is_4pct_of_initial_from_day_start():
    for worst, fires in ((-0.0132, False), (-0.0134, True)):     # x L=3: -3.96% vs -4.02%
        nz, cf, cl, w = toy(crypto_final=0.0)
        slide(nz, 0, worst)
        ev = {}
        G.simulate_guard(nz, cf, cl, w, 0, 3, events=ev)
        assert ev == ({"daily": 1} if fires else {})


def test_guard_fill_includes_slippage():
    # day 0 guard -> equity 1 - 0.04 - 0.0025 = 0.9575; day 1's guard level is then 0.9175 (4% of INITIAL below 0.9575)
    # fires iff worst1 <= -0.013925; without the slippage (equity 0.96, level 0.92) it would fire from -0.013889 on
    for worst1, fires in ((-0.01391, False), (-0.01394, True)):
        nz, cf, cl, w = toy(crypto_final=0.0)
        slide(nz, 0, -0.015)
        slide(nz, 1, worst1)
        ev = {}
        G.simulate_guard(nz, cf, cl, np.zeros_like(w), 0, 3, events=ev)
        assert ev == {"daily": 2 if fires else 1}


def test_overall_guard_stops_the_attempt_at_91pct():
    nz, cf, cl, w = toy(n=10, crypto_final=0.0)
    for d in range(3):
        slide(nz, d, -0.0125)                         # -3.75% a day at L=3: 1 -> 0.9625 -> 0.9264 -> floor 0.91 binds on day 3
    ev = {}
    assert G.simulate_guard(nz, cf, cl, w, 0, 3, events=ev) == ("stopped (91% guard)", 3) and ev == {"overall": 1}


def test_gap_through_the_guard_is_still_a_daily_loss_failure():
    nz, cf, cl, w = toy(crypto_low=-0.02)            # crypto low lands at once at day start: 3 x -2% = -6% <= -5% limit
    nz["env"][0] = 0.0
    nz["low"][0] = 0.0
    assert G.simulate_guard(nz, cf, cl, w, 0, 3) == ("failed (daily loss)", 1)
    nz2, cf2, cl2, w2 = toy(crypto_low=-0.015)       # -4.5% at once: guard fires (no breach)
    nz2["env"][0] = 0.0
    ev = {}
    assert G.simulate_guard(nz2, cf2, cl2, w2, 0, 3, events=ev)[0] != "failed (daily loss)" and ev == {"daily": 1}


def test_guard_off_equals_study35_corrected_replay():
    nz, cf, cl, w = toy(noise_worst=-0.015)
    for z in (1, 2, 3):
        assert G.simulate_guard(nz, cf, cl, w, 0, z, guard=False) == ST.simulate_live(nz, cf, cl, 0, z)
