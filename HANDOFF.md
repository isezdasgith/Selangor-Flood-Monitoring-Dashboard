# Selangor Flood Monitoring Dashboard — Complete Technical & Project Handoff

**Last updated:** 18 December 2026 (Malaysia Time, UTC+8)  
**GitHub repository:** `https://github.com/isezdasgith/Selangor-Flood-Monitoring-Dashboard` (branch `main`)  
**Workspace root:** `D:\Downloads\GeoLibre`  
**Active project directory:** `D:\Downloads\GeoLibre\Selangor_Monitoring_Combined_PostGIS\Selangor_Monitoring_Combined`

> **Purpose of this document:** If you are starting a fresh AI chat or taking over development, this file contains the complete current state, architecture, feature inventory, design decisions, data sources, API endpoints, database schema, environment quirks, and next-step roadmap so you can resume immediately without losing context.

---

## 1. Executive Summary — What Has Been Built

The **Selangor Flood Monitoring Dashboard** is a live geospatial monitoring, forecasting, and AI assistant platform built on **GeoLibre (MapLibre GL)**, **Python (`http.server` + `psycopg` + `numpy`)**, **PostgreSQL/PostGIS**, and **Ask Hermes (Node.js MCP gateway)**.

### Complete Feature Inventory (as of 18 Dec 2026)

1. **Live JPS Selangor Telemetry & PostGIS Archival**
   - Polls official JPS feeds every ~5 minutes (`water`, `rain`, `alerts`, `sirens`, `sirenStations`, `territories`) and deduplicates history in PostgreSQL/PostGIS (`selangor_monitoring.jps_records` & `feed_state`).
   - Displays ~270 river water-level stations (with per-station Alert/Warning/Danger thresholds), ~320+ rain gauges (Last 1h and Since Midnight), highlighted waterways, siren stations, and JPS camera locations.
   - Automatically flags stale (>90 min), future-dated, offline, or conflicting rainfall readings.

2. **Live Multi-Source Flood & Hazard Intelligence (2-Stage AI Filtered)**
   - **Online Flood News (`Flood_News_Collector.py`):** Polls news feeds every 15 minutes, geolocates Selangor/KL/Putrajaya places, applies 2-stage AI relevance filtering, and displays pins (7d) + area outlines (72h).
   - **Social Media News — X (`X_Flood_Collector.py`):** Automatic hourly multilingual (EN / BM / ZH) X flood collector across 8 region query groups with a persisted 100-post/day MYT budget cap (4 waves of 25 at `00:00`, `06:00`, `12:00`, `18:00` MYT) stored in PostgreSQL `feed_state` (`x_flood_state`).
   - **Pothole & Road Hazard Monitoring (`Pothole_Collector.py`, `pothole_panel.js`):** Collects X pothole reports + accepts direct community photo uploads via **`Report Pothole`** (`POST /full/potholes/report`) verified by **Gemini Vision** (`ai_confidence`, `ai_reason`, `severity`), stored with photo bytes in `selangor_monitoring.pothole_reports`.

3. **30m ESA Copernicus GLO-30 DEM & 3D Elevation Layer (`selangor_dem.py`, `dem_control.js`)**
   - Local 30m bare-earth elevation archive (`services/selangor_dem.npz`, ~21.4 MB) + pre-rendered 3D hillshade hypsometric overlay (`services/selangor_dem_overlay.png`, clipped strictly to Selangor/KL/Putrajaya).
   - Toggleable **`3D Elevation DEM`** front-page button with opacity slider, `3D Tilt` (48° pitch), and live cursor hover elevation readout (`/full/api/elevation?lon=...&lat=...`).
   - Always stays stacked strictly **below** Storm Watch, Live Rain Runoff, Simulate Rain, and Flood Forecast polygons so terrain colours never wash out flood/rain overlays.

