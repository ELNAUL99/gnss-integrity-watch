import maplibregl from 'maplibre-gl';
import { MapboxOverlay } from '@deck.gl/mapbox';
import { ScatterplotLayer, ArcLayer, TextLayer, PolygonLayer, IconLayer, PathLayer } from '@deck.gl/layers';

/* =========================================================
   GNSS INTEGRITY WATCH — interference explorer (deck.gl + MapLibre)
   Real data (public/map_data.json, built by detector/experiments/build_map_data.py):
     emitter = aircraft-layer cluster off the Gulf of Gdansk (14 Oct 2024),
     main EUREF/IGS stations around real interference hotspots (GPSJAM),
     shipping lanes checked against the Natural Earth coastline.
   Simulated: ship traffic and the attack sequence.
     WITHOUT: autopilot trusts the spoofed fix -> real track drifts onto the coast.
     WITH: locate + warn (Prevent), GPS vs Galileo flags (Detect), fallback nav (Solve).
   Split  = same map, left WITHOUT | right WITH, draggable cut (like espoo-2040 'split').
   Compare = table + line chart over time, WITHOUT dashed (like espoo-2040 'comparison').
   ========================================================= */

const BASE = import.meta.env.BASE_URL;
const STYLE = 'https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json';
let D = null;

/* ---------- geometry ([lon, lat]) ---------- */
const rad = (d) => (d * Math.PI) / 180;
function km(a, b) {
  const dlat = rad(b[1] - a[1]), dlon = rad(b[0] - a[0]);
  const h = Math.sin(dlat / 2) ** 2 + Math.cos(rad(a[1])) * Math.cos(rad(b[1])) * Math.sin(dlon / 2) ** 2;
  return 2 * 6371 * Math.asin(Math.sqrt(h));
}
function bearing(a, b) { const dx = (b[0] - a[0]) * Math.cos(rad((a[1] + b[1]) / 2)); return (Math.atan2(dx, b[1] - a[1]) * 180) / Math.PI; }
function polyline(pts) { const cum = [0]; for (let i = 1; i < pts.length; i++) cum.push(cum[i - 1] + km(pts[i - 1], pts[i])); return { pts, cum, len: cum[cum.length - 1] }; }
function along(pl, d) {
  d = Math.max(0, Math.min(pl.len, d));
  let i = 1; while (i < pl.pts.length - 1 && pl.cum[i] < d) i++;
  const a = pl.pts[i - 1], b = pl.pts[i], f = (d - pl.cum[i - 1]) / (pl.cum[i] - pl.cum[i - 1] || 1e-9);
  return { p: [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f], hdg: bearing(a, b) };
}
function slice(pl, d) { const out = []; for (let i = 0; i < pl.pts.length && pl.cum[i] <= d; i++) out.push(pl.pts[i]); out.push(along(pl, d).p); return out; }
const north = (p, offKm) => [p[0], p[1] + offKm / 111];

/* ---------- icon atlas, drawn once (dynamic per-frame packing made the ships blink) ---------- */
const ICON_ATLAS = (() => {
  const c = document.createElement('canvas'); c.width = 128; c.height = 64;
  const g = c.getContext('2d');
  g.fillStyle = '#fff'; g.fill(new Path2D('M32 2C41 13 43 22 43 31V57Q43 62 38 62H26Q21 62 21 57V31C21 22 23 13 32 2Z'));
  g.globalAlpha = 0.45; g.fillStyle = '#000'; g.fillRect(25, 38, 14, 13); g.globalAlpha = 1;
  g.translate(64, 0); g.strokeStyle = '#fff'; g.lineWidth = 3.5; g.setLineDash([6, 4]);
  g.stroke(new Path2D('M32 4C40 14 41.5 22 41.5 31V57Q41.5 60.5 38 60.5H26Q22.5 60.5 22.5 57V31C22.5 22 24 14 32 4Z'));
  return c.toDataURL('image/png');
})();
const NO_DEPTH = { depthCompare: 'always', depthWriteEnabled: false }; // all layers flat at sea level: draw in order, never z-fight
const ICON_MAP = { ship: { x: 0, y: 0, width: 64, height: 64, anchorY: 32, mask: true }, ghost: { x: 64, y: 0, width: 64, height: 64, anchorY: 32, mask: true } };
const CHARSET = ' ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789·→≠±°/-:().,\'+ąćęłńóśźżĄĆĘŁŃÓŚŹŻė'.split('');

