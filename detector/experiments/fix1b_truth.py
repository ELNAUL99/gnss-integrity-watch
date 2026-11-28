"""Fix #1b — verify our ground truth against the official EPN solution.

Downloads the EUREF Permanent Network combined daily SINEX for 14 Oct 2024
(EUR0OPSSNX, ~7 MB, public), writes data/stations/epn_official_xyz.json, then:
  A. compares each station's RINEX-header position with the official one;
  B. re-runs the clean-day residual (LAMA00POL, 14 Oct 2024) with both truths;
  C. re-runs the newest live METG00FIN window with both truths, if cached.

Usage:  PYTHONPATH=src python experiments/fix1b_truth.py
"""
from __future__ import annotations
import glob, gzip, json, sys, warnings
from pathlib import Path
warnings.filterwarnings("ignore")
try: sys.stdout.reconfigure(encoding="utf-8")
except Exception: pass

import numpy as np
import pandas as pd
import requests
from gnss_watch import spp, truth as T

SNX_URL = "https://igs.bkg.bund.de/root_ftp/EUREF/products/2336/EUR0OPSSNX_20242880000_01D_01D_SOL.SNX.gz"
SNX = Path("data/raw/snx") / SNX_URL.rsplit("/", 1)[1]


def build_official() -> dict:
    SNX.parent.mkdir(parents=True, exist_ok=True)
    if not SNX.exists():
        SNX.write_bytes(requests.get(SNX_URL, timeout=300).content)
    txt = gzip.decompress(SNX.read_bytes()).decode("ascii", "replace")
    blk = txt.split("+SOLUTION/ESTIMATE")[1].split("-SOLUTION/ESTIMATE")[0]
    est: dict = {}
    for line in blk.splitlines():
        f = line.split()
        if len(f) >= 10 and f[1] in ("STAX", "STAY", "STAZ"):
            est.setdefault(f[2], {})[f[1]] = float(f[8])
    st = {c: [v["STAX"], v["STAY"], v["STAZ"]] for c, v in est.items() if len(v) == 3}
    T.OFFICIAL_PATH.write_text(json.dumps({
        "source": "EUREF EPN combined daily solution " + SNX.name,
        "frame": "ITRF (IGS20), epoch 2024-10-14, ground marker (add antenna DELTA H/E/N)",
        "stations": st}, indent=0))
    return st


def main():
    off = build_official()
    hdr = json.load(open("data/stations/baltic_xyz.json"))
    print(f"official EPN coordinates: {len(off)} stations -> {T.OFFICIAL_PATH.name}\n")
    print("A. RINEX-header 'truth' vs OFFICIAL EPN marker (header minus official)")
    print(f"   {'station':10s} {'3D':>8s} {'east':>8s} {'north':>8s} {'up':>8s}")
    for sid, v in sorted(hdr.items()):
        if sid[:4] not in off: continue
        o = np.array(off[sid[:4]]); d = T.enu_to_ecef_rot(o) @ (np.array(v["xyz"]) - o)
        print(f"   {sid:10s} {np.linalg.norm(d):6.2f} m {d[0]:+7.2f} {d[1]:+7.2f} {d[2]:+7.2f}")

    print("\nB. Clean day LAMA00POL 2024-10-14, iono-free + troposphere, 2,880 epochs")
    ifr = pd.read_csv("data/raw/LAMA00POL_2024288.G.IF.csv", index_col=0, parse_dates=True)
    nav = "data/raw/BRDC00IGS_R_20242880000_01D_MN.rnx.gz"
    for label, tr in [("header (old)", np.array(hdr["LAMA00POL"]["xyz"])),
                      ("EPN + antenna (new)", T.station_truth("LAMA00POL")[0])]:
        r = spp.residual_series(ifr, nav, tr, tropo=True, use_tgd=False).residual_m.dropna()
        print(f"   truth = {label:20s}: median {r.median():.2f} m | 95th {r.quantile(.95):.2f} | max {r.max():.2f}")

    live = sorted(glob.glob("data/nrt/METG00FIN_R_*10s.rnx"))
    brdc = sorted(glob.glob("data/nrt/BRDC00WRD_S_*.rnx.gz"))
    if live and brdc:
        import georinex as gr
        f = Path(live[-1]); text = f.read_text(encoding="ascii", errors="replace")
        approx, _ = T.parse_header(text)
        obs = gr.load(str(f), use=["G"], meas=["C1C", "C2W"])
        ifm = spp.iono_free(obs["C1C"].to_pandas(), obs["C2W"].to_pandas())
        print(f"\nC. Live METG00FIN window {f.name[12:23]} (2 m antenna mast)")
        for label, tr in [("header (old)", approx), ("EPN + antenna (new)", T.station_truth("METG00FIN", text)[0])]:
            r = spp.residual_series(ifm, brdc[-1], tr, tropo=True, use_tgd=False).residual_m.dropna()
            print(f"   truth = {label:20s}: median {r.median():.2f} m | max {r.max():.2f} m")


if __name__ == "__main__":
    main()
