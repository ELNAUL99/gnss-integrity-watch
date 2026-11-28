"""Single Point Positioning (GPS, broadcast ephemeris) + position residual.

This is the spoofing signal. We solve the receiver position from its own
pseudoranges and the broadcast ephemeris, then compare to the station's
surveyed reference coordinates:  residual r = || p_solved - p_surveyed ||.

On clean data r is a few metres (SPP noise). Under spoofing the pseudoranges
are dragged to a false but self-consistent solution, so r jumps to tens or
hundreds of metres while C/N0 stays healthy — the spoofing fingerprint.

GPS-only, L1 C/A. Ionosphere/troposphere are left in the residual noise
(thresholds are set from the observed clean-day distribution, data-driven).
Reference: IS-GPS-200 (broadcast ephemeris -> ECEF SV position & clock).
"""
from __future__ import annotations
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import georinex as gr

# WGS-84 / GPS constants
MU = 3.986005e14            # earth gravitational constant (m^3/s^2), GPS ICD
MU_BY_SYS = {"G": 3.986005e14, "E": 3.986004418e14}   # GPS ICD / Galileo OS-SIS-ICD
OMEGA_E = 7.2921151467e-5   # earth rotation rate (rad/s)
C = 299_792_458.0           # speed of light (m/s)
F_REL = -4.442807633e-10    # relativistic clock constant
GPS_EPOCH = datetime(1980, 1, 6)
F_L1, F_L2, F_L5 = 1575.42e6, 1227.60e6, 1176.45e6     # Hz (Galileo E1 = L1, E5a = L5)


def iono_free(p1: pd.DataFrame, p2: pd.DataFrame, f1: float = F_L1, f2: float = F_L2) -> pd.DataFrame:
    """Ionosphere-free pseudorange: removes the first-order ionospheric delay.

    P_IF = (f1^2 P1 - f2^2 P2) / (f1^2 - f2^2). The broadcast clock is referenced
    to this combination, so no single-frequency group delay (TGD) is applied.
    """
    a, b = f1 ** 2, f2 ** 2
    common = p1.columns.intersection(p2.columns)
    return (a * p1[common] - b * p2[common]) / (a - b)


def tropo_delay(rx: np.ndarray, elev_rad: float) -> float:
    """Saastamoinen zenith delay (standard atmosphere) x Black-Eisner mapping (m)."""
    x, y, z = rx
    lat = np.arctan2(z, np.hypot(x, y))
    h = max(np.linalg.norm(rx) - 6371000.0, 0.0)              # rough height (m)
    press = 1013.25 * (1 - 2.2557e-5 * h) ** 5.2568            # hPa
    zhd = 0.0022768 * press / (1 - 0.00266 * np.cos(2 * lat) - 0.00028 * h / 1000)
    zwd = 0.1                                                  # nominal wet delay (m)
    m = 1.001 / np.sqrt(0.002001 + np.sin(elev_rad) ** 2)
    return (zhd + zwd) * m


