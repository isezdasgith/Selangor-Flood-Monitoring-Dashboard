# Selangor Flood Monitoring Dashboard — Complete Technical & Project Handoff

**Last updated:** 31 December 2026 (Malaysia Time, UTC+8)  
**GitHub repository:** `https://github.com/isezdasgith/Selangor-Flood-Monitoring-Dashboard` (branch `main`)  
**Workspace root:** `D:\Downloads\GeoLibre`  
**Active project directory:** `D:\Downloads\GeoLibre\Selangor_Monitoring_Combined_PostGIS\Selangor_Monitoring_Combined`

> **Purpose of this document:** If you are starting a fresh AI chat or taking over development, this file contains the complete current state, architecture, feature inventory, design decisions, data sources, API endpoints, database schema, environment quirks, and next-step roadmap so you can resume immediately without losing context.

---

## 1. Executive Summary — What Has Been Built

The **Selangor Flood Monitoring Dashboard** is a live geospatial monitoring, forecasting, and AI assistant platform built on **GeoLibre (MapLibre GL)**, **Python (`http.server` + `psycopg` + `numpy`)**, **PostgreSQL/PostGIS**, and **Ask Hermes (Node.js MCP gateway)**.

### Complete Feature Inventory (as of 31 Dec 2026)

1. **Live JPS Selangor Telemetry & PostGIS Archival**
   - Polls official JPS feeds every ~5 minutes (`water`, `rain`, `alerts`, `sirens`, `sirenStations`, `territories`) and deduplicates history in PostgreSQL/PostGIS (`selangor_monitoring.jps_records` & `feed_state`).
   - Displays ~270 river water-level stations (with per-station Alert/Warning/Danger thresholds), ~320+ rain gauges (Last 1h and Since Midnight), highlighted waterways, siren stations, and JPS camera locations.
   - Automatically flags stale (>90 min), future-dated, offline, or conflicting rainfall readings.

