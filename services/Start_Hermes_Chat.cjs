// Start the dashboard's dedicated Hermes gateway or serve its read-only monitoring tools.
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { createRequire } = require('node:module');
const { randomBytes } = require('node:crypto');
const { spawnSync } = require('node:child_process');
const { parseArgs } = require('node:util');

const sourceRequire = createRequire(path.resolve(__dirname, '../../../GeoLibre-Web-Source/package.json'));
const serverName = 'selangor_monitoring';
const toolNames = [
  'find_jps_stations', 'station_history', 'water_level_ranking', 'flood_reports',
  'district_overview', 'threshold_history', 'compare_station_readings', 'search_flood_reports',
  'show_jps_station_on_map', 'social_flood_reports',
  'rainfall_ranking', 'water_alerts_overview', 'threshold_exceedance_ranking', 'visualize_on_map',
  'pothole_reports', 'flood_risk_forecast', 'storm_watch_48h', 'road_flood_impact', 'flood_hotspots',
  'satellite_change_scan',
];

async function records(endpoint, filters) {
  const url = new URL(endpoint, 'http://127.0.0.1:8781');
  for (const [key, value] of Object.entries(filters)) {
    if (value === undefined) continue;
    for (const item of Array.isArray(value) ? value : [value]) url.searchParams.append(key, item);
  }
  const response = await fetch(url, { signal: AbortSignal.timeout(15000) });
  if (!response.ok) throw new Error(`The local monitoring API returned HTTP ${response.status}.`);
  const data = await response.json();
  return { content: [{ type: 'text', text: JSON.stringify(data) }] };
}

