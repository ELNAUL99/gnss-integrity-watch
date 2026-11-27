# GNSS Integrity Watch — interference explorer

A real-map 3D viewer for GNSS spoofing/jamming detection over the Baltic, built the
proper way: **[deck.gl](https://deck.gl) + [MapLibre GL](https://maplibre.org)** on a
live vector basemap with 3D buildings — not a hand-rolled three.js scene.

CASSINI Hackathon — *Space for Peace and Resilience*, Challenge #1.

## What it shows
- A **real basemap** (CARTO dark, free/keyless).
- **Real 3D buildings** for Helsinki + Tallinn — 6,777 actual OpenStreetMap footprints
  with heights, extruded with a deck.gl `PolygonLayer` (`public/buildings.json`, **no key
  needed**). Set a free MapTiler key (below) to get tile-based 3D buildings worldwide.
- **Reference stations** (EUREF cluster: METG00FIN, SUR400EST, RIGA00LVA, VLNS00LTU,
  VIS000SWE, LAMA00POL, WARN00DEU, BUDP00DNK) with labels.
- **Ships** moving across the Gulf of Finland (deck.gl `ScatterplotLayer`).
- **Interference heatmap** (`HeatmapLayer`) and a pulsing **hotspot** when the system is on.
- **Spoofed vessel positions + scattered noise** when the system is off.
- **Signal arcs** from stations to the event (`ArcLayer`).
- A **timeline** (14:00–15:00 UTC) that runs the spoofing event, a **with / without**
  toggle, **mode** tabs (Ships / Interference / Signal), and **scale** (Helsinki → Baltic
  → Europe → World via `map.flyTo`).

## Run it
```bash
npm install
npm run dev        # opens http://localhost:5173
```

## Build & deploy (gives you a live URL)
```bash
npm run build      # outputs ./dist
```
Deploy `./dist` (a static site) anywhere:
- **Vercel:** `npx vercel deploy --prod` (or import the repo at vercel.com)
- **Netlify:** `npx netlify deploy --prod --dir dist`
- **GitHub Pages / Cloudflare Pages:** publish the `dist/` folder

Because it uses live vector tiles, it must be **hosted** (or run via `npm run dev`) — it
will not run inside a sandboxed claude.ai artifact, which blocks map-tile requests.

## Why deck.gl + MapLibre
This is the industry-standard geospatial stack (the same kind the Espoo 2040 viewer's
polish points to). deck.gl gives GPU layers purpose-built for this story —
`HeatmapLayer`, `ArcLayer`, animated flows, extrusions — over a real basemap, instead of
drawing every building and road by hand.

## Next steps
- **Before/after swipe:** add [`@maplibre/maplibre-gl-compare`](https://github.com/maplibre/maplibre-gl-compare)
  with two synced maps (one with the system, one without) for an Espoo-style split.
- **Animated ship trails:** swap the ship `ScatterplotLayer` for deck.gl `TripsLayer`.
- **Worldwide / photoreal 3D buildings:** paste a free [MapTiler](https://cloud.maptiler.com/account/keys/)
  key into `MAPTILER_KEY` in `src/app.js` (switches the basemap and adds tile buildings
  everywhere), or add Google Photorealistic 3D Tiles for photoreal cities.
- **Globe:** MapLibre supports a globe projection (`map.setProjection({type:'globe'})`)
  for the Europe/World scales.
- Wire in the real detector output (position residuals, per-station C/N₀) in place of the
  scripted demo event.
