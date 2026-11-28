"""RINEX fetch + cleanup helpers.

Real archive files have two warts that trip naive parsers:
  1. they're Hatanaka-compressed and gzipped (.crx.gz)
  2. they carry in-file "event" records (epoch flag >= 2) and the odd
     malformed epoch header line, which make some georinex versions stop early.

`clean_rinex` decompresses and keeps only well-formed observation epochs
(flag 0/1), so the downstream loader sees a clean full-day file.
"""
from __future__ import annotations
from datetime import date
from pathlib import Path

import hatanaka

RAW = Path(__file__).resolve().parents[2] / "data" / "raw"
# BKG open archive. Core IGS stations (METG, LAMA, ...) live under the IGS tree.
BKG = "https://igs.bkg.bund.de/root_ftp/{tree}/obs/{yyyy}/{ddd:03d}"


def fetch_rinex(station: str, day: date, tree: str = "IGS", dst_dir: Path = RAW) -> Path:
    """Download one day of 30s mixed-obs RINEX for a station. Returns local path."""
    import requests
    ddd = day.timetuple().tm_yday
    fname = f"{station}_R_{day.year}{ddd:03d}0000_01D_30S_MO.crx.gz"
    url = f"{BKG.format(tree=tree, yyyy=day.year, ddd=ddd)}/{fname}"
    dst_dir.mkdir(parents=True, exist_ok=True)
    out = dst_dir / fname
    if out.exists() and out.stat().st_size > 0:
        return out
    r = requests.get(url, timeout=120)
    r.raise_for_status()
    out.write_bytes(r.content)
    return out


def clean_rinex(src: str | Path, dst: str | Path | None = None, decimate_s: int = 0) -> Path:
    """Decompress .crx.gz and strip event/malformed epochs. Returns a .clean.rnx path.

    Cached: if the clean file already exists and is newer than the source, reuse it.
    """
    src = Path(src)
    if dst is None:
        tag = src.name.split("_R_")[0] + "_" + "".join(c for c in src.name if c.isdigit())[:7]
        dst = src.with_name(f"{tag}.clean.rnx")
    dst = Path(dst)
    if dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime:
        return dst

    raw = hatanaka.decompress(src.read_bytes()).decode("ascii", "replace")
    lines = raw.splitlines()
    hi = next(i for i, l in enumerate(lines) if "END OF HEADER" in l)
    header, body = lines[: hi + 1], lines[hi + 1:]

    out, i, kept = [], 0, 0
    while i < len(body):
        l = body[i]
        if l.startswith(">"):
            parts = l[1:].split()
            try:
                flag, nrec = int(parts[6]), int(parts[7])
            except Exception:         # malformed epoch header -> drop it
                i += 1
                continue
            keep = True
            if decimate_s:            # keep one epoch every `decimate_s` seconds
                try:                  # seconds of day, so steps > 60 s work too
                    sod = int(parts[3]) * 3600 + int(parts[4]) * 60 + int(float(parts[5]))
                    keep = sod % decimate_s == 0
                except Exception:
                    keep = True
            if flag in (0, 1) and keep:   # normal epoch: header + nrec satellite lines
                out.append(l)
                out.extend(body[i + 1:i + 1 + nrec])
                kept += 1
            i += 1 + nrec             # flag>=2 event block is skipped
        else:
            i += 1

    dst.write_text("\n".join(header + out) + "\n", encoding="ascii")
    return dst