async function serveTools() {
  const { McpServer } = sourceRequire('@modelcontextprotocol/sdk/server/mcp.js');
  const { StdioServerTransport } = sourceRequire('@modelcontextprotocol/sdk/server/stdio.js');
  const { z } = sourceRequire('zod');
  const server = new McpServer({ name: 'Selangor Monitoring', version: '1.0.0' });
  const timeRange = { start: z.string().optional(), end: z.string().optional() };
  const observationWindow = { ...timeRange, hours: z.number().int().min(1).max(168).optional() };
  const district = z.string().trim().min(1).max(40);
  const observationMetric = z.enum(['water', 'rain']).optional();
  const limit = z.number().int().min(1).max(50).optional();
  server.registerTool('find_jps_stations', {
    description: 'Find current JPS station names and codes by partial name, code or district before asking for station history.',
    inputSchema: z.object({ query: z.string().trim().min(1).max(100), metric: z.enum(['water', 'rain']).optional() }),
  }, (filters) => records('/api/jps-stations', filters));
  server.registerTool('station_history', {
    description: 'Read saved JPS station records by exact name or code. Newest observations come first. Water results include the change from the oldest to newest returned measurement. Use ISO times with +08:00.',
    inputSchema: z.object({
      station: z.string().trim().min(1).max(200),
      metric: z.enum(['water', 'rain', 'alerts', 'sirens', 'sirenStations']).optional(),
      ...timeRange,
      limit,
    }),
  }, (filters) => records('/api/jps-history', filters));
  server.registerTool('water_level_ranking', {
    description: 'Rank all JPS stations by median water level across Malaysia calendar days. Uses a median of daily medians, includes stations with at least three days with readings, and returns actual coverage and sample counts. Defaults to the past 30 days including today.',
    inputSchema: z.object({
      days: z.number().int().min(3).max(366).optional(),
      limit: z.number().int().min(1).max(20).optional(),
    }),
  }, (filters) => records('/api/jps-water-ranking', filters));
  server.registerTool('flood_reports', {
    description: 'Read saved flood-news reports across Selangor, Kuala Lumpur, and Putrajaya by publication time. Use ISO times with +08:00. Preserve article URLs and location precision when citing reports.',
    inputSchema: z.object({ ...timeRange, limit: limit.default(25) }),
  }, (filters) => records('/api/flood-reports', filters));
  server.registerTool('district_overview', {
    description: 'Summarize the latest saved river levels, rainfall, and recent JPS telemetry alerts for a district, Kuala Lumpur, or Putrajaya. Includes gauge threshold categories, measurement times, and counts of stale or unavailable observations.',
    inputSchema: z.object({ district, limit: z.number().int().min(1).max(15).optional() }),
  }, (filters) => records('/api/district-overview', filters));
  server.registerTool('threshold_history', {
    description: 'Find episodes during which a district water gauge was observed at or above its own alert, warning, or danger threshold. Defaults to warning over the last 24 hours. Use hours or ISO start and end with +08:00 for up to seven days. Returns evidence of crossings, first and last observed times, and peak margins.',
    inputSchema: z.object({ district, threshold: z.enum(['alert', 'warning', 'danger']).optional(),
      ...observationWindow, limit: z.number().int().min(1).max(30).optional() }),
  }, (filters) => records('/api/threshold-history', filters));
  server.registerTool('compare_station_readings', {
    description: 'Compare two to five exact water-level or rainfall station codes across shared Malaysia time buckets. Defaults to the last six hours. Use hours or ISO start and end with +08:00 for up to seven days. Returns a table, measurement coverage, and individual station summaries.',
    inputSchema: z.object({ stations: z.array(z.string().trim().min(1).max(80)).min(2).max(5),
      metric: observationMetric, ...observationWindow }),
  }, ({ stations, ...filters }) => records('/api/compare-stations', { ...filters, station: stations }));
  server.registerTool('search_flood_reports', {
    description: 'Find saved flood reports by tagged place name or alias before limiting results (including archived reports older than 7 days). Use ISO times with +08:00 to filter publication dates. Return the original article URLs, preserve location precision, and copy the returned map_action verbatim onto its own line when asked to show or visualize them on the map.',
    inputSchema: z.object({ place: z.string().trim().min(2).max(100), ...timeRange,
      limit: z.number().int().min(1).max(30).default(10) }),
  }, (filters) => records('/api/flood-reports/place', filters));
  server.registerTool('show_jps_station_on_map', {
    description: 'Resolve an exact JPS station code for the Show on map button in GeoLibre. With no metric, search water and rainfall. Copy the returned map_action exactly onto its own line in the final answer so the visitor can open the station details and zoom.',
    inputSchema: z.object({ station: z.string().trim().regex(/^[a-z0-9_-]{1,40}$/i), metric: observationMetric }),
  }, (filters) => records('/api/station-map-action', filters));
  server.registerTool('social_flood_reports', {
    description: 'Read saved unverified flood posts from X (Social Media) across Selangor, Kuala Lumpur, and Putrajaya in English (en), Malay (ms), Chinese (zh), or mixed posts (including older archived posts >7 days). Optionally filter by place name, language, or ISO publication time with +08:00. Always label results as unverified social media reports, preserve the original X post URLs, and copy the returned map_action verbatim onto its own line when asked to visualize social flood reports on the map.',
    inputSchema: z.object({
      place: z.string().trim().min(2).max(100).optional(),
      language: z.enum(['en', 'ms', 'zh', 'mixed']).optional(),
      ...timeRange,
      limit: z.number().int().min(1).max(30).default(10),
    }),
  }, (filters) => records('/api/x-flood-reports', filters));
  server.registerTool('rainfall_ranking', {
    description: 'Rank the wettest current JPS rain gauges and districts across all of Selangor, Kuala Lumpur, and Putrajaya (or one district). Use period "hour" for last-hour rainfall or "today" for since-midnight rainfall. Returns a map_action token that you can copy verbatim onto its own line to give the visitor a Visualize on map button.',
    inputSchema: z.object({
      period: z.enum(['hour', 'today']).default('hour'),
      district: district.optional(),
      limit: z.number().int().min(1).max(15).default(8),
    }),
  }, (filters) => records('/api/rain-ranking', filters));
  server.registerTool('water_alerts_overview', {
    description: 'List all current JPS water-level gauges at or above alert, warning, or danger across all of Selangor, Kuala Lumpur, and Putrajaya (or one district). Returns a map_action token that you can copy verbatim onto its own line to give the visitor a Visualize on map button.',
    inputSchema: z.object({
      threshold: z.enum(['alert', 'warning', 'danger']).default('alert'),
      district: district.optional(),
      limit: z.number().int().min(1).max(30).default(15),
    }),
  }, (filters) => records('/api/water-alerts', filters));
  server.registerTool('threshold_exceedance_ranking', {
    description: 'Rank JPS water-level stations across Selangor, Kuala Lumpur, and Putrajaya (or one district) by how frequently they reach or exceed their own alert, warning, or danger threshold over a historical window (default 30 days, up to 366 days). Use this instead of water_level_ranking whenever someone asks which stations usually or most often reach alert, warning, or danger levels. Returns days at/above threshold, percentage of readings, separate alert/warning/danger counts, coverage dates, and a map_action token for a Visualize on map button.',
    inputSchema: z.object({
      threshold: z.enum(['alert', 'warning', 'danger']).default('alert'),
      days: z.number().int().min(1).max(366).default(30),
      district: district.optional(),
      limit: z.number().int().min(1).max(20).default(10),
    }),
  }, (filters) => records('/api/threshold-ranking', filters));
  server.registerTool('visualize_on_map', {
    description: 'Build a Visualize on map button for the GeoLibre dashboard. Modes: "top_rain" (highlight wettest gauges), "water_alerts" (highlight gauges at/above alert/warning/danger), "flood_forecast" (turn on the experimental 1-6h flood risk forecast layer), "potholes" / "news" / "social" (plot pothole reports, online flood news, or unverified X social flood posts on the map — set include_historical: true to plot ALL saved reports including archived older ones, distinguished by purple colour from recent pins), "focus" (zoom to a district or ALL and switch specific layers: rain, water, alerts, sirens, sirenStations, news, social, potholes, cameras, forecast, floodForecast), or "stations" (highlight 1-8 exact station codes). Copy the returned map_action verbatim onto its own line in the final answer.',
    inputSchema: z.object({
      mode: z.enum(['top_rain', 'water_alerts', 'flood_forecast', 'potholes', 'news', 'social', 'focus', 'stations']),
      district: district.optional(),
      layers: z.array(z.enum(['rain', 'water', 'alerts', 'sirens', 'sirenStations', 'news', 'social', 'potholes', 'cameras', 'forecast', 'floodForecast'])).max(11).optional(),
      period: z.enum(['hour', 'today']).optional(),
      threshold: z.enum(['alert', 'warning', 'danger']).optional(),
      horizon: z.enum(['0', '1', '3', '6']).optional(),
      include_historical: z.boolean().optional(),
      limit: z.number().int().min(1).max(10).optional(),
      metric: observationMetric,
      stations: z.array(z.string().trim().regex(/^[a-z0-9_-]{1,40}$/i)).min(1).max(8).optional(),
    }),
  }, ({ layers, stations, include_historical, ...filters }) => records('/api/map-visualize', {
    ...filters,
    layer: layers,
    station: stations,
    ...(include_historical !== undefined ? { include_historical: include_historical ? '1' : '0' } : {}),
  }));
  server.registerTool('flood_risk_forecast', {
    description: 'Compute the dashboard’s tide-aware experimental short-term (Now, +1h, +3h, or +6h) hybrid flood risk nowcast across Selangor, Kuala Lumpur, and Putrajaya purely from live JPS telemetry (water-level rise rates, MFD confirmation, IDW local rain, 7-day API, Port Klang astronomical tide coupling for 23 coastal gauges, incoming Storm Watch rain, upstream-to-downstream basin waves, and v2 split ML models). Also returns live port_klang_tide status and chronological holdout model_verification metrics (RMSE, skill %, alert precision/recall). Always label results clearly as an experimental nowcast separate from official JPS/METMalaysia warnings.',
    inputSchema: z.object({
      horizon: z.number().int().refine((v) => [0, 1, 3, 6].includes(v), { message: 'Choose horizon 0, 1, 3, or 6 hours.' }).default(3),
      district: district.optional(),
    }),
  }, (filters) => records('/api/flood-forecast', filters));
  server.registerTool('storm_watch_48h', {
    description: 'Query the dashboard’s 48-hour AI ensemble Storm Watch powered by Combined (Google DeepMind WeatherNext 3 64-member 0.1° + ECMWF AIFS ENS 51-member 0.25° = 115 AI members, with automatic fallback to ECMWF AIFS ENS when WeatherNext 3 is not configured) + live official METMalaysia warnings for Selangor, Kuala Lumpur, and Putrajaya. Returns Likely (p50) and Worst-Case (p90) rainfall totals, estimated peak hourly bursts, ensemble agreement percentages, inter-model agreement (WeatherNext 3 vs ECMWF AIFS), peak districts over the next 48 hours, and any active METMalaysia warnings. Keep this clearly distinguished from live JPS 1-6h river flood forecasts.',
    inputSchema: z.object({
      district: district.optional(),
    }),
  }, (filters) => records('/api/storm-watch', filters));
  server.registerTool('road_flood_impact', {
    description: 'Check which Selangor highways, primary/secondary roads, hospitals, Bomba fire stations, and PPS relief schools/halls intersect active Live Rain Runoff or 1-6h Flood Forecast terrain zones using cached OpenStreetMap data. Reports exposed road km and exposure tier (Low, Moderate, High) without claiming official road closures.',
    inputSchema: z.object({
      mode: z.enum(['live', 'forecast']).default('live'),
      horizon: z.number().int().refine((v) => [0, 1, 3, 6].includes(v), { message: 'Choose horizon 0, 1, 3, or 6 hours.' }).default(3),
    }),
  }, (filters) => records('/api/road-impact', filters));
  server.registerTool('flood_hotspots', {
    description: 'Query Selangor structural flood-prone susceptibility rankings and chronic flood hotspots computed from 30m Copernicus DEM HAND (Height Above Nearest Drainage) + TWI (Topographic Wetness Index) fused with historical PostGIS JPS river Alert/Warning/Danger exceedances and archived flood news. Note: shows terrain & recently observed susceptibility, not an official JPS 100-year ARI hazard map.',
    inputSchema: z.object({
      district: district.optional(),
    }),
  }, (filters) => records('/api/flood-hotspots', filters));
  server.registerTool('satellite_change_scan', {
    description: 'Run or read Copernicus Sentinel-2 L2A (10m optical NDVI + BSI, ESA cloud-masked) + Sentinel-1 RTC (10m SAR radar VV/VH dB, cloud-piercing) satellite change detection over a Selangor/KL corridor (zones: klang_port, rawang_kundang, sepang_dengkil, kuala_langat, shah_alam_subang, kajang_semenyih, sg_buloh_selayang, cheras_ampang, puchong_cyberjaya, kuala_selangor, hulu_selangor) over 3, 6, or 12 months. Set ai: true to run Gemini Vision AI triage on the real Before/After satellite images to filter out construction grids, farms, and clouds and surface only the Top Suspects for illegal dumping.',
    inputSchema: z.object({
      zone: z.enum(['klang_port', 'rawang_kundang', 'sepang_dengkil', 'kuala_langat', 'shah_alam_subang', 'kajang_semenyih', 'sg_buloh_selayang', 'cheras_ampang', 'puchong_cyberjaya', 'kuala_selangor', 'hulu_selangor']).optional(),
      months: z.number().int().refine((v) => [3, 6, 12].includes(v), { message: 'Choose 3, 6, or 12 months.' }).optional(),
      ai: z.boolean().optional(),
    }),
  }, ({ ai, ...filters }) => records('/api/sat-change', {
    ...filters,
    ...(ai !== undefined ? { ai: ai ? '1' : '0' } : {}),
  }));
  server.registerTool('pothole_reports', {
    description: 'Read saved Selangor, Kuala Lumpur, and Putrajaya pothole reports from community photo uploads (with AI verification & severity when available), online news RSS articles (source_kind "news"), and unverified X social posts, including older archived (>14d) historical potholes. Optionally filter by district, road/place name, severity (Minor, Moderate, Severe, Unverified), source_kind (community, x_social, or news), or ISO publication time with +08:00. Always distinguish AI-verified community uploads, online news articles, and unverified social posts. Returns a map_action token that you can copy verbatim onto its own line to give the visitor a Visualize on map button that plots ALL matching potholes (including historical >14d reports).',
    inputSchema: z.object({
      district: district.optional(),
      place: z.string().trim().min(2).max(100).optional(),
      severity: z.enum(['Minor', 'Moderate', 'Severe', 'Unverified']).optional(),
      source_kind: z.enum(['community', 'x_social', 'news']).optional(),
      ...timeRange,
      limit: z.number().int().min(1).max(30).default(15),
    }),
  }, (filters) => records('/api/pothole-reports', filters));
  await server.connect(new StdioServerTransport());
}

