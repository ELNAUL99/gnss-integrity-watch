import maplibregl from 'maplibre-gl';
import { MapboxOverlay } from '@deck.gl/mapbox';
import { ScatterplotLayer, ArcLayer, TextLayer, PolygonLayer } from '@deck.gl/layers';
import { HeatmapLayer } from '@deck.gl/aggregation-layers';

/* =========================================================
   GNSS INTERFERENCE EXPLORER  (deck.gl + MapLibre)
   Real map basemap + 3D buildings, with ships, signal arcs,
   an interference heatmap and a spoofing timeline.
   ========================================================= */

/* ---- data ---- */
const STATIONS = [
  { code: 'METG00FIN', c: [24.3958, 60.2175], city: 'Helsinki', affected: false },
  { code: 'SUR400EST', c: [24.3772, 59.4639], city: 'Tallinn', affected: true },
  { code: 'RIGA00LVA', c: [24.0589, 56.9486], city: 'Riga', affected: false },
  { code: 'VLNS00LTU', c: [25.2797, 54.6872], city: 'Vilnius', affected: false },
  { code: 'VIS000SWE', c: [18.3673, 57.6538], city: 'Gotland', affected: false },
  { code: 'LAMA00POL', c: [20.6700, 53.8925], city: 'NE Poland', affected: false },
  { code: 'WARN00DEU', c: [12.1033, 54.1714], city: 'Warnemunde', affected: false },
  { code: 'BUDP00DNK', c: [12.5008, 55.7407], city: 'Copenhagen', affected: false },
];
const SPOOF = [24.98, 60.12]; // Helsinki maritime approaches / South Harbour

// ship routes as lon/lat polylines (looping)
const ROUTES = [
  { path: [[24.95, 60.14], [24.86, 59.92], [24.78, 59.45]], spd: 0.55 }, // Helsinki-Tallinn ferry
  { path: [[24.78, 59.46], [24.88, 59.9], [24.96, 60.15]], spd: 0.5 },
  { path: [[22.6, 59.75], [24.2, 59.9], [26.3, 59.98]], spd: 0.7 },      // east-west lane
  { path: [[26.6, 60.0], [24.4, 59.88], [22.4, 59.7]], spd: 0.65 },
  { path: [[23.3, 59.6], [24.5, 59.95], [25.6, 60.1]], spd: 0.6 },
  { path: [[25.4, 59.55], [24.3, 59.8], [23.1, 60.0]], spd: 0.58 },
  { path: [[24.1, 59.3], [24.6, 59.85], [25.0, 60.2]], spd: 0.52 },
  { path: [[20.2, 59.2], [22.5, 59.6], [24.2, 59.9]], spd: 0.8 },
  // Helsinki approaches / South Harbour (visible at city zoom)
  { path: [[25.02, 60.18], [24.99, 60.13], [24.95, 60.07]], spd: 0.32 },
  { path: [[24.9, 60.08], [24.99, 60.125], [25.06, 60.17]], spd: 0.3 },
  { path: [[24.86, 60.16], [24.97, 60.12], [25.08, 60.1]], spd: 0.34 },
];
// precompute cumulative lengths
for (const r of ROUTES) {
  r.seg = []; r.len = 0;
  for (let i = 0; i < r.path.length - 1; i++) {
    const a = r.path[i], b = r.path[i + 1];
    const d = Math.hypot(b[0] - a[0], b[1] - a[1]);
    r.seg.push({ a, b, d, s: r.len }); r.len += d;
  }
  r.pos = Math.random() * r.len;
}
function posAlong(r, dist) {
  dist = ((dist % r.len) + r.len) % r.len;
  for (const s of r.seg) { if (dist <= s.s + s.d) { const f = (dist - s.s) / s.d; return [s.a[0] + (s.b[0] - s.a[0]) * f, s.a[1] + (s.b[1] - s.a[1]) * f]; } }
  return r.path[r.path.length - 1];
}

