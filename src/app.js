import maplibregl from 'maplibre-gl';
import { MapboxOverlay } from '@deck.gl/mapbox';
import { ScatterplotLayer, ArcLayer, TextLayer, PolygonLayer, IconLayer, PathLayer } from '@deck.gl/layers';

/* =========================================================
   GNSS INTEGRITY WATCH — interference explorer (deck.gl + MapLibre)
   Baltic scenario built on real data (public/map_data.json, made by
   detector/experiments/build_map_data.py):
     - emitter = real aircraft-layer cluster off the Gulf of Gdansk (14 Oct 2024)
     - stations = official EUREF EPN + IGS network
     - ships on shipping lanes checked against the Natural Earth coastline
     - WITHOUT: autopilot trusts the spoofed fix -> true track drifts to the coast
     - WITH: Tier 1 + 4 locate & warn (PREVENT), Tier 2 flags ships inside (DETECT),
             Tier 3 fallback navigation keeps them on course (SOLVE)
   ========================================================= */

const BASE = import.meta.env.BASE_URL;
let D = null; // map data

/* ---------- geometry helpers ([lon, lat]) ---------- */
const R_E = 6371;
const rad = (d) => (d * Math.PI) / 180;
function km(a, b) {
  const dlat = rad(b[1] - a[1]), dlon = rad(b[0] - a[0]);
  const h = Math.sin(dlat / 2) ** 2 + Math.cos(rad(a[1])) * Math.cos(rad(b[1])) * Math.sin(dlon / 2) ** 2;
  return 2 * R_E * Math.asin(Math.sqrt(h));
}
function bearing(a, b) { // degrees clockwise from north
  const dx = (b[0] - a[0]) * Math.cos(rad((a[1] + b[1]) / 2)), dy = b[1] - a[1];
  return (Math.atan2(dx, dy) * 180) / Math.PI;
}
function polyline(pts) {
  const cum = [0];
  for (let i = 1; i < pts.length; i++) cum.push(cum[i - 1] + km(pts[i - 1], pts[i]));
  return { pts, cum, len: cum[cum.length - 1] };
}
function along(pl, d) { // position + heading at distance d (km)
  d = Math.max(0, Math.min(pl.len, d));
  let i = 1;
  while (i < pl.pts.length - 1 && pl.cum[i] < d) i++;
  const a = pl.pts[i - 1], b = pl.pts[i], seg = pl.cum[i] - pl.cum[i - 1] || 1e-9, f = (d - pl.cum[i - 1]) / seg;
  return { p: [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f], hdg: bearing(a, b) };
}
function slice(pl, d) { // polyline points up to distance d
  const out = [];
  for (let i = 0; i < pl.pts.length && pl.cum[i] <= d; i++) out.push(pl.pts[i]);
  out.push(along(pl, d).p);
  return out;
}
const north = (p, offKm) => [p[0], p[1] + offKm / 111];

/* ---------- ship icons (top view, bow up) ---------- */
const svg = (body) => 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">${body}</svg>`);
const ICON_SHIP = { url: svg('<path d="M32 2C41 13 43 22 43 31V57Q43 62 38 62H26Q21 62 21 57V31C21 22 23 13 32 2Z" fill="#fff"/><rect x="25" y="38" width="14" height="13" rx="2" fill="#fff" fill-opacity=".55"/>'), width: 64, height: 64, anchorY: 32, mask: true };
const ICON_GHOST = { url: svg('<path d="M32 4C40 14 41.5 22 41.5 31V57Q41.5 60.5 38 60.5H26Q22.5 60.5 22.5 57V31C22.5 22 24 14 32 4Z" fill="none" stroke="#fff" stroke-width="3.5" stroke-dasharray="6 4"/>'), width: 64, height: 64, anchorY: 32, mask: true };

/* ---------- colours ---------- */
const C = { ship: [226, 233, 243], warn: [243, 178, 60], spoof: [255, 90, 95], ok: [69, 230, 160], station: [69, 230, 160], stationOff: [120, 134, 158], flow: [57, 225, 255] };

