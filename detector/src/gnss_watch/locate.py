"""Network source localisation: where is the jammer/spoofer transmitting from?

A single station says "interference here". Several stations, each measuring how
*strongly* they are affected, locate the source: received interference power
falls with distance, so the severity gradient across the network points back to
the emitter.

Honest scope: true microsecond time-difference-of-arrival (TDOA) multilateration
needs raw IF samples we don't have in 30 s RINEX. This severity-gradient method
is the realistic form from standard observables (C/N0 depression for jamming,
detection strength for spoofing). It is coarse (tens of km), which we report.

RF model (dB): severity_i = A - 20*log10(d_i)   (free-space path loss).
A (emitter strength) is a nuisance parameter fitted per candidate location, so
localisation uses only the *gradient* -- the closer station sees it stronger.
"""
from __future__ import annotations
import json
from pathlib import Path

import numpy as np


def load_stations(json_path: str | Path) -> dict[str, tuple[float, float]]:
    d = json.load(open(json_path))
    return {sid: (v["lat"], v["lon"]) for sid, v in d.items()}


def _enu_xy(lat, lon, lat0, lon0):
    """Local planar metres (equirectangular) around a reference point."""
    x = np.radians(lon - lon0) * 6_371_000 * np.cos(np.radians(lat0))
    y = np.radians(lat - lat0) * 6_371_000
    return x, y


def locate_source(severity_db: dict[str, float], stations: dict[str, tuple[float, float]],
                  grid_deg: float = 0.1):
    """Estimate the emitter lat/lon from per-station severity (dB).

    Returns (lat, lon, residual_rms_db).
    """
    sids = [s for s in severity_db if s in stations]
    if len(sids) < 3:
        raise ValueError("need >= 3 affected stations to localise")
    sev = np.array([severity_db[s] for s in sids])
    lats = np.array([stations[s][0] for s in sids])
    lons = np.array([stations[s][1] for s in sids])
    lat0, lon0 = lats.mean(), lons.mean()
    sx, sy = _enu_xy(lats, lons, lat0, lon0)

    # search grid over the region (+ margin), vectorised
    glat = np.arange(lats.min() - 3, lats.max() + 3, grid_deg)
    glon = np.arange(lons.min() - 5, lons.max() + 5, grid_deg)
    GLON, GLAT = np.meshgrid(glon, glat)
    gx, gy = _enu_xy(GLAT, GLON, lat0, lon0)

    best = (None, None, np.inf)
    for k in range(len(sids)):
        pass
    # distance from every grid point to every station -> predicted severity
    # shape (nlat, nlon, nstat)
    d = np.sqrt((gx[..., None] - sx) ** 2 + (gy[..., None] - sy) ** 2) + 1.0
    pred = -20 * np.log10(d)                       # minus the fitted A
    A = (sev - pred).mean(axis=-1, keepdims=True)  # best-fit strength per cell
    sse = ((sev - (pred + A)) ** 2).mean(axis=-1)  # mean sq error per cell
    i, j = np.unravel_index(np.argmin(sse), sse.shape)
    return float(GLAT[i, j]), float(GLON[i, j]), float(np.sqrt(sse[i, j]))


def haversine_km(lat1, lon1, lat2, lon2):
    R = 6371.0
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dp, dl = np.radians(lat2 - lat1), np.radians(lon2 - lon1)
    a = np.sin(dp/2)**2 + np.cos(p1)*np.cos(p2)*np.sin(dl/2)**2
    return 2 * R * np.arcsin(np.sqrt(a))


if __name__ == "__main__":
    import sys, warnings
    warnings.filterwarnings("ignore")
    here = Path(__file__).resolve().parents[2]
    stations = load_stations(here / "data/stations/baltic_xyz.json")

    # --- DEMO: simulated terrestrial jammer near Kaliningrad -----------------
    # (controlled simulation; real station geometry, real RF path-loss model)
    rng = np.random.default_rng(7)
    SRC = (54.70, 20.50)                      # Kaliningrad area
    A0 = 60.0                                 # emitter strength (arbitrary dB ref)
    sev = {}
    for sid, (la, lo) in stations.items():
        dkm = haversine_km(SRC[0], SRC[1], la, lo)
        s = A0 - 20 * np.log10(dkm * 1000) + rng.normal(0, 0.8)  # +measurement noise
        sev[sid] = round(s, 2)
    print("simulated jammer at Kaliningrad area:", SRC)
    print("per-station severity (dB, higher = more affected):")
    for sid, s in sorted(sev.items(), key=lambda kv: -kv[1]):
        print(f"  {sid}  {s:6.2f} dB   ({haversine_km(SRC[0],SRC[1],*stations[sid]):.0f} km from source)")

    lat, lon, rms = locate_source(sev, stations)
    err = haversine_km(SRC[0], SRC[1], lat, lon)
    print(f"\nLOCATED source at: lat {lat:.2f}, lon {lon:.2f}  (fit rms {rms:.2f} dB)")
    print(f"error vs true source: {err:.0f} km")