2. **Live Multi-Source Flood & Hazard Intelligence (2-Stage AI Filtered · Upgraded 29 Dec 2026)**
   - **Local OSM Road & Landmark Geocoder (`services/local_geocoder.py`):** Instant zero-network lookup against Selangor's cached `13,583` OSM roads and `1,381` hospitals/Bomba/PPS landmarks (`selangor_infra.json`), expanding Malaysian road/highway abbreviations (`Jln`, `Kg`, `Tmn`, `Federal Highway`, `KESAS`, `NKVE`, `LDP`, `SILK`, `SKVE`, `SUKE`, `LATAR`, `DASH`, `ELITE`, `Guthrie`, `WCE`, etc.) before falling back to Nominatim.
   - **Online Flood News (`Flood_News_Collector.py`):** Polls 5 direct Malaysian news sites plus **Google News RSS (BM/EN covering 50+ MY outlets across Selangor, Kuala Lumpur & Putrajaya)** and **Oriental Daily Central & Society RSS (ZH)** every 15 minutes with headline deduplication, local OSM geocoding, KL/Putrajaya boundary polygons & localities, 2-stage AI relevance filtering, and live pins (7d) + area outlines (72h), while keeping all older articles permanently in `selangor_monitoring.flood_reports` (`/full/flood-news*.geojson?historical=1`).
   - **Social Media News — X (`X_Flood_Collector.py`):** Automatic hourly multilingual (EN / BM / ZH) X flood collector across **10 query groups** covering **Selangor, Kuala Lumpur, and Putrajaya** — including a priority group for official Malaysian traffic, rescue & local council accounts (`@plustrafik`, `@llmtrafik`, `@BombaSelangor`, `@nadmamalaysia`, `@JPSSelangor`, `@jkrselangor`, `@DBKL2u`, `@mbsa_official`, `@mbpj`, `@mbsj_official`, `@mpkj_official`, `@MPSelayang`, `@mbdk_official`) with local OSM highway pinning — and a **Storm-Triggered Adaptive Budget** (`40/day` in Calm mode across 4 waves of 10, auto-surging to the full `100/day` immediately whenever live PostGIS JPS rain hits `≥ 11 mm/h`, `≥ 2` gauges hit `≥ 5 mm/h`, or any non-stuck river hits `Alert+`), persisted in PostgreSQL `feed_state` (`x_flood_state`).
   - **Direct & Ask Hermes Historical Archive Viewing (28 Dec 2026):** Both the **`Include archived history (>7d / >14d)`** checkbox inside the **`Reports & News`** card and Ask Hermes **`Visualize on map`** (`[[viz:news:...]]`, `[[viz:social:...]]`, `[[viz:potholes:...]]`) can plot all archived Flood News, X Social, and Pothole pins/outlines in purple alongside live layers with clickable detail popups.
   - **Pothole & Road Hazard Monitoring (`Pothole_Collector.py`, `pothole_panel.js`):** Collects X pothole reports across **Selangor, Kuala Lumpur, and Putrajaya** (including highway/council accounts like `@DBKL2u`), scrapes free **Google News RSS (BM/EN) + Oriental Daily Central/Society RSS (ZH)** labeled transparently as `Online news (<publisher>)` (runs on startup and on `Refresh news`, even without `X_BEARER_TOKEN`), and accepts direct community photo uploads via **`Report Pothole`** (`POST /full/potholes/report`) verified by **Gemini Vision** (`ai_confidence`, `ai_reason`, `severity`), stored permanently in `selangor_monitoring.pothole_reports`. Default map layer shows the last 14 days (`POTHOLE_DAYS = 14`); `/full/potholes.geojson?historical=1` and Ask Hermes **`Visualize on map · All potholes incl. historical`** plot all archived potholes.
   - **Automatic Free Chinese-to-English Translation (`services/zh_translator.py`):** Automatically translates Chinese Flood News, X Social, and Pothole headlines/summaries into English for map popups while preserving `Original headline (ZH)` and `Translation` attribution — piggybacking on existing free Gemini Flash Lite Stage-2 responses (`0` extra API calls) with an automatic zero-cost, no-API-key **MyMemory** fallback using a Malaysian place/road glossary, persisted once in PostGIS JSONB.
   - **Shared Gemini Free-Tier Rate Pacer (`services/gemini_rate_limit.py`, 21 Dec 2026):** Coordinates all Gemini API requests across `Flood_News_Collector.py`, `X_Flood_Collector.py`, and `Pothole_Collector.py` (`5.5s` spacing for Flash Lite `≤ 11 RPM`, `13s` for Flash `≤ 4.6 RPM`, `65s` cooldown on HTTP 429, plus `priority=True` `1.5s` fast slot for live community pothole uploads) to prevent AI Studio free-tier RPM spikes.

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
     - **7-Day Flatline / Stuck-Sensor QC (WMO / Nevo et al., 2022; widened 21 Dec 2026):** Automatically flags and suppresses JPS gauges frozen within `≤ 1 cm` over `≥ 18h` (`≥ 8` readings) across a 7-day lookback window while reporting `Alert/Warning/Danger` (e.g. `BSBM0004` stuck at `2.80 m` remains filtered even immediately after weekend PC restarts).
     - **Chronological 25% Holdout Verification (Live **`Accuracy & Tide`** scorecard on `Flood Outlook` bar & `/full/api/forecast-accuracy`):** `+1h` RMSE `6.0 cm` (`+33.6%` skill, `76.9%` crossing precision), `+3h` RMSE `11.5 cm` (`+56.4%` skill, `88.9%` precision, tidal RMSE cut `73.0 → 19.1 cm`), `+6h` RMSE `15.4 cm` (`+61.4%` skill, `85.7%` precision / `78.3%` recall).
   - **Nevo et al. (2022) Operational Upgrades (17 Dec 2026):**
     - **Hindcast + Forecast Rain Coupling:** `+1h / +3h / +6h` river projections query `StormWatchService.forecast_rain_at()` at each river gauge's exact coordinates and add a conservative, soil-wetness-adjusted future river lift when incoming rain is Moderate/Heavy (`≥ 7.0 mm/6h`; light rain adds `0.0 m` to prevent false alarms).
     - **6-Basin Upstream → Downstream River Wave Routing:** Active river gauges are grouped into Selangor's 6 real river basins (`Klang`, `Langat`, `Selangor`, `Bernam`, `Buloh`, `Sepang`) so surging higher-elevation upstream gauges (`≥ 4 m` higher on 30m DEM, `2.5–32 km` upstream) propagate a time-lagged flood wave (`~6 km/hr`) to downstream gauges. Both **`Upcoming Storm Watch`**, **`Upstream river wave`**, and **`Port Klang tide`** are shown transparently in station/zone popups and Ask Hermes.
   - Filters out calm/steady rivers and normal dry rising tides below Alert so only genuine alerts/surges appear cleanly on the map, with an explicit **`All clear (0 active zones)`** / **`N active zones`** indicator on the `Flood Outlook` bar.
   - Connected 30m DEM terrain flood spread with D8 downhill routing and RFC 7946 dry-hill hole cutouts (`rings_to_geojson_geometry`).
   - Note: Clicking Flood Outlook time horizons does **not** auto-toggle the 3D Elevation DEM layer.

