"""Attack fingerprinting: label HOW an interference event is being carried out.

From the same observables the detector already produces, infer the attack's
character -- its 'tactics, techniques and procedures' -- so operators (and
attribution) know what they're dealing with:

  type      jamming vs spoofing
  technique broadband jamming | coherent spoofing walk-off | ...
  method    (spoofing) generated/forged vs replayed/meaconing  -- from OSNMA
  power     coarse strength class from C/N0 depression / residual size
  systems   which constellations are involved

This is characterisation from signal behaviour, not reverse-engineering the
attacker's hardware. Fields are best-effort and flagged when uncertain.
"""
from __future__ import annotations
from dataclasses import dataclass, field


@dataclass
class Fingerprint:
    type: str
    technique: str
    method: str
    power_class: str
    systems: list[str]
    confidence: str
    notes: list[str] = field(default_factory=list)

    def label(self) -> str:
        sysr = "+".join(self.systems) if self.systems else "n/a"
        line = (f"{self.type.upper()} | {self.technique} | method: {self.method} "
                f"| power: {self.power_class} | systems: {sysr} "
                f"| confidence: {self.confidence}")
        if self.notes:
            line += "\n  notes: " + "; ".join(self.notes)
        return line


def _power_class_jam(cn0_drop_db: float) -> str:
    if cn0_drop_db >= 15: return "high (receiver denied)"
    if cn0_drop_db >= 8:  return "medium"
    return "low"


def _power_class_spoof(residual_m: float) -> str:
    if residual_m >= 1000: return "high (large position capture)"
    if residual_m >= 100:  return "medium"
    return "low"


def fingerprint(feat: dict) -> Fingerprint:
    """feat keys (any missing -> treated as unknown):
       cn0_drop_db, sats_lost, residual_m, residual_rate_m_s,
       cn0_during_db, osnma_ok (True/False/None), systems (list[str])
    """
    cn0_drop = feat.get("cn0_drop_db", 0.0) or 0.0
    sats_lost = feat.get("sats_lost", 0) or 0
    residual = feat.get("residual_m", 0.0) or 0.0
    rate = feat.get("residual_rate_m_s")
    cn0_now = feat.get("cn0_during_db")
    osnma = feat.get("osnma_ok", None)
    systems = feat.get("systems", []) or []
    notes: list[str] = []

    # --- jamming branch: signal strength collapses / satellites lost ---------
    if cn0_drop >= 6.0 or sats_lost >= 4:
        technique = "broadband jamming" if len(systems) >= 2 else "narrowband jamming"
        notes.append(f"C/N0 down ~{cn0_drop:.0f} dB; {sats_lost} sats lost")
        return Fingerprint(
            type="jamming", technique=technique, method="denial (noise)",
            power_class=_power_class_jam(cn0_drop), systems=systems,
            confidence="high" if cn0_drop >= 10 else "medium", notes=notes)

    # --- spoofing branch: position captured while signal stays healthy -------
    if residual >= 60.0:
        healthy = cn0_now is None or cn0_now >= 40.0
        if healthy:
            notes.append("C/N0 stayed healthy -> consistent with spoofing, not jamming")
        if rate is not None and rate > 0.05:
            technique = f"coherent position walk-off (~{rate:.1f} m/s drag)"
        else:
            technique = "position capture (coherent offset)"
        # generated/forged vs replayed, from OSNMA
        if osnma is False:
            method = "generated / forged signal (OSNMA auth failed)"
            conf = "high"
        elif osnma is True:
            method = "likely replay / meaconing (OSNMA passed but position wrong)"
            notes.append("authentic signed frames replayed -> OSNMA alone can't reject; needs timing check")
            conf = "medium"
        else:
            method = "unknown (no OSNMA on this signal)"
            conf = "medium"
        return Fingerprint(
            type="spoofing", technique=technique, method=method,
            power_class=_power_class_spoof(residual), systems=systems,
            confidence=conf, notes=notes)

    return Fingerprint(type="clear", technique="-", method="-",
                       power_class="-", systems=systems, confidence="n/a",
                       notes=["no interference signature"])
