"""Controlled spoofing injection for demonstration (clearly labelled, not real).

We take the REAL pseudoranges and simulate a spoofer performing a position
"walk-off": over an event window the apparent position is dragged away from
truth along a horizontal direction. For each satellite we add only the
*geometric* delta consistent with the false position --

    P_spoofed = P_real + ( |sat - p_false| - |sat - p_true| )

-- so every real error term (clock, ionosphere, multipath, noise) is preserved;
only the geometry is manipulated, exactly as a spoofer would. C/N0 is untouched
(stays healthy), which is the spoofing fingerprint.

This demonstrates detector *sensitivity* on real data; the clean run (no
injection) demonstrates *specificity*. Nothing here is presented as a real event.
"""
from __future__ import annotations
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from .spp import load_gps_nav, sv_pos_clock, to_gps_sow, C, OMEGA_E


def _geodetic_enu(truth: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Local East and North unit vectors (ECEF) at the truth point."""
    x, y, z = truth
    lon = np.arctan2(y, x)
    lat = np.arctan2(z, np.sqrt(x*x + y*y))
    east = np.array([-np.sin(lon), np.cos(lon), 0.0])
    north = np.array([-np.sin(lat)*np.cos(lon), -np.sin(lat)*np.sin(lon), np.cos(lat)])
    return east, north


def offset_profile(t: datetime, start: datetime, mag_m: float = 400.0,
                   ramp_s: float = 300.0, hold_s: float = 1200.0) -> float:
    """Walk-off magnitude (m) at time t: ramp up, hold, ramp down."""
    dt = (t - start).total_seconds()
    if dt < 0:
        return 0.0
    if dt < ramp_s:
        return mag_m * dt / ramp_s
    if dt < ramp_s + hold_s:
        return mag_m
    if dt < 2 * ramp_s + hold_s:
        return mag_m * (1 - (dt - ramp_s - hold_s) / ramp_s)
    return 0.0


def inject(prange_csv, nav_path, truth_xyz, event_start: datetime,
           mag_m: float = 400.0) -> Path:
    pr = pd.read_csv(prange_csv, index_col=0, parse_dates=True)
    nav = load_gps_nav(nav_path)
    truth = np.array(truth_xyz, float)
    east, _ = _geodetic_enu(truth)

    spoofed = pr.copy()
    for t, row in pr.iterrows():
        off = offset_profile(t.to_pydatetime(), event_start, mag_m)
        if off == 0.0:
            continue
        p_false = truth + off * east
        _, sow = to_gps_sow(t.to_pydatetime())
        for sv, P in row.items():
            if not np.isfinite(P) or sv not in nav:
                continue
            tbl = nav[sv]
            idx = int(np.argmin(np.abs((tbl.index - pd.Timestamp(t)).total_seconds())))
            e = tbl.iloc[idx]
            tau = P / C
            sp, _, _ = sv_pos_clock(e, sow - tau)
            theta = OMEGA_E * tau
            Rm = np.array([[np.cos(theta), np.sin(theta), 0],
                           [-np.sin(theta), np.cos(theta), 0], [0, 0, 1]])
            sp = Rm @ sp
            delta = np.linalg.norm(sp - p_false) - np.linalg.norm(sp - truth)
            spoofed.at[t, sv] = P + delta

    out = Path(prange_csv).with_name(Path(prange_csv).stem.replace(".C1C", "") + ".C1C.spoofed.csv")
    spoofed.to_csv(out)
    return out


if __name__ == "__main__":
    import sys, warnings
    warnings.filterwarnings("ignore")
    pr_csv, nav, tx, ty, tz, start = sys.argv[1:7]
    out = inject(pr_csv, nav, (float(tx), float(ty), float(tz)),
                 datetime.fromisoformat(start))
    print(f"wrote spoofed pseudoranges -> {out}")


def inject_time(pr: pd.DataFrame, event_start: datetime, mag_ns: float,
                ramp_s: float = 300.0, hold_s: float = 1200.0) -> pd.DataFrame:
    """Controlled TIME-spoofing injection (clearly labelled, not real).

    A time spoofer delays every satellite's signal by the same amount, so the
    position solution stays correct and only the receiver clock moves — the
    attack on grid / telecom / finance timing that a position check cannot see.
    Adds c * offset(t) to every pseudorange, with the same ramp/hold/ramp
    profile as the position walk-off.
    """
    out = pr.copy()
    for t in pr.index:
        off_ns = offset_profile(pd.Timestamp(t).to_pydatetime(), event_start, mag_ns, ramp_s, hold_s)
        if off_ns:
            out.loc[t] = pr.loc[t] + C * off_ns * 1e-9
    return out