5. **48-Hour Multi-Model AI Ensemble `Storm Watch (AI)` — Combined (WeatherNext 3 + ECMWF AIFS · 115 Members) (`storm_watch.py`, `weathernext_login.py`, `storm_watch_ui.js`)** *(Upgraded 21 Dec 2026)*
   - **Default Mode — Combined Multi-Model Ensemble (`115 AI members · 6h aligned`):**
     - Blends **Google DeepMind WeatherNext 3** (64 members, `0.1°`) and **ECMWF AIFS ENS** (51 members, `0.25°`) on matching 3-hour UTC boundaries `[T-6h, T]` projected onto WeatherNext 3's `0.1°` grid (upsampled to `0.05°` smooth contours), using **true BMA mixture-distribution quantiles** (`F_mix(x) = w_wn3·F_wn3(x) + w_aifs·F_aifs(x)` solved via vectorized bisection so `p90` preserves worst-case storm peaks and `p10–p90` widens honestly when models disagree on track), horizon-aware weighting (**65% WN3 / 35% AIFS** for `0–24h`, **50% / 50%** for `24–48h`), and ensemble-weighted 115-member rain probability.
     - Displays a **location-aware Model Agreement** badge (`✓ Both models agree · Same area / Dry`, `↔ Both expect rain · Locations differ`, or `⚠ Models split · WeatherNext 3 / ECMWF AIFS wetter`) measuring both intensity and spatial overlap / peak-district distance (`km`), alongside exact per-model district + `mm/6h` values in the panel, peak tooltip, and Ask Hermes (`storm_watch_48h`).
     - Feeds the 115-member combined rainfall signal directly into `FloodForecaster.forecast_rain_at()` (`~0.14 ms` cached spatial lookup).
   - **Individual Model Views (`3-way switcher`):**
     - **`WeatherNext 3 (0.1° · 1h)`:** Streams directly from Google's free, non-Requester-Pays sharded Zarr v3 store (`gs://weathernext_3_0_0_statistics/zarr/predictions.zarr`, group `res_0p1`) via `google-cloud-storage` async Range reads on a single `[1, 48, 45, 45]` Selangor sub-chunk (~9–19s live refresh, cached in `services/storm_watch_wn3_cache.json`). Emits **~42–43 native hourly `mm/hr` frames** for crisp local convective storm detail.
     - **`ECMWF AIFS (0.25° · 6h)`:** Free 51-member open data via `dynamical.org` (cached in `services/storm_watch_cache.json`). Serves as both an independent comparison benchmark and an **automatic zero-crash fallback** on fresh clones without Google credentials.
   - **Portable Handover Auth (`services/weathernext_login.py`):**
     - Supports 3 zero-code handover modes: (1) `GOOGLE_APPLICATION_CREDENTIALS` service account JSON, (2) standard `gcloud` ADC, or (3) a **one-time browser login** (`py services/weathernext_login.py`) via Google's official verified `earthengine-api` OAuth client (uses `truststore` to trust the OS certificate store on Windows/WARP networks; silently refreshes on every future launch with `project=None` and zero billing/Requester Pays).
   - Combined with live official **METMalaysia warnings** (`https://api.data.gov.my/weather/warning?limit=20`, refreshed every 15 minutes), exact 11-district polygon masking, 8-band graduated isohyet contours + glowing peak-district outlines, toggleable 10m wind arrows, draggable panel, and one-click **`Preview Peak on 30m DEM Terrain`**.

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

