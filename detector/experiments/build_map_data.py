"""Build public/map_data.json for the interference explorer (web app).

Everything is real data or checked against a real coastline:
  - stations: official EUREF EPN coordinates (397) + IGS network API (535)
  - interference: GPSJAM aircraft integrity cells (Baltic event 14 Oct 2024;
    worldwide hotspots from the most recent cached week)
  - ships: Baltic shipping lanes and generated Europe/World tracks, every
    segment checked against Natural Earth land (10m Baltic, 50m elsewhere)
  - scenario: emitter = real aircraft-layer cluster near Kaliningrad; the
    'without' track follows the autopilot physics (true = lane - spoof offset)
    until it meets the coast; the 'with' track is rerouted around the zone.

Usage:  PYTHONPATH=src python experiments/build_map_data.py
"""
from __future__ import annotations
import glob, json, math, random, sys, warnings
from datetime import date
from pathlib import Path

warnings.filterwarnings("ignore")
try: sys.stdout.reconfigure(encoding="utf-8")
except Exception: pass

import h3
import numpy as np
import pandas as pd
from shapely.geometry import shape, Point, LineString
from shapely.ops import unary_union
from shapely.prepared import prep

from gnss_watch import adsb, stations as ST

GEO = Path("data/geo")
OUT = Path("../public/map_data.json")
random.seed(7)


def load_land(name, bbox=None):
    gj = json.load(open(GEO / f"{name}.geojson", encoding="utf-8"))
    geoms = [shape(f["geometry"]) for f in gj["features"]]
    if bbox:
        from shapely.geometry import box
        b = box(*bbox)
        geoms = [g.intersection(b) for g in geoms if g.intersects(b)]
    return prep(unary_union(geoms))


LAND10 = load_land("ne_10m_land", bbox=(8.0, 52.5, 32.0, 66.5))   # lon0, lat0, lon1, lat1
LAND50 = load_land("ne_50m_land")


def km(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


def at_sea(land, lat, lon, buf=0.0):
    if land.contains(Point(lon, lat)):
        return False
    if buf:
        for dx, dy in ((buf, 0), (-buf, 0), (0, buf * 0.6), (0, -buf * 0.6)):
            if land.contains(Point(lon + dx, lat + dy)):
                return False
    return True


def seg_ok(land, a, b, step_km=1.0, buf=0.0):
    n = max(2, int(km(a, b) / step_km))
    return all(at_sea(land, a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n, buf) for i in range(n + 1))


def check_path(name, path, land=LAND10, buf=0.0):
    bad = [i for i in range(len(path) - 1) if not seg_ok(land, path[i], path[i + 1], buf=buf)]
    if bad:
        print(f"   LAND HIT  {name}: segments {bad} -> {[(path[i], path[i + 1]) for i in bad]}")
    return not bad


# ------------------------------------------------------------------ Baltic lanes (lat, lon)
LANES = {
    "gulf_of_finland": [(60.0, 28.6), (59.95, 27.0), (59.85, 25.8), (59.72, 24.5), (59.58, 23.3), (59.4, 22.3), (59.25, 21.5)],
    "baltic_main": [(54.45, 12.3), (54.85, 13.4), (55.35, 14.55), (55.65, 15.8), (56.05, 17.2), (56.7, 19.0), (57.6, 19.85), (58.6, 20.6), (59.25, 21.5)],
    "helsinki_tallinn": [(60.08, 24.95), (59.8, 24.85), (59.52, 24.76)],
    "stockholm_helsinki": [(59.45, 20.0), (59.6, 21.5), (59.75, 22.8), (59.8, 23.8), (59.85, 24.5), (60.05, 24.95)],
    "riga": [(57.4, 20.4), (57.72, 21.6), (57.82, 22.3), (57.85, 22.9), (57.6, 23.5), (57.15, 23.95)],
    "klaipeda": [(56.5, 19.8), (56.05, 20.4), (55.72, 20.85)],
    "liepaja": [(56.9, 19.9), (56.52, 20.8)],
    "gdansk_karlskrona": [(54.6, 18.95), (55.0, 18.6), (55.7, 16.5), (56.02, 15.6)],
    "swinoujscie_ystad": [(54.05, 14.25), (54.7, 14.05), (55.33, 13.85)],
    "rostock_trelleborg": [(54.25, 12.1), (54.8, 12.6), (55.3, 13.15)],
    "bothnia": [(60.2, 19.2), (61.0, 19.5), (61.8, 19.6), (62.6, 19.7)],
    "gotland": [(57.64, 18.15), (58.2, 18.3), (58.75, 18.25)],
}

# ------------------------------------------------------------------ scenario
def scenario():
    st = {s.id: (s.lat, s.lon) for s in ST.CLUSTER}
    st.update({k: (v["lat"], v["lon"]) for k, v in json.load(open("data/stations/baltic_xyz.json")).items()})
    cov = adsb.coverage(adsb.load_gpsjam(adsb.fetch_gpsjam(date(2024, 10, 14))), st, reach_km=100)
    src = adsb.interference_sources(cov)
    kal = (54.71, 20.51)
    src["d_kal"] = [km((r.lat, r.lon), kal) for r in src.itertuples()]
    e = src.sort_values("d_kal").iloc[0]
    print(f"emitter cluster: lat {e.lat}, lon {e.lon} ({e.d_kal:.0f} km from Kaliningrad, {int(e.cells)} cells)")
    return (float(e.lat), float(e.lon)), cov


def interp(path, n_per_km=1.0):
    pts = []
    for a, b in zip(path[:-1], path[1:]):
        n = max(2, int(km(a, b) * n_per_km))
        pts += [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n)]
    pts.append(path[-1])
    return pts


