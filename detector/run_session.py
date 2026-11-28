"""End-to-end demo session: run the whole detector on real data, live, and
print a timestamped transcript of exactly what ran, what data, what signals.

Usage:  PYTHONPATH=src python run_session.py
"""
from __future__ import annotations
import sys, time, warnings
from datetime import datetime
from pathlib import Path

warnings.filterwarnings("ignore")
try: sys.stdout.reconfigure(encoding="utf-8")
except Exception: pass

import numpy as np, pandas as pd
from gnss_watch import spp, inject, detect, locate, fingerprint, stations, profiles

RAW = Path("data/raw")
NAV = RAW / "BRDC00IGS_R_20242880000_01D_MN.rnx.gz"
PR  = RAW / "LAMA00POL_2024288.C1C.csv"
MET = RAW / "LAMA00POL_2024288.clean.metrics.csv"
STATION, DAY = "LAMA00POL", "2024-10-14"
EVENT = datetime(2024, 10, 14, 14, 0, 0)
t0 = time.time()

def stamp(msg):
    print(f"[{datetime.now().strftime('%H:%M:%S')}  +{time.time()-t0:5.1f}s] {msg}")

def rule(title):
    print("\n" + "=" * 68 + f"\n{title}\n" + "=" * 68)

rule("GNSS INTEGRITY WATCH — LIVE RUN SESSION")
stamp(f"session start (wall clock {datetime.now().isoformat(timespec='seconds')})")
stamp(f"python {sys.version.split()[0]}  |  repo: ELNAUL99/gnss-integrity-watch")
print(f"station  : {STATION} (Lamkowko, Poland - ~90 km S of Kaliningrad)")
print(f"data day : {DAY}  (UTC)   source: EUREF/IGS archive at BKG (free, open)")

# ---------------------------------------------------------------- provenance
rule("STAGE 0 - DATA PROVENANCE (real files on disk)")
for f in [RAW / "LAMA00POL_R_20242880000_01D_30S_MO.crx.gz", NAV, PR, MET]:
    if f.exists():
        stamp(f"{f.name:48s} {f.stat().st_size/1e6:6.2f} MB")
truth = stations.load_surveyed_coords(STATION)
print(f"surveyed reference coordinates (ECEF m, official EUREF + antenna): X={truth[0]:.3f}  Y={truth[1]:.3f}  Z={truth[2]:.3f}")

# ------------------------------------------------------------------- signals
rule("STAGE 1 - SIGNALS READ FROM THE STATION (C/N0 + satellites)  [Reference layer: signal]")
m = pd.read_csv(MET, index_col=0, parse_dates=True)
stamp(f"loaded {len(m)} epochs ({m.index[0]} -> {m.index[-1]} UTC)")
print("  sample (first 3 epochs):")
for t, r in m.head(3).iterrows():
    print(f"    {t.strftime('%H:%M:%S')}  C/N0 {r.cn0_mean_db:5.1f} dB-Hz  "
          f"sats {int(r.n_sats)} (GPS {int(r.n_G)} + GAL {int(r.n_E)})")
print(f"  day summary: C/N0 median {m.cn0_mean_db.median():.1f} dB-Hz "
      f"(min {m.cn0_mean_db.min():.1f}) | sats median {int(m.n_sats.median())} "
      f"(min {int(m.n_sats.min())})")

# --------------------------------------------------------- SPP clean residual
rule("STAGE 2 - SOLVE POSITION vs SURVEYED REFERENCE (clean data, run live)  [Reference layer: baseline]")
stamp("solving single-point position for every epoch ...")
res_clean = spp.residual_series(PR, NAV, truth)
r = res_clean.residual_m.dropna()
stamp(f"solved {len(r)} epochs")
print(f"  position residual: median {r.median():.1f} m | 95th {r.quantile(.95):.1f} m "
      f"| max {r.max():.1f} m  -> quiet, no spoofing")

# ----------------------------------------------------------- inject + detect
rule("STAGE 3 - INJECT CONTROLLED SPOOF + DETECT (run live)  [Reference layer: detection]")
stamp(f"injecting 400 m walk-off at {EVENT.strftime('%H:%M')} UTC into REAL pseudoranges ...")
spoof_csv = inject.inject(PR, NAV, truth, EVENT, mag_m=400.0)
stamp("re-solving position from spoofed data ...")
res = spp.residual_series(spoof_csv, NAV, truth).join(m[["cn0_mean_db", "n_sats"]])
base = profiles.get(STATION) or m.cn0_mean_db.median()   # profile from past clean data (fix #5)
states = []
for t, row in res.iterrows():
    em = detect.EpochMetrics(STATION, t.isoformat(), residual_m=row.residual_m,
         clock_bias_ns=None, cn0_mean_db=row.cn0_mean_db,
         n_sats=int(row.n_sats), osnma_ok=None)
    states.append(detect.classify(em, base).state.value)
res["state"] = states
# print state transitions with data-UTC times
stamp("detector verdict timeline (state changes):")
prev = None
for t, s in res["state"].items():
    if s != prev:
        print(f"    {t.strftime('%H:%M:%S')} UTC  ->  {s.upper()}")
        prev = s
ev = res[res.state == "spoofing"]
from collections import Counter
print(f"  counts: {dict(Counter(states))}")
print(f"  spoof window {ev.index.min().strftime('%H:%M')}-{ev.index.max().strftime('%H:%M')} UTC "
      f"| residual median {ev.residual_m.median():.0f} m | C/N0 {ev.cn0_mean_db.median():.1f} dB-Hz (healthy)")

# ----------------------------------------------------------------- localise
rule("STAGE 4 - LOCATE THE SOURCE (7 real stations, run live)  [Reference layer: localisation]")
st = locate.load_stations(Path("data/stations/baltic_xyz.json"))
SRC = (54.70, 20.50)  # simulated emitter (Kaliningrad area) - clearly labelled
rng = np.random.default_rng(7)
sev = {sid: round(60 - 20*np.log10(locate.haversine_km(*SRC, la, lo)*1000) + rng.normal(0, .8), 2)
       for sid, (la, lo) in st.items()}
stamp("per-station severity (higher = more affected):")
for sid, s in sorted(sev.items(), key=lambda kv: -kv[1]):
    print(f"    {sid}  {s:6.2f} dB   ({locate.haversine_km(*SRC, *st[sid]):.0f} km from source)")
lat, lon, _ = locate.locate_source(sev, st)
err = locate.haversine_km(*SRC, lat, lon)
print(f"  LOCATED source: lat {lat:.2f}, lon {lon:.2f}  (error vs true {err:.0f} km)")

# --------------------------------------------------------------- fingerprint
rule("STAGE 5 - FINGERPRINT THE ATTACK  [Reference layer: attribution]")
fp = fingerprint.fingerprint(dict(residual_m=float(ev.residual_m.median()),
     residual_rate_m_s=1.33, cn0_during_db=float(ev.cn0_mean_db.median()),
     osnma_ok=None, systems=["GPS"]))
print("  " + fp.label())

rule("SESSION COMPLETE")
stamp(f"total wall-clock time: {time.time()-t0:.1f}s")
print("notes: data & baseline are real (EUREF/IGS). The spoof is a controlled,")
print("       labelled injection; the located source is a simulated emitter on")
print("       real station geometry. Nothing here is presented as a real event.")
