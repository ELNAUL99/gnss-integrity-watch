"""Fix #2 — latency. Live sweep of the Baltic network on data minutes old.

Usage:  PYTHONPATH=src python experiments/fix2_live.py
Pulls each station's newest 1 Hz / 15-minute file from BKG (no account
needed), decimates to 10 s, and runs jamming, station-residual and truth-free
GPS-vs-Galileo checks. Prints how old the data is.
"""
from __future__ import annotations
import sys, time, warnings
from datetime import datetime, timezone

warnings.filterwarnings("ignore")
try: sys.stdout.reconfigure(encoding="utf-8")
except Exception: pass

import pandas as pd
from gnss_watch import nrt

STATIONS = ["METG00FIN", "MET300FIN", "LAMA00POL", "JOZ200POL",
            "VIS000SWE", "SPT000SWE", "ONSA00SWE", "WARN00DEU"]


def main():
    t0 = time.time()
    now = datetime.now(timezone.utc)
    print(f"LIVE BALTIC SWEEP — started {now:%Y-%m-%d %H:%M:%S} UTC  [Tier 1 coastal reference + Tier 2 GPS-vs-Galileo check]")
    rows = []
    for s in STATIONS:
        try:
            rows.append(nrt.run_latest(s, now=now))
        except Exception as e:                       # one bad file must not stop the sweep
            rows.append(dict(station=s, verdict=f"error: {type(e).__name__}"))
    df = pd.DataFrame(rows)
    cols = ["station", "window", "data_age_min", "mode", "sats", "cn0", "residual_med_m",
            "residual_max_m", "gps_gal_max_m", "verdict"]
    print(df[[c for c in cols if c in df]].to_string(index=False))
    ages = df["data_age_min"].dropna() if "data_age_min" in df else []
    if len(ages):
        print(f"\ndata age: {ages.min():.1f}-{ages.max():.1f} min  (was 1-2 days with daily files)")
    print(f"sweep time: {time.time() - t0:.0f} s for {len(STATIONS)} stations")


if __name__ == "__main__":
    main()