4. **1–6h Flood Risk Forecast (`flood_forecast.py`, `flood_ml.py`, `tide_service.py`, `forecast_bar.js`)**
   - Pure live JPS telemetry + **Tide-Aware Split ML v2** nowcast (`Now`, `+1h`, `+3h`, `+6h`) — **no synthetic/fake telemetry** and **no database persistence of forecasts** (on-demand recalculation from saved JPS history).
   - **Port Klang Tide Integration & Split ML v2 (18 Dec 2026):**
     - `tide_service.py` fetches free hourly Port Klang sea-level height (`3.00°N, 101.39°E`) from Open-Meteo Marine (3h refresh, disk-cached in `port_klang_tide_cache.json`, with a 4-constituent `M2/S2/K1/O1` harmonic fallback).
     - `flood_ml.py` auto-detects empirically tidal Selangor gauges (**23 gauges** with `r = 0.45–0.992`, per-station amplitude `alpha` & upstream lag `-0.5h..+3.0h` fitted strictly on the training split) and trains **separate residual Ridge models for Tidal vs. Inland gauges** + a tide-aware calibrated Logistic Alert classifier.
     - Unbiased bidirectional exponentially saturating physics (`tau = 1.2h`) allows receding rivers and outgoing tides to step down cleanly below Alert instead of clamping slopes to zero.
     - **24h Flatline / Stuck-Sensor QC (WMO / Nevo et al., 2022):** Automatically flags and suppresses JPS gauges frozen within `≤ 1 cm` over `≥ 18h` (`≥ 8` readings) while reporting `Alert/Warning/Danger` (e.g. `BSBM0004` stuck at `2.80 m` for 7 days).
     - **Chronological 25% Holdout Verification (Live **`Accuracy & Tide`** scorecard on `Flood Outlook` bar & `/full/api/forecast-accuracy`):** `+1h` RMSE `6.0 cm` (`+33.6%` skill, `76.9%` crossing precision), `+3h` RMSE `11.5 cm` (`+56.4%` skill, `88.9%` precision, tidal RMSE cut `73.0 → 19.1 cm`), `+6h` RMSE `15.4 cm` (`+61.4%` skill, `85.7%` precision / `78.3%` recall).
   - **Nevo et al. (2022) Operational Upgrades (17 Dec 2026):**
     - **Hindcast + Forecast Rain Coupling:** `+1h / +3h / +6h` river projections query `StormWatchService.forecast_rain_at()` at each river gauge's exact coordinates and add a conservative, soil-wetness-adjusted future river lift when incoming rain is Moderate/Heavy (`≥ 7.0 mm/6h`; light rain adds `0.0 m` to prevent false alarms).
     - **6-Basin Upstream → Downstream River Wave Routing:** Active river gauges are grouped into Selangor's 6 real river basins (`Klang`, `Langat`, `Selangor`, `Bernam`, `Buloh`, `Sepang`) so surging higher-elevation upstream gauges (`≥ 4 m` higher on 30m DEM, `2.5–32 km` upstream) propagate a time-lagged flood wave (`~6 km/hr`) to downstream gauges. Both **`Upcoming Storm Watch`**, **`Upstream river wave`**, and **`Port Klang tide`** are shown transparently in station/zone popups and Ask Hermes.
   - Filters out calm/steady rivers and normal dry rising tides below Alert so only genuine alerts/surges appear cleanly on the map, with an explicit **`All clear (0 active zones)`** / **`N active zones`** indicator on the `Flood Outlook` bar.
   - Connected 30m DEM terrain flood spread with D8 downhill routing and RFC 7946 dry-hill hole cutouts (`rings_to_geojson_geometry`).
   - Note: Clicking Flood Outlook time horizons does **not** auto-toggle the 3D Elevation DEM layer.

