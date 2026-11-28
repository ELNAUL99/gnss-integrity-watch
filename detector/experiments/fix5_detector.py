"""Fix #5 — detector logic bugs, each shown BEFORE -> AFTER on real data.

  (a) station outage was reported as JAMMING            -> NO_DATA / INSUFFICIENT
  (b) C/N0 baseline from the judged day: all-day jammer -> profile from past clean data
      hid itself
  (c) one global baseline: METG00FIN "jammed" forever   -> per-station profiles
  (d) clock bias unused: timing attacks invisible       -> clock-deviation check

Usage:  PYTHONPATH=src python experiments/fix5_detector.py
"""
from __future__ import annotations
import sys, warnings
from collections import Counter
from datetime import datetime

warnings.filterwarnings("ignore")
try: sys.stdout.reconfigure(encoding="utf-8")
except Exception: pass

import numpy as np
import pandas as pd
from gnss_watch import detect as D, inject, profiles as P, spp

T = np.array((3524523.2670, 1329693.4580, 5129846.1890))
NAV = "data/raw/BRDC00IGS_R_20242880000_01D_MN.rnx.gz"
LAMA, METG = P.get("LAMA00POL"), P.get("METG00FIN")


def legacy_classify(m, base):
    """The detector as it was before fix #5 (same-day/global baseline, gap = jamming)."""
    if m.cn0_mean_db is not None and base is not None and base - m.cn0_mean_db >= 6.0:
        return "jamming"
    if m.residual_m is None or (m.n_sats is not None and m.n_sats < 4):
        return "jamming"
    return "spoofing" if m.residual_m >= 60 else ("degraded" if m.residual_m >= 35 else "clear")


def em(sid, t, r, cn0, n, mode="L1", clk_dev=None):
    return D.EpochMetrics(sid, str(t), r, None, cn0, n, None, clk_dev, mode)


def counts(states):
    return dict(Counter(states))


