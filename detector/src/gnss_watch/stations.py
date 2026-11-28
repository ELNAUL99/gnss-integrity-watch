"""The EUREF/EPN reference-station cluster we monitor around the Baltic.

Each station has a *surveyed* position published in its EPN site log / SINEX
solution. That surveyed position is the ground truth the detector compares the
GNSS-solved position against.

IMPORTANT: the lon/lat/height below are approximate (for map placement only).
Before any residual is trusted, `surveyed_xyz` must be loaded from the official
EPN coordinates — ITRF cartesian (X, Y, Z) from the station's .SNX / sitelog —
not from these round numbers. See `load_surveyed_coords()` TODO.
"""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Station:
    id: str                 # 9-char EPN/IGS long name
    name: str               # human-readable site
    country: str            # ISO-3
    lon: float              # approx, degrees (map placement)
    lat: float              # approx, degrees
    role: str = "primary"   # primary | backup
    # Surveyed ITRF cartesian truth (metres). None until loaded from EPN.
    surveyed_xyz: tuple[float, float, float] | None = None


# The 8-country Baltic monitoring cluster (primary) + national backups.
CLUSTER: list[Station] = [
    Station("METG00FIN", "Metsahovi",   "FIN", 24.3958, 60.2175),
    Station("SUR400EST", "Suurupi",     "EST", 24.3772, 59.4639),
    Station("RIGA00LVA", "Riga",        "LVA", 24.0589, 56.9485),
    Station("VLNS00LTU", "Vilnius",     "LTU", 25.2900, 54.6500),
    Station("VIS000SWE", "Visby",       "SWE", 18.3673, 57.6538),
    Station("LAMA00POL", "Lamkowko",    "POL", 20.6700, 53.8923),
    Station("WARN00DEU", "Warnemunde",  "DEU", 12.1013, 54.1714),
    Station("BUDP00DNK", "Buddinge",    "DNK", 12.5000, 55.7400),
    # --- national backups / extensions ---
    Station("KEV200FIN", "Kevo",        "FIN", 27.0073, 69.7556, role="backup"),
    Station("MET300FIN", "Metsahovi 3", "FIN", 24.3844, 60.2175, role="backup"),
    Station("TOR300EST", "Toravere",    "EST", 26.4608, 58.2644, role="backup"),
]

PRIMARY = [s for s in CLUSTER if s.role == "primary"]
BY_ID = {s.id: s for s in CLUSTER}


def load_surveyed_coords(station_id: str) -> tuple[float, float, float]:
    """Return the surveyed ITRF (X, Y, Z) antenna position in metres for a station.

    Official EPN daily SINEX coordinate (ITRF, mm-level) plus the antenna
    height, via truth.station_truth. Falls back to the RINEX-header position
    cached in data/stations/baltic_xyz.json (ETRS89, ~0.9 m off) if the station
    is not in the EPN table. This is the ground truth the residual is measured against.
    """
    import json
    from pathlib import Path
    from .truth import load_official, station_truth
    if station_id[:4].upper() in load_official():
        return tuple(station_truth(station_id)[0])
    path = Path(__file__).resolve().parents[2] / "data" / "stations" / "baltic_xyz.json"
    table = json.load(open(path))
    if station_id not in table:
        raise KeyError(f"no surveyed position cached for {station_id}; "
                       f"fetch its RINEX and extract APPROX POSITION XYZ")
    return tuple(table[station_id]["xyz"])