def featured(E, R_KM=60.0):
    lane = [(55.72, 20.8), (55.45, 20.0), (55.15, 19.2), (55.0, 18.4), (55.1, 17.2), (55.3, 15.8), (55.35, 14.55), (54.85, 13.4)]
    check_path("featured lane", lane)
    dense = interp(lane)
    # spoof offset grows after entering the zone; autopilot holds the DISPLAYED position on the lane,
    # so the TRUE position = lane - offset. The spoofer shows the ship north of reality, so the
    # autopilot steers it south: the real ship drifts toward the Polish coast.
    coslat = math.cos(math.radians(55))
    without, grounded = [], None
    entered = None
    for i, p in enumerate(dense):
        d = km(p, E)
        if entered is None and d < R_KM:
            entered = i
        off_km = 0.0 if entered is None else min(22.0, (i - entered) * 0.35)
        q = (p[0] - off_km / 111.0, p[1])                                               # true track: south of the lane
        if not at_sea(LAND10, *q):
            grounded = q
            break
        without.append(q)
    # with: warned ~45 km before the zone, detour west around it, rejoin after
    warn_i = next(i for i, p in enumerate(dense) if km(p, E) < R_KM + 45)
    exit_i = max(i for i, p in enumerate(dense) if km(p, E) < R_KM + 20)
    W, X = dense[warn_i], dense[exit_i]
    def brg(p):  # bearing of p seen from the emitter, degrees, -180..180 (0 = north)
        return math.degrees(math.atan2((p[1] - E[1]) * 111.0 * coslat, (p[0] - E[0]) * 111.0))
    bW, bX = brg(W), brg(X)
    if bX > bW:
        bX -= 360
    detour, r = [], R_KM + 22
    for ang in np.linspace(bW, bX, 9)[1:-1]:         # arc from the warning point round the north side to the rejoin point
        detour.append((E[0] + r * math.cos(math.radians(ang)) / 111.0, E[1] + r * math.sin(math.radians(ang)) / (111.0 * coslat)))
    print(f"   detour arc: bearing {bW:.0f} -> {bX:.0f} deg at {r:.0f} km from the emitter")
    with_path = dense[:warn_i + 1] + detour + dense[exit_i:]
    ok = check_path("featured WITH (reroute)", [with_path[0]] + with_path[warn_i:warn_i + len(detour) + 2] + [with_path[-1]])
    km_without = sum(km(a, b) for a, b in zip(without[:-1], without[1:]))
    off_end = km(without[-1], dense[min(len(without) - 1, len(dense) - 1)])
    print(f"featured: zone entry at {entered} km; WITHOUT track {km_without:.0f} km, ends {'GROUNDED at ' + str(tuple(round(v, 3) for v in grounded)) if grounded else 'at sea'}, "
          f"{off_end:.1f} km off the lane; WITH warned at {warn_i} km, detour ok={ok}")
    return dict(lane=dense, without=without, grounded=grounded, with_=with_path, warn=W, rejoin=X, zone_km=R_KM)