/* ---------- colours ---------- */
const C = { ship: [226, 233, 243], warn: [243, 178, 60], spoof: [255, 90, 95], ok: [69, 230, 160], euref: [69, 230, 160], igs: [77, 140, 255], off: [120, 134, 158], flow: [57, 225, 255] };

/* ---------- state ---------- */
let systemOn = true, mode = 'ships', scale = 'baltic', playing = true, timeT = 0, split = false, cutX = 0.5;
const VIEWS = {
  baltic: { center: [19.2, 55.75], zoom: 5.9, pitch: 28, bearing: 0 },
  europe: { center: [26.0, 50.0], zoom: 3.2, pitch: 10, bearing: 0 },
  world: { center: [45.0, 30.0], zoom: 1.45, pitch: 0, bearing: 0 },
};
const EMIT_ON = 0.06;          // emitter switches on (timeline fraction)
const FEAT_KM = 330;           // distance the cargo ship covers over the timeline
const KNOTS = 15, KMH = KNOTS * 1.852, DAY_START = 6 * 60, SPAN_MIN = (FEAT_KM / KMH) * 60; // realistic clock
const clockAt = (tt) => { const m = Math.round(DAY_START + tt * SPAN_MIN); return `${String(Math.floor(m / 60) % 24).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`; };

/* ---------- maps (map = left / single, map2 = right side of the split) ---------- */
function tint(m) {
  for (const l of m.getStyle().layers) {
    try {
      if (l.type === 'background') m.setPaintProperty(l.id, 'background-color', '#1a2130');
      else if (l.type === 'fill' && /water/.test(l.id)) m.setPaintProperty(l.id, 'fill-color', '#0b2742');
      else if (l.type === 'fill' && /landcover|park|landuse/.test(l.id)) m.setPaintProperty(l.id, 'fill-opacity', 0.35);
    } catch (e) { /* no such property */ }
  }
}
const map = new maplibregl.Map({ container: 'map', style: STYLE, ...VIEWS.baltic, antialias: true, attributionControl: { compact: true } });
map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), 'bottom-right');
map.on('load', () => tint(map));
const overlay = new MapboxOverlay({ interleaved: false, layers: [] });
map.addControl(overlay);
let map2 = null, overlay2 = null, syncing = false;
const cam = (m) => ({ center: m.getCenter(), zoom: m.getZoom(), bearing: m.getBearing(), pitch: m.getPitch() });
function link(a, b) { a.on('move', () => { if (syncing || !split) return; syncing = true; b.jumpTo(cam(a)); syncing = false; }); }
function ensureMap2() {
  if (map2) return;
  map2 = new maplibregl.Map({ container: 'map2', style: STYLE, ...cam(map), antialias: true, attributionControl: false });
  map2.on('load', () => tint(map2));
  overlay2 = new MapboxOverlay({ interleaved: false, layers: [] });
  map2.addControl(overlay2);
  link(map, map2); link(map2, map);
}

/* ---------- data + ships ---------- */
let SHIPS = [], FEAT = null, HOT = null;
fetch(`${BASE}map_data.json`).then((r) => r.json()).then((d) => {
  D = d;
  Object.values(d.lanes).forEach((pts) => {
    const pl = polyline(pts), n = pl.len > 300 ? 2 : 1;
    for (let k = 0; k < n; k++) SHIPS.push({ pl, s: Math.random() * pl.len * 2, v: 5 + Math.random() * 2, baltic: true });
  });
  d.tracks.forEach((t) => { const pl = polyline(t.path); SHIPS.push({ pl, s: Math.random() * pl.len * 2, v: t.scope === 'world' ? 45 : 22, baltic: false }); });
  const f = d.featured;
  FEAT = { withPl: polyline(f.with_), woPl: polyline(f.without), lanePl: polyline(f.lane) };
  FEAT.warnD = FEAT.withPl.cum[f.with_.findIndex((p) => p[0] === f.warn[0] && p[1] === f.warn[1])] || 36;
  FEAT.entryD = FEAT.lanePl.cum.find((_, i) => km(FEAT.lanePl.pts[i], d.emitter) < d.zone_km) ?? 83;
  FEAT.extraKm = Math.max(0, FEAT.withPl.len - FEAT.lanePl.len);
  FEAT.groundOff = Math.round(km(FEAT.woPl.pts[FEAT.woPl.pts.length - 1], along(FEAT.lanePl, FEAT.woPl.len).p));
  FEAT.misledKm = Math.round(FEAT.woPl.len - FEAT.entryD);
  HOT = new Map();
  d.world_cells.forEach((c) => { if (c.lvl !== 'high') return; const k = `${Math.floor(c.c[0])},${Math.floor(c.c[1])}`; if (!HOT.has(k)) HOT.set(k, []); HOT.get(k).push(c); });
  $('loading').classList.add('done');
  applyDeepLinks();
  updateStatus();
  requestAnimationFrame(frame);
});
function inHotspot(p) {
  for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) {
    const cells = HOT.get(`${Math.floor(p[0]) + dx},${Math.floor(p[1]) + dy}`);
    if (cells) for (const c of cells) if (km(p, c.c) < 45) return true;
  }
  return false;
}

