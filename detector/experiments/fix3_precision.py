"""Fix #3 — sensitivity floor. Better positioning maths, same real data.

  1. Residual vs surveyed reference coordinates in three modes (LAMA00POL, 2024-10-14):
     L1 only -> + troposphere model -> iono-free L1/L2 + troposphere
  2. Alarm thresholds re-derived from the new clean distribution
  3. Spoof-size sweep: smallest walk-off now caught (was: alarm from ~60 m)

The injected spoof shifts BOTH L1 and L2 by the same geometric amount, as a
spoofer's counterfeit signals on both bands would.

Usage:  PYTHONPATH=src python experiments/fix3_precision.py
"""
from __future__ import annotations
import math, sys, warnings
from datetime import datetime

warnings.filterwarnings("ignore")
try: sys.stdout.reconfigure(encoding="utf-8")
except Exception: pass

import pandas as pd
from gnss_watch import inject, spp

T = (3524523.2670, 1329693.4580, 5129846.1890)
NAV = "data/raw/BRDC00IGS_R_20242880000_01D_MN.rnx.gz"
C1, C2 = "data/raw/LAMA00POL_2024288.G.C1C.csv", "data/raw/LAMA00POL_2024288.G.C2W.csv"
START, END = datetime(2024, 10, 14, 14, 0), datetime(2024, 10, 14, 14, 30)
OFFSETS = [3, 5, 8, 10, 15, 20, 30, 60]


def _load(p):
    return pd.read_csv(p, index_col=0, parse_dates=True)


def main():
    c1, c2 = _load(C1), _load(C2)
    modes = {
        "L1 only, no corrections (before)": (c1, dict()),
        "L1 + troposphere": (c1, dict(tropo=True)),
        "iono-free L1/L2 + troposphere": (spp.iono_free(c1, c2), dict(tropo=True, use_tgd=False)),
    }
    print("1. RESIDUAL VS SURVEYED REFERENCE COORDINATES — LAMA00POL 2024-10-14 (2880 epochs)")
    clean = None
    for name, (pr, kw) in modes.items():
        r = spp.residual_series(pr, NAV, T, **kw).residual_m.dropna()
        print(f"   {name:34s} median {r.median():5.1f} m | 95th {r.quantile(.95):5.1f} | max {r.max():5.1f}")
        clean = r
    warn = math.ceil(clean.max() * 1.25)
    alarm = math.ceil(clean.max() * 2.0)
    print(f"\n2. THRESHOLDS FROM CLEAN IONO-FREE DISTRIBUTION: warn {warn} m, alarm {alarm} m"
          f"   (single-frequency was warn 35 m, alarm 60 m)")

    print("\n3. SPOOF-SIZE SWEEP (iono-free + troposphere)")
    print(f"   {'offset':>7} {'med resid':>10} {'alarm':>6} {'warn':>5}  verdict")
    lo, hi = pd.Timestamp(START) - pd.Timedelta("10min"), pd.Timestamp(END) + pd.Timedelta("10min")
    for mag in OFFSETS:
        s1 = _load(inject.inject(C1, NAV, T, START, mag_m=mag))
        s2 = _load(inject.inject(C2, NAV, T, START, mag_m=mag))
        ifr = spp.iono_free(s1, s2).loc[lo:hi]
        r = spp.residual_series(ifr, NAV, T, tropo=True, use_tgd=False).residual_m
        w = r[(r.index >= START) & (r.index < END)]
        n_alarm, n_warn = int((w >= alarm).sum()), int(((w >= warn) & (w < alarm)).sum())
        verdict = "SPOOFING" if n_alarm else ("warning" if n_warn else "clear")
        print(f"   {mag:5d} m {w.median():8.1f} m {n_alarm:6d} {n_warn:5d}  {verdict}")


if __name__ == "__main__":
    main()
