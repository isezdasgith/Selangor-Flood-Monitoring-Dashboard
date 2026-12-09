# Selangor Flood Monitoring Dashboard Handoff

Updated 8 December 2026 (Malaysia time).

## Project status

- **GeoLibre dashboard and data collection are in place.** The combined service saves JPS river levels, rainfall, telemetry alerts and siren feeds to PostgreSQL/PostGIS, archives online flood news, and runs an automatic hourly multilingual (English, Malay, Chinese) X social-media flood collector. The map shows stations, waterways, boundaries, camera locations, online flood news, and purple unverified **Social Media News (X)** pins and area outlines.
- **Public dashboard sharing was tested with a Cloudflare Quick Tunnel.** The `/full/` entry point opens the saved Selangor project, shows the **Social Media News** toggle button next to **Flood news**, and displays Ask Hermes. The tunnel runs from the host laptop and its public address is temporary.
- **Ask Hermes has 14 dashboard tools and interactive map visualization.** It can answer questions across JPS telemetry, online news, and archived X social posts, rank stations by historical Alert/Warning/Danger exceedance frequency or current rainfall, and emit clickable **Show on map** and **Visualize on map** buttons that switch layers, draw non-overlapping callout pills with leader lines, highlight districts, and zoom the GeoLibre map.
- **Standalone X pilot remains archived in `Selangor_X_Flood_Pilot_Manual`.** Live multilingual X collection is now integrated directly into the main PostGIS dashboard (`services/X_Flood_Collector.py`), running automatically every 60 minutes with a 100-post/day Malaysia-time cap.

## Working folders

The workspace is `D:\Downloads\GeoLibre`. Run the main dashboard and Hermes commands from `D:\Downloads\GeoLibre\Selangor_Monitoring_Combined_PostGIS\Selangor_Monitoring_Combined`.

| Folder or file | Purpose |
| --- | --- |
| [Combined PostGIS dashboard](Selangor_Monitoring_Combined_PostGIS/Selangor_Monitoring_Combined/) | Active project with the collector, local data API, public dashboard, and Hermes integration |
| [START_HERE.txt](Selangor_Monitoring_Combined_PostGIS/Selangor_Monitoring_Combined/START_HERE.txt) | Project setup, local GeoLibre plugin instructions, and database notes |
| [GeoLibre-Web-Source](GeoLibre-Web-Source/) | Frontend source, built assets for `/full/`, and Node dependencies used by the dashboard and Hermes |
| `Selangor_Monitoring_Combined` at the workspace root | Earlier project copy |
| `Selangor_River_Level_Pilot` | Earlier river history source that can be imported on first initialization |
| [Selangor_X_Flood_Pilot_Manual](Selangor_X_Flood_Pilot_Manual/README.md) | Standalone X pilot with its own GeoLibre project, local status page, query configuration, and demo |

## Start and share the dashboard

### Local only

Start PostgreSQL if it is stopped. From PowerShell, run the launcher and enter the PostgreSQL password at the prompt. Leave the tab running.

```powershell
Set-Location 'D:\Downloads\GeoLibre\Selangor_Monitoring_Combined_PostGIS\Selangor_Monitoring_Combined'
.\Start_Selangor_Monitoring.cmd
```

Open `http://127.0.0.1:8782/full/`. Use `http://127.0.0.1:8781/status.json` to check saved feed times, counts, and the last news check. Start Hermes in a second tab if chat is needed. Local map and data collection can run with the tunnel and Hermes stopped.

The dashboard uses Python 3.10 or later with `psycopg` from `requirements.txt`. If the Windows `py` launcher cannot find the right Python, use the Python 3.13 installation used for this project. For a fresh environment, install `requirements.txt` with that same interpreter using `-m pip install -r requirements.txt`.

```powershell
$dashboardPython = 'C:\Users\User\AppData\Local\Programs\Python\Python313\python.exe'
& $dashboardPython .\services\Start_Selangor_Monitoring.py
```

The full browser dashboard reads the existing build at `GeoLibre-Web-Source\apps\geolibre-desktop\dist\index.html`. If it is missing, build from `GeoLibre-Web-Source` with `npm run build` once dependencies are installed. `SELANGOR_WEB_DIST` can point to a different build directory. The separate `SelangorMonitoring.geolibre` file and `Selangor_Monitoring_Plugin.zip` are for opening the project directly in GeoLibre.