/* ---------- state ---------- */
let systemOn = true, mode = 'ships', scale = 'baltic', playing = true, timeT = 0, compare = false;
const VIEWS = {
  baltic: { center: [19.2, 55.75], zoom: 5.9, pitch: 28, bearing: 0 },
  europe: { center: [14.0, 50.5], zoom: 3.3, pitch: 12, bearing: 0 },
  world: { center: [25.0, 25.0], zoom: 1.35, pitch: 0, bearing: 0 },
};
const EMIT_ON = 0.06;      // emitter switches on (timeline fraction)
const FEAT_KM = 330;       // distance the featured ship covers over the timeline

/* ---------- map ---------- */
const map = new maplibregl.Map({ container: 'map', style: 'https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json', ...VIEWS.baltic, antialias: true, attributionControl: { compact: true } });
map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), 'bottom-right');
const overlay = new MapboxOverlay({ interleaved: true, layers: [] });
map.addControl(overlay);

map.on('load', () => {
  // lift the land/sea contrast so ships clearly sit on water
  for (const l of map.getStyle().layers) {
    try {
      if (l.type === 'background') map.setPaintProperty(l.id, 'background-color', '#1a2130');
      else if (l.type === 'fill' && /water/.test(l.id)) map.setPaintProperty(l.id, 'fill-color', '#0b2742');
      else if (l.type === 'fill' && /landcover|park|landuse/.test(l.id)) map.setPaintProperty(l.id, 'fill-opacity', 0.35);
    } catch (e) { /* layer without that property */ }
  }
});

/* ---------- data + ships ---------- */
let SHIPS = [], FEAT = null, WORLD_HOT = null;
fetch(`${BASE}map_data.json`).then((r) => r.json()).then((d) => {
  D = d;
  // Baltic lane traffic: a few ships per lane, both directions
  Object.entries(d.lanes).forEach(([name, pts], li) => {
    const pl = polyline(pts);
    const n = Math.max(2, Math.min(4, Math.round(pl.len / 120)));
    for (let k = 0; k < n; k++) SHIPS.push({ pl, s: Math.random() * pl.len * 2, v: 5 + Math.random() * 3, scope: 'baltic', name });
  });
  d.tracks.forEach((t) => { const pl = polyline(t.path); SHIPS.push({ pl, s: Math.random() * pl.len * 2, v: t.scope === 'world' ? 70 : 28, scope: t.scope }); });
  const f = d.featured;
  FEAT = { withPl: polyline(f.with_), woPl: polyline(f.without), lanePl: polyline(f.lane), grounded: f.grounded };
  FEAT.warnD = FEAT.withPl.cum[f.with_.findIndex((p) => p[0] === f.warn[0] && p[1] === f.warn[1])] || 36;
  // spatial hash of persistent world interference (1 deg grid) for 'ship in a hotspot'
  WORLD_HOT = new Map();
  d.world_cells.forEach((c) => { const k = `${Math.floor(c.c[0])},${Math.floor(c.c[1])}`; if (!WORLD_HOT.has(k)) WORLD_HOT.set(k, []); WORLD_HOT.get(k).push(c); });
  document.getElementById('loading').classList.add('done');
  updateStatus();
  requestAnimationFrame(frame);
});

function inWorldHotspot(p) {
  for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) {
    const cells = WORLD_HOT.get(`${Math.floor(p[0]) + dx},${Math.floor(p[1]) + dy}`);
    if (cells) for (const c of cells) if (c.lvl === 'high' && km(p, c.c) < 45) return true;
  }
  return false;
}

/* ---------- scenario state for the current time ---------- */
function scenarioState() {
  const emitOn = timeT > EMIT_ON;
  const I = emitOn ? Math.min(1, (timeT - EMIT_ON) / 0.05) : 0; // ramp-in
  const d = timeT * FEAT_KM;
  const w = along(FEAT.withPl, d);
  const woD = Math.min(d, FEAT.woPl.len);
  const wo = along(FEAT.woPl, woD);
  const aground = d >= FEAT.woPl.len;
  const ghost = along(FEAT.lanePl, woD); // where the crew THINKS they are (on the lane)
  const warned = emitOn && d >= FEAT.warnD;
  const E = D.emitter;
  const inZone = km(wo.p, E) < D.zone_km;
  const offKm = km(wo.p, ghost.p);
  return { emitOn, I, d, w, wo, woD, aground, ghost, warned, inZone, offKm };
}