/* ---------- scenario at a given time ---------- */
function scenarioAt(tt) {
  const emitOn = tt > EMIT_ON, I = emitOn ? Math.min(1, (tt - EMIT_ON) / 0.05) : 0, d = tt * FEAT_KM;
  const w = along(FEAT.withPl, d), woD = Math.min(d, FEAT.woPl.len), wo = along(FEAT.woPl, woD), ghost = along(FEAT.lanePl, woD);
  return { emitOn, I, d, w, wo, woD, ghost, aground: d >= FEAT.woPl.len, warned: emitOn && d >= FEAT.warnD, inZone: km(wo.p, D.emitter) < D.zone_km, offKm: km(wo.p, ghost.p) };
}

/* ---------- layers for one side (sys = platform on/off) ---------- */
function buildLayers(t, sys, zoom) {
  if (!D) return [];
  const S = scenarioAt(timeT), baltic = zoom >= 4.6, E = D.emitter, shipPx = zoom >= 5 ? 22 : zoom >= 3 ? 13 : 9;
  const L = [];

  // real interference cells (aircraft data) — what the platform shows
  const cells = baltic ? (S.emitOn ? D.baltic_cells : []) : D.world_cells;
  if (sys && cells.length) {
    const a = mode === 'heat' ? 1 : baltic ? 0.32 : 0.6;
    L.push(new PolygonLayer({ id: 'cells', data: cells, getPolygon: (c) => c.b, filled: true, stroked: baltic,
      getFillColor: (c) => (c.lvl === 'high' ? [255, 90, 95, 120 * a] : [243, 178, 60, 95 * a]), getLineColor: [255, 255, 255, 25], lineWidthMinPixels: 0.5,
      opacity: baltic ? S.I : 1, updateTriggers: { getFillColor: [mode, baltic] } }));
  }
  // conflict hotspots (Europe / World)
  if (!baltic) {
    const pulse = 0.5 + 0.5 * Math.sin(t * 2.2);
    L.push(new ScatterplotLayer({ id: 'hot-ring', data: D.regions, getPosition: (r) => r.c, stroked: true, filled: false,
      getLineColor: sys ? [255, 90, 95, 200 * (1 - pulse * 0.6)] : [255, 90, 95, 70], lineWidthMinPixels: 1.5,
      getRadius: (r) => (90000 + Math.sqrt(r.n) * 9000) * (0.85 + pulse * 0.3), radiusUnits: 'meters', updateTriggers: { getLineColor: [sys, Math.round(pulse * 20)], getRadius: Math.round(pulse * 20) } }));
  }

  // Baltic scenario: zone + located emitter (with) / unexplained noise (without)
  if (baltic && S.emitOn) {
    if (sys) {
      const pulse = 0.5 + 0.5 * Math.sin(t * 2.5);
      L.push(new ScatterplotLayer({ id: 'zone', data: [E], getPosition: (p) => p, getRadius: D.zone_km * 1000, radiusUnits: 'meters', stroked: true, getFillColor: [255, 90, 95, 38 * S.I], getLineColor: [255, 90, 95, 200 * S.I], lineWidthMinPixels: 2, updateTriggers: { getFillColor: S.I, getLineColor: S.I } }));
      L.push(new ScatterplotLayer({ id: 'locate', data: [E], getPosition: (p) => p, getRadius: D.locate_err_km * 1000, radiusUnits: 'meters', filled: false, stroked: true, getLineColor: [243, 178, 60, 230], lineWidthMinPixels: 1.5 }));
      L.push(new ScatterplotLayer({ id: 'emit-ring', data: [E], getPosition: (p) => p, getRadius: 6000 + pulse * 26000, radiusUnits: 'meters', filled: false, stroked: true, getLineColor: [243, 178, 60, 220 * (1 - pulse * 0.7)], lineWidthMinPixels: 2, updateTriggers: { getRadius: Math.round(pulse * 30), getLineColor: Math.round(pulse * 30) } }));
      L.push(new ScatterplotLayer({ id: 'emit-core', data: [E], getPosition: (p) => p, getRadius: 4500, radiusUnits: 'meters', radiusMinPixels: 5, getFillColor: [243, 178, 60] }));
    } else {
      const noise = [];
      for (let i = 0; i < 90; i++) { const a = i * 2.39 + t * 0.4, r = (8 + (i % 12) * 5) * (0.7 + 0.3 * Math.sin(i + t)); noise.push([E[0] + (Math.cos(a) * r) / 64, E[1] + (Math.sin(a) * r) / 111]); }
      L.push(new ScatterplotLayer({ id: 'noise', data: noise, getPosition: (p) => p, getRadius: 1800, radiusUnits: 'meters', radiusMinPixels: 1.5, getFillColor: [255, 90, 95, 110] }));
    }
  }
  if (mode === 'signal' && baltic && sys && S.emitOn) {
    L.push(new ArcLayer({ id: 'arcs', data: D.stations.filter((s) => km(s.ll, E) < 650), getSourcePosition: (s) => s.ll, getTargetPosition: () => E, getSourceColor: [...C.flow, 170], getTargetColor: [243, 178, 60, 220], getWidth: 1.6, getHeight: 0.35 }));
  }

  // main stations
  L.push(new ScatterplotLayer({ id: 'stations', data: D.stations, getPosition: (s) => s.ll,
    getRadius: baltic ? 5000 : 12000, radiusUnits: 'meters', radiusMinPixels: baltic ? 4.5 : 3, radiusMaxPixels: 10,
    getFillColor: (s) => (!sys ? C.off : baltic && S.emitOn && km(s.ll, E) < 260 ? C.warn : s.net === 'IGS' ? C.igs : C.euref),
    stroked: true, getLineColor: [8, 16, 28], lineWidthMinPixels: 1, updateTriggers: { getFillColor: [sys, baltic, S.emitOn] } }));

  // cargo-ship trail for this side
  if (baltic) {
    const lines = sys
      ? [{ path: slice(FEAT.withPl, S.d), c: [...(S.warned ? C.ok : C.ship), 210], w: 3 }, ...(S.warned ? [{ path: FEAT.withPl.pts.filter((_, i) => FEAT.withPl.cum[i] >= S.d), c: [...C.ok, 70], w: 2 }] : [])]
      : [{ path: slice(FEAT.woPl, S.woD), c: [...C.spoof, 220], w: 3 }, ...(S.inZone || S.aground ? [{ path: slice(FEAT.lanePl, S.woD), c: [255, 255, 255, 60], w: 2 }] : [])];
    L.push(new PathLayer({ id: 'trail', data: lines, getPath: (o) => o.path, getColor: (o) => o.c, getWidth: (o) => o.w, widthUnits: 'pixels', capRounded: true, jointRounded: true }));
  }

  // ships
  const ships = [], ghosts = [], off = S.emitOn ? Math.min(15, (timeT - EMIT_ON) * 120) : 0;
  for (const sh of SHIPS) {
    if (sh.baltic !== baltic && !(!baltic && sh.baltic)) continue;
    const Ln = sh.pl.len, ss = ((sh.s % (2 * Ln)) + 2 * Ln) % (2 * Ln), fwd = ss < Ln, a = along(sh.pl, fwd ? ss : 2 * Ln - ss), hdg = fwd ? a.hdg : a.hdg + 180;
    let col = C.ship, flag = false;
    if (baltic && S.emitOn && km(a.p, E) < D.zone_km) { col = sys ? C.warn : C.spoof; flag = sys; if (!sys) ghosts.push({ p: north(a.p, off), hdg, col: C.spoof, size: shipPx }); }
    else if (!baltic && inHotspot(a.p)) col = sys ? C.warn : C.spoof;
    ships.push({ p: a.p, hdg, col, size: shipPx, flag });
  }
  if (baltic) {
    if (sys) ships.push({ p: S.w.p, hdg: S.w.hdg, col: S.warned ? C.ok : C.ship, size: shipPx * 1.7, feat: true });
    else {
      ships.push({ p: S.wo.p, hdg: S.wo.hdg, col: S.inZone || S.aground ? C.spoof : C.ship, size: shipPx * 1.7, feat: true });
      if (S.inZone || S.aground) ghosts.push({ p: S.ghost.p, hdg: S.ghost.hdg, col: [255, 255, 255], size: shipPx * 1.7 });
    }
  }
  if (mode !== 'heat' || !baltic) {
    const icon = (id, data) => new IconLayer({ id, data, iconAtlas: ICON_ATLAS, iconMapping: ICON_MAP, getIcon: () => (id === 'ghosts' ? 'ghost' : 'ship'),
      getPosition: (o) => o.p, getSize: (o) => o.size, sizeUnits: 'pixels', getAngle: (o) => -o.hdg, getColor: (o) => [...o.col, id === 'ghosts' ? 210 : 255], billboard: false });
    L.push(icon('ghosts', ghosts), icon('ships', ships));
  }

  // labels
  const labs = [];
  if (baltic) {
    const zl = [E[0] + (D.zone_km + 6) / 64, E[1] + 0.12];
    if (S.emitOn) labs.push(sys ? { p: zl, t: 'SPOOFING EMITTER · LOCATED ±32 km', c: C.warn, a: 'start' } : { p: zl, t: 'INTERFERENCE · SOURCE UNKNOWN', c: C.spoof, a: 'start' });
    if (sys) {
      labs.push({ p: S.w.p, t: S.warned ? 'CARGO SHIP · WARNED → REROUTED' : 'CARGO SHIP → KIEL', c: S.warned ? C.ok : C.ship, dy: -30 });
      const fl = ships.find((o) => o.flag);
      if (fl && S.emitOn) labs.push({ p: fl.p, t: 'GPS ≠ GALILEO → FLAGGED · FALLBACK NAV', c: C.warn, a: 'end', dx: -16 });
    } else {
      labs.push({ p: S.wo.p, t: S.aground ? `AGROUND · ${FEAT.groundOff} km OFF COURSE` : S.inZone ? `SPOOFED · ${S.offKm.toFixed(0)} km OFF COURSE` : 'CARGO SHIP → KIEL', c: S.inZone || S.aground ? C.spoof : C.ship, dy: 30 });
      if (S.inZone || S.aground) labs.push({ p: S.ghost.p, t: 'WHAT THE CREW SEES', c: [220, 225, 235], dy: -28 });
    }
  } else {
    D.regions.filter((r) => zoom >= 2.5 || r.n >= 45 || r.minor).forEach((r) => labs.push({ p: r.c, t: r.name.toUpperCase(), c: sys ? [255, 160, 150] : [170, 120, 125], dy: -18, s: 10 }));
  }
  L.push(new TextLayer({ id: 'labels', data: labs, getPosition: (o) => o.p, getText: (o) => o.t, getColor: (o) => [...o.c, 255], getSize: (o) => o.s || 12,
    getPixelOffset: (o) => [o.dx || 0, o.dy || 0], getTextAnchor: (o) => o.a || 'middle', fontFamily: 'IBM Plex Mono, monospace', fontWeight: 600,
    background: true, getBackgroundColor: [8, 14, 26, 215], backgroundPadding: [6, 3], characterSet: CHARSET }));
  return L.map((l) => l.clone({ parameters: NO_DEPTH }));
}