5. **48-Hour AI Ensemble `Storm Watch (AI)` (`storm_watch.py`, `storm_watch_ui.js`)** *(Built 16–17 Dec 2026)*
   - Powered by **free open-data ECMWF AIFS ENS** (51-member AI ensemble, `0.25°` / ~25 km, `CC BY 4.0`) fetched directly from `dynamical.org` S3 Icechunk store (`icechunk`, `zarr`, `xarray`), refreshed every 45 minutes with disk caching (`services/storm_watch_cache.json`, schema v5).
   - Combined with live official **METMalaysia warnings** (`https://api.data.gov.my/weather/warning?limit=20`, refreshed every 15 minutes).
   - **16 smooth 3-hour frames (48h)** with Play/Pause animation, timeline scrubber, quick jumps (`Now`, `+6h`, `+12h`, `+24h`, `+36h`, `+48h`), draggable panel (position persisted in `localStorage`), and clickable SVG `p10–p90` uncertainty chart.
   - **`Likely (p50)` vs `Worst-Case (p90)`** toggle + **51-member agreement confidence %**.
   - **Exact Selangor District Polygon Masking:** Chart bars, peak district readout, and peak coordinates are computed strictly inside the 11 real district polygons from `SelangorMonitoring.geolibre` on the exact upsampled smooth radar grid (`factor=4`), preventing offshore Straits of Malacca or neighbouring Pahang/Perak rain from leaking into Selangor stats.
   - **Graduated Isohyet Contour Map Styling & Glowing Peak District Outlines:** Trace drizzle (`< 2.5 mm/6h`) stays cleanly dark/unshaded. Above `2.5 mm/6h`, renders an 8-band progressive radar fill (`2.5 → 3.5 → 5.0 → 7.0 → 11.0 → 15.0 → 24.0 → 35.0 mm/6h`) paired with graduated contour outlines (`selangor-storm-watch-outline`) clipped strictly beneath `layer-selangor-state-mask`, plus glowing colour-coded **Peak District boundary outlines** (supporting tied peak districts within `0.1 mm`, e.g., `Petaling, KL & Gombak`), and toggleable `0.12°` (~13 km) surface wind direction arrows (`→ Wind`). Cache schema `v6` also stores compact `short_grids` for sub-millisecond `forecast_rain_at()` lookups by `FloodForecaster`.
   - **Honest JPS Malaysia Rain Standardisation:** Displays the raw transparent `Model 25 km avg: X.X mm/6h` alongside a calibrated **`Est. local gauge burst: ~lo–hi mm/hr`** (`1.7x–2.5x`, midpoint `2.1x`, validated against the 16 Dec Klang storm where `7.7 mm/6h` model avg produced `17–22 mm/hr` at live JPS gauges) and JPS legend (`Light 1–10/h`, `Mod 11–30/h`, `Heavy 31–60/h`, `V.Heavy >60/h`).
   - **`Preview Peak on 30m DEM Terrain`** one-click button routes the forecast peak's realistic JPS-equivalent local burst directly onto the 30m Copernicus DEM terrain engine.
   - **WeatherNext 3 Ready:** Designed with a clean provider abstraction so **Google WeatherNext 3 (`0.1°` hourly)** can drop straight into Storm Watch once Google approves the user's submitted WeatherNext data access request.

6. **Front-Page `Live Rain Runoff` & `Simulate Rain` (`live_runoff_ui.js`, `flood_forecast.py`, `forecast_bar.js`)** *(Built 16 Dec 2026)*
   - Both **`[Live Rain Runoff · N]`** (blue, with 60s auto-updating count badge of actively raining JPS gauges) and **`[Simulate Rain]`** (amber, promoted out of hidden `Flood forecast` bar) sit permanently on the bottom-left front-page dock.
   - **`Live Rain Runoff`** reads 100% real live JPS rain gauge readings:
     - Switch between **`Last 1h (mm/hr)`** (threshold pills `≥ 5`, `≥ 11 JPS Mod+`, `≥ 31 JPS Heavy+`) and **`Today Total (mm)`** (`≥ 10`, `≥ 20`, `≥ 40 mm`).
     - Deduplicates co-located `(F2)` / legacy gauges within `0.45 km`, couples with each location's live **7-day Antecedent Precipitation Index (API)** soil wetness and **nearby live JPS rivers (`≤ 4.5 km`)**, and spatially clusters neighbouring raining gauges (`≤ 9.5 km`) onto **one shared 30m DEM grid** so downhill runoff merges and compounds naturally.
     - Includes clickable basin & gauge popups, **`Zoom to Active Rain`**, clickable top-gauge list, **`→ Flow`** downhill arrows toggle, 60-second automatic refresh, and draggable panel.
   - **`Simulate Rain`** supports up to 12 interactive multi-point rain spots on one shared 30m DEM grid (merged valleys compound water depth +65%), live or custom soil wetness, JPS rain presets, and a draggable card independent of the `Flood forecast` layer.
   - **Terrain Physics Calibrations (16 Dec):** Phase-locked DEM subgrid origins (`r_start // stride * stride`) prevent slider parity jumps; RFC 7946 `rings_to_geojson_geometry` cuts out elevated dry hills cleanly; calibrated Light/Moderate water head keeps Light rain (`5 mm/hr`) compact (`~0.05 km²` at Taman Sri Muda) while Heavy/Very Heavy (`75 mm/hr`) overtops basins (`~10.9 km²`). *(Note: 30m DEM models surface terrain pooling only and does not include underground storm drains, pumps, or retention gates.)*