/* ---------- layers ---------- */
function buildLayers(t) {
  if (!D) return [];
  const S = scenarioState();
  const z = map.getZoom();
  const baltic = z >= 4.6;
  const E = D.emitter;
  const shipPx = z >= 5 ? 22 : z >= 3 ? 12 : 8;
  const layers = [];

  /* interference cells (real aircraft data) — part of what the platform shows */
  const cells = baltic ? (S.emitOn ? D.baltic_cells : []) : D.world_cells;
  if (systemOn && cells.length) {
    const a = mode === 'heat' ? 1.0 : baltic ? 0.32 : 0.6;
    layers.push(new PolygonLayer({
      id: 'cells', data: cells, getPolygon: (c) => c.b, filled: true, stroked: !baltic ? false : true,
      getFillColor: (c) => (c.lvl === 'high' ? [255, 90, 95, 120 * a] : [243, 178, 60, 95 * a]), getLineColor: [255, 255, 255, 25], lineWidthMinPixels: 0.5,
      opacity: baltic ? S.I : 1, updateTriggers: { getFillColor: [mode] },
    }));
  }
  /* world attack spots pulse (Europe / World) */
  if (!baltic) {
    const pulse = 0.5 + 0.5 * Math.sin(t * 2.2);
    const hot = D.world_cells.filter((c, i) => c.lvl === 'high' && i % 3 === 0);
    layers.push(new ScatterplotLayer({
      id: 'attack-pulse', data: hot, getPosition: (c) => c.c, stroked: true, filled: false,
      getLineColor: systemOn ? [255, 90, 95, 160 * (1 - pulse * 0.6)] : [255, 90, 95, 50], lineWidthMinPixels: 1,
      getRadius: 12000 + pulse * 26000, radiusUnits: 'meters', updateTriggers: { getLineColor: [systemOn, Math.round(pulse * 20)], getRadius: Math.round(pulse * 20) },
    }));
  }

  /* Baltic scenario: zone, located emitter, interference noise */
  if (baltic && S.emitOn) {
    if (systemOn) {
      const pulse = 0.5 + 0.5 * Math.sin(t * 2.5);
      layers.push(new ScatterplotLayer({ id: 'zone', data: [{ p: E }], getPosition: (o) => o.p, getRadius: D.zone_km * 1000, radiusUnits: 'meters', filled: true, stroked: true, getFillColor: [255, 90, 95, 38 * S.I], getLineColor: [255, 90, 95, 200 * S.I], lineWidthMinPixels: 2 }));
      layers.push(new ScatterplotLayer({ id: 'locate', data: [{ p: E }], getPosition: (o) => o.p, getRadius: D.locate_err_km * 1000, radiusUnits: 'meters', filled: false, stroked: true, getLineColor: [243, 178, 60, 230 * S.I], lineWidthMinPixels: 1.5 }));
      layers.push(new ScatterplotLayer({ id: 'emit-ring', data: [{ p: E }], getPosition: (o) => o.p, getRadius: 6000 + pulse * 26000, radiusUnits: 'meters', filled: false, stroked: true, getLineColor: [243, 178, 60, 220 * (1 - pulse * 0.7)], lineWidthMinPixels: 2, updateTriggers: { getRadius: Math.round(pulse * 30) } }));
      layers.push(new ScatterplotLayer({ id: 'emit-core', data: [{ p: E }], getPosition: (o) => o.p, getRadius: 4500, radiusUnits: 'meters', radiusMinPixels: 5, getFillColor: [243, 178, 60] }));
    } else {
      const noise = [];
      for (let i = 0; i < 90; i++) { const a = i * 2.39 + t * 0.4, r = (8 + (i % 12) * 5) * (0.7 + 0.3 * Math.sin(i + t)); noise.push({ p: [E[0] + (Math.cos(a) * r) / 64, E[1] + (Math.sin(a) * r) / 111] }); }
      layers.push(new ScatterplotLayer({ id: 'noise', data: noise, getPosition: (o) => o.p, getRadius: 1800, radiusUnits: 'meters', radiusMinPixels: 1.5, getFillColor: [255, 90, 95, 110 * S.I], updateTriggers: { getPosition: t } }));
    }
  }

  /* signal mode: multi-station localisation arcs */
  if (mode === 'signal' && baltic && systemOn && S.emitOn) {
    const near = D.stations.filter((s) => km(s.ll, E) < 650);
    layers.push(new ArcLayer({ id: 'arcs', data: near, getSourcePosition: (s) => s.ll, getTargetPosition: () => E, getSourceColor: [...C.flow, 170], getTargetColor: [243, 178, 60, 220], getWidth: 1.6, getHeight: 0.35 }));
  }

  /* stations */
  layers.push(new ScatterplotLayer({
    id: 'stations', data: D.stations, getPosition: (s) => s.ll,
    getRadius: baltic ? 4200 : 9000, radiusUnits: 'meters', radiusMinPixels: baltic ? 3.5 : 1.8, radiusMaxPixels: 9,
    getFillColor: (s) => { if (!systemOn) return [...C.stationOff, 200]; if (baltic && S.emitOn && km(s.ll, E) < 260) return C.warn; return s.net === 'IGS' ? [77, 140, 255] : C.station; },
    stroked: true, getLineColor: [8, 16, 28], lineWidthMinPixels: 0.6, updateTriggers: { getFillColor: [systemOn, baltic, S.emitOn] },
  }));

  /* compare lines + featured trails (Baltic only) */
  if (baltic) {
    const lines = [];
    if (compare) {
      lines.push({ path: FEAT.withPl.pts, c: [...C.ok, 230], w: 4 });
      lines.push({ path: FEAT.woPl.pts, c: [...C.spoof, 230], w: 4 });
      lines.push({ path: slice(FEAT.lanePl, FEAT.woPl.len), c: [255, 255, 255, 70], w: 2 });
    } else if (systemOn) {
      lines.push({ path: slice(FEAT.withPl, S.d), c: [...(S.warned ? C.ok : C.ship), 200], w: 3 });
      if (S.warned) lines.push({ path: FEAT.withPl.pts.filter((_, i) => FEAT.withPl.cum[i] >= S.d), c: [...C.ok, 70], w: 2 });
    } else {
      lines.push({ path: slice(FEAT.woPl, S.woD), c: [...C.spoof, 220], w: 3 });
      if (S.inZone || S.aground) lines.push({ path: slice(FEAT.lanePl, S.woD), c: [255, 255, 255, 60], w: 2 });
    }
    layers.push(new PathLayer({ id: 'feat-lines', data: lines, getPath: (o) => o.path, getColor: (o) => o.c, getWidth: (o) => o.w, widthUnits: 'pixels', capRounded: true, jointRounded: true }));
  }

  /* ships */
  const ships = [], ghosts = [];
  const off = S.emitOn ? Math.min(15, (timeT - EMIT_ON) * 120) : 0;
  for (const sh of SHIPS) {
    const L = sh.pl.len, ss = ((sh.s % (2 * L)) + 2 * L) % (2 * L), fwd = ss < L, a = along(sh.pl, fwd ? ss : 2 * L - ss);
    const hdg = fwd ? a.hdg : a.hdg + 180;
    let col = C.ship;
    if (baltic && S.emitOn && km(a.p, E) < D.zone_km) {
      col = systemOn ? C.warn : C.spoof;
      if (!systemOn) ghosts.push({ p: north(a.p, off), hdg, col: C.spoof });
    } else if (!baltic && sh.scope !== 'baltic' && inWorldHotspot(a.p)) {
      col = systemOn ? C.warn : C.spoof;
    }
    ships.push({ p: a.p, hdg, col, size: shipPx });
  }
  /* featured cargo ship(s) */
  if (baltic) {
    if (compare || systemOn) ships.push({ p: S.w.p, hdg: S.w.hdg, col: S.warned ? C.ok : C.ship, size: shipPx * 1.7, feat: 'with' });
    if (compare || !systemOn) {
      ships.push({ p: S.wo.p, hdg: S.wo.hdg, col: S.inZone || S.aground ? C.spoof : C.ship, size: shipPx * 1.7, feat: 'without' });
      if ((S.inZone || S.aground) && !compare) ghosts.push({ p: S.ghost.p, hdg: S.ghost.hdg, col: [255, 255, 255], size: shipPx * 1.7 });
    }
  }
  if (mode !== 'heat' || !baltic) {
    layers.push(new IconLayer({ id: 'ghosts', data: ghosts, getPosition: (o) => o.p, getIcon: () => ICON_GHOST, getSize: (o) => o.size || shipPx, sizeUnits: 'pixels', getAngle: (o) => -o.hdg, getColor: (o) => [...o.col, 210], billboard: false }));
    layers.push(new IconLayer({ id: 'ships', data: ships, getPosition: (o) => o.p, getIcon: () => ICON_SHIP, getSize: (o) => o.size, sizeUnits: 'pixels', getAngle: (o) => -o.hdg, getColor: (o) => [...o.col, 255], billboard: false }));
  }

  /* labels */
  const labs = [];
  if (baltic) {
    const zl = [E[0] + (D.zone_km + 6) / 64, E[1] + 0.12];
    if (systemOn && S.emitOn) labs.push({ p: zl, t: 'SPOOFING EMITTER · LOCATED ±32 km', c: C.warn, a: 'start' });
    if (!systemOn && S.emitOn) labs.push({ p: zl, t: 'INTERFERENCE · SOURCE UNKNOWN', c: C.spoof, a: 'start' });
    if (compare || systemOn) labs.push({ p: S.w.p, t: S.warned ? 'CARGO SHIP · WARNED → REROUTED' : 'CARGO SHIP → KIEL', c: S.warned ? C.ok : C.ship, dy: -30 });
    if (compare || !systemOn) labs.push({ p: S.wo.p, t: S.aground ? 'AGROUND · 22 km OFF COURSE' : S.inZone ? `SPOOFED · ${S.offKm.toFixed(0)} km OFF COURSE` : 'CARGO SHIP → KIEL', c: S.inZone || S.aground ? C.spoof : C.ship, dy: 30 });
    if (!systemOn && !compare && (S.inZone || S.aground)) labs.push({ p: S.ghost.p, t: 'WHAT THE CREW SEES', c: [220, 225, 235], dy: -28 });
    if (systemOn && S.emitOn && !compare) {
      const flagged = ships.find((o) => !o.feat && o.col === C.warn);
      if (flagged) labs.push({ p: flagged.p, t: 'GPS ≠ GALILEO → FLAGGED · FALLBACK NAV', c: C.warn, a: 'end', dx: -16 });
    }
    if (compare) {
      labs.push({ p: FEAT.woPl.pts[FEAT.woPl.pts.length - 1], t: 'WITHOUT: RUNS AGROUND NEAR GDYNIA', c: C.spoof, a: 'end', dx: -18 });
      const apex = FEAT.withPl.pts.reduce((m, p) => (p[1] > m[1] && km(p, E) < D.zone_km + 40 ? p : m), [0, -90]);
      labs.push({ p: apex, t: 'WITH: WARNED, REROUTED, SAFE', c: C.ok, dy: -22 });
    }
  }
  layers.push(new TextLayer({
    id: 'labels', data: labs, getPosition: (o) => o.p, getText: (o) => o.t, getColor: (o) => [...o.c, 255], getSize: 12,
    getPixelOffset: (o) => [o.dx || 0, o.dy || 0], getTextAnchor: (o) => o.a || 'middle', fontFamily: 'IBM Plex Mono, monospace', fontWeight: 600, background: true,
    getBackgroundColor: [8, 14, 26, 215], backgroundPadding: [6, 3], characterSet: 'auto',
  }));
  return layers;
}