/* ---------- animation ---------- */
let t = 0, last = performance.now();
function frame(now) {
  const dt = Math.min(0.05, (now - last) / 1000); last = now; t += dt;
  if (playing) { timeT += dt / 45; if (timeT >= 1) { timeT = 1; playing = false; playBtn.textContent = '▶'; } bar.value = Math.round(timeT * 1000); }
  for (const sh of SHIPS) sh.s += sh.v * dt;
  clock.textContent = `${clockAt(timeT)} UTC`;
  clock.classList.toggle('hot', timeT > EMIT_ON);
  overlay.setProps({ layers: buildLayers(t, split ? false : systemOn, map.getZoom()) });
  if (split && overlay2) overlay2.setProps({ layers: buildLayers(t, true, map2.getZoom()) });
  if (cmpOpen) markNow();
  tickStatus();
  requestAnimationFrame(frame);
}

/* ---------- UI ---------- */
function $(id) { return document.getElementById(id); }
const track = $('track'), labOn = $('labOn'), labOff = $('labOff'), playBtn = $('play'), bar = $('bar'), clock = $('clock');
function setSystem(on) { systemOn = on; track.classList.toggle('on', on); labOn.classList.toggle('hot', on); labOff.classList.toggle('hot', !on); updateStatus(); }
$('switch').addEventListener('click', () => { if (!split) setSystem(!systemOn); });
const modeSeg = $('modeSeg');
modeSeg.addEventListener('click', (e) => { const b = e.target.closest('button'); if (!b) return; mode = b.dataset.mode; [...modeSeg.children].forEach((x) => x.classList.toggle('on', x === b)); });
const scaleSeg = $('scaleSeg');
function setScale(sc, jump) {
  scale = sc; [...scaleSeg.children].forEach((x) => x.classList.toggle('on', x.dataset.scale === sc));
  if (jump) map.jumpTo(VIEWS[sc]); else map.flyTo({ ...VIEWS[sc], duration: 2200, essential: true });
  updateStatus();
}
scaleSeg.addEventListener('click', (e) => { const b = e.target.closest('button'); if (b) setScale(b.dataset.scale); });
playBtn.addEventListener('click', () => { if (timeT >= 1) timeT = 0; playing = !playing; playBtn.textContent = playing ? '⏸' : '▶'; });
bar.addEventListener('input', () => { timeT = bar.value / 1000; playing = false; playBtn.textContent = '▶'; updateStatus(); });

