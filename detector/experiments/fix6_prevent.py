"""Fix #6 — make the Prevent claims real with the data we actually have.

 A. "Too close / one source" test from RINEX C/N0 alone (needs only a rough
    position): real satellites' C/N0 follows elevation; one spoofer antenna
    flattens it. Clean LAMA00POL day + controlled single-antenna spoof.
 B. Spectrum fingerprint library (fingerprint_rf.py) on SYNTHETIC RF of the
    documented jammer types — real input needs an SDR / u-blox MON-SPAN node.

Usage:  PYTHONPATH=src python experiments/fix6_prevent.py
"""
from __future__ import annotations
import sys, warnings
warnings.filterwarnings("ignore")
try: sys.stdout.reconfigure(encoding="utf-8")
except Exception: pass

import numpy as np
import pandas as pd
from gnss_watch import fingerprint_rf as F, selfcheck as sc


S1C, ELEV = "data/raw/LAMA00POL_2024288.S1C_120s.csv", "data/raw/LAMA00POL_2024288.elev_120s.csv"


def _build_caches():
    """Per-satellite C/N0 and elevations at 120 s, from the raw RINEX (first run only)."""
    from datetime import date
    from pathlib import Path
    import georinex as gr
    from gnss_watch import rinex, spp
    src = rinex.fetch_rinex("LAMA00POL", date(2024, 10, 14))
    c = rinex.clean_rinex(src, dst=Path(src).with_name("LAMA00POL_2024288.120s.rnx"), decimate_s=120)
    cn0 = gr.load(str(c), use=["G"], meas=["S1C"])["S1C"].to_pandas()
    nav = spp.load_nav("data/raw/BRDC00IGS_R_20242880000_01D_MN.rnx.gz", "G")
    el = sc.elevations(cn0.index, list(cn0.columns), nav, sc.llh_to_ecef(53.7, 20.7))
    cn0.to_csv(S1C)
    el.to_csv(ELEV)


def part_a():
    from pathlib import Path
    if not (Path(S1C).exists() and Path(ELEV).exists()):
        _build_caches()
    cn0 = pd.read_csv(S1C, index_col=0, parse_dates=True)
    el = pd.read_csv(ELEV, index_col=0, parse_dates=True)
    clean = sc.single_source_stats(cn0, el)
    print("A. SINGLE-SOURCE ('too close to be a satellite') TEST — LAMA00POL 2024-10-14, rough position only")
    print(f"   clean: C/N0-elevation corr median {clean['corr'].median():.2f} (min {clean['corr'].min():.2f}), "
          f"spread median {clean.spread_db.median():.1f} dB (min {clean.spread_db.min():.1f})")
    rng = np.random.default_rng(1)
    sp = cn0.copy()
    w = (sp.index >= "2024-10-14 14:00") & (sp.index < "2024-10-14 14:30")
    for t in sp.index[w]:                      # one antenna: same power for every satellite
        vis = sp.loc[t].notna()
        sp.loc[t, vis] = sp.loc[t][vis].median() + 2.0 + rng.normal(0, 0.7, vis.sum())
    st = sc.single_source_stats(sp, el)
    f = sc.single_source_flag(st)
    print(f"   controlled single-antenna spoof 14:00-14:30: {int(f[w].sum())}/{int(w.sum())} flagged "
          f"(corr {st['corr'][w].median():.2f}, spread {st.spread_db[w].median():.1f} dB); "
          f"false alarms {int(f[~w].sum())}/{int((~w).sum())}")


def part_b():
    lib = F.build_library(n_per_class=40, seed=0)
    rng = np.random.default_rng(123)
    rows = [(c, F.classify_rf(F.synth(c, rng), lib)[0]) for c in F.CLASSES for _ in range(60)]
    print("\nB. SPECTRUM FINGERPRINT LIBRARY — synthetic RF (clearly labelled)")
    print(f"   known types, held-out, J/N 8-30 dB: accuracy {np.mean([a == b for a, b in rows]):.1%}")
    for jnr in (0, 3, 6, 10):
        truth = [c for c in F.CLASSES[1:] for _ in range(30)]
        p = [F.classify_rf(F.synth(c, rng, jnr_db=jnr), lib)[0] for c in truth]
        print(f"   J/N {jnr:2d} dB: flagged {np.mean([x != 'clean' for x in p]):4.0%} | "
              f"exact type {np.mean([x == c for x, c in zip(p, truth)]):4.0%}")
    nov = pd.Series([F.classify_rf(F.synth("multitone", rng, jnr_db=j), lib)[0] for j in np.linspace(10, 30, 60)])
    print(f"   unseen 'new technology' (multi-tone): flagged {int((nov != 'clean').mean() * 100)}% "
          f"-> labels {nov.value_counts().to_dict()}  (detected, but type label needs richer features)")
    cl = [F.classify_rf(F.synth("clean", rng), lib)[0] for _ in range(200)]
    print(f"   false alarms on clean noise: {sum(x != 'clean' for x in cl)}/200")


if __name__ == "__main__":
    part_a()
    part_b()
