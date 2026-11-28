"""Ground truth for the reference stations — the position every residual is measured against.

Two corrections over the raw RINEX header, both found by checking against the
official EUREF Permanent Network (EPN) solution:

1. Frame. Header positions are ETRS89 (fixed to the European plate). Broadcast
   orbits are in WGS84/ITRF, so the two frames have drifted apart by ~2.5 cm/yr
   since 1989 -> 0.7-0.95 m in the Baltic in 2024. We use the official EPN
   daily SINEX coordinates, which are ITRF and millimetre-accurate.
2. Antenna height. RINEX/SINEX coordinates are the ground marker; the receiver
   measures at the antenna, `ANTENNA: DELTA H/E/N` above it (METG 2.035 m,
   ONSA 0.995 m). We add that eccentricity.

Fallback when a station is not in the EPN file: header APPROX POSITION + antenna
offset, reported as source "header" so the caller knows the truth is weaker.

Rebuild the official table with experiments/fix1b_truth.py.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

OFFICIAL_PATH = Path(__file__).resolve().parents[2] / "data" / "stations" / "epn_official_xyz.json"

# ANTENNA: DELTA H/E/N (metres, up/east/north) read from each station's RINEX header.
ANTENNA_HEN = {
    "BOGI": (0.0534, 0.0, 0.0), "JOZ2": (0.0, 0.0, 0.0), "KURE": (0.0, 0.0, 0.0),
    "LAMA": (0.06, 0.0, 0.0), "MET3": (0.0, 0.0, 0.0), "METG": (2.0352, 0.002, 0.0046),
    "MIK3": (0.0, 0.0, 0.0), "ONSA": (0.995, 0.0, 0.0), "RIGA": (0.085, 0.0, 0.0),
    "SPT0": (0.071, 0.0, 0.0), "VIR2": (0.0, 0.0, 0.0), "VIS0": (0.071, 0.0, 0.0),
    "WARN": (0.069, 0.0, 0.0),
}


def enu_to_ecef_rot(xyz) -> np.ndarray:
    """Rows = east, north, up unit vectors at `xyz` (so ecef = R.T @ enu)."""
    x, y, z = xyz
    lon = np.arctan2(y, x)
    lat = np.arctan2(z, np.hypot(x, y))
    return np.array([
        [-np.sin(lon), np.cos(lon), 0.0],
        [-np.sin(lat) * np.cos(lon), -np.sin(lat) * np.sin(lon), np.cos(lat)],
        [np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)],
    ])


def apply_antenna(marker_xyz, hen) -> np.ndarray:
    """Marker position + antenna eccentricity (DELTA H/E/N) -> antenna position."""
    h, e, n = hen
    m = np.asarray(marker_xyz, float)
    return m + enu_to_ecef_rot(m).T @ np.array([e, n, h])


def parse_header(text: str) -> tuple[np.ndarray | None, tuple[float, float, float] | None]:
    """APPROX POSITION XYZ and ANTENNA: DELTA H/E/N from a RINEX header."""
    approx = hen = None
    for line in text.split("END OF HEADER")[0].splitlines():
        if "APPROX POSITION XYZ" in line:
            approx = np.array([float(v) for v in line.split()[:3]])
        elif "ANTENNA: DELTA H/E/N" in line:
            hen = tuple(float(v) for v in line.split()[:3])
    return approx, hen


def load_official() -> dict:
    if not OFFICIAL_PATH.exists():
        return {}
    return json.loads(OFFICIAL_PATH.read_text())["stations"]


def station_truth(station_id: str, header_text: str | None = None) -> tuple[np.ndarray, str]:
    """Antenna position (ITRF, metres) and its source: 'EPN official' or 'header'."""
    code = station_id[:4].upper()
    approx, hen_hdr = parse_header(header_text) if header_text else (None, None)
    hen = hen_hdr or ANTENNA_HEN.get(code, (0.0, 0.0, 0.0))
    official = load_official()
    if code in official:
        return apply_antenna(official[code], hen), "EPN official"
    if approx is None:
        raise KeyError(f"{station_id}: not in the EPN table and no RINEX header given")
    return apply_antenna(approx, hen), "header"