7. **Road & Critical Facility Exposure Overlay (`road_impact.py`, `road_impact_ui.js`, `selangor_infra.json`)** *(Built 18 Dec 2026)*
   - Cached real OpenStreetMap Selangor + KL + Putrajaya infrastructure (`services/selangor_infra.json`, ~3.57 MB, loads in `~75 ms`): **117 Hospitals**, **66 Bomba fire stations**, **1,198 PPS relief schools/halls**, and **13,583 road segments** (`8,192 km` of motorways/trunks/primary/named secondary roads, tagged with OSM `bridge=yes` / `layer >= 1` elevated bridge awareness).
   - Intersects active `Simulate Rain`, `Live Rain Runoff`, or `1–6h Flood Forecast` footprints and reports honest spatial flood-zone exposure (`Low` yellow / `Moderate` orange / `High Core` red) and exposed `km` without claiming official road closures or street water depth.
   - Highlights full affected major highway corridors transitioning smoothly from **Emerald Green (`Clear Hwy`) → Lime → Yellow → Orange** approaching the flood footprint, then **Yellow / Orange / Red** inside the zone, while skipping elevated bridges and flagging Hospitals/Bomba/PPS as **`In zone`** or **`Nearby (<1.2 km)`** (plus a dry-day `Show all Hospitals & Bomba` toggle).

8. **Unified Centered Dock, Fullscreen Support & Mobile Polish** *(Updated 18 Dec 2026)*
   - Automatic desktop-width mobile viewport (`<meta name="viewport" content="width=1024, viewport-fit=cover">`) in `dashboard_startup.js` and `monitoring_http.py` so mobile phones (e.g. Samsung S26 Ultra) open directly in full desktop layout without tapping "Desktop site".
   - All **7** front-page buttons live inside one centered dark-glass dock (`#selangor-main-dock`, completely clear of the `30 km` scale bar and JPS panel), grouped cleanly with vertical dividers:
     `[Storm Watch (AI)] [Live Rain Runoff · N] [Simulate Rain]` | `[Road Exposure] [3D Elevation DEM]` | `[Report Pothole] [Ask Hermes]`
   - **Ask Hermes** starts closed by default (`showChat(false)`) and toggles the bottom-right resizable chat drawer cleanly.
   - **Fullscreen overlay preservation (`fullscreenchange`):** Automatically moves the unified dock, floating timeline bars, panels, and Ask Hermes into GeoLibre's fullscreen container when entering fullscreen (and back to `document.body` on exit).
   - Gzip compression (`compress=True`) enabled on all heavy JSON/GeoJSON endpoints.

9. **Ask Hermes AI Assistant (`Start_Hermes_Chat.cjs`, `hermes_chat.py`, `hermes_panel.js`)**
   - **18 read-only MCP tools** querying the local API on port `8781` (including `road_flood_impact` and the upgraded `flood_risk_forecast` returning live Port Klang tide & holdout verification metrics), plus clickable **Show on map** and **Visualize on map** buttons and a resizable chat window.

---

## 2. Folder Structure & Key Files

All paths below are relative to `D:\Downloads\GeoLibre\Selangor_Monitoring_Combined_PostGIS\Selangor_Monitoring_Combined` unless noted.

