"""Near-real-time monitoring — fixes the latency loophole (daily files run 1-2 days late).

BKG publishes 1 Hz, 15-minute RINEX files for EUREF/IGS stations within about
a minute of each 15-minute window closing, plus a continuously updated
broadcast ephemeris (BRDC00WRD_S). No registration is needed for either, so
data reaches us ~1-16 minutes after it was recorded instead of 1-2 days.

For each station we take the newest 15-minute file, decimate to `step_s`
seconds (so it parses in seconds), and run all three checks on it:
  1. jamming  : C/N0 drop vs the station's clean baseline, satellite loss
  2. spoofing : SPP position residual vs the surveyed reference coordinates (station check)
  3. truth-free: GPS-only vs Galileo-only disagreement (same check a ship runs)

Seconds-level latency needs the real-time NTRIP stream, which requires free
caster credentials (EUREF-IP / BKG) — a follow-up, not needed for minutes.
"""
from __future__ import annotations
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import georinex as gr
import requests

from .rinex import clean_rinex
from .spp import load_nav, solve_epoch
from .selfcheck import disagreement
from . import profiles
from .detect import R_WARN_M, R_ALARM_M, R_WARN_IF_M, R_ALARM_IF_M, CN0_DROP_DB
from .spp import iono_free

NRT = Path(__file__).resolve().parents[2] / "data" / "nrt"
HR = "https://igs.bkg.bund.de/root_ftp/IGS/highrate/{y}/{d:03d}/{h}/"
NAV = "https://igs.bkg.bund.de/root_ftp/IGS/BRDC/{y}/{d:03d}/BRDC00WRD_S_{y}{d:03d}0000_01D_MN.rnx.gz"
# clean-day C/N0 baselines we measured (dB-Hz); stations without one are reported, not judged
CN0_BASELINE = {"METG00FIN": 40.0, "LAMA00POL": 48.0}
GAL_GPS_THRESH_M = 21.0          # from the clean LAMA day (selfcheck.threshold_from_clean)
_ROW = re.compile(r'href="([^"?/][^"]*\.gz)".*?<td align="right">([0-9-]+ [0-9:]+)')


def _hour_letter(h: int) -> str:
    return "abcdefghijklmnopqrstuvwx"[h]


def latest_highrate(station: str, now: datetime | None = None) -> tuple[str, datetime] | None:
    """URL + posted time of the newest 15-minute file for a station (searches back 3 h)."""
    c = highrate_candidates(station, now)
    return c[0] if c else None


def highrate_candidates(station: str, now: datetime | None = None, n: int = 3) -> list:
    """Up to `n` newest 15-minute files for a station, newest first."""
    now = now or datetime.now(timezone.utc)
    found = []
    for back in range(0, 4):
        t = now - timedelta(hours=back)
        base = HR.format(y=t.year, d=t.timetuple().tm_yday, h=_hour_letter(t.hour))
        r = requests.get(base, timeout=30)
        if r.status_code != 200:
            continue
        rows = [(nm, m) for nm, m in _ROW.findall(r.text) if nm.startswith(station)]
        for name, posted in sorted(rows, reverse=True):
            found.append((base + name,
                          datetime.strptime(posted, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)))
        if len(found) >= n:
            break
    return found[:n]


def _get(url: str, dst: Path) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if not dst.exists():
        r = requests.get(url, timeout=120)
        r.raise_for_status()
        dst.write_bytes(r.content)
    return dst


def _truth(rnx: Path) -> np.ndarray:
    """Antenna position: official EPN (ITRF) + antenna offset; header only as fallback."""
    try:
        from .truth import station_truth
    except ImportError:
        from gnss_watch.truth import station_truth
    text = rnx.read_text(encoding="ascii", errors="replace")[:20000]
    xyz, _source = station_truth(rnx.name[:9], text)
    return xyz


