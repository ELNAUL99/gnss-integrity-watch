"""Unit tests for the classifier — one per state, plus each fix-#5 regression."""
import math

import pytest

from gnss_watch.detect import EpochMetrics, State, classify
from gnss_watch.profiles import StationProfile

PROF = StationProfile("TEST00XXX", "unit test", cn0_baseline_db=48.0, cn0_drop_db=6.0,
                      resid={"L1": {"warn": 38, "alarm": 60},
                             "iono-free+tropo": {"warn": 12, "alarm": 19}},
                      clock_dev_ns=22.8)


def m(resid=5.0, cn0=48.0, n=12, osnma=None, clk=None, mode="L1"):
    return EpochMetrics("TEST00XXX", "t", resid, None, cn0, n, osnma, clk, mode)


def state(x, base=PROF):
    return classify(x, base).state


def test_clear():
    assert state(m()) is State.CLEAR


# (a) an outage is not an attack
def test_no_observations_is_no_data_not_jamming():
    assert state(m(resid=None, cn0=None, n=0)) is State.NO_DATA


def test_few_sats_healthy_signal_is_insufficient_not_jamming():
    assert state(m(resid=None, cn0=47.5, n=3)) is State.INSUFFICIENT


def test_nan_residual_is_not_silently_clear():
    assert state(m(resid=math.nan, cn0=48.0, n=12)) is State.INSUFFICIENT


def test_sats_lost_with_cn0_down_is_jamming():
    assert state(m(resid=None, cn0=44.0, n=3)) is State.JAMMING     # 4 dB >= 6/2


# (b) baseline comes from the profile, not the judged epoch
def test_cn0_drop_vs_profile_is_jamming():
    assert state(m(cn0=40.0)) is State.JAMMING


# (c) per-station baselines
def test_low_cn0_receiver_clear_with_its_own_profile():
    own = StationProfile("METG00FIN", "unit test", cn0_baseline_db=40.0, resid={"L1": {"warn": 31, "alarm": 50}})
    assert state(m(cn0=40.0), own) is State.CLEAR
    assert state(m(cn0=40.0), 48.0) is State.JAMMING               # shared baseline = false alarm


def test_spoofing_by_residual_uses_mode_thresholds():
    assert state(m(resid=20.0, mode="iono-free+tropo")) is State.SPOOFING
    assert state(m(resid=20.0, mode="L1")) is State.CLEAR
    assert state(m(resid=15.0, mode="iono-free+tropo")) is State.DEGRADED


def test_spoofing_by_osnma():
    assert state(m(osnma=False)) is State.SPOOFING


# (d) timing attack: position fine, clock pulled
def test_timing_attack():
    assert state(m(resid=2.0, clk=100.0, mode="iono-free+tropo")) is State.TIMING
    assert state(m(resid=2.0, clk=5.0, mode="iono-free+tropo")) is State.CLEAR


def test_legacy_float_baseline_and_keyword_still_work():
    assert classify(m(cn0=40.0), 48.0).state is State.JAMMING
    assert classify(m(), cn0_baseline=48.0).state is State.CLEAR


def test_jamming_takes_priority_over_spoofing():
    assert state(m(resid=500.0, cn0=30.0)) is State.JAMMING
