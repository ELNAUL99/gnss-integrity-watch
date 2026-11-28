"""Core detector: reference-station observations -> integrity verdict.

States: clear, jamming, spoofing, timing, degraded, insufficient, no_data.
Thresholds come from a per-station profile learned on past clean data
(profiles.py); module defaults are used only when no profile exists.

Pipeline per station, per epoch:
    1. solve receiver position p_hat from the RINEX obs (or read the SPP solution)
    2. residual  r = || p_hat - p_surveyed ||           -> position integrity
    3. clock bias delta_t and its jump d(delta_t)       -> timing integrity
    4. mean C/N0 across tracked sats, and its drop       -> jamming tell
    5. (Galileo) OSNMA authentication pass/fail          -> spoofing tell
Then combine into a per-station state, and corroborate across the cluster.
"""
from __future__ import annotations
import math
from dataclasses import dataclass
from enum import Enum


class State(str, Enum):
    CLEAR = "clear"
    JAMMING = "jamming"          # C/N0 collapses, solution degrades/drops
    SPOOFING = "spoofing"        # position moves coherently, C/N0 stays high
    TIMING = "timing"            # clock pulled while position stays right (time spoofing)
    DEGRADED = "degraded"        # something off, not yet classified
    INSUFFICIENT = "insufficient"  # no / poor solution, but no evidence of jamming
    NO_DATA = "no_data"          # station produced no observations (outage)


# --- thresholds -------------------------------------------------------------
# Defaults, used only when a station has no learned profile (see profiles.py).
# Position-residual thresholds are set from the measured clean-day SPP
# distribution at LAMA00POL (median 15 m, 95th 25 m, max 30 m), with margin,
# so a quiet day never false-alarms.
R_WARN_M = 35.0       # position residual warning (m) - just above clean max
R_ALARM_M = 60.0      # position residual alarm (m)  - unambiguous spoof
# Iono-free L1/L2 + troposphere mode (fix #3): clean LAMA max 9.4 m -> x1.25 / x2
R_WARN_IF_M = 12.0
R_ALARM_IF_M = 19.0
CN0_DROP_DB = 6.0     # mean C/N0 drop vs baseline that flags jamming
DCLK_NS = 50.0        # clock-bias jump (ns) that flags timing anomaly
DEFAULT_RESID = {"L1": (R_WARN_M, R_ALARM_M), "iono-free+tropo": (R_WARN_IF_M, R_ALARM_IF_M)}


@dataclass
class EpochMetrics:
    station_id: str
    t: str                     # ISO epoch
    residual_m: float | None   # ||p_hat - p_surveyed||
    clock_bias_ns: float | None
    cn0_mean_db: float | None
    n_sats: int | None
    osnma_ok: bool | None = None
    clock_dev_ns: float | None = None   # |clock - recent clock| (profiles.clock_deviation)
    mode: str = "L1"                    # positioning mode the residual came from


@dataclass
class Verdict:
    station_id: str
    t: str
    state: State
    reason: str


def _missing(v) -> bool:
    return v is None or (isinstance(v, float) and math.isnan(v))


def classify(m: EpochMetrics, baseline=None, *, cn0_baseline=None) -> Verdict:
    """Turn one epoch's metrics into a state. Pure function -> easy to test.

    `baseline` is either a StationProfile (preferred: learned from past clean
    data) or, for backward compatibility, a plain C/N0 baseline in dB-Hz.
    """
    try:
        from .profiles import StationProfile
    except ImportError:                      # run as a plain script
        from gnss_watch.profiles import StationProfile
    if baseline is None:
        baseline = cn0_baseline              # legacy keyword
    if isinstance(baseline, StationProfile):
        base, drop, clk_thr = baseline.cn0_baseline_db, baseline.cn0_drop_db, baseline.clock_dev_ns
        warn, alarm = (baseline.thresholds(m.mode) if m.mode in baseline.resid
                       else DEFAULT_RESID.get(m.mode, DEFAULT_RESID["L1"]))
    else:
        base, drop, clk_thr = baseline, CN0_DROP_DB, None
        warn, alarm = DEFAULT_RESID.get(m.mode, DEFAULT_RESID["L1"])

    # (a) An outage is not an attack: no observations at all -> NO_DATA.
    if (_missing(m.n_sats) or m.n_sats == 0) and _missing(m.cn0_mean_db):
        return Verdict(m.station_id, m.t, State.NO_DATA, "no observations (station outage)")

    cn0_drop = None if (_missing(base) or _missing(m.cn0_mean_db)) else base - m.cn0_mean_db
    if cn0_drop is not None and cn0_drop >= drop:
        return Verdict(m.station_id, m.t, State.JAMMING, f"C/N0 down {cn0_drop:.1f} dB")

    if _missing(m.residual_m) or (not _missing(m.n_sats) and m.n_sats < 4):
        if cn0_drop is not None and cn0_drop >= drop / 2:
            return Verdict(m.station_id, m.t, State.JAMMING,
                           f"satellites lost with C/N0 down {cn0_drop:.1f} dB")
        return Verdict(m.station_id, m.t, State.INSUFFICIENT,
                       "no position solution, no jamming evidence")

    # Spoofing: coherent position offset while signal looks healthy,
    # and (for Galileo) OSNMA authentication fails.
    if m.osnma_ok is False:
        return Verdict(m.station_id, m.t, State.SPOOFING, "OSNMA auth failed")
    if m.residual_m >= alarm:
        return Verdict(m.station_id, m.t, State.SPOOFING,
                       f"residual {m.residual_m:.1f} m with healthy C/N0")
    # (d) Timing attack: position right, clock pulled.
    if not _missing(clk_thr) and not _missing(m.clock_dev_ns) and m.clock_dev_ns >= clk_thr:
        return Verdict(m.station_id, m.t, State.TIMING,
                       f"clock pulled {m.clock_dev_ns:.0f} ns, position normal")
    if m.residual_m >= warn:
        return Verdict(m.station_id, m.t, State.DEGRADED, f"residual {m.residual_m:.1f} m")
    return Verdict(m.station_id, m.t, State.CLEAR, "within survey noise")


# --- TODO: the real work ----------------------------------------------------
def metrics_from_rinex(obs_path: str, station_id: str) -> list[EpochMetrics]:
    """Read a RINEX obs file and produce per-epoch metrics.

    TODO:
      - load obs with georinex.load(obs_path)
      - get p_surveyed via stations.load_surveyed_coords(station_id)
      - per epoch: SPP position solve -> residual; mean C/N0 (S1C/S1X);
        clock bias; sat count
    """
    raise NotImplementedError


if __name__ == "__main__":
    # Smoke test of the classifier with synthetic numbers (no data needed).
    demo = EpochMetrics("METG00FIN", "2024-05-10T14:32:00Z",
                        residual_m=42.0, clock_bias_ns=12.0,
                        cn0_mean_db=45.0, n_sats=9, osnma_ok=False)
    print(classify(demo, cn0_baseline=46.0))
