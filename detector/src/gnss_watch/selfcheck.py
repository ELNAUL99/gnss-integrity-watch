"""On-board, truth-free integrity checks — what a vessel can do with NO ground truth.

A ship at sea never knows its true position, so it can't compute our station
residual. It *can* check whether independent measurements agree with each other.
The standard, cheap one: solve position separately from GPS and from Galileo.
Cheap spoofers usually fake only GPS L1, so the two fixes split apart. With
Galileo protected by OSNMA authentication, a disagreement points at GPS.

Nothing here uses the surveyed position: each fix is seeded only from the
previous fix (the first from a coarse "somewhere in the Baltic" guess).

Limits (stated honestly): a spoofer that fakes every constellation coherently
defeats this particular check — that case is what the station network, the
aircraft layer and OSNMA are for.
"""
from __future__ import annotations
from pathlib import Path

import numpy as np
import pandas as pd

from .spp import load_nav, solve_epoch

WGS84_A, WGS84_E2 = 6378137.0, 6.69437999014e-3


def llh_to_ecef(lat_deg: float, lon_deg: float, h: float = 0.0) -> np.ndarray:
    lat, lon = np.radians(lat_deg), np.radians(lon_deg)
    n = WGS84_A / np.sqrt(1 - WGS84_E2 * np.sin(lat) ** 2)
    return np.array([(n + h) * np.cos(lat) * np.cos(lon),
                     (n + h) * np.cos(lat) * np.sin(lon),
                     (n * (1 - WGS84_E2) + h) * np.sin(lat)])


BALTIC_SEED = llh_to_ecef(56.0, 20.0)   # a coarse a-priori, NOT the station's truth
GATE_MIN_SATS, GATE_PDOP_MAX = 5, 6.0    # only judge epochs with adequate geometry (DOP gating)


def solve_free(pr_csv: str | Path, nav_path: str | Path, system: str,
               seed_xyz: np.ndarray = BALTIC_SEED, min_sats: int = 4) -> pd.DataFrame:
    """Per-epoch fix from one constellation, without any surveyed reference coordinates."""
    pr = pd.read_csv(pr_csv, index_col=0, parse_dates=True)
    nav = load_nav(nav_path, system)
    x = np.asarray(seed_xyz, float)
    rows = {}
    for t, row in pr.iterrows():
        xyz, n, pdop = solve_epoch(row.to_dict(), nav, t.to_pydatetime(), x,
                                   min_sats=min_sats, return_dop=True)
        if xyz is not None:
            x = xyz                                   # receiver keeps its last fix
            rows[t] = (xyz[0], xyz[1], xyz[2], n, pdop)
        else:
            rows[t] = (np.nan, np.nan, np.nan, n, np.inf)
    df = pd.DataFrame.from_dict(rows, orient="index", columns=["x", "y", "z", "n_used", "pdop"])
    df.index.name = "time"
    return df


def good_geometry(fix: pd.DataFrame, min_sats: int = GATE_MIN_SATS,
                  pdop_max: float = GATE_PDOP_MAX) -> pd.Series:
    """True where a fix has enough satellites and low enough PDOP to be judged."""
    if "pdop" not in fix:
        return fix["x"].notna()
    return (fix["n_used"] >= min_sats) & (fix["pdop"] <= pdop_max) & fix["x"].notna()


def disagreement(a: pd.DataFrame, b: pd.DataFrame, gate: bool = True) -> pd.Series:
    """Distance (m) between two independent fixes, epoch by epoch.

    With `gate`, epochs where either constellation has poor geometry are NaN
    ("insufficient geometry") instead of being judged — no verdict beats a
    false one.
    """
    d = a[["x", "y", "z"]] - b[["x", "y", "z"]]
    out = np.sqrt((d ** 2).sum(axis=1, min_count=3)).rename("disagree_m")
    if gate:
        out = out.where(good_geometry(a) & good_geometry(b))
    return out


def threshold_from_clean(clean: pd.Series, margin: float = 1.5) -> float:
    """Alarm level set from the clean distribution: 99.5th percentile x margin."""
    return float(np.nanpercentile(clean.dropna(), 99.5) * margin)


# ---------------------------------------------------------------------------
# Single-source ("too close to be a satellite") signature — fix #6
# Real satellites are spread across the sky and their C/N0 follows elevation
# (high = strong, low = weak). A spoofer transmits every satellite from ONE
# antenna, so C/N0 comes out flat and loses its link to elevation. Measurable
# from RINEX C/N0 alone; needs only a rough position (km level), not truth.
# ---------------------------------------------------------------------------
def elevations(times, svs, nav: dict, rx_xyz: np.ndarray) -> pd.DataFrame:
    """Elevation (deg) of each satellite at each epoch, from broadcast orbits."""
    from .spp import sv_pos_clock, to_gps_sow, _pick_eph, MU_BY_SYS, MU
    up = rx_xyz / np.linalg.norm(rx_xyz)
    out = pd.DataFrame(index=times, columns=svs, dtype=float)
    for t in times:
        tt = pd.Timestamp(t).to_pydatetime()
        _, sow = to_gps_sow(tt)
        for sv in svs:
            tbl = nav.get(sv)
            e = _pick_eph(tbl, tt) if tbl is not None else None
            if e is None:
                continue
            sp, _, _ = sv_pos_clock(e, sow, MU_BY_SYS.get(sv[0], MU))
            los = sp - rx_xyz
            out.at[t, sv] = np.degrees(np.arcsin(np.dot(los / np.linalg.norm(los), up)))
    return out


def single_source_stats(cn0: pd.DataFrame, elev: pd.DataFrame, min_elev: float = 10.0,
                        min_sats: int = 6) -> pd.DataFrame:
    """Per epoch: correlation of C/N0 with elevation, and C/N0 spread across satellites."""
    rows = {}
    for t in cn0.index:
        c, e = cn0.loc[t], elev.loc[t] if t in elev.index else None
        if e is None:
            continue
        ok = c.notna() & e.notna() & (e >= min_elev)
        if ok.sum() < min_sats:
            rows[t] = (np.nan, np.nan, int(ok.sum()))
            continue
        rows[t] = (float(np.corrcoef(c[ok].astype(float), e[ok].astype(float))[0, 1]),
                   float(c[ok].std()), int(ok.sum()))
    return pd.DataFrame.from_dict(rows, orient="index", columns=["corr", "spread_db", "n"])


# thresholds learned on the clean LAMA00POL day (min corr 0.79, min spread 3.2 dB)
SINGLE_SOURCE_CORR, SINGLE_SOURCE_SPREAD_DB = 0.49, 1.6


def single_source_flag(stats: pd.DataFrame, corr_max: float = SINGLE_SOURCE_CORR,
                       spread_max_db: float = SINGLE_SOURCE_SPREAD_DB) -> pd.Series:
    """True where C/N0 has lost its elevation pattern AND is flat across satellites."""
    return (stats["corr"] < corr_max) & (stats["spread_db"] < spread_max_db)