/* ---- split: left WITHOUT | right WITH, draggable cut ---- */
const splitBtn = $('splitBtn'), map2El = $('map2'), cut = $('cut'), sides = [$('sideL'), $('sideR')];
function placeCut() {
  const X = Math.round(cutX * innerWidth);
  map2El.style.clipPath = `inset(0 0 0 ${X}px)`;
  cut.style.left = `${X}px`; sides[0].style.right = `${innerWidth - X + 14}px`; sides[1].style.left = `${X + 14}px`;
}
function setSplit(on) {
  split = on; splitBtn.classList.toggle('on', on);
  map2El.hidden = cut.hidden = !on; sides.forEach((s) => (s.hidden = !on));
  $('switch').classList.toggle('disabled', on);
  if (on) { ensureMap2(); map2.jumpTo(cam(map)); placeCut(); requestAnimationFrame(() => map2.resize()); }
  updateStatus();
}
splitBtn.addEventListener('click', () => setSplit(!split));
let dragCut = false;
cut.addEventListener('pointerdown', (e) => { dragCut = true; cut.setPointerCapture(e.pointerId); });
cut.addEventListener('pointermove', (e) => { if (dragCut) { cutX = Math.min(0.95, Math.max(0.05, e.clientX / innerWidth)); placeCut(); } });
cut.addEventListener('pointerup', () => (dragCut = false));
cut.addEventListener('dblclick', () => { cutX = 0.5; placeCut(); });
addEventListener('resize', () => split && placeCut());
addEventListener('keydown', (e) => { if (e.key.toLowerCase() === 's' && !e.target.closest('input')) setSplit(!split); if (e.key === 'Escape') closeCompare(); });

