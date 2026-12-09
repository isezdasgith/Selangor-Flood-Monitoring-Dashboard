<img width="1370" height="914" alt="image" src="https://github.com/user-attachments/assets/47deef48-0350-495d-ad3d-398f59f627cd" />

# Selangor Flood Monitoring Dashboard (GeoLibre + PostGIS + Ask Hermes)

A real-time flood monitoring dashboard for **Selangor, Kuala Lumpur, and Putrajaya**, combining official JPS hydrological telemetry, Malaysian online flood news, multilingual (English, Malay, Chinese) social media reports from X, PostgreSQL/PostGIS archiving, and **Ask Hermes**—a read-only AI assistant with 14 MCP tools and interactive GeoLibre map visualizations.

## Key Features

- **Official JPS Telemetry (every 5 min):** Collects and deduplicates river water levels, rainfall gauges, telemetry alerts, siren notifications, and siren stations into PostgreSQL/PostGIS (`selangor_monitoring.jps_records`).
- **Online Flood News (every 15 min):** Scrapes Malaysian news portals, matches Selangor localities and boundaries, archives articles by URL (`selangor_monitoring.flood_reports`), and publishes 7-day location pins and 72-hour area outlines.
- **Multilingual X Social Media News (every 60 min):** Independent automatic collector (`services/X_Flood_Collector.py`) using the official X Recent Search API across 8 Selangor query groups (6 English/Malay + 2 Chinese, all under 512 chars), capped at 100 posts/day across 4 Malaysia-time release waves. Archives posts and budget state in PostGIS (`selangor_monitoring.x_flood_reports`), toggled via the **Social Media News** button (purple/indigo pins & outlines, labeled unverified, no manual refresh button).
- **Ask Hermes AI Assistant (14 read-only MCP tools):** Embedded in `/full/` via a dedicated local Hermes gateway (`127.0.0.1:8643`). Queries saved JPS readings, historical Alert/Warning/Danger exceedance frequency, statewide rainfall rankings, online news, and archived X posts, and generates clickable **Show on map** / **Visualize on map** buttons with glowing rings, non-overlapping callout pills, leader lines, district highlights, and layer switching.
- **Shareable Web Dashboard:** Serves a read-only viewer at `/` and the full GeoLibre Web app + Ask Hermes at `/full/` on port `8782` (designed for Cloudflare Quick Tunnel sharing while keeping PostgreSQL `5432`, local API `8781`, and Hermes `8643` strictly local).

## Repository Layout

| Path | Purpose |
| --- | --- |
| `Start_Selangor_Monitoring.cmd` | Windows launcher for the dashboard, collectors, and web servers |
| `SelangorMonitoring.geolibre` | Saved GeoLibre map project (layers, styles, popups, legend, identify list) |
| `Selangor_Monitoring_Plugin.zip` | Local GeoLibre Desktop plugin package (`JPS layers`, `Cameras`, `Flood news`, `Social Media News`, map visualization bridge) |
| `web-plugin/selangor-monitoring-dashboard/` | Source copy of the hosted `/full/` GeoLibre Web plugin (`index.js`, `style.css`, `plugin.json`) |
| `services/Start_Selangor_Monitoring.py` | Main entrypoint starting JPS, news, and X collectors + HTTP servers |
| `services/monitoring_schema.sql` | PostGIS schema (`feed_state`, `jps_records`, `flood_reports`, `x_flood_reports`) |
| `services/monitoring_store.py`, `services/monitoring_queries.py` | Database archiving, station history, rankings, threshold exceedances, and visualization actions |
| `services/monitoring_http.py`, `services/hosted_map.py` | Local API (`8781`), public dashboard (`8782`), GeoJSON endpoints, and `/full/` hosting |
| `services/Flood_News_Collector.py`, `Flood_News_Places.json`, `Flood_News_Areas.geojson` | Online flood news scraper and Selangor place/boundary database |
| `services/X_Flood_Collector.py`, `services/X_Flood_Queries.json` | Multilingual (EN/BM/ZH) hourly X collector, budget ledger, and purple social GeoJSON feeds |
| `services/Start_Hermes_Chat.cjs`, `services/hermes_chat.py`, `services/hermes_panel.*` | 14-tool Node MCP server, isolated Hermes gateway launcher, rate-limited chat proxy, and browser chat UI |
| `HANDOFF.md`, `START_HERE.txt` | Operational runbooks, troubleshooting, and database verification queries |

## Quick Start

### Prerequisites
- **PostgreSQL 14+ with PostGIS** running locally on `127.0.0.1:5432` (default DB: `Selangor Geolibre Dashboard`, user: `postgres`, override via `JPS_PILOT_DATABASE_URL`)
- **Python 3.10+** with dependencies installed: `pip install -r requirements.txt`
- **Node.js** (for the hosted JPS renderer and Hermes MCP server) and **Hermes Agent CLI** (for Ask Hermes)
- **Built GeoLibre Web dist** (defaults to `../../../GeoLibre-Web-Source/apps/geolibre-desktop/dist`, override via `SELANGOR_WEB_DIST`; copy `web-plugin/selangor-monitoring-dashboard/` into `<dist>/plugins/selangor-monitoring-dashboard/`)
- Optional: **`X_BEARER_TOKEN`** environment variable for live hourly X collection (or run with `--x-demo` for zero-cost simulated EN/BM/ZH preview)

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
- No API keys, tokens, or database passwords are stored in this repository.
- PostgreSQL (`5432`), the data API (`8781`), and the Hermes gateway (`8643`) bind only to `127.0.0.1`.
- Ask Hermes runs in an isolated profile with only its 14 read-only `selangor_monitoring` MCP tools enabled.