/* ---- state ---- */
let systemOn = true, mode = 'ships', scale = 'helsinki', playing = false, timeT = 0;
const VIEWS = {
  helsinki: { center: [24.96, 60.145], zoom: 12.0, pitch: 55, bearing: -15 },
  baltic:   { center: [23.0, 59.2],  zoom: 6.0,  pitch: 35, bearing: 0 },
  europe:   { center: [15.0, 54.0],  zoom: 3.6,  pitch: 10, bearing: 0 },
  world:    { center: [10.0, 30.0],  zoom: 1.4,  pitch: 0,  bearing: 0 },
};
function intensity() { const a = 0.33, b = 0.87; if (timeT < a) return 0; if (timeT > b) return Math.max(0, 1 - (timeT - b) / 0.08); return Math.min(1, (timeT - a) / 0.12); }

/* ---- basemap style ----
   Real 3D buildings for Helsinki & Tallinn come from our own OSM data below
   (no key needed). For worldwide tile-based 3D buildings, paste a free MapTiler
   key (https://cloud.maptiler.com/account/keys/) and it switches basemap + adds
   tile buildings everywhere. */
const MAPTILER_KEY = ''; // <-- paste your free MapTiler key here (optional)
const STYLE = MAPTILER_KEY
  ? `https://api.maptiler.com/maps/streets-v2-dark/style.json?key=${MAPTILER_KEY}`
  : 'https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json';

/* real OSM building footprints + heights (Helsinki + Tallinn), loaded async */
let BUILDINGS = [];
fetch(`${import.meta.env.BASE_URL}buildings.json`).then(r => r.json()).then(b => { BUILDINGS = b; }).catch(() => {});

/* ---- map ---- */
const map = new maplibregl.Map({
  container: 'map',
  style: STYLE,
  ...VIEWS.helsinki,
  antialias: true,
  attributionControl: { compact: true },
});
map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), 'bottom-right');

const overlay = new MapboxOverlay({ interleaved: true, layers: [] });
map.addControl(overlay);

map.on('load', () => {
  // Tile-based 3D buildings only when a MapTiler key is set (good heights worldwide).
  // The CARTO default has poor height data, so we use our own OSM buildings instead (below).
  try {
    const sources = map.getStyle().sources;
    const vsrc = Object.keys(sources).find(id => sources[id].type === 'vector');
    if (vsrc && MAPTILER_KEY) {
      map.addLayer({
        id: 'buildings-3d', type: 'fill-extrusion', source: vsrc, 'source-layer': 'building', minzoom: 11,
        paint: {
          'fill-extrusion-color': ['interpolate', ['linear'], ['coalesce', ['get', 'render_height'], 10], 0, '#2c3e63', 45, '#55709e'],
          'fill-extrusion-height': ['coalesce', ['get', 'render_height'], ['*', ['coalesce', ['get', 'levels'], 3], 3.2], 10],
          'fill-extrusion-base': ['coalesce', ['get', 'render_min_height'], 0],
          'fill-extrusion-opacity': 0.92,
        },
      });
    }
  } catch (e) { console.warn('3D buildings skipped:', e); }
  requestAnimationFrame(frame);
});

