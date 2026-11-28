"""Per-station profiles: baselines and thresholds learned from PAST clean data.

Fixes two detector bugs:
  * the C/N0 baseline used to be the median of the very day being judged, so a
    jammer active all day dragged the baseline down and hid itself;
  * thresholds were global, tuned on one station — but receivers differ (our
    LAMA00POL reads ~48 dB-Hz on a clean day, METG00FIN ~40), so a shared
    baseline makes one station look permanently "jammed".

A profile is built once from a reference clean period and stored in
data/stations/profiles.json; the judged day never feeds its own baseline.
"""
from __future__ import annotations
import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

PROFILES = Path(__file__).resolve().parents[2] / "data" / "stations" / "profiles.json"


@dataclass
class StationProfile:
    station: str
    reference: str                      # which clean period it was learned from
    cn0_baseline_db: float | None = None
    cn0_drop_db: float = 6.0            # jamming threshold (>= 6 dB, widened by noise)
    resid: dict = field(default_factory=dict)   # mode -> {"warn": m, "alarm": m}
    clock_dev_ns: float | None = None   # timing-anomaly threshold (deviation from recent clock)
    selfcheck_m: float | None = None    # GPS-vs-Galileo disagreement threshold

    def thresholds(self, mode: str) -> tuple[float, float]:
        t = self.resid.get(mode)
        if t is None:
            raise KeyError(f"{self.station}: no residual thresholds for mode '{mode}'")
        return t["warn"], t["alarm"]


def cn0_terms(cn0: pd.Series) -> tuple[float, float]:
    """Baseline = median; drop threshold = max(6 dB, 6 x MAD) so noisy receivers aren't flagged."""
    c = cn0.dropna()
    mad = float(np.median(np.abs(c - c.median())))
    return float(c.median()), max(6.0, 6.0 * mad)


def resid_terms(resid: pd.Series) -> dict:
    """warn = 1.25 x clean max, alarm = 2 x clean max (same rule as fixes #1-#3)."""
    mx = float(resid.dropna().max())
    return {"warn": math.ceil(mx * 1.25), "alarm": math.ceil(mx * 2.0)}


def clock_deviation(clk_ns: pd.Series, window: int = 120) -> pd.Series:
    """How far each epoch's clock sits from the median of the PREVIOUS `window` epochs."""
    ref = clk_ns.shift(1).rolling(window, min_periods=max(3, window // 2)).median()
    return (clk_ns - ref).abs()


def clock_terms(clk_ns: pd.Series, margin: float = 1.5) -> float:
    return float(np.nanpercentile(clock_deviation(clk_ns).dropna(), 99.9) * margin)


def save(profiles: list[StationProfile], path: Path = PROFILES) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = load_all(path)
    existing.update({p.station: p for p in profiles})
    path.write_text(json.dumps({k: asdict(v) for k, v in sorted(existing.items())}, indent=1))
    return path


def load_all(path: Path = PROFILES) -> dict[str, StationProfile]:
    if not path.exists():
        return {}
    return {k: StationProfile(**v) for k, v in json.loads(path.read_text()).items()}


def get(station: str, path: Path = PROFILES) -> StationProfile | None:
    return load_all(path).get(station)