/* ---------- animation ---------- */
let t = 0, last = performance.now();
function frame(now) {
  const dt = Math.min(0.05, (now - last) / 1000); last = now; t += dt;
  if (playing) { timeT += dt / 45; if (timeT >= 1) { timeT = 1; playing = false; playBtn.textContent = '▶'; } bar.value = Math.round(timeT * 1000); }
  for (const sh of SHIPS) sh.s += sh.v * dt;
  const mins = Math.floor(timeT * 120), hh = 14 + Math.floor(mins / 60), mm = mins % 60;
  clock.textContent = `${String(hh).padStart(2, '0')}:${String(mm).padStart(2, '0')} UTC`;
  clock.classList.toggle('hot', timeT > EMIT_ON);
  overlay.setProps({ layers: buildLayers(t) });
  tickStatus();
  requestAnimationFrame(frame);
}

/* ---------- UI ---------- */
const $ = (id) => document.getElementById(id);
const track = $('track'), labOn = $('labOn'), labOff = $('labOff');
$('switch').addEventListener('click', () => { systemOn = !systemOn; track.classList.toggle('on', systemOn); labOn.classList.toggle('hot', systemOn); labOff.classList.toggle('hot', !systemOn); updateStatus(); });
const modeSeg = $('modeSeg');
modeSeg.addEventListener('click', (e) => { const b = e.target.closest('button'); if (!b) return; mode = b.dataset.mode; [...modeSeg.children].forEach((x) => x.classList.toggle('on', x === b)); });
const scaleSeg = $('scaleSeg'), cmpBtn = $('cmpBtn');
scaleSeg.addEventListener('click', (e) => {
  const b = e.target.closest('button'); if (!b) return; scale = b.dataset.scale;
  [...scaleSeg.children].forEach((x) => x.classList.toggle('on', x === b));
  map.flyTo({ ...VIEWS[scale], duration: 2200, essential: true });
  cmpBtn.style.display = scale === 'baltic' ? '' : 'none';
  if (scale !== 'baltic' && compare) setCompare(false);
  updateStatus();
});
function setCompare(on) { compare = on; cmpBtn.classList.toggle('on', on); if (on) { timeT = 1; playing = false; playBtn.textContent = '▶'; bar.value = 1000; } updateStatus(); }
cmpBtn.addEventListener('click', () => setCompare(!compare));
const playBtn = $('play'), bar = $('bar'), clock = $('clock');
playBtn.addEventListener('click', () => { if (timeT >= 1) timeT = 0; playing = !playing; playBtn.textContent = playing ? '⏸' : '▶'; });
bar.addEventListener('input', () => { timeT = bar.value / 1000; playing = false; playBtn.textContent = '▶'; updateStatus(); });

