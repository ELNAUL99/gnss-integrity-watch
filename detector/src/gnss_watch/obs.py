"""Load a RINEX observation file and derive per-epoch integrity metrics.

First real-data milestone: from a station's RINEX we extract, per epoch,
  - number of satellites tracked (per constellation)
  - mean C/N0 (carrier-to-noise) across tracked satellites
These are two of the detector's signals (the C/N0 collapse = jamming tell;
sat-count drop = loss of lock). Position residual comes next.
"""
from __future__ import annotations
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")  # quiet georinex/xarray FutureWarnings
try:  # Windows console is cp1252 by default; force UTF-8 for output
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import numpy as np
import pandas as pd
import georinex as gr


def load_metrics(path: str | Path, use: tuple[str, ...] = ("G", "E")) -> pd.DataFrame:
    """Return a per-epoch DataFrame: mean C/N0 and satellite counts.

    `use` selects constellations: G=GPS, E=Galileo, R=GLONASS, C=BeiDou.
    georinex transparently handles .gz and Hatanaka (.crx) when `hatanaka`
    is installed.
    """
    obs = gr.load(str(path), use=list(use))

    snr_codes = [v for v in obs.data_vars if v.startswith("S")]
    rng_codes = [v for v in obs.data_vars if v.startswith("C")]
    if not snr_codes or not rng_codes:
        raise RuntimeError(f"no SNR/range obs in file (vars={list(obs.data_vars)[:8]}…)")

    # Prefer L1 SNR codes (S1C, S1X, …) for the C/N0 metric.
    l1_snr = [v for v in snr_codes if v.startswith("S1")] or snr_codes
    snr = obs[l1_snr].to_array(dim="code")               # (code, time, sv)
    cn0_mean = snr.mean(dim=("code", "sv"), skipna=True).to_series()

    # A satellite counts as "tracked" this epoch if it has any valid range.
    rng = obs[rng_codes].to_array(dim="code")
    valid = rng.notnull().any(dim="code")                # (time, sv)
    sv = [str(s) for s in obs.sv.values]

    df = pd.DataFrame({"cn0_mean_db": cn0_mean})
    for c in use:
        idx = [i for i, s in enumerate(sv) if s.startswith(c)]
        df[f"n_{c}"] = valid.isel(sv=idx).sum(dim="sv").to_series() if idx else 0
    df["n_sats"] = df[[f"n_{c}" for c in use]].sum(axis=1)
    df.index.name = "time"
    return df


def load_pseudoranges(path: str | Path, system: str = "G", code: str = "C1C") -> pd.DataFrame:
    """Return a time x satellite table of pseudoranges (metres) for one system.

    Cached for the SPP solver so we don't re-parse the full day each iteration.
    """
    obs = gr.load(str(path), use=[system], meas=[code])
    da = obs[code]                                  # dims (time, sv)
    df = da.to_pandas()                             # index time, cols sv
    df = df.loc[:, [c for c in df.columns if str(c).startswith(system)]]
    df.index.name = "time"
    return df


def summarize(df: pd.DataFrame) -> str:
    span = f"{df.index[0]} -> {df.index[-1]}"
    return (
        f"epochs:       {len(df)}\n"
        f"time span:    {span}\n"
        f"sats tracked: median {df['n_sats'].median():.0f}  "
        f"(min {df['n_sats'].min():.0f}, max {df['n_sats'].max():.0f})\n"
        f"mean C/N0:    median {df['cn0_mean_db'].median():.1f} dB-Hz  "
        f"(min {df['cn0_mean_db'].min():.1f}, max {df['cn0_mean_db'].max():.1f})"
    )


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else None
    if not path:
        sys.exit("usage: python -m gnss_watch.obs <rinex file>")
    print(f"loading {path} ...")
    df = load_metrics(path)
    out = Path(str(path).replace(".crx.gz", "").replace(".rnx.gz", "")).with_suffix(".metrics.csv")
    df.to_csv(out)                      # write first, so a print error can't lose it
    print(f"wrote {out}  ({len(df)} rows)")
    print(summarize(df))
