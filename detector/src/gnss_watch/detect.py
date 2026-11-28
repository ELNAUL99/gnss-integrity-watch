"""Core detector: reference-station observations -> integrity verdict.

Skeleton. The maths is specified here as docstrings + typed stubs so the first
build milestone is just "fill in the TODOs against real RINEX", not "design it".

Pipeline per station, per epoch:
    1. solve receiver position p_hat from the RINEX obs (or read the SPP solution)
    2. residual  r = || p_hat - p_surveyed ||           -> position integrity
    3. clock bias delta_t and its jump d(delta_t)       -> timing integrity
    4. mean C/N0 across tracked sats, and its drop       -> jamming tell
    5. (Galileo) OSNMA authentication pass/fail          -> spoofing tell
Then combine into a per-station state, and corroborate across the cluster.
"""
from __future__ import annotations
from dataclasses import dataclass
from enum import Enum


class State(str, Enum):
    CLEAR = "clear"
    JAMMING = "jamming"      # C/N0 collapses, solution degrades/drops
    SPOOFING = "spoofing"    # position/clock move coherently, C/N0 stays high
    DEGRADED = "degraded"    # something off, not yet classified


# --- thresholds -------------------------------------------------------------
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


@dataclass
class EpochMetrics:
    station_id: str
    t: str                     # ISO epoch
    residual_m: float | None   # ||p_hat - p_surveyed||
    clock_bias_ns: float | None
    cn0_mean_db: float | None
    n_sats: int | None
    osnma_ok: bool | None = None


@dataclass
class Verdict:
    station_id: str
    t: str
    state: State
    reason: str


def classify(m: EpochMetrics, cn0_baseline: float | None) -> Verdict:
    """Turn one epoch's metrics into a state. Pure function -> easy to test."""
    # Jamming: signal strength collapses / solution lost.
    if m.cn0_mean_db is not None and cn0_baseline is not None:
        if cn0_baseline - m.cn0_mean_db >= CN0_DROP_DB:
            return Verdict(m.station_id, m.t, State.JAMMING,
                           f"C/N0 down {cn0_baseline - m.cn0_mean_db:.1f} dB")
    if m.residual_m is None or (m.n_sats is not None and m.n_sats < 4):
        return Verdict(m.station_id, m.t, State.JAMMING, "no position solution")

    # Spoofing: coherent position/clock offset while signal looks healthy,
    # and (for Galileo) OSNMA authentication fails.
    if m.osnma_ok is False:
        return Verdict(m.station_id, m.t, State.SPOOFING, "OSNMA auth failed")
    if m.residual_m >= R_ALARM_M:
        return Verdict(m.station_id, m.t, State.SPOOFING,
                       f"residual {m.residual_m:.1f} m with healthy C/N0")

    if m.residual_m >= R_WARN_M:
        return Verdict(m.station_id, m.t, State.DEGRADED,
                       f"residual {m.residual_m:.1f} m")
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