def run_latest(station: str, step_s: int = 10, now: datetime | None = None) -> dict:
    """Fetch the newest 15-minute file for `station` and run all three checks."""
    now = now or datetime.now(timezone.utc)
    cands = highrate_candidates(station, now)
    if not cands:
        return dict(station=station, verdict="no recent file")
    rnx, url, posted, why = None, None, None, ""
    for url, posted in cands:                      # newest first; fall back if one is bad
        try:
            raw = _get(url, NRT / url.rsplit("/", 1)[1])
            rnx = clean_rinex(raw, dst=raw.with_suffix("").with_suffix(f".{step_s}s.rnx"),
                              decimate_s=step_s)
            break
        except Exception as e:
            why = str(e)
            if "ver.1.0-2.0" in why:                 # format, not a transient: don't retry
                return dict(station=station,
                            verdict="unsupported: Compact RINEX 3.x (decoder handles <=2.0)")
    if rnx is None:
        return dict(station=station, verdict=f"no readable file ({why[:60]})")
    d = now.timetuple().tm_yday
    nav_path = _get(NAV.format(y=now.year, d=d), NRT / f"BRDC00WRD_S_{now.year}{d:03d}.rnx.gz")

    obs = gr.load(str(rnx), use=["G", "E"])
    times = pd.to_datetime(obs.time.values)
    sv = [str(s) for s in obs.sv.values]
    snr = [v for v in obs.data_vars if v.startswith("S1")]
    cn0 = float(obs[snr].to_array().mean(skipna=True)) if snr else np.nan
    codes = [c for c in ("C1C", "C1X") if c in obs]
    pr_all = pd.concat([obs[c].to_pandas() for c in codes], axis=1)
    pr_all = pr_all.T.groupby(level=0).first().T     # one E1/L1 range per satellite
    nsat = int(pr_all.notnull().sum(axis=1).median()) if codes else 0
    has_gal = any(str(c).startswith("E") and pr_all[c].notnull().any() for c in pr_all.columns)

    truth = _truth(rnx)
    navs = {s: load_nav(nav_path, s) for s in ("G", "E")}
    pr = pr_all
    # precise mode for the station check: GPS iono-free L1/L2 + troposphere
    gps_l1 = pr_all[[c for c in pr_all.columns if str(c).startswith("G")]]
    gps_if = None
    if "C2W" in obs:
        l2 = obs["C2W"].to_pandas()
        l2 = l2[[c for c in l2.columns if str(c).startswith("G")]]
        if l2.notnull().any().sum() >= 5:
            gps_if = iono_free(gps_l1, l2)
    mode = "iono-free+tropo" if gps_if is not None else "L1"
    warn_m, alarm_m = (R_WARN_IF_M, R_ALARM_IF_M) if gps_if is not None else (R_WARN_M, R_ALARM_M)
    res, fixes = [], {"G": [], "E": []}
    for t in pr.index:
        row = pr.loc[t]
        for s in ("G", "E"):
            sub = {k: v for k, v in row.items() if str(k).startswith(s)}
            xyz, n, pdop = solve_epoch(sub, navs[s], pd.Timestamp(t).to_pydatetime(), truth,
                                       min_sats=5 if s == "G" else 4, return_dop=True)
            fixes[s].append(np.r_[xyz, n, pdop] if xyz is not None else np.r_[np.full(3, np.nan), n, np.inf])
        if gps_if is not None:                    # station residual in precise mode
            gx, _ = solve_epoch(gps_if.loc[t].to_dict(), navs["G"], pd.Timestamp(t).to_pydatetime(),
                                truth, tropo=True, use_tgd=False)
            g = gx if gx is not None else np.full(3, np.nan)
        else:
            g = fixes["G"][-1][:3]
        res.append(np.linalg.norm(g - truth) if np.isfinite(g).all() else np.nan)
    res = pd.Series(res, index=pr.index).dropna()
    cols = ["x", "y", "z", "n_used", "pdop"]
    fg = pd.DataFrame(fixes["G"], index=pr.index, columns=cols)
    fe = pd.DataFrame(fixes["E"], index=pr.index, columns=cols)
    dis = disagreement(fg, fe).dropna()

    prof = profiles.get(station)            # learned from past clean data (fix #5)
    base = prof.cn0_baseline_db if prof and prof.cn0_baseline_db else CN0_BASELINE.get(station)
    jam = (base is not None and np.isfinite(cn0) and base - cn0 >= CN0_DROP_DB) or nsat < 4
    worst = float(res.max()) if len(res) else np.nan
    verdict = ("JAMMING" if jam else
               "SPOOFING" if worst >= alarm_m else
               "WARNING" if (worst >= warn_m or (len(dis) and dis.max() > GAL_GPS_THRESH_M)) else
               "CLEAR")
    end = times.max().to_pydatetime().replace(tzinfo=timezone.utc)
    return dict(station=station, window=f"{times.min():%H:%M:%S}-{end:%H:%M:%S} UTC",
                posted=f"{posted:%H:%M} UTC", data_age_min=round((now - end).total_seconds() / 60, 1),
                epochs=len(times), sats=nsat, mode=mode, cn0=round(cn0, 1), cn0_baseline=base,
                residual_med_m=round(float(res.median()), 1) if len(res) else None,
                residual_max_m=round(worst, 1) if len(res) else None,
                gps_gal_med_m=round(float(dis.median()), 1) if len(dis) else None,
                gps_gal_max_m=(round(float(dis.max()), 1) if len(dis)
                               else ("no Galileo in stream" if not has_gal else None)),
                verdict=verdict)