8. **Structural Flood-Prone Hotspots Layer (`flood_hotspots.py`, `flood_hotspots_ui.js`)** *(Built 22 Dec 2026; startup PNG pre-warm 28 Dec 2026)*
   - Dedicated **`Flood Hotspots`** dock button mapping Selangor's chronic flood susceptibility even on dry days by combining **30m Copernicus DEM hydrology** — **HAND** (Height Above Nearest Drainage, *Nobre et al., 2011*) + **TWI** (Topographic Wetness Index, *Beven & Kirkby, 1979*, with a `0.0045` coastal-flat slope floor) — fused with **live PostGIS flood history** (JPS river Alert/Warning/Danger exceedance episodes with flatline-sensor filtering + archived flood news & X report density).
   - **3 interactive view modes:** **`Combined (HAND + TWI + Hist)`** (default with terrain-history synergy boost), **`Terrain Only (HAND + TWI)`**, and **`History Only (JPS + News)`** rendered as Selangor-clipped RGBA PNG overlays (pre-warmed on a startup background thread so first overlay request returns in `~50–150 ms`; terrain cache stored in `services/selangor_hotspots_terrain.npz`, gitignored).
   - Includes live hover & click point inspection (`score/100`, `HAND`, `TWI`, elevation, nearby JPS alert stations & flood news, plain-English explanation), opacity slider, and a clickable **Most Flood-Prone Districts** ranking list that flies straight to each district's peak flood bowl. *(Honest caveat: shows structural terrain & recently observed susceptibility — not an official JPS 100-year ARI hazard map; 30m DEM excludes underground storm drains/pumps.)*

9. **Past-Storm "Time Machine" Replay (`storm_replay.py`, `storm_replay_ui.js`)** *(Built 28 Dec 2026)*
   - Dedicated **`Storm Replay`** dock button that replays real historical Selangor storms directly from PostGIS `jps_records` (`117,787+` rain & `71,806+` river readings across 49+ days).
   - Auto-detects the top 12 recorded storm episodes (sorted **newest → oldest** in the dropdown) alongside **`24h`**, **`72h`**, and **`7d`** playback windows, with 30-min / hourly scrubber frames, Play/Pause, `0.5x / 1x / 2x` speed controls, clickable peak-rain SVG timeline, and Rain / River / chronological Flood News & X report layer toggles with clickable popups.
   - Automatically filters stuck river sensors (e.g. `BSBM0004`) and transparently flags PC offline gaps (`gap_before_hours`) instead of fabricating interpolated readings.