# ------------------------------------------------------------------ generated tracks (Europe / World)
REGIONS = [  # lat0, lat1, lon0, lon1, ships, step_deg, scope
    (51, 58, -2, 8, 22, 0.5, "europe"), (49.3, 51, -6, 2, 14, 0.45, "europe"), (43.5, 48, -9, -2, 10, 0.6, "europe"),
    (36, 43.5, -11, -9.3, 8, 0.6, "europe"), (36, 43, -1, 9, 18, 0.7, "europe"), (34, 40, 10, 20, 18, 0.8, "europe"),
    (32, 37, 20, 35, 18, 0.8, "europe"), (36, 40.5, 23, 26.5, 8, 0.4, "europe"), (41.5, 46, 28, 41, 14, 0.7, "europe"),
    (58, 70, 1, 10, 10, 0.8, "europe"), (54, 60, 14, 24, 16, 0.5, "europe"), (51.5, 54.5, -6, -3.5, 6, 0.35, "europe"),
    (13, 27, 33, 42, 12, 1.0, "world"), (11, 14, 44, 51, 6, 0.9, "world"), (10, 24, 55, 70, 14, 1.6, "world"),
    (24, 29.5, 49, 56, 10, 0.7, "world"), (8, 20, 82, 92, 10, 1.4, "world"), (1, 6, 96, 104, 12, 0.6, "world"),
    (5, 20, 106, 118, 18, 1.4, "world"), (24, 35, 120, 128, 14, 1.2, "world"), (30, 40, 131, 142, 10, 1.0, "world"),
    (30, 42, -77, -66, 14, 1.2, "world"), (22, 29, -96, -83, 12, 1.2, "world"), (11, 18, -80, -62, 12, 1.4, "world"),
    (32, 48, -128, -119, 12, 1.4, "world"), (-25, -5, -42, -32, 10, 1.6, "world"), (0, 15, -22, -6, 10, 1.6, "world"),
    (-38, -29, 14, 32, 8, 1.6, "world"), (-38, -20, 151, 157, 8, 1.4, "world"), (-5, 5, 60, 90, 12, 2.5, "world"),
    (40, 50, -50, -15, 14, 3.0, "world"), (35, 45, 150, 175, 10, 3.0, "world"), (-10, 0, 100, 118, 8, 1.4, "world"),
    (-20, -4, -82, -76, 8, 1.2, "world"), (5, 12, -80, -75, 6, 0.7, "world"),
]