/* ---- compare: table + line chart over time (WITHOUT dashed) ---- */
const fm = $('fm'), fmc = $('fmc');
let cmpOpen = false, cmpMark = null, cmpX = null;
const SVGNS = 'http://www.w3.org/2000/svg';
const sv = (tag, at, ...kids) => { const e = document.createElementNS(SVGNS, tag); for (const k in at) e.setAttribute(k, at[k]); e.append(...kids); return e; };
const el = (tag, cls, ...kids) => { const e = document.createElement(tag); if (cls) e.className = cls; e.append(...kids); return e; };
function openCompare() {
  if (!D) return;
  const N = 240, ts = [...Array(N + 1).keys()].map((i) => i / N);
  const wo = ts.map((tt) => (tt > EMIT_ON ? scenarioAt(tt).offKm : 0));
  const wi = ts.map(() => 0); // with: flagged + fallback navigation -> the ship always knows its true position
  const W = 860, H = 260, Lm = 40, Rm = 120, T = 14, B = 28, top = Math.ceil(Math.max(...wo) / 5) * 5 || 5;
  const X = (tt) => Lm + tt * (W - Lm - Rm), Y = (v) => H - B - (v / top) * (H - T - B);
  const warnT = FEAT.warnD / FEAT_KM, entryT = FEAT.entryD / FEAT_KM, groundT = Math.min(1, FEAT.woPl.len / FEAT_KM);
  let evN = 0;
  const ev = (tt, txt, col) => [sv('line', { x1: X(tt), x2: X(tt), y1: T, y2: H - B, stroke: col, 'stroke-dasharray': '2 4', opacity: 0.7 }), sv('text', { x: X(tt) + 4, y: T + 10 + (evN++ % 2) * 14, fill: col, class: 'ev' }, txt)];
  cmpMark = sv('line', { y1: T, y2: H - B, stroke: '#9fb0c8', 'stroke-width': 1 });
  const read = el('p', 'read', ' ');
  const pts = (arr) => arr.map((v, i) => `${X(ts[i])},${Y(v)}`).join(' ');
  const plot = sv('svg', { viewBox: `0 0 ${W} ${H}`, class: 'chart' },
    ...[0, top / 2, top].flatMap((v) => [sv('line', { x1: Lm, x2: W - Rm, y1: Y(v), y2: Y(v), stroke: '#22304a' }), sv('text', { x: Lm - 8, y: Y(v) + 4, 'text-anchor': 'end' }, `${v}`)]),
    ...[0, 0.25, 0.5, 0.75, 1].map((tt) => sv('text', { x: X(tt), y: H - 8, 'text-anchor': 'middle' }, clockAt(tt))),
    ...ev(EMIT_ON, 'spoofing starts', '#ff5a5f'), ...ev(warnT, 'warning sent', '#f3b23c'), ...ev(entryT, 'zone', '#9fb0c8'), ...ev(groundT, 'aground', '#ff5a5f'),
    cmpMark,
    sv('polyline', { points: pts(wi), fill: 'none', stroke: '#45e6a0', 'stroke-width': 2.5 }),
    sv('polyline', { points: pts(wo), fill: 'none', stroke: '#ff5a5f', 'stroke-width': 2.5, 'stroke-dasharray': '5 4' }),
    sv('circle', { cx: X(1), cy: Y(0), r: 4, fill: '#45e6a0', stroke: '#0b1423', 'stroke-width': 2 }),
    sv('circle', { cx: X(groundT), cy: Y(wo[Math.round(groundT * N)]), r: 4, fill: '#ff5a5f', stroke: '#0b1423', 'stroke-width': 2 }),
    sv('text', { x: W - Rm + 10, y: Y(0) + 4, fill: '#45e6a0', class: 'n' }, 'WITH'),
    sv('text', { x: W - Rm + 10, y: Y(wo[N]) + 4, fill: '#ff5a5f', class: 'n' }, 'WITHOUT'));
  plot.addEventListener('pointermove', (e) => {
    const b = plot.getBoundingClientRect(), tt = Math.min(1, Math.max(0, ((e.clientX - b.left) / b.width * W - Lm) / (W - Lm - Rm))), i = Math.round(tt * N);
    read.textContent = `${clockAt(tt)} UTC    WITH ${wi[i].toFixed(1)} km    WITHOUT ${wo[i].toFixed(1)} km${tt >= groundT ? '  (aground)' : ''}`;
    cmpX = tt;
  });
  plot.addEventListener('pointerleave', () => { read.textContent = ' '; cmpX = null; });
  const warnKm = Math.round(FEAT.entryD - FEAT.warnD), warnH = warnKm / KMH;
  const rows = [
    ['WITH', '#45e6a0', `${warnKm} km ahead (≈${Math.floor(warnH)} h ${Math.round((warnH % 1) * 60)} min)`, 'within 30 s (GPS ≠ Galileo)', '0 km', `rerouted, +${Math.round(FEAT.extraKm)} km, arrives safely`],
    ['WITHOUT', '#ff5a5f', 'none', 'never', `${Math.round(Math.max(...wo))} km`, 'aground near Władysławowo (Poland)'],
  ];
  const table = el('table', 'cmp-t',
    el('thead', '', el('tr', '', ...['', 'Warning before the zone', 'Spoofing detected', 'Position error (max)', 'Outcome'].map((h) => el('th', '', h)))),
    el('tbody', '', ...rows.map(([n, c, ...v]) => { const tag = el('span', 'sw', n); tag.style.setProperty('--c', c); return el('tr', '', el('td', '', tag), ...v.map((x) => el('td', '', x))); })));
  fmc.replaceChildren(
    el('h3', '', 'Same cargo ship, same attack'),
    el('p', 'sub', 'How far the ship really is from where its bridge thinks it is, Klaipėda → Kiel at 15 knots. Simulated scenario on the real emitter location.'),
    table, plot, read);
  fm.hidden = false; cmpOpen = true; markNow();
}
function markNow() { if (!cmpMark) return; const W = 860, Lm = 40, Rm = 120, x = Lm + (cmpX ?? timeT) * (W - Lm - Rm); cmpMark.setAttribute('x1', x); cmpMark.setAttribute('x2', x); }
function closeCompare() { fm.hidden = true; cmpOpen = false; }
$('cmpBtn').addEventListener('click', openCompare);
$('fx').addEventListener('click', closeCompare);
fm.addEventListener('click', (e) => { if (e.target === fm) closeCompare(); });