### Public sharing

**Cloudflare tab.** Start the tunnel and copy the HTTPS address it prints.

```powershell
& 'C:\Program Files (x86)\cloudflared\cloudflared.exe' tunnel --url http://127.0.0.1:8782
```

**Dashboard tab.** If the local launcher is already running, stop it with `Ctrl+C` first. Start it again with the Cloudflare origin. Paste only `https://<name>.trycloudflare.com` at the prompt. The share link gets `/full/` when you open or send it.

```powershell
Set-Location 'D:\Downloads\GeoLibre\Selangor_Monitoring_Combined_PostGIS\Selangor_Monitoring_Combined'
$publicUrl = Read-Host 'Paste the Cloudflare HTTPS origin'
.\Start_Selangor_Monitoring.cmd --public-base $publicUrl
```

**Hermes tab.** Run this for chat on either the local or shared dashboard. It requires Node.js and the native Hermes CLI on `PATH`. On a first launch, follow the model sign-in prompts. To change the model later, add `--configure-model`.

```powershell
Set-Location 'D:\Downloads\GeoLibre\Selangor_Monitoring_Combined_PostGIS\Selangor_Monitoring_Combined'
node .\services\Start_Hermes_Chat.cjs
```

Share `https://<name>.trycloudflare.com/full/`. A redirect to `/full/index.html` with a project URL in the query string is expected. Check the link on a phone using mobile data and look for the **Selangor Monitoring** project, station layers, and a working chat reply. Keep the relevant tabs open and the host laptop awake and online. Press `Ctrl+C` in each tab you want to stop.

| Port | Service |
| --- | --- |
| `5432` | Local PostgreSQL |
| `8781` | Local monitoring API, status page, and local news refresh |
| `8782` | Browser dashboard and the only target for the public tunnel |
| `8643` | Local Hermes gateway |
| `8773` | Separate X pilot status page and map feeds |

## Data and storage

The database defaults to `Selangor Geolibre Dashboard` on `127.0.0.1:5432` with user `postgres`. `JPS_PILOT_DATABASE_URL` overrides the connection. The launcher initializes PostGIS and the `selangor_monitoring` schema in the existing database.

| Table | What it holds |
| --- | --- |
| `selangor_monitoring.feed_state` | Latest saved feed snapshots, collection times, and the persisted `x_flood_state` daily X budget/cursor ledger |
| `selangor_monitoring.jps_records` | Station readings and events, including station codes, JPS measurement times, first collection times, and coordinates where available |
| `selangor_monitoring.flood_reports` | Saved online news, keyed by article URL, with publication times, place matches, and geometry where available |
| `selangor_monitoring.x_flood_reports` | Archived X (Social Media) flood posts, keyed by X `post_id`, with language (`en`/`ms`/`zh`/`mixed`), cleaned excerpt, linked source URL, place matches, and PostGIS geometry |

The JPS collector runs about every five minutes. Repeated polls of the same reading keep a single history record. The news collector checks about every 15 minutes and archives articles by URL. Map pins display for up to seven days and area outlines for up to 72 hours. Older saved reports remain available in the database. Initial setup can import `public.jps_river_readings` from the earlier river pilot and the existing news cache.

JPS measurement time and dashboard collection time are separate. The district summary flags readings older than 90 minutes, future-dated timestamps, unavailable gauges, and rainfall totals that conflict. Thresholds belong to each gauge. The water-level ranking reports measured levels and coverage. Flood severity should be interpreted using each gauge's own alert, warning, and danger thresholds.

To verify saved readings in pgAdmin, open the Query Tool for the dashboard database and run this read-only query.

```sql
SELECT station_name,
       station_code,
       observed_at AT TIME ZONE 'Asia/Kuala_Lumpur' AS measured_myt,
       payload ->> 'waterLevel' AS water_level_m,
       first_collected_at
FROM selangor_monitoring.jps_records
WHERE feed = 'water' AND upper(station_code) = 'BKLG0002L'
ORDER BY observed_at DESC NULLS LAST
LIMIT 5;
```