def gen_tracks():
    tracks = []
    for la0, la1, lo0, lo1, n, step, scope in REGIONS:
        made = tries = 0
        while made < n and tries < n * 60:
            tries += 1
            p = (random.uniform(la0, la1), random.uniform(lo0, lo1))
            if not at_sea(LAND50, *p, buf=0.25):
                continue
            path, hdg = [p], random.uniform(0, 360)
            for _ in range(5):
                for _try in range(14):
                    h = hdg + random.uniform(-55, 55)
                    q = (p[0] + step * math.cos(math.radians(h)), p[1] + step * math.sin(math.radians(h)) / max(0.25, math.cos(math.radians(p[0]))))
                    if abs(q[0]) < 75 and -179 < q[1] < 179 and seg_ok(LAND50, p, q, step_km=8, buf=0.2):
                        path.append(q); p, hdg = q, h
                        break
            if len(path) >= 3:
                tracks.append(dict(scope=scope, path=[[round(b, 3), round(a, 3)] for a, b in path]))
                made += 1
    print(f"generated {len(tracks)} Europe/World tracks (all segments at sea, ~20 km from coast)")
    return tracks


# ------------------------------------------------------------------ stations + interference
def ecef_to_ll(x, y, z):
    a, e2 = 6378137.0, 6.69437999014e-3
    lon = math.atan2(y, x); p = math.hypot(x, y); lat = math.atan2(z, p * (1 - e2))
    for _ in range(5):
        n = a / math.sqrt(1 - e2 * math.sin(lat) ** 2); lat = math.atan2(z + e2 * n * math.sin(lat), p)
    return math.degrees(lat), math.degrees(lon)


def stations():
    epn = json.load(open("data/stations/epn_official_xyz.json"))["stations"]
    out = [dict(id=c, net="EUREF", ll=[round(v, 4) for v in ecef_to_ll(*xyz)[::-1]]) for c, xyz in epn.items()]
    seen = {s["id"] for s in out}
    for s in json.load(open(GEO / "igs_stations.json")):
        if s["id"][:4] not in seen:
            out.append(dict(id=s["id"][:4], net="IGS", ll=[s["lon"], s["lat"]]))
    print(f"stations: {sum(s['net'] == 'EUREF' for s in out)} EUREF + {sum(s['net'] == 'IGS' for s in out)} IGS")
    return out


def hexes(df, min_total=5):
    cells = []
    for r in df.itertuples():
        b = [[round(lo, 3), round(la, 3)] for la, lo in h3.cell_to_boundary(r.hex)]
        if max(p[0] for p in b) - min(p[0] for p in b) > 180:
            continue
        la, lo = h3.cell_to_latlng(r.hex)
        cells.append(dict(c=[round(lo, 3), round(la, 3)], b=b, lvl=r.level))
    return cells


def world_interference():
    files = sorted(glob.glob("data/adsb/gpsjam_2026-*.csv"))[-7:]
    frames = []
    for f in files:
        d = pd.read_csv(f)
        d["total"] = d.count_good_aircraft + d.count_bad_aircraft
        d = d[d.total >= 5]
        d["frac"] = d.count_bad_aircraft / d.total
        frames.append(d[["hex", "frac"]])
    allf = pd.concat(frames)
    agg = allf.groupby("hex").frac.agg(["mean", "count"]).reset_index()
    bad = agg[(agg["count"] >= 3) & (agg["mean"] > 0.02)].copy()
    bad["level"] = np.where(bad["mean"] > 0.10, "high", "medium")
    print(f"world interference: {len(bad)} cells persistent over {len(files)} days ({files[0][-14:-4]} .. {files[-1][-14:-4]}), {int((bad.level == 'high').sum())} high")
    return hexes(bad), f"{files[0][-14:-4]} to {files[-1][-14:-4]}", bad