/* ---------- status panel ---------- */
const statusEl = $('status'), sK = $('sKick'), sT = $('sTitle'), sB = $('sBody'), steps = $('steps');
function setSteps(n) { steps.hidden = !(systemOn && scale === 'baltic' && !split); [...steps.children].forEach((e, i) => { e.classList.toggle('done', i + 1 < n); e.classList.toggle('active', i + 1 === n); }); }
function say(ok, kick, title, body) { statusEl.classList.toggle('ok', ok); sK.textContent = kick; sT.textContent = title; sB.textContent = body; }
let _key = '';
function tickStatus() { if (!D) return; const S = scenarioAt(timeT); const k = [scale, systemOn, split, S.emitOn, S.warned, S.inZone, S.aground, timeT > 0.55].join(); if (k !== _key) { _key = k; updateStatus(); } }
function updateStatus() {
  if (!D || !FEAT) return;
  if (split) { setSteps(0); return say(true, 'Split view', 'Left: without · Right: with', 'The same ships and the same attack, side by side. Drag the white line to move the cut; press S to close.'); }
  const nS = D.stations.length, names = D.regions.slice(0, 4).map((r) => r.name).join(', ');
  if (scale !== 'baltic') {
    setSteps(0);
    return systemOn
      ? say(true, 'System active', scale === 'world' ? 'Interference hotspots worldwide' : 'Europe and its conflict zones', `${D.regions.length} hotspots from real aircraft reports this week (${names}…), watched by ${nS} main reference stations. Ships heading into them are warned (amber).`)
      : say(false, 'No integrity layer', 'Nobody connects the dots', 'The stations exist, but nobody watches them for interference. Ships sail into jammed and spoofed areas unaware (red).');
  }
  const S = scenarioAt(timeT);
  if (!S.emitOn) { setSteps(0); return say(true, systemOn ? 'System active' : 'No integrity layer', 'Normal Baltic traffic', 'A cargo ship leaves Klaipėda for Kiel at 15 knots. Press play to start the interference event (real emitter location, aircraft data 14 Oct 2024).'); }
  const warnKm = Math.round(FEAT.entryD - FEAT.warnD);
  if (systemOn) {
    if (!S.warned) { setSteps(1); return say(true, '① Prevent', 'Emitter located', 'Reference stations (Tier 1) and aircraft reports (Tier 4) locate a spoofing emitter off the Gulf of Gdańsk to ±32 km. A warning zone goes out to every ship.'); }
    if (timeT < 0.55) { setSteps(2); return say(true, '② Detect', 'Ships inside are flagged', `Ships already in the zone see their GPS and Galileo fixes disagree (Tier 2) — flagged within 30 s. The cargo ship got the warning ${warnKm} km before the zone and is rerouting.`); }
    setSteps(3); return say(true, '③ Solve', 'Everyone stays on course', `Flagged ships navigate on gyro, speed log and radar (Tier 3) until clear. The cargo ship passes north of the zone, +${Math.round(FEAT.extraKm)} km, and rejoins its lane.`);
  }
  setSteps(0);
  if (S.aground) return say(false, 'No integrity layer', 'Aground near Władysławowo', `The autopilot followed the fake position for ${FEAT.misledKm} km. The real ship ended ${FEAT.groundOff} km from where the bridge thought it was, on the Polish coast — with no alarm.`);
  if (S.inZone) return say(false, 'No integrity layer', 'Pulled off course — crew sees nothing', `On screen (dashed outline) the ship is on its lane. In reality it is ${S.offKm.toFixed(0)} km south and drifting toward the Polish coast.`);
  return say(false, 'No integrity layer', 'Interference — nobody knows', 'A spoofing emitter is active off the Gulf of Gdańsk. No one has located it and no warning goes out; the cargo ship sails straight in.');
}

/* ---------- deep links: ?scale=europe&sys=0&t=0.4&split=1&cmp=1&mode=signal ---------- */
function applyDeepLinks() {
  const q = new URLSearchParams(location.search);
  if (q.get('sys') === '0') setSystem(false);
  if (q.has('mode')) modeSeg.querySelector(`[data-mode="${q.get('mode')}"]`)?.click();
  if (q.has('scale') && VIEWS[q.get('scale')]) setScale(q.get('scale'), true);
  if (q.has('t')) { timeT = Math.max(0, Math.min(1, parseFloat(q.get('t')) || 0)); playing = false; playBtn.textContent = '▶'; bar.value = Math.round(timeT * 1000); }
  if (q.get('split') === '1') setSplit(true);
  if (q.get('cmp') === '1') openCompare();
}