def to_gps_sow(t: datetime) -> tuple[int, float]:
    """Datetime (GPS time) -> (week, seconds of week)."""
    s = (t - GPS_EPOCH).total_seconds()
    week = int(s // 604800)
    return week, s - week * 604800


def load_nav(nav_path: str | Path, system: str = "G") -> dict[str, pd.DataFrame]:
    """Broadcast nav for one system -> {sv: DataFrame indexed by Toc datetime}."""
    nav = gr.load(str(nav_path), use=[system])
    df = nav.to_dataframe().reset_index()         # columns: time, sv, params...
    df = df.dropna(subset=["sqrtA"])
    return {sv: sub.set_index("time").sort_index() for sv, sub in df.groupby("sv")}


def load_gps_nav(nav_path: str | Path) -> dict[str, pd.DataFrame]:
    return load_nav(nav_path, "G")


def _pick_eph(table: pd.DataFrame, t: datetime, max_age_h: float = 2.0):
    """Nearest ephemeris set to epoch t within max_age; else None."""
    idx = table.index
    dt = np.abs((idx - pd.Timestamp(t)).total_seconds())
    i = int(np.argmin(dt))
    if dt[i] > max_age_h * 3600:
        return None
    return table.iloc[i]


def _healthy(e: pd.Series) -> bool:
    """Broadcast health screening (receiver standard): any non-zero flag -> skip.

    Found via live data: Galileo E14 (stranded in an eccentric orbit since 2014,
    health=130) produced a 395 m range error and a false WARNING at WARN00DEU.
    """
    h = e.get("health", 0.0)
    try:
        return not (np.isfinite(h) and int(h) != 0)
    except (TypeError, ValueError):
        return True


def _group_delay(e: pd.Series) -> float:
    """Single-frequency group delay: GPS TGD, Galileo BGD(E1,E5b)."""
    for k in ("TGD", "BGDe5b"):
        v = e.get(k, np.nan)
        if np.isfinite(v):
            return float(v)
    return 0.0


def sv_pos_clock(e: pd.Series, t_sow: float, mu: float = MU,
                 use_tgd: bool = True) -> tuple[np.ndarray, float, float]:
    """SV ECEF position (m), clock bias (s), and eccentric anomaly Ek."""
    A = e["sqrtA"] ** 2
    n0 = np.sqrt(mu / A**3)
    toe = e["Toe"]
    tk = t_sow - toe
    if tk > 302400: tk -= 604800
    elif tk < -302400: tk += 604800
    n = n0 + e["DeltaN"]
    Mk = e["M0"] + n * tk
    Ek = Mk
    for _ in range(12):
        Ek = Mk + e["Eccentricity"] * np.sin(Ek)
    ecc = e["Eccentricity"]
    nu = np.arctan2(np.sqrt(1 - ecc**2) * np.sin(Ek), np.cos(Ek) - ecc)
    Phi = nu + e["omega"]
    du = e["Cus"] * np.sin(2*Phi) + e["Cuc"] * np.cos(2*Phi)
    dr = e["Crs"] * np.sin(2*Phi) + e["Crc"] * np.cos(2*Phi)
    di = e["Cis"] * np.sin(2*Phi) + e["Cic"] * np.cos(2*Phi)
    u = Phi + du
    r = A * (1 - ecc * np.cos(Ek)) + dr
    i = e["Io"] + di + e["IDOT"] * tk
    xp, yp = r * np.cos(u), r * np.sin(u)
    Om = e["Omega0"] + (e["OmegaDot"] - OMEGA_E) * tk - OMEGA_E * toe
    x = xp * np.cos(Om) - yp * np.cos(i) * np.sin(Om)
    y = xp * np.sin(Om) + yp * np.cos(i) * np.cos(Om)
    z = yp * np.sin(i)
    # satellite clock (incl. relativistic + group delay)
    toc_sow = to_gps_sow(e.name.to_pydatetime())[1]
    dtc = t_sow - toc_sow
    dtsv = (e["SVclockBias"] + e["SVclockDrift"] * dtc + e["SVclockDriftRate"] * dtc**2
            + F_REL * ecc * e["sqrtA"] * np.sin(Ek) - (_group_delay(e) if use_tgd else 0.0))
    return np.array([x, y, z]), dtsv, Ek


def solve_epoch(pr: dict[str, float], nav: dict[str, pd.DataFrame], t: datetime,
                x0: np.ndarray, elev_mask_deg: float = 10.0, min_sats: int = 5,
                return_dop: bool = False, tropo: bool = False, use_tgd: bool = True):
    """Least-squares SPP for one epoch. Returns (xyz, n_used) or (None, n)."""
    week, sow = to_gps_sow(t)
    x = np.r_[x0, 0.0]                      # [X,Y,Z, c*dt_rx]
    sats = []
    for sv, P in pr.items():
        if not np.isfinite(P):
            continue
        tbl = nav.get(sv)
        if tbl is None:
            continue
        e = _pick_eph(tbl, t)
        if e is None or not _healthy(e):
            continue
        sats.append((sv, P, e))
    if len(sats) < min_sats:
        return (None, len(sats), np.inf) if return_dop else (None, len(sats))

    for _ in range(8):
        rows, resid = [], []
        rx = x[:3]
        for sv, P, e in sats:
            tau = P / C
            t_tx = sow - tau
            sp, dtsv, _ = sv_pos_clock(e, t_tx, MU_BY_SYS.get(sv[0], MU), use_tgd)
            theta = OMEGA_E * tau                         # Sagnac (earth rotation)
            R = np.array([[ np.cos(theta), np.sin(theta), 0],
                          [-np.sin(theta), np.cos(theta), 0],
                          [0, 0, 1]])
            sp = R @ sp
            los = rx - sp
            rho = np.linalg.norm(los)
            # elevation mask (needs a rough rx position; x0 is fine)
            up = rx / np.linalg.norm(rx)
            elev = np.degrees(np.arcsin(np.dot(-los/rho, up)))
            if elev < elev_mask_deg:
                continue
            rows.append(np.r_[los / rho, 1.0])
            trop = tropo_delay(rx, np.radians(elev)) if tropo else 0.0
            resid.append((P + C * dtsv) - (rho + trop + x[3]))
        if len(rows) < min_sats:
            return (None, len(rows), np.inf) if return_dop else (None, len(rows))
        A = np.array(rows); b = np.array(resid)
        dx, *_ = np.linalg.lstsq(A, b, rcond=None)
        x = x + dx
        if np.linalg.norm(dx[:3]) < 1e-3:
            break
    solve_epoch.last_clock_m = float(x[3])          # receiver clock bias (m), see solve_epoch_full
    if return_dop:
        try:
            q = np.linalg.inv(A.T @ A)
            pdop = float(np.sqrt(q[0, 0] + q[1, 1] + q[2, 2]))
        except np.linalg.LinAlgError:
            pdop = np.inf
        return x[:3], len(rows), pdop
    return x[:3], len(rows)


def solve_epoch_full(pr, nav, t, x0, **kw) -> dict:
    """Like solve_epoch, but also returns the receiver clock bias.

    Keys: xyz (or None), clk_m (clock bias x c, metres), clk_ns, n, pdop.
    """
    solve_epoch.last_clock_m = np.nan
    xyz, n, pdop = solve_epoch(pr, nav, t, x0, return_dop=True, **kw)
    clk = solve_epoch.last_clock_m if xyz is not None else np.nan
    return dict(xyz=xyz, clk_m=clk, clk_ns=clk / C * 1e9, n=n, pdop=pdop)


def residual_series(prange_csv, nav_path: str | Path,
                    truth_xyz: tuple[float, float, float],
                    tropo: bool = False, use_tgd: bool = True) -> pd.DataFrame:
    """Per-epoch position residual vs surveyed reference coordinates.

    `prange_csv` may be a CSV path or an already-loaded DataFrame (e.g. an
    iono-free combination). For iono-free input pass use_tgd=False.
    """
    pr = (prange_csv if isinstance(prange_csv, pd.DataFrame)
          else pd.read_csv(prange_csv, index_col=0, parse_dates=True))
    nav = load_gps_nav(nav_path)
    truth = np.array(truth_xyz)
    out = {}
    for t, row in pr.iterrows():
        xyz, n = solve_epoch(row.to_dict(), nav, t.to_pydatetime(), truth,
                             tropo=tropo, use_tgd=use_tgd)
        out[t] = (np.linalg.norm(xyz - truth) if xyz is not None else np.nan, n)
    df = pd.DataFrame.from_dict(out, orient="index", columns=["residual_m", "n_used"])
    df.index.name = "time"
    return df


if __name__ == "__main__":
    import sys, warnings
    warnings.filterwarnings("ignore")
    try: sys.stdout.reconfigure(encoding="utf-8")
    except Exception: pass
    pr_csv, nav, tx, ty, tz = sys.argv[1:6]
    df = residual_series(pr_csv, nav, (float(tx), float(ty), float(tz)))
    out = Path(pr_csv).with_name(Path(pr_csv).stem.replace(".C1C", "") + ".residual.csv")
    df.to_csv(out)
    r = df["residual_m"].dropna()
    print(f"wrote {out}  ({len(df)} epochs, {len(r)} solved)")
    print(f"residual: median {r.median():.2f} m | 95th {r.quantile(.95):.2f} m | "
          f"max {r.max():.2f} m")