PLACES = {"Gulf of Finland": (60.0, 27.5), "Kaliningrad": (54.8, 20.0), "Baltic states": (57.0, 25.0), "Black Sea": (44.0, 34.0),
          "Ukraine": (48.5, 35.0), "Caucasus": (42.0, 44.5), "Eastern Mediterranean": (34.5, 33.5), "Israel / Lebanon": (32.8, 35.3),
          "Syria / Iraq": (34.5, 40.5), "Persian Gulf": (26.5, 52.5), "Red Sea": (18.5, 39.5), "Libya": (32.0, 16.0),
          "Arctic / Murmansk": (69.0, 33.0), "Myanmar": (20.5, 96.0), "Korea": (37.6, 126.8), "Sudan": (15.5, 32.5), "Iran": (32.0, 53.0),
          "Moscow region": (55.7, 37.6), "Volga region": (54.5, 49.0), "Central Russia": (59.0, 48.0), "Siberia": (55.0, 85.0),
          "Irkutsk / Baikal": (52.3, 104.3), "India / Pakistan border": (31.5, 74.0), "Ethiopia": (9.0, 38.7), "Caspian Sea": (43.5, 51.0),
          "Moldova / Romania": (47.0, 28.0), "Kaliningrad / Lithuania": (54.9, 22.2), "Myanmar coast": (16.3, 97.4),
          "US–Mexico border": (30.0, -103.0), "Northern Mexico": (25.6, -107.7), "Colombia": (4.5, -74.5), "Peru (Andes)": (-13.5, -72.0),
          "Northern Canada": (62.8, -111.3), "Caribbean": (20.0, -82.7), "West Africa": (8.0, -2.0), "Horn of Africa": (9.0, 42.0),
          "South China Sea": (15.0, 114.0), "Australia": (-25.0, 134.0), "Kuwait / southern Iraq": (29.5, 47.8),
          "Thailand–Cambodia border": (13.5, 103.0), "Java (Indonesia)": (-7.5, 110.5)}

CONTINENTS = {"North America": (12, 75, -170, -50), "South America": (-56, 12, -82, -34), "Africa": (-35, 37, -18, 52),
              "East Asia": (0, 55, 95, 150), "Oceania": (-48, 0, 110, 180)}