## Ask Hermes

The browser chat sends a request to the dashboard, which forwards it to the local Hermes gateway. Hermes uses its read-only `selangor_monitoring` MCP tools to query the local API on `8781`. The API reads PostgreSQL. The checked-in `Start_Hermes_Chat.cjs` is the launcher for all **14 tools**. The older optional `hermes_monitoring_mcp.py` setup exposes two tools.

| Tool | What it does |
| --- | --- |
| `find_jps_stations` | Finds station names and codes by partial name, code, or district. |
| `station_history` | Retrieves saved readings or events for an exact station name or code. For water levels it also returns the change from the oldest to the newest reading in the result. |
| `water_level_ranking` | Ranks stations by the median of their daily median raw water levels in metres. Defaults to 30 Malaysia calendar days including today, requires readings on at least three days, and returns actual coverage. |
| `threshold_exceedance_ranking` | Ranks water-level stations statewide (or per district) by how often they reached or exceeded their own Alert, Warning, or Danger thresholds over 1–366 days (default 30), grouping co-located legacy/`(F2)` gauges and returning a **Visualize on map** button. |
| `rainfall_ranking` | Ranks the wettest current JPS rain gauges and districts statewide (or per district) for the last hour or since midnight, grouping co-located sites and returning a **Visualize on map** button. |
| `water_alerts_overview` | Lists all current river gauges statewide (or per district) at or above Alert, Warning, or Danger, returning a **Visualize on map** button. |
| `flood_reports` | Retrieves saved online flood news by publication time, with source links. |
| `social_flood_reports` | Retrieves archived unverified X social-media flood posts filtered by place, language (`en`/`ms`/`zh`/`mixed`), or time range, preserving original X links. |
| `district_overview` | Summarizes the latest saved river levels, rainfall, telemetry alerts, and data freshness for one district, Kuala Lumpur, or Putrajaya. |
| `threshold_history` | Finds observed episodes at or above a gauge's own alert, warning, or danger level over a window of up to seven days. |
| `compare_station_readings` | Compares readings for two to five water-level or rainfall stations in shared Malaysia-time intervals, with gaps shown. |
| `search_flood_reports` | Looks up saved news tagged with the specified place name or alias. |
| `show_jps_station_on_map` | Resolves a station code so the chat can show a **Show on map** button that opens the station panel and zooms to the gauge. |
| `visualize_on_map` | Builds a **Visualize on map** button to highlight top rainfall, active water alerts, specific station codes, or focus a district with selected layers (`rain`, `water`, `news`, `social`, `cameras`, `forecast`). |

The gateway uses `%LOCALAPPDATA%\SelangorDashboard\Hermes` for its profile and private key. The demo used the Nous provider with `upstage/solar-mini-4-5:free`. The model selection lives in the profile and can change independently of the dashboard code.

The dashboard accepts **12 chat requests per rolling minute** and **two simultaneous requests**, shared by all visitors. The earlier **120-per-24-hour cap was removed**. Each question can be up to **1,500 characters**, and the request can carry the previous four exchanges. These are dashboard limits. The model provider controls token usage, billing, and any provider limits. A single visitor question can use multiple model requests while Hermes calls its tools. Refreshing the page starts a new chat on that page and the shared rate limit continues on the server.

### Demo prompt

> Based on the latest saved JPS data, which stations in Klang had the highest rainfall in the last hour, and were any current river gauges at or above their own alert threshold? Show the last five water-level readings for Taman Sri Muda in Malaysia time, summarize the trend, and add a Show on map button. Flag any stale or unavailable readings.

