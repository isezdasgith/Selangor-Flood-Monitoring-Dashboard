<img width="1370" height="914" alt="image" src="https://github.com/user-attachments/assets/47deef48-0350-495d-ad3d-398f59f627cd" />
<img width="1919" height="920" alt="image" src="https://github.com/user-attachments/assets/1d60bfca-9f75-4857-a8f5-e7b6f91c5bfb" />

# Selangor Flood Monitoring Dashboard (GeoLibre + PostGIS + Ask Hermes)

A real-time flood monitoring, forecasting, and geospatial intelligence dashboard for **Selangor, Kuala Lumpur, and Putrajaya**, combining official JPS hydrological telemetry, **1–6h tide-aware ML flood forecasting**, **48h multi-model AI Storm Watch (Combined Google WeatherNext 3 + ECMWF AIFS · 115 AI members)**, **Past-Storm "Time Machine" Replay** from PostGIS archives, **30m Copernicus DEM terrain runoff, simulation & Flood Hotspots (HAND + TWI + PostGIS history)**, **OSM Road & Critical Facility Exposure**, **Satellite Change Detection (`Sat Waste Scan` — Sentinel-2 Optical + Sentinel-1 SAR Radar + Gemini Vision AI Triage)**, flood news & multilingual X social reports, community pothole verification, PostgreSQL/PostGIS archiving, and **Ask Hermes** (20 read-only MCP tools with interactive GeoLibre map visualizations).

## Key Features

- **Official JPS Telemetry (every 5 min):** Collects and deduplicates river water levels, rainfall gauges, telemetry alerts, siren notifications, and siren stations into PostgreSQL/PostGIS (`selangor_monitoring.jps_records`).
- **48-Hour Multi-Model AI `Storm Watch (AI)`:** Combines **Google DeepMind WeatherNext 3** (`0.1°` hourly, 64 members) and **ECMWF AIFS ENS** (`0.25°` 6h, 51 members) into a **115-member Combined forecast** using true BMA mixture-distribution quantiles (`p10/p50/p90`) and a live **location-aware Model Agreement** badge, plus 1-click switching to individual `WeatherNext 3` and `ECMWF AIFS` views, live **METMalaysia warnings**, wind vectors, and automatic zero-crash fallback to free ECMWF AIFS if Google login is not configured.
- **1–6h Tide-Aware Hybrid Flood Risk Forecast:** Combines live JPS water levels, Port Klang tide forecasts (`Open-Meteo Marine` + harmonic fallback), split Tidal/Inland Ridge + calibrated Logistic ML v2 models, 6-basin upstream-to-downstream wave routing, Storm Watch rainfall coupling, 7-day stuck-sensor QC, and a live `Accuracy & Tide` verification scorecard.
- **Past-Storm "Time Machine" Replay (`Storm Replay`):** Replays historical Selangor storm episodes directly from saved PostGIS JPS telemetry (`Recorded Storms` sorted newest-first, plus `24h`, `72h`, and `7d` views) with Play/Pause/speed controls, clickable peak-rain timeline chart, stuck-sensor filtering, chronological Flood News & X report overlays, and transparent offline-gap indicators.
- **30m Copernicus DEM Terrain Runoff, Simulator, Flood Hotspots & Road Exposure:** Toggleable `3D Elevation DEM`, structural `Flood Hotspots` (HAND + TWI + PostGIS JPS/news flood history with Combined, Terrain Only, and History Only modes plus interactive hover/click inspection), live raining-gauge terrain runoff (`Live Rain Runoff`), multi-spot `Simulate Rain`, and OpenStreetMap `Road & Facility Exposure` highlighting affected highway corridors, hospitals, Bomba fire stations, and PPS shelters.
- **Satellite Change Detection (`Sat Waste Scan` — Sentinel-2 Optical + Sentinel-1 Radar + Gemini Vision AI):** 100% free multi-sensor orbital change detection via Microsoft Planetary Computer (`320×320` grid, `3M / 6M / 12M` across 11 Selangor/KL corridors or any custom **`Scan Map View`** area). Fuses ESA cloud/shadow-masked Sentinel-2 L2A optical (`ΔNDVI`, `ΔBSI`, Red+SWIR anti-shadow brightness gate) with same-orbit cloud-penetrating Sentinel-1 RTC SAR radar (`ΔVV/ΔVH dB`), displays **interactive Before/After 10m RGB & SAR comparisons (Side-by-Side + Swipe Slider)** synced 1-to-1 with numbered map pins, and includes a **`✨ AI Filter Top Suspects`** button using Gemini Vision to visually review every site and auto-hide construction grids, urban areas, farms, and clouds.
- **Online Flood News, Multilingual X & Community Pothole Reports (`Reports & News`):** Unified coverage across **Selangor, Kuala Lumpur, and Putrajaya** combining 5 direct Malaysian news sites + **Google News RSS (BM/EN)** + **Oriental Daily Central & Society RSS (ZH)** (7d live pins / 72h outlines), multilingual (EN/BM/ZH) X collection targeting official Malaysian traffic, rescue & council accounts (`@plustrafik`, `@llmtrafik`, `@DBKL2u`, Selangor councils) with a **storm-triggered adaptive budget** (`40/day` calm → `100/day` active storm), instant local OSM road/highway geocoding (`services/local_geocoder.py`), and pothole monitoring combining X, free BM/EN/ZH news RSS, and Gemini Vision community photo uploads (14d live pins, coordinated via `services/gemini_rate_limit.py`). All report layers, the **`Include archived history (>7d / >14d)`** toggle, and `Report Pothole` live in a dedicated **`Reports & News`** dock card, and archived records can also be plotted anytime via Ask Hermes **`Visualize on map`**.
- **Ask Hermes AI Assistant (20 read-only MCP tools):** Embedded in `/full/` via a dedicated local Hermes gateway (`127.0.0.1:8643`), returning live telemetry, flood forecasts, Storm Watch model agreement, flood hotspots, road exposure, satellite change detection scans, news/X/pothole records, and clickable **Show on map** / **Visualize on map** actions.
- **Shareable Web Dashboard:** Serves a read-only viewer at `/` and the full GeoLibre Web app + Ask Hermes at `/full/` on port `8782` (designed for Cloudflare Quick Tunnel sharing while keeping PostgreSQL `5432`, local API `8781`, and Hermes `8643` strictly local).