def focus(st, bad, tracks, E):
    """Keep only the main stations and ships around real conflict hotspots."""
    hi = bad[bad.level == "high"].copy()
    hi["par"] = [h3.cell_to_parent(h, 1) for h in hi.hex]
    ll = np.array([h3.cell_to_latlng(h) for h in hi.hex])
    hi["lat"], hi["lon"] = ll[:, 0], ll[:, 1]
    g = hi.groupby("par").agg(lat=("lat", "mean"), lon=("lon", "mean"), n=("hex", "size")).reset_index()
    g = g[g.n >= 6].sort_values("n", ascending=False)
    regions = []
    for r in g.itertuples():                      # merge parents closer than 600 km
        c = (r.lat, r.lon)
        m = next((x for x in regions if km(c, x["c"]) < 600), None)
        if m: m["n"] += int(r.n)
        else: regions.append(dict(c=c, n=int(r.n)))
    regions = sorted(regions, key=lambda x: -x["n"])[:14]
    # plus the strongest (smaller) hotspots on every other continent, so the map is not Eurasia-only
    allc = bad.copy()
    allc["par"] = [h3.cell_to_parent(h, 1) for h in allc.hex]
    ll2 = np.array([h3.cell_to_latlng(h) for h in allc.hex]); allc["lat"], allc["lon"] = ll2[:, 0], ll2[:, 1]
    ga = allc.groupby("par").agg(lat=("lat", "mean"), lon=("lon", "mean"), n=("hex", "size")).reset_index().sort_values("n", ascending=False)
    inbox = lambda c, b: b[0] <= c[0] <= b[1] and b[2] <= c[1] <= b[3]
    for cname, box in CONTINENTS.items():
        have = sum(inbox(x["c"], box) for x in regions)
        for r in ga.itertuples():
            c = (r.lat, r.lon)
            if have >= 3 or r.n < 2: break
            if inbox(c, box) and all(km(c, x["c"]) > 500 for x in regions):
                regions.append(dict(c=c, n=int(r.n), minor=True)); have += 1
    for x in regions:
        nm = min(PLACES, key=lambda k: km(x["c"], PLACES[k]))
        x["name"] = nm if km(x["c"], PLACES[nm]) < 450 else "Interference hotspot"
    ours = {s.id[:4] for s in ST.CLUSTER}
    keep = {s["id"] for s in st if s["id"] in ours}
    for x in regions:
        near = sorted((km(x["c"], (s["ll"][1], s["ll"][0])), s["id"]) for s in st if s["id"] not in keep)
        keep |= {i for d, i in near[:4 if not x.get("minor") else 3] if d < 900}
    # backbone: 5 well-spread stations per continent (farthest-point sampling)
    for cname, box in CONTINENTS.items():
        cand = [s for s in st if inbox((s["ll"][1], s["ll"][0]), box)]
        pick = [s for s in cand if s["id"] in keep]
        target = len(pick) + 5
        while cand and len(pick) < min(target, len(cand)):
            far = max((s for s in cand if s not in pick), key=lambda s: min([km((s["ll"][1], s["ll"][0]), (q["ll"][1], q["ll"][0])) for q in pick] or [1e9]), default=None)
            if far is None: break
            pick.append(far); keep.add(far["id"])
    main_st = [s for s in st if s["id"] in keep]
    bal = lambda p: 53.0 <= p[1] <= 66.5 and 9.0 <= p[0] <= 31.5
    per, out_tr = {}, []
    for t in tracks:
        p0 = (t["path"][0][1], t["path"][0][0])
        if bal(t["path"][0]):
            continue
        k = min(range(len(regions)), key=lambda i: km(p0, regions[i]["c"]))
        if km(p0, regions[k]["c"]) < (1500 if regions[k].get("minor") else 900) and per.get(k, 0) < (4 if regions[k].get("minor") else 5):
            per[k] = per.get(k, 0) + 1; out_tr.append(t)
    print(f"focus: {len(regions)} conflict hotspots -> {len(main_st)} main stations (of {len(st)}), {len(out_tr)} ships (of {len(tracks)})")
    for x in regions:
        print(f"   {x['name']:24s} {x['n']:4d} high cells  at {x['c'][0]:.1f}, {x['c'][1]:.1f}")
    return main_st, out_tr, [dict(name=x["name"], c=[round(x["c"][1], 2), round(x["c"][0], 2)], n=x["n"], minor=bool(x.get("minor"))) for x in regions]


def main():
    E, cov = scenario()
    print("checking Baltic lanes against the 10 m coastline:")
    ok = all(check_path(n, p) for n, p in LANES.items())
    print(f"   all lanes at sea: {ok}")
    F = featured(E)
    tracks = gen_tracks()
    st = stations()
    wcells, wdates, wbad = world_interference()
    st, tracks, regions = focus(st, wbad, tracks, E)
    bcells = hexes(cov[cov.level != "low"])
    data = dict(
        emitter=[E[1], E[0]], zone_km=F["zone_km"], locate_err_km=32,
        lanes={k: [[b, a] for a, b in v] for k, v in LANES.items()},
        featured=dict(lane=[[b, a] for a, b in F["lane"]], without=[[round(b, 4), round(a, 4)] for a, b in F["without"]],
                      grounded=[F["grounded"][1], F["grounded"][0]] if F["grounded"] else None,
                      with_=[[round(b, 4), round(a, 4)] for a, b in F["with_"]], warn=[F["warn"][1], F["warn"][0]], rejoin=[F["rejoin"][1], F["rejoin"][0]]),
        tracks=tracks, stations=st, regions=regions, baltic_cells=bcells, world_cells=wcells,
        sources=dict(baltic_cells="GPSJAM aircraft integrity, 14 Oct 2024", world_cells=f"GPSJAM aircraft integrity, {wdates} (persistent cells)",
                     stations="EUREF EPN official coordinates + IGS network", coast="Natural Earth land 1:10m / 1:50m"),
    )
    OUT.write_text(json.dumps(data, separators=(",", ":")))
    print(f"wrote {OUT} ({OUT.stat().st_size / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
