"""Fix #4 — validate on REAL interference, not injected.

The aircraft layer (GPSJAM / ADS-B) picks the days: for each target station
near the Russian border we take its 3 worst and 3 quietest days (share of
aircraft within 60 km reporting degraded navigation integrity, last 120 days).
We then ask: do the ground station's own signals differ on those days?

A same-day control station far from the border (KURE00EST) removes common
day-to-day effects (ionosphere, satellite geometry, space weather).

Result (2026 data): on 6 real heavy-interference days (45-71 % of nearby
aircraft affected) the ground stations 30-60 km away show NO measurable
change — same C/N0 within the receiver's 0.25 dB steps, no extra dips, no
satellite loss. The Baltic interference reaches aircraft at altitude, not
ground geodetic antennas: the aircraft layer is the real-event detector,
stations are the truth anchor. A real ground event with known truth needs
Jammertest participant recordings (no open station near Andøya; TRO100NOR is
~130 km away).

Usage:  PYTHONPATH=src python experiments/fix4_real_event.py
"""
from __future__ import annotations
import sys, warnings
from concurrent.futures import ProcessPoolExecutor
from datetime import date

import numpy as np
import pandas as pd

TARGETS = {
    "VIR200FIN": (["2026-08-14", "2026-08-30", "2026-09-11"], ["2026-09-16", "2026-10-21", "2026-10-22"]),
    "MIK300FIN": (["2026-10-10", "2026-10-31", "2026-11-19"], ["2026-09-21", "2026-10-12", "2026-11-22"]),
}
CONTROL = "KURE00EST"


def day_metrics(task: tuple[str, str]) -> dict:
    sid, day = task
    warnings.filterwarnings("ignore")
    import georinex as gr
    from gnss_watch import rinex
    d = date.fromisoformat(day)
    try:
        p = rinex.fetch_rinex(sid, d, tree="EUREF")
        c = rinex.clean_rinex(p, dst=p.with_name(f"{sid}_{d:%Y%j}.120s.rnx"), decimate_s=120)
        obs = gr.load(str(c), use=["G", "E"], meas=["S1C", "C1C"])
    except Exception as e:
        return dict(station=sid, day=day, error=f"{type(e).__name__}")
    snr = obs["S1C"].values.ravel()
    snr = snr[np.isfinite(snr)]
    sats = obs["C1C"].notnull().sum(dim="sv").values
    return dict(station=sid, day=day, epochs=int(obs.time.size),
                cn0_med=float(np.median(snr)), cn0_p05=float(np.percentile(snr, 5)),
                frac_below_30=float((snr < 30).mean()), sats_med=float(np.median(sats)),
                sats_min=int(sats.min()))


def main():
    try: sys.stdout.reconfigure(encoding="utf-8")
    except Exception: pass
    tasks, label = [], {}
    for sid, (quiet, worst) in TARGETS.items():
        for kind, days in (("quiet", quiet), ("worst", worst)):
            for d in days:
                for s in (sid, CONTROL):
                    tasks.append((s, d))
                label[(sid, d)] = kind
    tasks = sorted(set(tasks))
    with ProcessPoolExecutor(max_workers=8) as ex:
        res = pd.DataFrame(list(ex.map(day_metrics, tasks)))
    res.to_csv("data/adsb/fix4_station_days.csv", index=False)
    if "error" in res and res["error"].notna().any():
        print("errors:", res[res["error"].notna()][["station", "day", "error"]].to_string(index=False))

    m = ["cn0_med", "cn0_p05", "frac_below_30", "sats_med", "sats_min"]
    for sid in TARGETS:
        rows = []
        for (s, d), kind in label.items():
            if s != sid:
                continue
            t = res[(res.station == sid) & (res.day == d)]
            c = res[(res.station == CONTROL) & (res.day == d)]
            if t.empty or c.empty or "cn0_med" not in t or t.cn0_med.isna().all():
                continue
            r = {"day": d, "kind": kind}
            for k in m:
                r[k] = float(t[k].iloc[0])
                r["d_" + k] = float(t[k].iloc[0] - c[k].iloc[0])     # minus same-day control
            rows.append(r)
        df = pd.DataFrame(rows).sort_values(["kind", "day"])
        print(f"\n=== {sid} (target) vs {CONTROL} (same-day control) ===")
        print(df[["day", "kind", "cn0_med", "cn0_p05", "frac_below_30", "sats_med", "sats_min",
                  "d_cn0_p05", "d_frac_below_30"]].round(3).to_string(index=False))
        g = df.groupby("kind")[["cn0_med", "cn0_p05", "frac_below_30", "d_cn0_p05", "d_frac_below_30"]].mean()
        print("means:\n" + g.round(3).to_string())
    dips()


def dips():
    """Time-resolved: deepest 10-minute C/N0 dip vs day median, target and control."""
    import georinex as gr
    print("\n=== TIME-RESOLVED: deepest 10-min C/N0 dip (dB vs day median) ===")
    for sid, (quiet, worst) in TARGETS.items():
        for kind, days in (("quiet", quiet), ("worst", worst)):
            for day in days:
                d = date.fromisoformat(day)
                out = []
                for s in (sid, CONTROL):
                    o = gr.load(f"data/raw/{s}_{d:%Y%j}.120s.rnx", use=["G", "E"], meas=["S1C", "C1C"])
                    c = o["S1C"].mean(dim="sv").to_series()
                    out.append((c.rolling(5).mean().min() - c.median(),
                                int(o["C1C"].notnull().sum(dim="sv").min())))
                print(f"   {sid} {day} {kind}: dip {out[0][0]:5.2f} dB, min sats {out[0][1]}, "
                      f"vs control {out[0][0] - out[1][0]:+.2f} dB")


if __name__ == "__main__":
    main()
