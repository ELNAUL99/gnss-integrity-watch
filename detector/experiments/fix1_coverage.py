"""Fix #1 — closing the ground-truth / coverage blind spot. Reproduces:

  A. Aircraft (ADS-B) layer: interference cells the station network can't see
  B. Real-data emitter areas from aircraft clusters
  C. Fused ground + air verdict per station
  D. Truth-free on-board self-check: GPS-only vs Galileo-only consistency

Usage:  PYTHONPATH=src python experiments/fix1_coverage.py
Needs:  data from fetch_gpsjam(2024-10-14) and the LAMA00POL 2024-288
        per-code pseudorange caches (see obs.py / rinex.py).
"""
from __future__ import annotations
import json, sys, warnings
from datetime import date, datetime

warnings.filterwarnings("ignore")
try: sys.stdout.reconfigure(encoding="utf-8")
except Exception: pass

from gnss_watch import adsb, locate, selfcheck as sc, stations

DAY = date(2024, 10, 14)
NAV = "data/raw/BRDC00IGS_R_20242880000_01D_MN.rnx.gz"
KNOWN = {"Kaliningrad": (54.71, 20.51), "St Petersburg": (59.94, 30.31)}


def main():
    st = {s.id: (s.lat, s.lon) for s in stations.CLUSTER}
    st.update({k: (v["lat"], v["lon"]) for k, v in json.load(open("data/stations/baltic_xyz.json")).items()})
    cov = adsb.coverage(adsb.load_gpsjam(adsb.fetch_gpsjam(DAY)), st, reach_km=100)
    bad = cov[cov.level != "low"]
    print(f"A. AIRCRAFT LAYER {DAY}: {len(bad)} interference cells over the Baltic, "
          f"{int(bad.beyond_station_reach.sum())} beyond 100 km of any of {len(st)} stations "
          f"({int(bad.bad.sum())} aircraft affected)")

    print("\nB. REAL-DATA EMITTER AREAS (affected-area centroids; biased west — no aircraft over Russia)")
    for _, r in adsb.interference_sources(cov).iterrows():
        k = min(KNOWN, key=lambda n: locate.haversine_km(r.lat, r.lon, *KNOWN[n]))
        print(f"   {int(r.cells):3d} cells, {int(r.aircraft_affected):4d} aircraft -> lat {r.lat}, lon {r.lon} "
              f"({locate.haversine_km(r.lat, r.lon, *KNOWN[k]):.0f} km from {k})")

    print("\nC. FUSED VERDICT (stations were clean on the ground that day)")
    print(adsb.fuse({"LAMA00POL": "clear", "METG00FIN": "clear", "RIGA00LVA": "clear"}, cov).to_string(index=False))

    print("\nD. TRUTH-FREE SELF-CHECK (no surveyed position; seeded ~300 km away)")
    gal = sc.solve_free("data/raw/LAMA00POL_2024288.E.C1C.csv", NAV, "E")
    clean = sc.disagreement(sc.solve_free("data/raw/LAMA00POL_2024288.G.C1C.csv", NAV, "G"), gal)
    thr = sc.threshold_from_clean(clean)
    d = sc.disagreement(sc.solve_free("data/raw/LAMA00POL_2024288.C1C.spoofed.csv", NAV, "G"), gal)
    win = (d.index >= datetime(2024, 10, 14, 14, 0)) & (d.index < datetime(2024, 10, 14, 14, 30))
    flag = d > thr
    judged = int(clean.notna().sum())
    print(f"   geometry gate (>=5 sats, PDOP<=6): {judged}/{len(clean)} epochs judgeable "
          f"({100 * judged / len(clean):.0f}%); the rest reported 'geometry insufficient'")
    print(f"   clean GPS vs Galileo: median {clean.median():.1f} m, max {clean.max():.1f} m -> threshold {thr:.0f} m")
    print(f"   GPS-only spoof: {int(flag[win].sum())}/{int(d[win].notna().sum())} judged epochs flagged, "
          f"first {d[win & flag].index.min():%H:%M:%S} UTC; "
          f"false alarms {int(flag[~win].sum())}/{int(d[~win].notna().sum())} judged clean epochs")


if __name__ == "__main__":
    main()