10. **Satellite Change Detection — `Sat Waste Scan` (`satellite_change.py`, `satellite_change_ui.js`)** *(Built 31 Dec 2026)*
   - 100% free, zero-API-key multi-sensor orbital change detection via Microsoft Planetary Computer (`320×320` scan grid, `3M / 6M / 12M` windows across 11 Selangor/KL corridors + custom **`Scan Map View`**):
     - **Sentinel-2 L2A (10m Optical):** Strict ESA `SCL` clear-land mask (`4/5` only), morphological cloud (`~270 m`) & cloud-shadow (`~180 m`) dilation, and a Red (`B04`) + SWIR (`B11`) brightness anti-shadow physics gate measuring vegetation loss (`ΔNDVI`) and bare-earth/debris emergence (`ΔBSI`).
     - **Sentinel-1 RTC (10m SAR Radar):** Same-orbit `VV/VH` backscatter change (in `dB`, 3×3 boxcar speckle-filtered, clipped strictly to Selangor/KL land) that pierces Malaysia's tropical cloud cover.
     - **1-to-1 Map Sync & Interactive Before/After Viewer:** Connected-component clustering (`≥ 0.35 ha`, top 20 sites) synced 1-to-1 with the raster overlay, plus a clickable **Before vs. After 10m Satellite Popup** supporting **Side-by-Side** and **Draggable Swipe Slider** across both Sentinel-2 RGB and Sentinel-1 SAR (auto-defaulting cloudy pins to SAR) + direct Google Maps Satellite verification link.
     - **2-Stage AI Suspect Triage (`POST /full/api/sat-change/ai-triage`):** Combines Stage-1 geospatial pre-scoring (OSM road access, realistic dump size, river proximity) with Stage-2 batched **Gemini Vision** visual inspection of real Before/After chips (with strict anti-hallucination cloud rules and radar-context routing for cloudy pins), auto-hiding unlikely construction/urban/cloud detections while preserving a `Hide unlikely` toggle.

11. **Unified 11-Button Dock, Dedicated `Reports & News` Card, JPS Sensor Filter, ClearType Sharpness & F5 Overview Framing** *(Updated 31 Dec 2026)*
   - Automatic desktop-width mobile viewport (`<meta name="viewport" content="width=1024, viewport-fit=cover">`) and automatic **full Selangor/KL/Putrajaya overview framing** on fresh open / F5 reload (`dashboard_startup.js`).
   - All **11** front-page buttons live inside one pixel-snapped centered dark-glass dock (`#selangor-main-dock`) with ClearType-crisp integer pixel fonts and responsive compact sizing:
     `[Flood Forecast] [Storm Watch (AI)] [Storm Replay] [Live Rain Runoff · N] [Simulate Rain]` | `[Road Exposure] [3D Elevation DEM] [Flood Hotspots] [Sat Waste Scan]` | `[Reports & News · N] [Ask Hermes]`
   - **`JPS station monitoring`** includes an **`All / Active / Stale / Offline`** sensor status filter bar and clean list height (`min(30vh, 15.2rem)`) leaving breathing room above the bottom dock.
   - **`Reports & News` floating card (`#selangor-reports-card`):** Houses `Flood news`, `Social Media News`, `Potholes`, `Refresh news`, `Include archived history (>7d / >14d)`, and `Report Pothole` (with active layer count badge).
   - **Fullscreen overlay preservation (`fullscreenchange`)** and gzip compression (`compress=True`) across heavy JSON/GeoJSON endpoints.