On 7 December the demo returned Klang rainfall and gauge status, separated an earlier Pekan Meru telemetry alert from current readings, and produced a map button for Taman Sri Muda (`BKLG0002L`). The history showed a rise from `0.64 m` at `15:00 MYT` to `1.09 m` at `16:00 MYT`. The map popup showed the `15:45` reading of `0.95 m`. Compare measurement times when checking the chat against the map, since the two can reflect different saved snapshots. Judge response accuracy against the tool result and its timestamps.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Launcher reports `WinError 10048` | Another process is already listening on a dashboard port. Stop the older dashboard tab and start one copy. |
| Public link shows **Bad Gateway** | Open `http://127.0.0.1:8782/full/` on the host. If it fails, check the dashboard tab and PostgreSQL first. If it works locally, check that `cloudflared` is still running and points to `8782`. |
| Shared link shows an untitled globe or no layers | Open the clean `/full/` link. Check the dashboard was started with the exact current HTTPS origin and try a hard refresh or a private window. Check `https://<name>.trycloudflare.com/full/project.geolibre.json` loads. The runtime startup script also restores the project URL when the cached app shell opens without it. |
| Old link stops working | Check the address in the Cloudflare tab. A dashboard-only restart can reuse the running tunnel. If the Quick Tunnel was restarted, use its new origin in the launcher and share the new `/full/` link. |
| Chat is unavailable or lists fewer than 14 tools | Restart the dedicated Node Hermes launcher and look for **Tools discovered: 14**. Leave the tab running after the gateway banner. Refresh `/full/` and send one test question. Restart the dashboard too if its Python chat or query code changed. |
| Chat says it is busy or has reached its limit | Check current traffic and retry after a short wait. Two in-flight requests or 12 accepted requests in a minute can trigger this response. |
| Station history is empty | Use `find_jps_stations` or a known code such as `BKLG0002L`, check the metric and date range, and verify the latest JPS batch and stored history. District or partial names belong in station discovery. |

## X Social Media News (integrated)

Automatic multilingual X collection is now integrated directly into the active PostGIS dashboard (`services/X_Flood_Collector.py` and `services/X_Flood_Queries.json`) and toggled via the **Social Media News** button next to **Flood news** (ON by default, purple/indigo pins for 7 days and dashed outlines for 72 hours, with no manual Refresh X button).

- **8 search groups (EN / BM / ZH):** 6 English/Malay Selangor region groups + 2 Chinese Selangor region groups, all within X's 512-character query limit.
- **Automatic hourly schedule & budget guardrails:** Checks every **60 minutes** with a hard cap of **100 returned posts per Malaysia day** (released in 4 cumulative waves of 25 at `00:00`, `06:00`, `12:00`, `18:00` MYT; max ~US$0.50/day). State (`last_check`, daily `used` count, and per-group `start_time` / `next_token`) is persisted in PostgreSQL `feed_state` (`x_flood_state`), so irregular restarts never double-fetch or reset the daily cap.
- **Live mode:** Set `X_BEARER_TOKEN` in your Windows user environment (or pass `--x-prompt` to `Start_Selangor_Monitoring.cmd`).
- **Demo mode (0 API calls):** Pass `--x-demo` to `Start_Selangor_Monitoring.cmd` to preview 4 simulated EN/BM/ZH posts in memory without writing to `x_flood_reports`.
- **Standalone legacy pilot:** `Selangor_X_Flood_Pilot_Manual` remains untouched as a separate reference.

## Files to edit for future changes

Paths in this table are relative to the active PostGIS dashboard folder.

| Files | Responsibility |
| --- | --- |
| `services/Start_Selangor_Monitoring.py`, `services/monitoring_http.py` | Startup, collection workers, routes, and public project loading |
| `services/monitoring_schema.sql`, `services/monitoring_store.py`, `services/monitoring_queries.py` | Database schema, storage, station history and summaries |
| `services/Flood_News_Collector.py`, `services/Flood_News_Places.json`, `services/Flood_News_Areas.geojson` | Website news collection, place matching, and map geometry |
| `services/X_Flood_Collector.py`, `services/X_Flood_Queries.json` | Automatic hourly multilingual (EN/BM/ZH) X collector, budget ledger, and purple social GeoJSON feeds |
| `services/hosted_map.py`, `services/dashboard_startup.js`, `SelangorMonitoring.geolibre` | Map layers, saved project, and opening `/full/` with the project loaded |
| `services/Start_Hermes_Chat.cjs`, `services/hermes_chat.py`, `services/hermes_panel.js` | 14 MCP tools, gateway profile, chat request limits/instructions, and chat + Visualize on map UI |

This handoff was checked against the launchers, source files, available web build, and the demo shared in the chat. The database, live X API, and public tunnel were not rerun for this handoff.