def main():
    lm = pd.read_csv("data/raw/LAMA00POL_2024288.clean.metrics.csv", index_col=0, parse_dates=True)
    lr = pd.read_csv("data/raw/LAMA00POL_2024288.residual.csv", index_col=0, parse_dates=True).residual_m
    df = lm.join(lr)

    # (a) outage: 20 minutes with no observations, 10 minutes with only 3 satellites
    gap = (df.index >= "2024-10-14 14:00") & (df.index < "2024-10-14 14:20")
    few = (df.index >= "2024-10-14 15:00") & (df.index < "2024-10-14 15:10")
    old, new = [], []
    for t, r in df.iterrows():
        if gap[df.index.get_loc(t)]:
            m = em("LAMA00POL", t, None, None, 0)
        elif few[df.index.get_loc(t)]:
            m = em("LAMA00POL", t, None, r.cn0_mean_db, 3)
        else:
            m = em("LAMA00POL", t, r.residual_m, r.cn0_mean_db, int(r.n_sats))
        old.append(legacy_classify(m, lm.cn0_mean_db.median()))
        new.append(D.classify(m, LAMA).state.value)
    print("(a) STATION OUTAGE (20 min no data + 10 min with 3 satellites, healthy signal)")
    print(f"    before: {counts(old)}   <- outage reported as an attack")
    print(f"    after : {counts(new)}")

    # (b) all-day jammer: every epoch 8 dB below normal
    jam = lm.cn0_mean_db - 8.0
    old = [legacy_classify(em("LAMA00POL", t, r, c, 12), jam.median()) for t, r, c in zip(df.index, df.residual_m, jam)]
    new = [D.classify(em("LAMA00POL", t, r, c, 12), LAMA).state.value for t, r, c in zip(df.index, df.residual_m, jam)]
    print("\n(b) ALL-DAY JAMMER (C/N0 8 dB low every epoch; controlled, labelled)")
    print(f"    before (baseline = median of the judged day): {counts(old)}   <- jammer hides itself")
    print(f"    after  (baseline from past clean profile {LAMA.cn0_baseline_db} dB-Hz): {counts(new)}")

    # (c) per-station: METG00FIN clean day judged with LAMA's baseline vs its own profile
    mm = pd.read_csv("data/raw/METG00FIN_0020263.clean.metrics.csv", index_col=0, parse_dates=True)
    mr = pd.read_csv("data/raw/METG00FIN_2026330.residual.csv", index_col=0, parse_dates=True).residual_m
    md = mm.join(mr)
    old = [legacy_classify(em("METG00FIN", t, r.residual_m, r.cn0_mean_db, int(r.n_sats)), LAMA.cn0_baseline_db)
           for t, r in md.iterrows()]
    new = [D.classify(em("METG00FIN", t, r.residual_m, r.cn0_mean_db, int(r.n_sats)), METG).state.value
           for t, r in md.iterrows()]
    print("\n(c) METG00FIN CLEAN DAY 2026-11-26 — shared baseline vs its own profile")
    print(f"    before (global baseline {LAMA.cn0_baseline_db} dB-Hz): {counts(old)}   <- false 'jamming' all day")
    print(f"    after  (METG profile {METG.cn0_baseline_db} dB-Hz)  : {counts(new)}")

    # (d) timing attack: same delay on every satellite -> position fine, clock pulled
    ifr = pd.read_csv("data/raw/LAMA00POL_2024288.G.IF.csv", index_col=0, parse_dates=True).loc["2024-10-14 12:00":"2024-10-14 15:30"]
    nav = spp.load_nav(NAV, "G")
    start, end = datetime(2024, 10, 14, 14, 0), datetime(2024, 10, 14, 14, 30)
    cn0 = lm.cn0_mean_db

    def run(pr):
        out = {}
        for t, row in pr.iterrows():
            s = spp.solve_epoch_full(row.to_dict(), nav, t.to_pydatetime(), T, tropo=True, use_tgd=False)
            out[t] = (np.linalg.norm(s["xyz"] - T) if s["xyz"] is not None else np.nan, s["clk_ns"], s["n"])
        return pd.DataFrame.from_dict(out, orient="index", columns=["resid", "clk", "n"])

    print("\n(d) TIMING ATTACK (every satellite delayed equally; controlled, labelled)")
    print(f"    clock threshold from profile: {LAMA.clock_dev_ns} ns   (clean clock: 2 ns epoch noise)")
    print(f"    {'pull':>7} {'max resid':>9} {'resid-only':>10} {'TIMING':>7} {'first':>9}")
    for mag in [10, 20, 30, 50, 100, 300, 1000]:
        r = run(inject.inject_time(ifr, start, mag))
        r["dev"] = P.clock_deviation(r.clk)
        w = (r.index >= start) & (r.index < end)
        st = [D.classify(em("LAMA00POL", t, x.resid, cn0.get(t), int(x.n), "iono-free+tropo", x.dev), LAMA).state.value
              for t, x in r.iterrows()]
        st = pd.Series(st, index=r.index)
        hit = st[w] == "timing"
        resid_only = "missed" if (r.resid[w] < LAMA.thresholds("iono-free+tropo")[0]).all() else "flags"
        first = st[w][hit].index.min()
        print(f"    {mag:5d} ns {r.resid[w].max():8.1f} m {resid_only:>10} {int(hit.sum()):4d}/{int(w.sum())} "
              f"{first:%H:%M:%S}" if hit.any() else
              f"    {mag:5d} ns {r.resid[w].max():8.1f} m {resid_only:>10} {0:4d}/{int(w.sum())}         -")
    clean = run(ifr)
    clean["dev"] = P.clock_deviation(clean.clk)
    fa = sum(D.classify(em("LAMA00POL", t, x.resid, cn0.get(t), int(x.n), "iono-free+tropo", x.dev), LAMA).state.value == "timing"
             for t, x in clean.iterrows())
    print(f"    clean data, no attack: {fa} timing alarms in {len(clean)} epochs")
    print("    note: threshold learned on this same clean day; validate on more days before quoting it as final")


if __name__ == "__main__":
    main()