/* ---- layer builders ---- */
function buildLayers(t) {
  const I = intensity();
  const show = I > 0.05;
  const layers = [];

  // real OSM 3D buildings (Helsinki + Tallinn), only at city zoom
  if (BUILDINGS.length && map.getZoom() > 9) {
    layers.push(new PolygonLayer({
      id: 'osm-buildings', data: BUILDINGS, extruded: true, filled: true, wireframe: false,
      getPolygon: d => d.p, getElevation: d => d.h,
      getFillColor: d => { const f = Math.min(1, d.h / 45); return [46 + f * 52, 58 + f * 52, 80 + f * 58, 242]; },
      material: { ambient: 0.5, diffuse: 0.7, shininess: 24, specularColor: [70, 92, 130] },
    }));
  }

  // ships
  const ships = ROUTES.map((r, i) => { r.pos += r.spd * 0.016 * 0.02; return { position: posAlong(r, r.pos), id: i, route: r }; });
  if (mode !== 'heat') {
    layers.push(new ScatterplotLayer({
      id: 'ships', data: ships, getPosition: d => d.position,
      getRadius: 420, radiusUnits: 'meters', radiusMinPixels: 3, radiusMaxPixels: 10,
      getFillColor: [223, 231, 242], stroked: true, getLineColor: [120, 150, 190], lineWidthMinPixels: 1,
    }));
  }

  // without-system: spoofed ghost positions + scattered red noise
  if (!systemOn && show) {
    const ghosts = ships.map(s => {
      const d = Math.hypot(s.position[0] - SPOOF[0], s.position[1] - SPOOF[1]);
      const near = d < 0.9 ? 1 - d / 0.9 : 0;
      const amt = near * I * 0.12;
      return { position: [s.position[0] + amt, s.position[1] + amt * 0.6] };
    }).filter((_, i) => { const s = ships[i]; return Math.hypot(s.position[0] - SPOOF[0], s.position[1] - SPOOF[1]) < 0.9; });
    layers.push(new ScatterplotLayer({ id: 'ghosts', data: ghosts, getPosition: d => d.position, getRadius: 500, radiusUnits: 'meters', radiusMinPixels: 4, radiusMaxPixels: 12, getFillColor: [255, 90, 95, 220] }));
    const noise = [];
    for (let i = 0; i < 70; i++) { const a = i * 2.4 + t * 0.6, rr = (0.004 + (i % 10) * 0.0022) * (0.6 + 0.4 * Math.sin(i + t)); noise.push({ position: [SPOOF[0] + Math.cos(a) * rr, SPOOF[1] + Math.sin(a) * rr * 0.7] }); }
    layers.push(new ScatterplotLayer({ id: 'noise', data: noise, getPosition: d => d.position, getRadius: 260, radiusUnits: 'meters', radiusMinPixels: 2, radiusMaxPixels: 6, getFillColor: [255, 90, 95, Math.round(140 * I)] }));
  }

  // with-system interference: one concentrated heatmap hotspot + pulsing ring
  if (systemOn && show) {
    const heatPts = [];
    for (let i = 0; i < 160; i++) { const a = Math.random() * 6.28, rr = (Math.random() ** 2) * 0.03; heatPts.push({ position: [SPOOF[0] + Math.cos(a) * rr, SPOOF[1] + Math.sin(a) * rr * 0.6], w: 1 - rr / 0.03 }); }
    layers.push(new HeatmapLayer({ id: 'heat', data: heatPts, getPosition: d => d.position, getWeight: d => d.w, radiusPixels: mode === 'heat' ? 55 : 38, intensity: 1 * I, threshold: 0.06, aggregation: 'SUM', colorRange: [[253, 219, 199], [253, 164, 92], [243, 120, 60], [255, 90, 60], [214, 40, 40]] }));
    const pulse = 0.5 + 0.5 * Math.sin(t * 2);
    layers.push(new ScatterplotLayer({ id: 'hotspot-ring', data: [{ position: SPOOF }], getPosition: d => d.position, stroked: true, filled: false, getLineColor: [243, 178, 60, Math.round(220 * (1 - pulse * 0.5))], lineWidthMinPixels: 2, getRadius: 900 + pulse * 1300, radiusUnits: 'meters' }));
    layers.push(new ScatterplotLayer({ id: 'hotspot-core', data: [{ position: SPOOF }], getPosition: d => d.position, getRadius: 300, radiusUnits: 'meters', radiusMinPixels: 5, radiusMaxPixels: 14, getFillColor: [243, 178, 60] }));
  }

  // signal mode: arcs from stations to the hotspot
  if (mode === 'signal') {
    layers.push(new ArcLayer({
      id: 'signal', data: STATIONS, getSourcePosition: d => d.c, getTargetPosition: () => SPOOF,
      getSourceColor: [57, 225, 255, 160], getTargetColor: [243, 178, 60, 200], getWidth: 2, getHeight: 0.4,
    }));
  }

  // stations
  layers.push(new ScatterplotLayer({
    id: 'stations', data: STATIONS, getPosition: d => d.c,
    getRadius: 900, radiusUnits: 'meters', radiusMinPixels: 5, radiusMaxPixels: 12,
    getFillColor: d => (systemOn && d.affected && show) ? [255, 90, 95] : [69, 230, 160],
    stroked: true, getLineColor: [10, 20, 35], lineWidthMinPixels: 1,
  }));
  layers.push(new TextLayer({
    id: 'station-labels', data: STATIONS, getPosition: d => d.c, getText: d => d.code,
    getSize: 11, getColor: [205, 217, 238], getTextAnchor: 'start', getAlignmentBaseline: 'center',
    getPixelOffset: [12, 0], fontFamily: 'IBM Plex Mono, monospace', background: true, getBackgroundColor: [11, 20, 35, 200], backgroundPadding: [5, 3],
  }));

  return layers;
}