function saveProfile(configPath) {
  const yaml = sourceRequire('yaml');
  const settings = (fs.existsSync(configPath) ? yaml.parse(fs.readFileSync(configPath, 'utf8')) : {}) || {};
  settings.mcp_servers = { [serverName]: {
    command: process.execPath,
    args: [__filename, '--mcp'],
    tools: { include: toolNames, resources: false, prompts: false },
  } };
  settings.platform_toolsets = { api_server: [serverName] };
  settings.platforms = { api_server: { enabled: true } };
  settings.gateway = { standalone: true, multiplex_profiles: false };
  settings.memory = { memory_enabled: false, user_profile_enabled: false };
  settings.agent = { max_turns: 6 };
  const existingPlugins = settings.plugins && typeof settings.plugins === 'object' ? settings.plugins : {};
  const disabledPlugins = Array.from(new Set([
    ...(Array.isArray(existingPlugins.disabled) ? existingPlugins.disabled : []),
    ...(Array.isArray(existingPlugins.enabled) ? existingPlugins.enabled : []),
    ...(Array.isArray(settings._default_plugins_installed) ? settings._default_plugins_installed : []),
    'google', 'hermes-mobile-app-connector', 'qqbot', 'weixin',
  ]));
  settings.plugins = { enabled: [], disabled: disabledPlugins };
  fs.writeFileSync(configPath, yaml.stringify(settings));
  return settings;
}