12. **Ask Hermes AI Assistant (`Start_Hermes_Chat.cjs`, `hermes_chat.py`, `hermes_panel.js`)**
   - **20 read-only MCP tools** querying the local API on port `8781` (including `satellite_change_scan` with optional Gemini Vision `ai: true`, `flood_hotspots`, `road_flood_impact`, `storm_watch_48h`, and `flood_risk_forecast`), plus clickable **Show on map** and **Visualize on map** buttons and a resizable chat window.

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
| `services/flood_forecast.py` | 1–6h tide-aware hybrid flood risk nowcast, 7-day flatline stuck-sensor QC, `simulate_rain_multi()`, `live_rain_runoff()`, and `accuracy_summary()` |
| `services/flood_ml.py`, `services/flood_ml_model.json` | Tide-aware split Tidal/Inland residual Ridge + calibrated Logistic v2 models trained on live JPS history with chronological holdout scorecard |
| `services/tide_service.py` | Live Port Klang sea-level & tide service (Open-Meteo Marine + 4-constituent `M2/S2/K1/O1` harmonic fallback, disk-cached in `port_klang_tide_cache.json`) |
| `services/road_impact.py`, `services/road_impact_ui.js`, `services/selangor_infra.json` | Selangor OSM Road & Critical Infrastructure flood-exposure engine, full highway corridor gradient overlay, and cached OSM dataset (`117` hospitals, `66` Bomba, `1,198` PPS, `13,583` roads) |
| `services/flood_hotspots.py`, `services/flood_hotspots_ui.js` | Structural Flood-Prone Hotspots engine (30m DEM HAND + TWI + PostGIS JPS/News history), startup PNG pre-warm, 3-mode RGBA overlays (`combined` / `terrain` / `history`), live point inspector, and clickable district rankings |
| `services/storm_replay.py`, `services/storm_replay_ui.js` | Past-Storm "Time Machine" Replay engine & UI: detects top 12 PostGIS storms (newest-first), builds `storm`/`24h`/`72h`/`7d` frames, filters stuck sensors, overlays matching Flood News & X reports, and flags offline PC gaps |
| `services/storm_watch.py`, `services/weathernext_login.py` | Multi-model 48h AI Storm Watch (**Combined 115-member** blend + **Google WeatherNext 3** `0.1°` hourly via sharded GCS Zarr v3 + **ECMWF AIFS ENS** `0.25°` 6h fallback + METMalaysia warnings) and portable one-time Google OAuth / ADC helper |
| `services/gemini_rate_limit.py` | Shared Gemini API free-tier rate pacer & 429 cooldown coordinator used by News, X, and Pothole collectors |
| `services/local_geocoder.py`, `services/zh_translator.py` | Instant zero-network Selangor/KL/Putrajaya OSM road & landmark geocoder (`selangor_infra.json`) + zero-cost automatic Chinese-to-English report translator (Gemini Stage-2 piggyback + free MyMemory Malaysian-glossary fallback) |
| `services/Flood_News_Collector.py`, `Flood_News_Places.json`, `Flood_News_Areas.geojson` | Online flood news scraper (5 direct MY sites + Google News BM/EN RSS + Oriental Daily Central/Society ZH RSS), local OSM geocoding, and 2-stage AI filter |
| `services/X_Flood_Collector.py`, `X_Flood_Queries.json` | Hourly multilingual (EN/BM/ZH) X flood collector across 10 Selangor/KL/Putrajaya groups (incl. official MY traffic/rescue/council accounts) with storm-triggered adaptive budget (`40/day` calm → `100/day` storm surge) |
| `services/Pothole_Collector.py`, `Pothole_Queries.json` | X + free RSS (Google News BM/EN + Oriental Daily ZH) pothole collector, local OSM road geocoding, and community photo upload + Gemini Vision verification |
| `services/hosted_map.py`, `SelangorMonitoring.geolibre` | GeoLibre project definition, layer styles, and Selangor district boundary polygons (`selangor-district-boundaries`) |
| `services/dashboard_startup.js` | Runtime bootstrap injected into `/full/index.html`: sets `1024px` mobile viewport, loads project URL, injects all custom UI scripts, builds unified centered 10-button `#selangor-main-dock` + draggable `#selangor-reports-card`, fixes JPS dark dropdown contrast, aligns floating cards cleanly clear of JPS/dock, and handles `fullscreenchange` overlay reparenting |
| `services/live_runoff_ui.js` | `[Live Rain Runoff · N]` & `[Simulate Rain]` buttons, draggable Live Rain Runoff panel, 60s badge polling, and clickable runoff/gauge map popups |
| `services/forecast_bar.js` | Centered `Flood Outlook` horizon bar (`Now / +1h / +3h / +6h`), live `All clear / N active zones` badge, **`Accuracy & Tide`** verification popover, draggable multi-point `Simulate Rain` panel, and `window.__selangorRainSim` bridge |
| `services/storm_watch_ui.js` | `[Storm Watch (AI)]` button, draggable 48h card, p10–p90 SVG chart, timeline player, graduated isohyet contour outlines, wind arrows toggle, and `Preview Peak on 30m DEM Terrain` |
| `services/dem_control.js` | `[3D Elevation DEM]` button, opacity/3D-tilt legend, and live hover elevation readout |
| `services/pothole_panel.html`, `services/pothole_panel.js` | `[Report Pothole]` photo upload modal & community submission flow |
| `services/Start_Hermes_Chat.cjs`, `services/hermes_chat.py`, `services/hermes_panel.html`, `services/hermes_panel.js` | Node.js MCP server (19 tools), gateway proxy, rate limiter, and resizable Ask Hermes chat UI (auto-closed on load) |
| `D:\Downloads\GeoLibre\GeoLibre-Web-Source` | Upstream GeoLibre web app source and compiled `apps\geolibre-desktop\dist\` served at `/full/` |

---

## 3. Running & Sharing the Dashboard

### Prerequisites & Python Environment

- **Python:** `C:\Users\User\AppData\Local\Programs\Python\Python313\python.exe` (Python 3.13)
- **Installed Python packages** (see `requirements.txt`):
  - `psycopg[binary]>=3.2,<4`
  - `numpy`
  - `icechunk`, `zarr`, `xarray` *(required for ECMWF AIFS ENS & WeatherNext 3 Storm Watch)*
  - `gcsfs`, `earthengine-api`, `truststore` *(required for Google WeatherNext 3 GCS auth & Windows OS certificate store trust)*
- **One-Time WeatherNext 3 Setup on a New PC:**
  ```powershell
  py -m pip install -r requirements.txt
  py .\services\weathernext_login.py
  ```
  *(Only needed once per PC using any WeatherNext-approved Google account; refreshes silently on every future launch. If skipped, Storm Watch automatically falls back to free ECMWF AIFS ENS.)*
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
| `/full/api/flood-hotspots/overlay.png?mode=combined\|terrain\|history` | Selangor-clipped RGBA PNG flood susceptibility overlay (HAND + TWI + PostGIS history) |
| `/full/api/flood-hotspots/inspect?lon=...&lat=...&mode=...` & `/summary` | Point inspection (`score`, `HAND`, `TWI`, elevation, nearby JPS alerts/news) and district susceptibility rankings |
| `/full/api/storm-replay/catalog` & `/full/api/storm-replay/frames?mode=storm\|24h\|72h\|7d` | Past-Storm Time Machine catalog (top 12 recorded storms newest-first + archive stats) and timeline playback frames (gzipped) |
| `/full/api/storm-watch?scenario=p50\|p90&provider=auto\|combined\|weathernext3\|ecmwf_aifs_ens&refresh=0\|1` | 48h Combined 115-member blend, Google WeatherNext 3 (`0.1°` 1h), or ECMWF AIFS ENS (`0.25°` 6h) + METMalaysia warnings payload (gzipped) |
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

## 6. Ask Hermes MCP Tools (19 Total in `Start_Hermes_Chat.cjs`)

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
| `storm_watch_48h` | Query the 48h Combined (WeatherNext 3 + ECMWF AIFS · 115 members) AI Storm Watch, inter-model agreement, and METMalaysia warnings |
| `road_flood_impact` | Query Selangor OSM highways, hospitals, Bomba & PPS intersecting active Live Runoff or 1–6h Flood Forecast zones |
| `flood_hotspots` | Query Selangor structural flood-prone susceptibility rankings & chronic flood bowls (30m DEM HAND + TWI + PostGIS JPS/News history) |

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
   - `services/storm_watch_cache.json`, `services/storm_watch_wn3_cache.json`, `services/port_klang_tide_cache.json`, and `services/selangor_hotspots_terrain.npz` are auto-generated runtime caches; all are `.gitignore`d and never committed.

---

## 8. Roadmap & Pending Next Steps

1. **Real-World Validation & Calibration (WeatherNext 3 vs. ECMWF AIFS vs. Live JPS Gauges):**
   - Compare `WeatherNext 3 (0.1° 1h)` and `ECMWF AIFS (0.25° 6h)` predictions side-by-side against actual Selangor afternoon thunderstorms and JPS gauge peaks to document model accuracy for supervisor review.
2. **Optional Future Enhancements:**
   - Add a `storm_watch` historical verification log (WeatherNext 3 vs. AIFS vs. observed JPS rain) for academic evaluation.
   - Explore adding drainage/retention-pond vectors or river cross-section data if JPS provides them to improve urban runoff realism beyond bare-earth 30m DEM terrain.
