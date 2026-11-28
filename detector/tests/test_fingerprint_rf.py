"""Fingerprint-library guarantees: clean stays clean, strong types are named, weak jammers never pass as clean."""
import numpy as np
import pytest
from gnss_watch import fingerprint_rf as F

LIB = F.build_library(n_per_class=30, seed=0)


@pytest.mark.parametrize("kind", ["cw", "chirp", "pulsed"])
def test_strong_known_types_identified(kind):
    rng = np.random.default_rng(7)
    assert F.classify_rf(F.synth(kind, rng, jnr_db=20), LIB)[0] == kind


def test_clean_stays_clean():
    rng = np.random.default_rng(8)
    assert all(F.classify_rf(F.synth("clean", rng), LIB)[0] == "clean" for _ in range(30))


def test_weak_jammer_never_reported_clean():
    rng = np.random.default_rng(9)
    assert all(F.classify_rf(F.synth(k, rng, jnr_db=0), LIB)[0] != "clean" for k in ["cw", "noise", "chirp"])


def test_noise_floor_is_not_the_median_of_the_judged_spectrum():
    # a broadband jammer covering most of the band must still show occupied bandwidth
    rng = np.random.default_rng(10)
    f = F.features(F.synth("noise", rng, jnr_db=15))
    assert f["occupied_bw"] > 0.1