| File / Folder | Responsibility |
| --- | --- |
| `Start_Selangor_Monitoring.cmd` | Windows launcher for `services/Start_Selangor_Monitoring.py` |
| `services/Start_Selangor_Monitoring.py` | Main entry point: initializes PostGIS, starts collectors, `FloodForecaster`, `StormWatchService`, and local (`8781`) + public (`8782`) HTTP servers |
| `services/monitoring_http.py` | HTTP router for `/full/`, `/map/*.geojson`, `/api/*`, `/full/api/*`, gzipped responses, static script injection, viewport rewriting, and Hermes chat proxy |
| `services/monitoring_schema.sql` | PostGIS schema (`selangor_monitoring`) defining all 5 tables and GiST/time indexes |
| `services/monitoring_store.py` | PostgreSQL/PostGIS persistence layer, district lookup, timestamp normalization, and trend helpers |
| `services/monitoring_queries.py` | SQL analytics powering Hermes tools (`rainfall_ranking`, `water_alerts_overview`, `threshold_exceedance_summary`, `district_overview`, `compare_stations`, etc.) |
| `services/jps_web_relay.py` | Upstream JPS Selangor HTTP feed reader & error formatter |
| `services/selangor_dem.py` | 30m Copernicus GLO-30 DEM loader, bare-earth filter, D8 downhill routing, `connected_terrain_spread`, `multi_point_terrain_spread`, `rings_to_geojson_geometry`, and hillshade PNG builder |
| `services/selangor_dem.npz` | Cached 30m Copernicus DEM elevation matrix for Selangor (~21.4 MB) |
| `services/selangor_dem_overlay.png` | Pre-rendered Selangor-clipped 3D hillshade elevation PNG (~2.5 MB) |
| `services/flood_forecast.py` | 1–6h tide-aware hybrid flood risk nowcast, 24h flatline stuck-sensor QC, `simulate_rain_multi()`, `live_rain_runoff()`, and `accuracy_summary()` |
| `services/flood_ml.py`, `services/flood_ml_model.json` | Tide-aware split Tidal/Inland residual Ridge + calibrated Logistic v2 models trained on live JPS history with chronological holdout scorecard |
| `services/tide_service.py` | Live Port Klang sea-level & tide service (Open-Meteo Marine + 4-constituent `M2/S2/K1/O1` harmonic fallback, disk-cached in `port_klang_tide_cache.json`) |
| `services/road_impact.py`, `services/road_impact_ui.js`, `services/selangor_infra.json` | Selangor OSM Road & Critical Infrastructure flood-exposure engine, full highway corridor gradient overlay, and cached OSM dataset (`117` hospitals, `66` Bomba, `1,198` PPS, `13,583` roads) |
| `services/storm_watch.py` | 48h AI Ensemble Storm Watch (`ECMWF AIFS ENS` via `dynamical.org` Icechunk + METMalaysia warnings, exact 11-district polygon masks, 8-band contours, wind arrows, JPS burst downscaling, disk cache `storm_watch_cache.json`) |
| `services/Flood_News_Collector.py`, `Flood_News_Places.json`, `Flood_News_Areas.geojson` | Online flood news scraper, 2-stage AI filter, and Selangor geolocation |
| `services/X_Flood_Collector.py`, `X_Flood_Queries.json` | Hourly multilingual (EN/BM/ZH) X flood collector with persisted 100-post/day MYT ledger |
| `services/Pothole_Collector.py`, `Pothole_Queries.json` | X pothole collector + community photo upload + Gemini Vision verification |
| `services/hosted_map.py`, `SelangorMonitoring.geolibre` | GeoLibre project definition, layer styles, and Selangor district boundary polygons (`selangor-district-boundaries`) |
| `services/dashboard_startup.js` | Runtime bootstrap injected into `/full/index.html`: sets `1024px` mobile viewport, loads project URL, injects all custom UI scripts, builds unified centered `#selangor-main-dock`, and handles `fullscreenchange` overlay reparenting |
| `services/live_runoff_ui.js` | `[Live Rain Runoff · N]` & `[Simulate Rain]` buttons, draggable Live Rain Runoff panel, 60s badge polling, and clickable runoff/gauge map popups |
| `services/forecast_bar.js` | Centered `Flood Outlook` horizon bar (`Now / +1h / +3h / +6h`), live `All clear / N active zones` badge, **`Accuracy & Tide`** verification popover, draggable multi-point `Simulate Rain` panel, and `window.__selangorRainSim` bridge |
| `services/storm_watch_ui.js` | `[Storm Watch (AI)]` button, draggable 48h card, p10–p90 SVG chart, timeline player, graduated isohyet contour outlines, wind arrows toggle, and `Preview Peak on 30m DEM Terrain` |
| `services/dem_control.js` | `[3D Elevation DEM]` button, opacity/3D-tilt legend, and live hover elevation readout |
| `services/pothole_panel.html`, `services/pothole_panel.js` | `[Report Pothole]` photo upload modal & community submission flow |
| `services/Start_Hermes_Chat.cjs`, `services/hermes_chat.py`, `services/hermes_panel.html`, `services/hermes_panel.js` | Node.js MCP server (18 tools), gateway proxy, rate limiter, and resizable Ask Hermes chat UI (auto-closed on load) |
| `D:\Downloads\GeoLibre\GeoLibre-Web-Source` | Upstream GeoLibre web app source and compiled `apps\geolibre-desktop\dist\` served at `/full/` |

---

## 3. Running & Sharing the Dashboard

### Prerequisites & Python Environment

- **Python:** `C:\Users\User\AppData\Local\Programs\Python\Python313\python.exe` (Python 3.13)
- **Installed Python packages** (see `requirements.txt`):
  - `psycopg[binary]>=3.2,<4`
  - `numpy`
  - `icechunk`, `zarr`, `xarray` *(required for ECMWF AIFS ENS Storm Watch)*
- **Node.js:** v26+ (for `Start_Hermes_Chat.cjs` and `node --check`)
- **PostgreSQL + PostGIS:** `127.0.0.1:5432`, database `Selangor Geolibre Dashboard`, user `postgres`
- **Environment variables** (stored in Windows User Registry `HKCU\Environment` — **NEVER commit to git**):
  - `PGPASSWORD` — PostgreSQL password
  - `GEMINI_API_KEY` — Gemini Vision / AI collector filtering key
  - `X_BEARER_TOKEN` — X API bearer token (optional; pass `--x-demo` to skip X API calls)

### Local Only

```powershell
Set-Location 'D:\Downloads\GeoLibre\Selangor_Monitoring_Combined_PostGIS\Selangor_Monitoring_Combined'
.\Start_Selangor_Monitoring.cmd
```

Open `http://127.0.0.1:8782/full/`. Check `http://127.0.0.1:8781/status.json` for feed timestamps and counts.

