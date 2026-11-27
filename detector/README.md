# GNSS Integrity Watch — detector

The detection backend: turns real GNSS reference-station observations into
spoofing / jamming alerts. This is the *core* of the project — the live map app
(`../`) is the front end that visualises what this produces.

## The idea in one line
A reference station sits on a **surveyed, known position**. If its GNSS-derived
position, clock, or signal strength suddenly disagrees with ground truth, the
sky over that station is being interfered with — and several stations together
localise *where*.

## Detection signals (per station, per epoch)
| Signal | Meaning | Spoofing | Jamming |
|---|---|---|---|
| **Position residual** `r = |p̂ − p_surveyed|` | solved position vs known truth | large, *consistent* offset | solution drops out / scatters |
| **Clock bias jump** `Δδt` | receiver clock estimate | steps / drifts abnormally | — |
| **C/N₀ drop** | carrier-to-noise density | can stay high (that's the tell) | collapses across all sats |
| **OSNMA auth fail** (Galileo) | cryptographic nav-message check | fails on forged signal | n/a |

Corroborate across the station cluster → classify (clear / jamming / spoofing)
and estimate the interference hotspot.

## Data
- **EUREF / EPN** open RINEX (CC BY 4.0) — the 8-country Baltic cluster in
  `gnss_watch/stations.py`. Raw files go in `data/raw/` (gitignored).
- **OSNMAlib** ships recorded Galileo samples — lets us demo OSNMA auth with no
  special receiver. Put samples in `data/samples/`.

## Layout
```
detector/
  src/gnss_watch/
    stations.py   # the reference-station cluster (IDs + surveyed coords)
    fetch.py      # pull RINEX from EPN  (TODO)
    detect.py     # residual / C-N0 / clock-bias detector  (skeleton)
  data/raw/       # downloaded RINEX (gitignored)
  data/samples/   # OSNMAlib sample recordings
  tests/
```

## Run (once built)
```bash
cd detector
python -m venv .venv && .venv\Scripts\activate   # Windows
pip install -r requirements.txt
python -m gnss_watch.detect --station METG00FIN --date 2024-05-10
```

## Status
Scaffold only. First real milestone: fetch one day of RINEX for one station and
compute the position residual time series (see `detect.py` TODOs).
