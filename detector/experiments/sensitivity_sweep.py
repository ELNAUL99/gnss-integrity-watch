"""Measure the detector's sensitivity floor: the smallest spoof it reliably catches.

Injects a spoofing walk-off of increasing size into the real LAMA00POL
pseudoranges, re-solves the position each time, and classifies every epoch in
the event window. Prints how the verdict changes with offset size.

Usage:  PYTHONPATH=src python experiments/sensitivity_sweep.py
Result (14 Oct 2024, thresholds warn 35 m / alarm 60 m):
    20 m  -> clear      40 m -> degraded (early warning)
    60 m  -> SPOOFING   >=80 m -> SPOOFING (reliable)
i.e. reliable alarm from ~60 m, early warning from ~40 m, ~30 m lost in noise.
"""
from __future__ import annotations
import sys, warnings
from datetime import datetime
from pathlib import Path

warnings.filterwarnings("ignore")
try: sys.stdout.reconfigure(encoding="utf-8")
except Exception: pass

import pandas as pd
from gnss_watch import inject, spp, detect

TRUTH = (3524523.2670, 1329693.4580, 5129846.1890)
NAV = "data/raw/BRDC00IGS_R_20242880000_01D_MN.rnx.gz"
PR = "data/raw/LAMA00POL_2024288.C1C.csv"
START = datetime(2024, 10, 14, 14, 0, 0)
WIN_END = datetime(2024, 10, 14, 14, 30, 0)
OFFSETS = [20, 40, 60, 80, 120, 200, 400]


def main():
    m = pd.read_csv("data/raw/LAMA00POL_2024288.clean.metrics.csv",
                    index_col=0, parse_dates=True)
    base = m.cn0_mean_db.median()
    print(f"station LAMA00POL  2024-10-14  |  thresholds: warn {detect.R_WARN_M:.0f} m, "
          f"alarm {detect.R_ALARM_M:.0f} m  |  clean residual median ~15 m")
    print(f"{'offset':>7} {'med resid':>10} {'spoofing':>9} {'degraded':>9}  verdict")
    for mag in OFFSETS:
        sc = inject.inject(PR, NAV, TRUTH, START, mag_m=mag)
        res = spp.residual_series(sc, NAV, TRUTH).join(m[["cn0_mean_db", "n_sats"]])
        w = res[(res.index >= START) & (res.index < WIN_END)]
        sp = deg = 0
        for t, r in w.iterrows():
            em = detect.EpochMetrics("LAMA00POL", t.isoformat(), r.residual_m, None,
                                     r.cn0_mean_db, int(r.n_sats), None)
            s = detect.classify(em, base).state.value
            sp += s == "spoofing"; deg += s == "degraded"
        verdict = "SPOOFING" if sp else ("degraded (warning)" if deg else "clear")
        print(f"{mag:5d} m {w.residual_m.median():8.0f} m {sp:9d} {deg:9d}  {verdict}")


if __name__ == "__main__":
    main()