/* ---------- status panel ---------- */
const statusEl = $('status'), sK = $('sKick'), sT = $('sTitle'), sB = $('sBody'), steps = $('steps');
function setSteps(n) { // 0 none, 1..3 active step
  steps.hidden = !(systemOn && scale === 'baltic' && !compare);
  [...steps.children].forEach((el, i) => { el.classList.toggle('done', i + 1 < n); el.classList.toggle('active', i + 1 === n); });
}
function say(ok, kick, title, body) { statusEl.classList.toggle('ok', ok); sK.textContent = kick; sT.textContent = title; sB.textContent = body; }
let _key = '';
function tickStatus() { if (!D) return; const S = scenarioState(); const k = [scale, systemOn, compare, S.emitOn, S.warned, S.inZone, S.aground, timeT > 0.55].join(); if (k !== _key) { _key = k; updateStatus(); } }
function updateStatus() {
  if (!D) return;
  const nE = D.stations.filter((s) => s.net === 'EUREF').length, nI = D.stations.length - nE, nC = D.world_cells.length;
  if (scale !== 'baltic') {
    setSteps(0);
    if (scale === 'europe') return systemOn
      ? say(true, 'System active', 'Europe in one picture', `${nE} official EUREF stations feed one view. ${nC} real interference areas reported by aircraft this week — ships heading into them are warned (amber).`)
      : say(false, 'No integrity layer', 'Scattered national reports', 'The stations exist, but nobody watches them for interference. Ships sail into jammed and spoofed areas unaware (red).');
    return systemOn
      ? say(true, 'System active', 'One pipeline, any network', `${nE + nI} reference stations worldwide (EUREF + IGS). Add a region by adding stations, not software.`)
      : say(false, 'No integrity layer', 'Blind spots everywhere', 'Interference hotspots on every continent, with no shared picture and no warning to ships.');
  }
  if (compare) { setSteps(0); return say(true, 'Comparison', 'Same ship, same attack', `Red: without the platform the autopilot trusts the fake position and the ship runs aground near Gdynia, ${FEAT ? Math.round(FEAT.woPl.len) : 180} km after Klaipėda. Green: with it, the ship is warned 45 km before the zone and steers around it.`); }
  const S = scenarioState();
  if (!S.emitOn) { setSteps(0); return say(true, systemOn ? 'System active' : 'No integrity layer', 'Normal Baltic traffic', 'A cargo ship leaves Klaipėda for Kiel. Press play to start the interference event (real emitter location, aircraft data 14 Oct 2024).'); }
  if (systemOn) {
    if (!S.warned) { setSteps(1); return say(true, '① Prevent', 'Emitter located', 'Reference stations (Tier 1) and aircraft reports (Tier 4) locate a spoofing emitter off the Gulf of Gdańsk to ±32 km. A warning zone goes out to every ship.'); }
    if (timeT < 0.55) { setSteps(2); return say(true, '② Detect', 'Ships inside are flagged', 'Ships already in the zone see their GPS and Galileo fixes disagree (Tier 2) — flagged within 30 s. The cargo ship got the warning 45 km out and is rerouting.'); }
    setSteps(3); return say(true, '③ Solve', 'Everyone stays on course', 'Flagged ships navigate on gyro, speed log and radar (Tier 3) until clear. The cargo ship passes north of the zone and rejoins its lane — no delay worth mentioning.');
  }
  if (S.aground) return say(false, 'No integrity layer', 'Aground near Gdynia', 'The autopilot followed the fake position for 100 km. The real ship ended 22 km off course on the Polish coast near Władysławowo — with no alarm on the bridge.');
  if (S.inZone) return say(false, 'No integrity layer', 'Pulled off course — crew sees nothing', `On screen (dashed) the ship is on its lane. In reality it is ${S.offKm.toFixed(0)} km south and drifting toward the coast near Gdynia.`);
  return say(false, 'No integrity layer', 'Interference — nobody knows', 'A spoofing emitter is active off the Gulf of Gdańsk. No one has located it and no warning goes out; the cargo ship sails straight in.');
}
cmpBtn.style.display = '';

/* ---------- deep links for demos: ?scale=europe&sys=0&t=0.4&cmp=1&mode=signal ---------- */
(() => {
  const q = new URLSearchParams(location.search);
  if (q.has('sys') && q.get('sys') === '0') $('switch').click();
  if (q.has('mode')) modeSeg.querySelector(`[data-mode="${q.get('mode')}"]`)?.click();
  if (q.has('scale') && q.get('scale') !== 'baltic') { const b = scaleSeg.querySelector(`[data-scale="${q.get('scale')}"]`); if (b) { scale = b.dataset.scale; [...scaleSeg.children].forEach((x) => x.classList.toggle('on', x === b)); map.jumpTo(VIEWS[scale]); cmpBtn.style.display = 'none'; } }
  if (q.has('t')) { timeT = Math.max(0, Math.min(1, parseFloat(q.get('t')) || 0)); playing = false; playBtn.textContent = '▶'; bar.value = Math.round(timeT * 1000); }
  if (q.get('cmp') === '1') setCompare(true);
})();
