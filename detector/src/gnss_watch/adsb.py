"""Wide-area interference layer from aircraft (ADS-B), no ground truth needed.

Fixes the coverage blind spot of station-only detection. Reference stations
have surveyed reference coordinates but sit on land; interference aimed at sea lanes or at
altitude may never reach them (our own LAMA00POL test on 14 Oct 2024 stayed
clean on a documented heavy-interference day). Aircraft are thousands of
moving sensors over the sea: each broadcasts its own navigation-integrity
level in ADS-B, so a cluster of aircraft reporting degraded integrity marks
an interference area -- without anyone needing to know the true position.

Data: GPSJAM (gpsjam.org) daily aggregates of ADS-B Exchange data, per H3
resolution-4 hex (~40 km): count of aircraft with good vs. degraded navigation
integrity. Same classification GPSJAM uses: share of affected aircraft
< 2 % low, 2-10 % medium, > 10 % high.
"""
from __future__ import annotations
from datetime import date
from pathlib import Path

import h3
import numpy as np
import pandas as pd

ADSB_DIR = Path(__file__).resolve().parents[2] / "data" / "adsb"
BALTIC = dict(lat=(53.0, 66.5), lon=(9.0, 31.5))
LOW, HIGH = 0.02, 0.10          # GPSJAM thresholds on share of affected aircraft


def fetch_gpsjam(day: date, dst_dir: Path = ADSB_DIR) -> Path:
    """Download one day's GPSJAM hex file (cached)."""
    out = dst_dir / f"gpsjam_{day.isoformat()}.csv"
    if out.exists() and out.stat().st_size > 0:
        return out
    import requests
    dst_dir.mkdir(parents=True, exist_ok=True)
    r = requests.get(f"https://gpsjam.org/data/{day.isoformat()}-h3_4.csv", timeout=60)
    r.raise_for_status()
    out.write_bytes(r.content)          # requests transparently decompresses gzip
    return out


def load_gpsjam(path: str | Path, bbox: dict = BALTIC, min_aircraft: int = 5) -> pd.DataFrame:
    """Hexes inside bbox with enough aircraft, plus centre lat/lon and level."""
    df = pd.read_csv(path)
    df = df.rename(columns={"count_good_aircraft": "good", "count_bad_aircraft": "bad"})
    ll = df["hex"].map(h3.cell_to_latlng)
    df["lat"] = ll.map(lambda t: t[0])
    df["lon"] = ll.map(lambda t: t[1])
    df = df[df.lat.between(*bbox["lat"]) & df.lon.between(*bbox["lon"])].copy()
    df["total"] = df.good + df.bad
    df = df[df.total >= min_aircraft].copy()
    df["frac_bad"] = df.bad / df.total
    df["level"] = np.select([df.frac_bad > HIGH, df.frac_bad > LOW], ["high", "medium"], "low")
    return df.reset_index(drop=True)


def _haversine_km(lat1, lon1, lat2, lon2):
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dp, dl = p2 - p1, np.radians(lon2 - lon1)
    a = np.sin(dp / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * 6371.0 * np.arcsin(np.sqrt(a))


def coverage(df: pd.DataFrame, stations: dict[str, tuple[float, float]],
             reach_km: float = 100.0) -> pd.DataFrame:
    """Add nearest station + distance; flag interference cells beyond station reach."""
    st_lat = np.array([v[0] for v in stations.values()])
    st_lon = np.array([v[1] for v in stations.values()])
    names = list(stations.keys())
    d = _haversine_km(df.lat.values[:, None], df.lon.values[:, None], st_lat, st_lon)
    df = df.copy()
    df["nearest_station"] = [names[i] for i in d.argmin(axis=1)]
    df["station_km"] = d.min(axis=1).round(0)
    df["beyond_station_reach"] = df.station_km > reach_km
    return df


def interference_sources(df: pd.DataFrame, link_km: float = 200.0,
                         min_cells: int = 3, level: str = "high") -> pd.DataFrame:
    """Cluster high-interference hexes and estimate each cluster's emitter area.

    Single-linkage clustering (cells within `link_km` join the same cluster),
    then an affected-aircraft-weighted centroid per cluster. Coarse by design
    (hexes are ~40 km), but it is real data, not a simulated source.
    """
    hot = df[df.level == level].reset_index(drop=True)
    n = len(hot)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    if n:
        d = _haversine_km(hot.lat.values[:, None], hot.lon.values[:, None],
                          hot.lat.values[None, :], hot.lon.values[None, :])
        for i in range(n):
            for j in range(i + 1, n):
                if d[i, j] <= link_km:
                    parent[find(i)] = find(j)
    hot["cluster"] = [find(i) for i in range(n)]
    rows = []
    for cid, g in hot.groupby("cluster"):
        if len(g) < min_cells:
            continue
        w = g.bad * g.frac_bad
        rows.append(dict(cells=len(g), aircraft_affected=int(g.bad.sum()),
                         lat=round(float((g.lat * w).sum() / w.sum()), 2),
                         lon=round(float((g.lon * w).sum() / w.sum()), 2),
                         peak_frac=round(float(g.frac_bad.max()), 2)))
    return pd.DataFrame(rows).sort_values("aircraft_affected", ascending=False).reset_index(drop=True)


def fuse(station_verdicts: dict[str, str], df_cov: pd.DataFrame,
         reach_km: float = 100.0) -> pd.DataFrame:
    """Fuse ground-station verdicts with the aircraft layer, per station area.

    ground-confirmed : the station itself flags interference
    air-only         : aircraft within reach are affected, station is clean
                       (interference at altitude / over sea the ground misses)
    clear            : neither sees anything
    """
    out = []
    for sid, verdict in station_verdicts.items():
        near = df_cov[(df_cov.nearest_station == sid) & (df_cov.station_km <= reach_km)]
        hit = near[near.level != "low"]
        if verdict in ("jamming", "spoofing"):
            state = "ground-confirmed"
        elif len(hit):
            state = "air-only"
        else:
            state = "clear"
        out.append(dict(station=sid, ground=verdict, air_cells=len(near),
                        air_interference=len(hit), fused=state))
    return pd.DataFrame(out)