### Public Sharing via Cloudflare Quick Tunnel (3 PowerShell Tabs)

**Tab 1 — Cloudflare Tunnel:**
```powershell
& 'C:\Program Files (x86)\cloudflared\cloudflared.exe' tunnel --url http://127.0.0.1:8782
```
Copy the `https://<name>.trycloudflare.com` origin it prints. *(Note: if `trycloudflare.com` fails with `DNS_PROBE_FINISHED_NXDOMAIN`, reconnect Cloudflare WARP / enable Cloudflare DNS-over-HTTPS so ISP DNS doesn't drop quick-tunnel subdomains.)*

**Tab 2 — Dashboard + Collectors:**
```powershell
Set-Location 'D:\Downloads\GeoLibre\Selangor_Monitoring_Combined_PostGIS\Selangor_Monitoring_Combined'
$publicUrl = Read-Host 'Paste the Cloudflare HTTPS origin'
.\Start_Selangor_Monitoring.cmd --public-base $publicUrl
```

**Tab 3 — Ask Hermes Chat (optional):**
```powershell
Set-Location 'D:\Downloads\GeoLibre\Selangor_Monitoring_Combined_PostGIS\Selangor_Monitoring_Combined'
node .\services\Start_Hermes_Chat.cjs
```

Share `https://<name>.trycloudflare.com/full/`.

### Ports

| Port | Service |
| --- | --- |
| `5432` | Local PostgreSQL / PostGIS |
| `8781` | Local monitoring API, status page, and Hermes MCP data backend |
| `8782` | Public/browser GeoLibre dashboard (only target for `cloudflared`) |
| `8643` | Local Hermes gateway |

---

## 4. Key HTTP Endpoints (`monitoring_http.py`)

| Route | Purpose |
| --- | --- |
| `/full/` | Full GeoLibre web dashboard with injected UI scripts and `1024px` mobile viewport |
| `/full/project.geolibre.json` | Dynamic hosted GeoLibre project pointing to current origin's map feeds |
| `/full/api/forecast-accuracy` | Live Port Klang tide status + chronological holdout verification scorecard (`+1h / +3h / +6h` RMSE, skill %, tidal/inland breakdown, alert precision/recall) |
| `/full/api/road-impact?mode=live\|simulate\|forecast\|facilities` | Selangor OSM road & critical facility spatial flood exposure + full affected highway corridor gradients (gzipped) |
| `/full/api/storm-watch?scenario=p50\|p90&refresh=0\|1` | 48h ECMWF AIFS ENS + METMalaysia warnings payload (gzipped) |
| `/full/api/live-rain-runoff?metric=1h\|today&min_mm=11&count_only=0\|1` | Live JPS raining-gauge 30m DEM runoff basins, flow lines, gauge pins & badge counts (gzipped) |
| `/full/api/simulate-rain?spots=lon,lat,rain;...&wetness=live&horizon=3` | Multi-spot interactive 30m DEM rainfall simulator (gzipped) |
| `/full/api/elevation?lon=...&lat=...` | Bilinearly interpolated 30m Copernicus elevation + zone name |
| `/full/selangor-dem.png` | Pre-rendered Selangor-clipped 3D hillshade elevation PNG |
| `/map/flood-forecast-districts.geojson?horizon=0\|1\|3\|6` | 1–6h Flood Risk Forecast terrain contours (gzipped) |
| `/map/flood-forecast-stations.geojson?horizon=0\|1\|3\|6` | Active/rising JPS river forecast markers (gzipped) |
| `/map/<feed>.geojson`, `/map/flood-news*.geojson`, `/map/x-flood*.geojson`, `/map/potholes.geojson` | Live JPS, news, X social, and pothole GeoJSON layers |
| `/full/potholes/report` (`POST`) & `/full/potholes/photo/<id>` (`GET`) | Community pothole photo submission (Gemini Vision verified) & photo serving |
| `/full/hermes/chat` (`POST`) | Browser chat proxy to local Hermes gateway (12 req/min, 2 concurrent, max 1,500 chars) |

---

## 5. Database Schema (`selangor_monitoring`)

Database: `Selangor Geolibre Dashboard` (`127.0.0.1:5432`, user `postgres`).

| Table | Purpose |
| --- | --- |
| `selangor_monitoring.feed_state` | Latest saved JPS feed snapshots, collection timestamps, and persisted `x_flood_state` / `pothole_state` collector cursors & daily budget ledgers |
| `selangor_monitoring.jps_records` | Historical JPS river, rain, alert, siren, and territory readings with `observed_at`, `first_collected_at`, `payload` (jsonb), and `geom` (Point, 4326) |
| `selangor_monitoring.flood_reports` | Archived online news reports keyed by URL, with place matches and GeometryCollection |
| `selangor_monitoring.x_flood_reports` | Archived multilingual X flood posts (`en`/`ms`/`zh`/`mixed`) keyed by `post_id` |
| `selangor_monitoring.pothole_reports` | X and community pothole reports with `severity`, `verification_status`, `ai_confidence`, `ai_reason`, and uploaded `photo_bytes` |

---

## 6. Ask Hermes MCP Tools (18 Total in `Start_Hermes_Chat.cjs`)

| Tool | Purpose |
| --- | --- |
| `find_jps_stations` | Find station names/codes by partial name, code, or district |
| `station_history` | Historical readings/trends for an exact station code/name |
| `water_level_ranking` | Rank stations by median daily water levels (default 30d) |
| `threshold_exceedance_ranking` | Rank stations by Alert/Warning/Danger exceedance frequency (1–366d) + Visualize button |
| `rainfall_ranking` | Wettest current JPS rain gauges & districts (1h / today) + Visualize button |
| `water_alerts_overview` | All current river gauges at Alert/Warning/Danger + Visualize button |
| `flood_reports` | Saved online flood news by publication time |
| `social_flood_reports` | Archived unverified X flood posts by place/language/time |
| `pothole_reports` | Saved AI-verified & community pothole reports by district/severity |
| `district_overview` | Latest river levels, rainfall, telemetry alerts & freshness for one district |
| `threshold_history` | Observed Alert/Warning/Danger episodes over up to 7 days |
| `compare_station_readings` | Side-by-side comparison of 2–5 water or rain stations in MYT |
| `search_flood_reports` | Search archived news by place name or alias |
| `show_jps_station_on_map` | Emit clickable **Show on map** button zooming to a station |
| `visualize_on_map` | Emit clickable **Visualize on map** button toggling layers, callouts & district focus |
| `flood_risk_forecast` | Query the 1–6h tide-aware hybrid JPS + ML v2 flood risk forecast (includes live Port Klang tide & holdout verification metrics) |
| `storm_watch_48h` | Query the 48h ECMWF AIFS ENS AI Storm Watch + METMalaysia warnings |
| `road_flood_impact` | Query Selangor OSM highways, hospitals, Bomba & PPS intersecting active Live Runoff or 1–6h Flood Forecast zones |

---

## 7. Known Technical Quirks & Important Conventions

1. **MapLibre Layer Ordering (CRITICAL):**
   - `selangor-storm-watch-fill`, `selangor-storm-watch-outline`, and `selangor-storm-watch-wind` **must** be inserted strictly **below** `layer-selangor-state-mask` so contours and wind arrows clip cleanly to Selangor's exact border on the very first frame.
   - `selangor-copernicus-dem-layer` **must** stay below Storm Watch, Live Rain Runoff, Simulate Rain, and Flood Forecast layers (managed via `findInsertBeforeId` in `dem_control.js`).
2. **Marching Squares Winding & Dry Holes (`_trace_mask_polygons`):**
   - Outer boundaries have negative shoelace area (`< 0`); interior dry holes have positive shoelace area (`> 0`). Always pass rings through `rings_to_geojson_geometry` (`selangor_dem.py`) or `_rings_to_geometry` (`storm_watch.py`) so dry pockets/hills are cut out as RFC 7946 holes instead of double-filling and glowing twice as bright!
3. **DEM Subgrid Parity (`selangor_dem.py`):**
   - Always snap `r_start` and `c_start` to multiples of `stride` (`(r_start // stride) * stride`) so changing rain sliders or thresholds never flips subsampling parity.
4. **Git Push on Windows:**
   - Local `.git/config` uses `schannel`, which can throw `SEC_E_UNTRUSTED_ROOT` on this machine. Push cleanly with:
     ```powershell
     git -c http.sslBackend=openssl push origin main
     ```
5. **Frontend vs. Backend Reload:**
   - Editing `.js` UI files under `services/` (`storm_watch_ui.js`, `live_runoff_ui.js`, `forecast_bar.js`, `dem_control.js`) only requires a browser hard refresh (`Ctrl + Shift + R`).
   - Editing `.py` backend files requires restarting `Start_Selangor_Monitoring.cmd`.
6. **MapLibre `isStyleLoaded()` Caveat (CRITICAL):**
   - Calling `map.addSource(...)` or `source.setData(...)` on a GeoJSON source immediately makes `map.isStyleLoaded()` return `false` while MapLibre's worker parses tiles. Never gate `map.addLayer(...)` on `map.isStyleLoaded()` after `addSource`/`setData`; use `isStyleReady(map)` (`map.isStyleLoaded() || map.getStyle()?.layers?.length > 0`) **before** adding sources/layers.
7. **Runtime Caches Excluded from Git:**
   - `services/storm_watch_cache.json` and `services/port_klang_tide_cache.json` are auto-generated runtime caches; both are `.gitignore`d and never committed.

---

## 8. Roadmap & Pending Next Steps

1. **Google WeatherNext 3 Integration (`storm_watch.py`):**
   - The user has submitted Google DeepMind's **WeatherNext 3 Data Request Form** (`developers.google.com/weathernext`) for free research/pre-computed access (`0.1°` / ~10 km resolution, hourly updates — ~2.5× sharper than ECMWF AIFS's `0.25°` / 6-hourly feed).
   - Once approval arrives, add a `'weathernext3'` provider inside `services/storm_watch.py` returning the exact same `timeline` + `frames` payload format (zero UI rewrite needed; adjust the `0.1°` local burst downscaling factor from `1.7x–2.5x` down to `~1.15x–1.5x` since `0.1°` averages over a much smaller ~10 km square).
2. **Real-World Validation & Calibration:**
   - Continue comparing `Storm Watch (AI)` predictions and `Live Rain Runoff` basins against actual Selangor afternoon rainstorms and JPS gauge peaks to fine-tune thresholds and document accuracy for supervisor review (Dr. Chua).
3. **Optional Future Enhancements:**
   - Add a `storm_watch` historical verification log (forecast vs. observed JPS rain) for academic evaluation.
   - Explore adding drainage/retention-pond vectors or river cross-section data if JPS provides them to improve urban runoff realism beyond bare-earth 30m DEM terrain.
