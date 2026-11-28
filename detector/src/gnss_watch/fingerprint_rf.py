"""Spectrum fingerprint library — classify the jammer TYPE from raw RF samples.

RINEX carries no spectrum, so real input needs an RF front end at a sentinel
node: an SDR (complex IQ) or a GNSS receiver with a spectrum output (e.g.
u-blox MON-SPAN), ~EUR 200-500 per node. This module is ready for that input:
pass complex baseband samples around L1 and it returns the closest known class.

Until a node exists it is trained and tested on SYNTHETIC RF (clearly labelled)
of the jammer types documented in open research:
  cw        continuous-wave tone           (simple / unintentional)
  chirp     fast linear sweep, sawtooth    (cheap "PPD" car jammer)
  noise     band-limited noise             (broadband jammer)
  pulsed    short high-power bursts        (DME / radar-like)
  clean     receiver noise only

Features (all cheap, interpretable): power above the noise floor, occupied
bandwidth, spectral peakiness, envelope constancy, burst duty cycle.
"""
from __future__ import annotations
import numpy as np

FS = 4.0e6          # sample rate (Hz), complex baseband around L1
N = 40_000          # 10 ms of samples
CLASSES = ["clean", "cw", "chirp", "noise", "pulsed"]
PRESENCE_DB = 1.0   # power above the known noise floor that means "something is transmitting"
FEATURES = ["power_db", "occupied_bw", "peak_ratio_db", "envelope_cv", "duty"]


def synth(kind: str, rng: np.random.Generator, jnr_db: float | None = None,
          fs: float = FS, n: int = N) -> np.ndarray:
    """Synthetic complex baseband: unit-power receiver noise + one jammer type.

    'multitone' is deliberately NOT in the library: it stands in for a new
    jammer technology, to test that unknown types are still caught."""
    t = np.arange(n) / fs
    x = (rng.normal(size=n) + 1j * rng.normal(size=n)) / np.sqrt(2)   # noise power = 1
    if kind == "clean":
        return x
    jnr = 10 ** ((jnr_db if jnr_db is not None else rng.uniform(8, 30)) / 10)
    a = np.sqrt(jnr)
    if kind == "cw":
        f0 = rng.uniform(-1.5e6, 1.5e6)
        j = a * np.exp(2j * np.pi * f0 * t + 1j * rng.uniform(0, 2 * np.pi))
    elif kind == "chirp":
        bw, period = rng.uniform(1.0e6, 3.0e6), rng.uniform(8e-6, 30e-6)
        tau = np.mod(t, period)
        phase = 2 * np.pi * (-bw / 2 * tau + 0.5 * (bw / period) * tau ** 2)
        j = a * np.exp(1j * phase)
    elif kind == "noise":
        bw = rng.uniform(1.0e6, 3.0e6)
        w = (rng.normal(size=n) + 1j * rng.normal(size=n)) / np.sqrt(2)
        f = np.fft.fftfreq(n, 1 / fs)
        W = np.fft.fft(w) * (np.abs(f) <= bw / 2)
        w = np.fft.ifft(W)
        j = a * w / np.sqrt(np.mean(np.abs(w) ** 2))
    elif kind == "pulsed":
        duty, width = rng.uniform(0.03, 0.2), rng.uniform(3e-6, 12e-6)
        period = width / duty
        gate = (np.mod(t, period) < width).astype(float)
        f0 = rng.uniform(-1.0e6, 1.0e6)
        j = a * gate / np.sqrt(duty) * np.exp(2j * np.pi * f0 * t)
    elif kind == "multitone":                     # held out: a "new" technology
        fs_ = rng.uniform(-1.5e6, 1.5e6, size=4)
        j = (a / 2) * sum(np.exp(2j * np.pi * f * t + 1j * rng.uniform(0, 6.28)) for f in fs_)
    else:
        raise ValueError(kind)
    return x + j


def features(iq: np.ndarray, fs: float = FS, noise_power: float = 1.0) -> dict:
    """Five interpretable features from raw IQ (noise_power from the node's clean profile)."""
    p = np.abs(iq) ** 2
    seg = 1024
    k = len(iq) // seg
    win_fn = np.hanning(seg)
    psd = np.mean(np.abs(np.fft.fft(iq[:k * seg].reshape(k, seg) * win_fn, axis=1)) ** 2, axis=0)
    # Noise floor from the node's KNOWN clean noise power, not the median of the
    # judged spectrum: a broadband jammer covering > half the band would
    # otherwise become the "floor" and hide itself (same bug class as fix #5b).
    floor = noise_power * np.sum(win_fn ** 2)
    env = np.abs(iq)
    win = max(1, int(1e-6 * fs))                                  # 1 us power envelope
    pe = np.convolve(p, np.ones(win) / win, mode="valid")
    return dict(
        power_db=10 * np.log10(np.mean(p) / noise_power),
        occupied_bw=float(np.mean(psd > 4 * floor)),
        peak_ratio_db=10 * np.log10(psd.max() / floor),
        envelope_cv=float(env.std() / env.mean()),
        duty=float(np.mean(pe > 4 * np.median(pe))),
    )


def _vec(f: dict) -> np.ndarray:
    return np.array([f[k] for k in FEATURES])


def build_library(n_per_class: int = 40, seed: int = 0) -> dict:
    """Class centroids, feature scale and a novelty radius, learned from labelled samples."""
    rng = np.random.default_rng(seed)
    X = {c: np.array([_vec(features(synth(c, rng))) for _ in range(n_per_class)]) for c in CLASSES}
    allx = np.vstack(list(X.values()))
    scale = allx.std(axis=0) + 1e-9
    mean = {c: X[c].mean(axis=0) for c in CLASSES}
    own = np.concatenate([np.linalg.norm((X[c] - mean[c]) / scale, axis=1) for c in CLASSES if c != "clean"])
    return dict(mean=mean, scale=scale, novel_dist=float(np.percentile(own, 99) * 1.3))


def classify_rf(iq: np.ndarray, library: dict, fs: float = FS,
                noise_power: float = 1.0) -> tuple[str, float]:
    """-> (label, distance). Labels: clean | a known jammer class | unknown | novel.

    * clean    : no power above the known noise floor
    * <class>  : nearest known jammer signature
    * unknown  : something IS transmitting, but too weak to tell which type
    * novel    : strong signal unlike every known class -> add it to the library
                 (how we still catch technology nobody has catalogued yet)
    """
    f = features(iq, fs, noise_power)
    v = _vec(f) / library["scale"]
    d = {c: float(np.linalg.norm(v - m / library["scale"]))
         for c, m in library["mean"].items() if c != "clean"}
    best = min(d, key=d.get)
    if f["power_db"] < PRESENCE_DB:
        return "clean", d[best]
    if d[best] > library["novel_dist"]:
        return ("novel" if f["power_db"] >= 6 else "unknown"), d[best]
    d_clean = float(np.linalg.norm(v - library["mean"]["clean"] / library["scale"]))
    if d_clean < d[best]:
        return "unknown", d[best]                 # present, but closer to noise than to any type
    return best, d[best]