## Repository Layout

| Path | Purpose |
| --- | --- |
| `Start_Selangor_Monitoring.cmd` | Windows launcher for the dashboard, collectors, and web servers |
| `SelangorMonitoring.geolibre` | Saved GeoLibre map project (layers, styles, popups, legend, identify list) |
| `Selangor_Monitoring_Plugin.zip` | Local GeoLibre Desktop plugin package (`JPS layers`, `Cameras`, `Flood news`, `Social Media News`, map visualization bridge) |
| `web-plugin/selangor-monitoring-dashboard/` | Source copy of the hosted `/full/` GeoLibre Web plugin (`index.js`, `style.css`, `plugin.json`) |
| `services/Start_Selangor_Monitoring.py` | Main entrypoint starting JPS, news, X, pothole, forecast, and Storm Watch services + HTTP servers |
| `services/monitoring_schema.sql` | PostGIS schema (`feed_state`, `jps_records`, `flood_reports`, `x_flood_reports`, `pothole_reports`) |
| `services/monitoring_store.py`, `services/monitoring_queries.py` | Database archiving, station history, rankings, threshold exceedances, and visualization actions |
| `services/monitoring_http.py`, `services/hosted_map.py` | Local API (`8781`), public dashboard (`8782`), GeoJSON endpoints, and `/full/` hosting |
| `services/storm_watch.py`, `services/weathernext_login.py`, `services/storm_watch_ui.js` | 48h Multi-Model AI Storm Watch (Combined 115-member + WeatherNext 3 + ECMWF AIFS + METMalaysia warnings) and one-time Google login helper |
| `services/flood_forecast.py`, `services/flood_ml.py`, `services/tide_service.py` | 1–6h tide-aware hybrid flood forecast, Port Klang tide service, 7-day stuck-sensor QC, live rain runoff & rainfall simulator |
| `services/selangor_dem.py`, `services/flood_hotspots.py`, `services/flood_hotspots_ui.js` | 30m Copernicus DEM terrain routing and Flood-Prone Hotspots susceptibility engine (HAND + TWI + PostGIS history) |
| `services/storm_replay.py`, `services/storm_replay_ui.js` | Past-Storm "Time Machine" Replay engine & interactive playback bar from PostGIS JPS, Flood News, and X archives |
| `services/road_impact.py`, `services/road_impact_ui.js` | OSM highway, hospital, Bomba, and PPS flood exposure overlay |
| `services/satellite_change.py`, `services/satellite_change_ui.js` | Free Copernicus Sentinel-2 L2A (10m optical) + Sentinel-1 RTC (10m SAR radar) change detection, Before/After Swipe Slider viewer, and Gemini Vision AI suspect triage |
| `services/dashboard_startup.js` | Unified 11-button responsive bottom dock, dedicated `Reports & News` card, ClearType-crisp fonts, default Selangor overview framing on reload, and fullscreen overlay management |
| `services/Flood_News_Collector.py`, `services/X_Flood_Collector.py`, `services/Pothole_Collector.py`, `services/local_geocoder.py`, `services/zh_translator.py`, `services/gemini_rate_limit.py` | Flood news (direct + Google News BM/EN + Oriental Daily ZH RSS), storm-adaptive multilingual X, pothole RSS/X/Gemini Vision collectors, local OSM road geocoder, free Chinese-to-English auto-translation, and shared free-tier rate pacing |
| `services/Start_Hermes_Chat.cjs`, `services/hermes_chat.py`, `services/hermes_panel.*` | 20-tool Node MCP server, isolated Hermes gateway launcher, rate-limited chat proxy, and browser chat UI |
| `HANDOFF.md`, `START_HERE.txt` | Full technical handoff, runbooks, troubleshooting, and database verification queries |