function startGateway(configureModel) {
  const profile = path.join(process.env.LOCALAPPDATA || path.join(os.homedir(), 'AppData', 'Local'), 'SelangorDashboard', 'Hermes');
  fs.mkdirSync(profile, { recursive: true });
  const configPath = path.join(profile, 'config.yaml');
  const keyPath = path.join(profile, 'dashboard-gateway-key.txt');
  const env = {
    ...process.env,
    HERMES_HOME: profile,
    API_SERVER_ENABLED: 'true',
    API_SERVER_HOST: '127.0.0.1',
    API_SERVER_PORT: '8643',
    API_SERVER_MODEL_NAME: 'hermes-agent',
    API_SERVER_CORS_ORIGINS: '',
  };
  delete env.GATEWAY_PROXY_URL;
  const run = (args) => {
    const result = spawnSync('hermes.exe', args, { env, stdio: 'inherit' });
    if (result.error) throw result.error;
    if (result.status !== 0) throw new Error(`Hermes stopped with exit code ${result.status}.`);
  };

  if (!saveProfile(configPath).model || configureModel) {
    console.log('Choose a model for the Selangor dashboard profile.');
    run(['model']);
    saveProfile(configPath);
  }
  run(['mcp', 'test', serverName]);
  if (!fs.existsSync(keyPath)) fs.writeFileSync(keyPath, randomBytes(32).toString('hex'), { flag: 'wx' });
  env.API_SERVER_KEY = fs.readFileSync(keyPath, 'utf8').trim();
  console.log('Starting the dashboard Hermes gateway on 127.0.0.1:8643.');
  run(['gateway', 'run']);
}

if (require.main === module) {
  const { values } = parseArgs({ options: { mcp: { type: 'boolean' }, 'configure-model': { type: 'boolean' } } });
  Promise.resolve().then(() => values.mcp ? serveTools() : startGateway(values['configure-model'])).catch((error) => {
    console.error(error.message);
    process.exitCode = 1;
  });
}

module.exports = { saveProfile };