/* ---- animation ---- */
let t = 0;
function frame() {
  t += 0.016;
  if (playing) { timeT += 0.0016; if (timeT >= 1) { timeT = 1; playing = false; playBtn.textContent = '▶'; } bar.value = Math.round(timeT * 1000); }
  const I = intensity();
  const mins = Math.floor(timeT * 60), hh = 14 + Math.floor(mins / 60), mm = mins % 60;
  clock.textContent = ('0' + hh).slice(-2) + ':' + ('0' + mm).slice(-2) + ' UTC';
  clock.classList.toggle('hot', I > 0.05);
  overlay.setProps({ layers: buildLayers(t) });
  requestAnimationFrame(frame);
}

/* ---- UI ---- */
const track = document.getElementById('track'), labOn = document.getElementById('labOn'), labOff = document.getElementById('labOff');
document.getElementById('switch').addEventListener('click', () => {
  systemOn = !systemOn; track.classList.toggle('on', systemOn); labOn.classList.toggle('hot', systemOn); labOff.classList.toggle('hot', !systemOn); updateStatus();
});
const modeSeg = document.getElementById('modeSeg');
modeSeg.addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; mode = b.dataset.mode; [...modeSeg.children].forEach(x => x.classList.toggle('on', x === b)); });
const scaleSeg = document.getElementById('scaleSeg');
scaleSeg.addEventListener('click', e => { const b = e.target.closest('button'); if (!b) return; scale = b.dataset.scale; [...scaleSeg.children].forEach(x => x.classList.toggle('on', x === b)); map.flyTo({ ...VIEWS[scale], duration: 2200, essential: true }); updateStatus(); });
const playBtn = document.getElementById('play'), bar = document.getElementById('bar'), clock = document.getElementById('clock');
playBtn.addEventListener('click', () => { playing = !playing; playBtn.textContent = playing ? '⏸' : '▶'; });
bar.addEventListener('input', () => { timeT = bar.value / 1000; playing = false; playBtn.textContent = '▶'; updateStatus(); });

const statusEl = document.getElementById('status'), sK = document.getElementById('sKick'), sT = document.getElementById('sTitle'), sB = document.getElementById('sBody');
function updateStatus() {
  const I = intensity();
  if (scale === 'world' || scale === 'europe') {
    statusEl.classList.toggle('ok', systemOn); sK.textContent = systemOn ? 'System active' : 'No integrity layer';
    sT.textContent = systemOn ? (scale === 'world' ? 'One pipeline, any network' : 'Europe in one picture') : 'Scattered national reports';
    sB.textContent = systemOn ? 'The same detector runs on any public GNSS reference network. Add a region by adding stations, not software.' : 'Interference reports stay siloed, with no shared picture.';
    return;
  }
  if (I < 0.05) { statusEl.classList.add('ok'); sK.textContent = 'System active'; sT.textContent = 'Monitoring the Gulf'; sB.textContent = 'Reference stations watch GNSS integrity across the Baltic. Scrub the timeline to run the spoofing event, or zoom out to Europe and the world.'; return; }
  if (!systemOn) { statusEl.classList.remove('ok'); sK.textContent = 'No integrity layer'; sT.textContent = 'Vessels reporting false positions'; sB.textContent = 'A spoofing source is pushing confident but wrong positions onto vessels in the Gulf. Nothing on board flags it, and no one can say where it comes from.'; }
  else { statusEl.classList.add('ok'); sK.textContent = 'System active'; sT.textContent = 'Spoofing located'; sB.textContent = 'The event is isolated to one hotspot in the Gulf of Finland, timed to 14:20-14:52 UTC, and corroborated by the Helsinki and Tallinn stations. Affected vessels are flagged.'; }
}
let _statusTick = 0; setInterval(() => { const I = intensity(); const k = I < 0.05 ? 'c' : (systemOn ? 'w' : 'o'); if (k !== _statusTick) { _statusTick = k; updateStatus(); } }, 150);
updateStatus();