## Quick Start

### Prerequisites
- **PostgreSQL 14+ with PostGIS** running locally on `127.0.0.1:5432` (default DB: `Selangor Geolibre Dashboard`, user: `postgres`, override via `JPS_PILOT_DATABASE_URL`)
- **Python 3.10+** with dependencies installed: `pip install -r requirements.txt`
- **Node.js** (for the hosted JPS renderer and Hermes MCP server) and **Hermes Agent CLI** (for Ask Hermes)
- **Built GeoLibre Web dist** (defaults to `../../../GeoLibre-Web-Source/apps/geolibre-desktop/dist`, override via `SELANGOR_WEB_DIST`; copy `web-plugin/selangor-monitoring-dashboard/` into `<dist>/plugins/selangor-monitoring-dashboard/`)
- Optional: **One-time Google WeatherNext 3 login** (`py .\services\weathernext_login.py`) using a WeatherNext-approved Google account to enable `WeatherNext 3` and `Combined (115)` modes (automatically falls back to free ECMWF AIFS ENS if skipped)
- Optional: **`GEMINI_API_KEY`** (for AI news/social filtering and pothole photo verification) and **`X_BEARER_TOKEN`** (or run with `--x-demo` to skip X API calls)

### Run Locally
1. **Tab 1 — Dashboard & Collectors:**
   ```powershell
   .\Start_Selangor_Monitoring.cmd
   ```
   *(Add `--x-demo` to preview simulated X reports without an X token, or `--x-prompt` to enter a token interactively.)*
2. **Tab 2 — Ask Hermes Gateway (optional, for chat):**
   ```powershell
   node .\services\Start_Hermes_Chat.cjs
   ```
3. Open `http://127.0.0.1:8782/full/` (and `http://127.0.0.1:8781/status.json` for collector status & X budget).

### Share Publicly via Cloudflare Quick Tunnel
1. **Tab 1 — Tunnel:** `cloudflared tunnel --url http://127.0.0.1:8782` (copy the `https://<name>.trycloudflare.com` origin)
2. **Tab 2 — Dashboard:** `.\Start_Selangor_Monitoring.cmd --public-base https://<name>.trycloudflare.com`
3. **Tab 3 — Ask Hermes:** `node .\services\Start_Hermes_Chat.cjs`
4. Share `https://<name>.trycloudflare.com/full/`.

## Security Notes
- No API keys, tokens, credentials, or database passwords are stored in this repository.
- PostgreSQL (`5432`), the data API (`8781`), and the Hermes gateway (`8643`) bind only to `127.0.0.1`.
- Ask Hermes runs in an isolated profile with only its 20 read-only `selangor_monitoring` MCP tools enabled.
