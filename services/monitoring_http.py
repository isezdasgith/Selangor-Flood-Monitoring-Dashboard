"""Database-backed feeds for the local dashboard and the public web maps."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from functools import lru_cache
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from shutil import copyfileobj
from urllib.parse import parse_qs, unquote, urlencode, urlsplit
import gzip
import json
import mimetypes
import os
import re
import socket

import Flood_News_Collector as news
import Pothole_Collector as potholes
import jps_web_relay as jps
from hermes_chat import CHAT_PATH, MAX_BODY_BYTES, ChatError, HermesChat
from hosted_map import JPS_LAYERS, full_hosted_project, full_web_view, hosted_project, hosted_view
from monitoring_queries import (WATER_THRESHOLDS, VALID_VIZ_LAYERS, compare_stations, district_overview,
                                map_visualize_action, rainfall_ranking, station_map_action,
                                threshold_exceedance_summary, threshold_history, water_alerts_overview)
from monitoring_store import DISTRICTS, FEEDS, MYT, clean_feed, point, source_time, station_district, utc_now, water_level_trend

LOCAL_PORT = 8781
PUBLIC_PORT = 8782
NEWS_MAP = {'/map/flood-news.geojson': 0, '/map/flood-news-areas.geojson': 1}
LOCAL_NEWS_MAP = {'/flood-news.geojson': 0, '/flood-news-areas.geojson': 1}
SOCIAL_MAP = {'/map/x-flood.geojson': 0, '/map/x-flood-areas.geojson': 1}
LOCAL_SOCIAL_MAP = {'/x-flood.geojson': 0, '/x-flood-areas.geojson': 1}
POTHOLE_REPORT_PATH = '/full/potholes/report'
SAT_AI_TRIAGE_PATH = '/full/api/sat-change/ai-triage'
MAX_POTHOLE_BODY_BYTES = 6 * 1024 * 1024
MAP_PATHS = {f'/map/{feed}.geojson': feed for feed in JPS_LAYERS.values()}
WEB_DASHBOARD = Path(__file__).with_name('public_dashboard.html')
HERMES_PANEL = Path(__file__).with_name('hermes_panel.html')
HERMES_SCRIPT = Path(__file__).with_name('hermes_panel.js')
POTHOLE_PANEL = Path(__file__).with_name('pothole_panel.html')
POTHOLE_SCRIPT = Path(__file__).with_name('pothole_panel.js')
FORECAST_BAR_SCRIPT = Path(__file__).with_name('forecast_bar.js')
DEM_CONTROL_SCRIPT = Path(__file__).with_name('dem_control.js')
STORM_WATCH_SCRIPT = Path(__file__).with_name('storm_watch_ui.js')
LIVE_RUNOFF_SCRIPT = Path(__file__).with_name('live_runoff_ui.js')
ROAD_IMPACT_SCRIPT = Path(__file__).with_name('road_impact_ui.js')
FLOOD_HOTSPOTS_SCRIPT = Path(__file__).with_name('flood_hotspots_ui.js')
STORM_REPLAY_SCRIPT = Path(__file__).with_name('storm_replay_ui.js')
SAT_CHANGE_SCRIPT = Path(__file__).with_name('satellite_change_ui.js')
DEM_OVERLAY_PNG = Path(__file__).with_name('selangor_dem_overlay.png')
DASHBOARD_STARTUP = Path(__file__).with_name('dashboard_startup.js')
FORECAST_MAP = {
    '/map/flood-forecast-districts.geojson': 'districts',
    '/map/flood-forecast-stations.geojson': 'stations',
}
LOCAL_FORECAST_MAP = {
    '/flood-forecast-districts.geojson': 'districts',
    '/flood-forecast-stations.geojson': 'stations',
}
DASHBOARD_QUERY_PATHS = {'/api/district-overview', '/api/threshold-history', '/api/compare-stations',
                         '/api/flood-reports/place', '/api/station-map-action',
                         '/api/rain-ranking', '/api/water-alerts', '/api/threshold-ranking',
                         '/api/map-visualize', '/api/flood-forecast', '/api/forecast-accuracy', '/api/storm-watch', '/api/road-impact', '/api/flood-hotspots', '/api/sat-change'}
LOCAL_QUERY_PATHS = DASHBOARD_QUERY_PATHS | {'/api/jps-history', '/api/jps-stations', '/api/jps-water-ranking',
                                             '/api/flood-reports', '/api/x-flood-reports', '/api/pothole-reports'}
DEFAULT_WEB_DIST = WEB_DASHBOARD.resolve().parents[3] / 'GeoLibre-Web-Source' / 'apps' / 'geolibre-desktop' / 'dist'
WEB_CONTENT_TYPES = {'.js': 'text/javascript', '.mjs': 'text/javascript', '.wasm': 'application/wasm'}
HASHED_WEB_ASSET = re.compile(r'assets/[^/]+-[A-Za-z0-9_-]{8}\.[a-z0-9]+', re.IGNORECASE)
COMPRESSIBLE_WEB_ASSETS = {'.js', '.mjs', '.css', '.json', '.svg', '.wasm'}


@lru_cache(maxsize=64)
def compressed_web_asset(asset, modified_ns, size):
    # The modification time and size invalidate cached bytes after a rebuild.
    return gzip.compress(asset.read_bytes(), compresslevel=4, mtime=0)


def collect_jps(store, stopped):
    def fetch(feed, path):
        try:
            observed = clean_feed(feed, jps.read_jps(path))
            store.save_feed(feed, observed, utc_now())
            print(f'JPS {feed}: saved {len(observed)} records.', flush=True)
        except (ValueError, OSError) as error:
            message = str(error) if isinstance(error, ValueError) else jps.upstream_reason(error)
            print(f'JPS {feed}: {message}. The last saved feed remains available.', flush=True)
        except Exception as error:
            print(f'JPS {feed}: storage failed ({type(error).__name__}). The last saved feed remains available.', flush=True)

    with ThreadPoolExecutor(max_workers=len(FEEDS)) as workers:
        while not stopped.is_set():
            list(workers.map(lambda item: fetch(*item), FEEDS.items()))
            stopped.wait(300)


def history_parameters(query, default_limit=50):
    args = parse_qs(query, max_num_fields=10)
    lower, upper = (args.get(key, [''])[0] for key in ('start', 'end'))
    start, end = source_time(lower), source_time(upper)
    if (lower and start is None) or (upper and end is None) or (start and end and start >= end):
        raise ValueError('Use valid ISO timestamps and put start before end.')
    limit = int(args.get('limit', [default_limit])[0])
    if not 1 <= limit <= 500:
        raise ValueError('Choose a limit from 1 to 500.')
    return args, start, end, limit


def observation_window(args, default_hours):
    now = utc_now()
    start_text, end_text = (args.get(key, [''])[0] for key in ('start', 'end'))
    hours = int(args.get('hours', [default_hours])[0])
    end = source_time(end_text) if end_text else now
    if end is None or not 1 <= hours <= 168:
        raise ValueError('Use ISO timestamps and a window of up to 168 hours.')
    end = min(end, now)
    start = source_time(start_text) if start_text else end - timedelta(hours=hours)
    if start is None or not timedelta(0) < end - start <= timedelta(days=7):
        raise ValueError('Choose a valid observation window of up to seven days.')
    return start, end


class DashboardServer(ThreadingHTTPServer):
    # GeoLibre preloads dozens of modules together on a cold browser visit.
    request_queue_size = 128

    def __init__(self, port, store, collector, jps_map, public_base=None, x_collector=None, pothole_collector=None, flood_forecaster=None, storm_watch=None, road_impact=None, flood_hotspots=None, storm_replay=None, sat_change=None):
        self.store = store
        self.collector = collector
        self.x_collector = x_collector
        self.pothole_collector = pothole_collector
        self.flood_forecaster = flood_forecaster
        self.storm_watch = storm_watch
        self.road_impact = road_impact
        self.flood_hotspots = flood_hotspots
        self.storm_replay = storm_replay
        self.sat_change = sat_change
        self.jps_map = jps_map
        self.public_base = public_base
        self.project = hosted_project(public_base) if public_base else None
        self.dashboard_html = None
        if public_base:
            self.hermes_chat = HermesChat()
            self.web_dist = Path(os.environ.get('SELANGOR_WEB_DIST') or DEFAULT_WEB_DIST).resolve()
            self.full_project = full_hosted_project()
            viewer = 'https://web.geolibre.app/?' + urlencode({'url': public_base + '/project.geolibre.json', 'layout': 'viewer'})
            local_access = ('allow="loopback-network https://web.geolibre.app; local-network-access https://web.geolibre.app"'
                            if public_base.startswith('http://127.0.0.1:') else '')
            self.dashboard_html = (WEB_DASHBOARD.read_text(encoding='utf-8')
                                   .replace('__GEOLIBRE_VIEWER__', escape(viewer, quote=True))
                                   .replace('__LOCAL_EMBED_PERMISSION__', local_access))
        super().__init__(('127.0.0.1', port), DashboardHandler)

    def server_bind(self):
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            self.allow_reuse_address = False
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class DashboardHandler(BaseHTTPRequestHandler):
    def accepts_gzip(self):
        for value in self.headers.get('Accept-Encoding', '').lower().split(','):
            name, *parameters = (part.strip() for part in value.split(';'))
            if name != 'gzip':
                continue
            quality = next((param.partition('=')[2].strip() for param in parameters if param.startswith('q=')), '1')
            try:
                return 0 < float(quality) <= 1
            except ValueError:
                return False
        return False

    def is_local(self):
        hosts = {f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}'}
        origin = self.headers.get('Origin')
        return (self.headers.get('Host') in hosts
                and (origin is None or origin in jps.ORIGINS or origin in {f'http://{host}' for host in hosts}))

    def send(self, status, body='', kind='text/plain; charset=utf-8', *, compress=False):
        encoded = body.encode('utf-8')
        self.send_response(status)
        if compress and self.accepts_gzip():
            encoded = gzip.compress(encoded, compresslevel=4, mtime=0)
            self.send_header('Content-Encoding', 'gzip')
        origin = self.headers.get('Origin')
        if origin in jps.ORIGINS:
            self.send_header('Access-Control-Allow-Origin', origin)
            self.send_header('Access-Control-Allow-Methods', 'GET, OPTIONS' if self.server.public_base else 'GET, POST, OPTIONS')
            self.send_header('Access-Control-Allow-Headers', 'Content-Type, If-None-Match, If-Modified-Since')
            if not self.server.public_base or self.server.public_base.startswith('http://127.0.0.1:'):
                self.send_header('Access-Control-Allow-Private-Network', 'true')
        self.send_header('Vary', 'Origin, Accept-Encoding' if compress else 'Origin')
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(encoded)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        try:
            self.wfile.write(encoded)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def json(self, value, status=200, geo=False, *, compress=False):
        self.send(status, json.dumps(value, default=lambda instant: instant.isoformat(), ensure_ascii=False),
                  'application/geo+json' if geo else 'application/json; charset=utf-8', compress=compress)

    def do_OPTIONS(self):
        if self.server.public_base:
            path = urlsplit(self.path).path
            allowed = (self.headers.get('Origin') in jps.ORIGINS
                       and (path in MAP_PATHS or path in NEWS_MAP or path in SOCIAL_MAP or path in FORECAST_MAP
                            or path == '/map/potholes.geojson' or path == '/project.geolibre.json'))
        else:
            allowed = self.is_local()
        self.send(204 if allowed else 403)

    def do_POST(self):
        if self.server.public_base and self.path == CHAT_PATH:
            self.post_hermes_chat()
            return
        if self.server.public_base and self.path == POTHOLE_REPORT_PATH:
            self.post_pothole_report()
            return
        if self.server.public_base and self.path == SAT_AI_TRIAGE_PATH:
            self.post_sat_ai_triage()
            return
        if self.server.public_base or self.path != '/refresh' or not self.is_local():
            self.send(404, 'Page not found.')
            return
        if self.headers.get_content_type() != 'application/json':
            self.send(400, 'Expected application/json.')
            return
        try:
            data = self.server.collector.request_refresh().result(timeout=350)
            pothole_news = 0
            if self.server.pothole_collector is not None:
                try:
                    pothole_news = self.server.pothole_collector.check_news_rss()
                except Exception:
                    pothole_news = 0
            errors = sum(bool(source['errors']) for source in data['sources'].values())
            self.json({'checked': data['checked'], 'source_errors': errors, 'pothole_news_added': pothole_news})
        except Exception as error:
            self.log_error('News refresh failed (%s)', type(error).__name__)
            self.json({'error': 'News refresh failed.'}, status=503)

    def post_hermes_chat(self):
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 1 <= length <= MAX_BODY_BYTES:
                raise ChatError(413, 'The conversation is too large or empty.')
            self.connection.settimeout(5)
            try:
                raw = self.rfile.read(length)
            finally:
                self.connection.settimeout(None)
            if self.headers.get('Origin') != self.full_web_origin():
                raise ChatError(403, 'Open Ask Hermes from the dashboard.')
            if self.headers.get_content_type() != 'application/json':
                raise ChatError(415, 'Expected a JSON conversation.')
            body = json.loads(raw)
            self.json({'reply': self.server.hermes_chat.ask(body)})
        except ChatError as error:
            if error.__cause__:
                self.log_error('Hermes gateway unavailable (%s)', type(error.__cause__).__name__)
            self.json({'error': str(error)}, status=error.status)
        except TimeoutError:
            self.json({'error': 'Timed out reading the question.'}, status=408)
        except ValueError:
            self.json({'error': 'Invalid JSON conversation.'}, status=400)

    def post_pothole_report(self):
        if self.server.pothole_collector is None:
            self.json({'error': 'Pothole reporting is unavailable.'}, status=503)
            return
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 1 <= length <= MAX_POTHOLE_BODY_BYTES:
                raise potholes.PotholeError(413, 'Photo upload is empty or exceeds the 4 MB limit.')
            self.connection.settimeout(15)
            try:
                raw = self.rfile.read(length)
            finally:
                self.connection.settimeout(None)
            if self.headers.get('Origin') != self.full_web_origin():
                raise potholes.PotholeError(403, 'Submit pothole reports from the dashboard.')
            if self.headers.get_content_type() != 'application/json':
                raise potholes.PotholeError(415, 'Expected a JSON pothole report.')
            body = json.loads(raw)
            report = self.server.pothole_collector.submit_community_report(body)
            self.json({'report': report}, status=201)
        except potholes.PotholeError as error:
            self.json({'error': str(error)}, status=error.status)
        except TimeoutError:
            self.json({'error': 'Timed out reading the uploaded photo.'}, status=408)
        except ValueError:
            self.json({'error': 'Invalid pothole submission JSON.'}, status=400)

    def pothole_map(self, public_origin='', query=''):
        if self.server.pothole_collector is None:
            self.json({'type': 'FeatureCollection', 'features': []}, geo=True)
            return
        params = parse_qs(query, max_num_fields=6) if query else {}
        inc_hist = (
            params.get('historical', ['0'])[0].strip().lower() in ('1', 'true', 'yes', 'all')
            or params.get('days', [''])[0].strip().lower() == 'all'
        )
        district = params.get('district', [''])[0].strip() or None
        self.json(
            self.server.pothole_collector.geojson(
                public_origin=public_origin,
                include_historical=inc_hist,
                district=district,
            ),
            geo=True,
        )

    def flood_forecast_map(self, kind, query=''):
        if self.server.flood_forecaster is None:
            self.json({'type': 'FeatureCollection', 'features': []}, geo=True)
            return
        args = parse_qs(query, max_num_fields=4)
        horizon = args.get('horizon', ['3'])[0]
        demo = args.get('demo', ['0'])[0].strip().lower() in ('1', 'true', 'yes')
        if kind == 'districts':
            self.json(self.server.flood_forecaster.districts_geojson(horizon, demo=demo), geo=True, compress=True)
        else:
            self.json(self.server.flood_forecaster.stations_geojson(horizon, demo=demo), geo=True, compress=True)

    def send_pothole_photo(self, report_id):
        report_id = report_id.split('.', 1)[0]
        if self.server.pothole_collector is None or not re.fullmatch(r'comm-[a-f0-9]{16}', report_id):
            self.send(404, 'Photo not found.')
            return
        photo = self.server.pothole_collector.get_photo(report_id)
        if not photo or not photo.get('photo_bytes'):
            self.send(404, 'Photo not found.')
            return
        raw = bytes(photo['photo_bytes'])
        self.send_response(200)
        self.send_header('Content-Type', photo.get('photo_mime') or 'image/jpeg')
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Cache-Control', 'public, max-age=86400')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        try:
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def news_map(self, index, query=''):
        params = parse_qs(query, max_num_fields=6) if query else {}
        inc_hist = (
            params.get('historical', ['0'])[0].strip().lower() in ('1', 'true', 'yes', 'all')
            or params.get('days', [''])[0].strip().lower() == 'all'
        )
        district = params.get('district', [''])[0].strip() or None
        if inc_hist:
            reports = self.server.store.all_news_reports()
        else:
            data = self.server.store.news_state() or {'reports': {}}
            reports = list(data['reports'].values())
        layers = news.map_features(
            reports,
            self.server.collector.places.areas,
            include_historical=inc_hist,
            district=district,
        )
        self.json(layers[index], geo=True)

    def social_map(self, index, query=''):
        if self.server.x_collector is None:
            self.json({'type': 'FeatureCollection', 'features': []}, geo=True)
            return
        params = parse_qs(query, max_num_fields=6) if query else {}
        inc_hist = (
            params.get('historical', ['0'])[0].strip().lower() in ('1', 'true', 'yes', 'all')
            or params.get('days', [''])[0].strip().lower() == 'all'
        )
        district = params.get('district', [''])[0].strip() or None
        layers = self.server.x_collector.map_layers(include_historical=inc_hist, district=district)
        self.json(layers[index], geo=True)

    def send_dem_png(self):
        if not DEM_OVERLAY_PNG.is_file():
            self.send(404, 'Elevation overlay not available.')
            return
        data = DEM_OVERLAY_PNG.read_bytes()
        self.send_response(200)
        self.send_header('Content-Type', 'image/png')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'public, max-age=86400')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def elevation_query(self, query):
        forecaster = getattr(self.server, 'flood_forecaster', None)
        dem = getattr(forecaster, 'dem', None)
        if dem is None or not dem.ready:
            self.json({'error': 'Elevation DEM not loaded.'}, status=503)
            return
        params = parse_qs(query, max_num_fields=8)
        lon, lat = point(params.get('lon', [''])[0], params.get('lat', [''])[0])
        if lon is None or lat is None:
            self.json({'error': 'Provide valid lon and lat parameters.'}, status=400)
            return
        elev = dem.elevation_at(lon, lat)
        if elev is None:
            self.json({'elevation_m': None, 'zone': 'Outside Selangor DEM'})
            return
        if elev < 5.0:
            zone = 'Coastal Plain'
        elif elev < 20.0:
            zone = 'Low Basin'
        elif elev < 60.0:
            zone = 'Valley'
        elif elev < 180.0:
            zone = 'Hills'
        elif elev < 500.0:
            zone = 'Foothills'
        else:
            zone = 'Mountain'
        self.json({'elevation_m': elev, 'zone': zone, 'source': dem.source})

    def simulate_rain_query(self, query):
        forecaster = getattr(self.server, 'flood_forecaster', None)
        if forecaster is None:
            self.json({'error': 'Flood forecaster unavailable.'}, status=503)
            return
        params = parse_qs(query, max_num_fields=12)
        wetness = params.get('wetness', ['live'])[0]
        horizon = params.get('horizon', ['3'])[0]
        raw_spots = params.get('spots', [''])[0].strip()
        if raw_spots:
            spots = []
            for part in raw_spots.split(';')[:12]:
                bits = [b.strip() for b in part.split(',')]
                if len(bits) >= 2:
                    lo, la = point(bits[0], bits[1])
                    if lo is not None and la is not None:
                        try:
                            rn = float(bits[2]) if len(bits) >= 3 else 45.0
                        except ValueError:
                            rn = 45.0
                        spots.append({'lon': lo, 'lat': la, 'rain': rn})
            if not spots:
                self.json({'error': 'Provide valid spots coordinates.'}, status=400)
                return
            self.json(forecaster.simulate_rain_multi(spots, wetness_mode=wetness, horizon=horizon), compress=True)
            return
        lon, lat = point(params.get('lon', [''])[0], params.get('lat', [''])[0])
        if lon is None or lat is None:
            self.json({'error': 'Provide valid lon and lat coordinates.'}, status=400)
            return
        try:
            rain = float(params.get('rain', ['45'])[0])
        except ValueError:
            rain = 45.0
        self.json(forecaster.simulate_rain(lon, lat, extra_rain_mm_hr=rain, wetness_mode=wetness, horizon=horizon), compress=True)

    def storm_watch_query(self, query):
        sw = getattr(self.server, 'storm_watch', None)
        if sw is None:
            self.json({'ready': False, 'error': 'Storm Watch service is unavailable.'}, status=503)
            return
        params = parse_qs(query, max_num_fields=8)
        scenario = params.get('scenario', ['p50'])[0]
        step = params.get('step', [None])[0]
        provider = params.get('provider', ['auto'])[0]
        refresh = params.get('refresh', ['0'])[0].strip().lower() in ('1', 'true', 'yes')
        self.json(sw.get_payload(scenario=scenario, step=step, force_sync=refresh, provider=provider), compress=True)

    def forecast_accuracy_query(self):
        forecaster = getattr(self.server, 'flood_forecaster', None)
        if forecaster is None:
            self.json({'ready': False, 'error': 'Flood forecaster unavailable.'}, status=503)
            return
        self.json(forecaster.accuracy_summary(), compress=True)

    def send_hotspots_png(self, query):
        fh = getattr(self.server, 'flood_hotspots', None)
        if fh is None or not fh.ready:
            self.send(503, 'Flood Hotspots overlay unavailable.')
            return
        params = parse_qs(query, max_num_fields=4)
        mode = params.get('mode', ['combined'])[0].strip().lower()
        if params.get('refresh', ['0'])[0].strip().lower() in ('1', 'true', 'yes'):
            fh.refresh_history(force=True)
        data = fh.get_overlay_png(mode=mode)
        if not data:
            self.send(404, 'Flood Hotspots overlay not available.')
            return
        self.send_response(200)
        self.send_header('Content-Type', 'image/png')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def flood_hotspots_inspect_query(self, query):
        fh = getattr(self.server, 'flood_hotspots', None)
        if fh is None or not fh.ready:
            self.json({'ready': False, 'error': 'Flood Hotspots service unavailable.'}, status=503)
            return
        params = parse_qs(query, max_num_fields=6)
        lon, lat = point(params.get('lon', [''])[0], params.get('lat', [''])[0])
        if lon is None or lat is None:
            self.json({'ready': True, 'inside': False, 'message': 'Outside Selangor boundary'})
            return
        mode = params.get('mode', ['combined'])[0].strip().lower()
        self.json(fh.inspect_point(lon, lat, mode=mode))

    def flood_hotspots_summary_query(self, query):
        fh = getattr(self.server, 'flood_hotspots', None)
        if fh is None or not fh.ready:
            self.json({'ready': False, 'error': 'Flood Hotspots service unavailable.'}, status=503)
            return
        params = parse_qs(query, max_num_fields=6)
        if params.get('refresh', ['0'])[0].strip().lower() in ('1', 'true', 'yes'):
            fh.refresh_history(force=True)
        district = params.get('district', [''])[0].strip() or None
        self.json(fh.summary(district=district), compress=True)

    def storm_replay_catalog_query(self, query):
        sr = getattr(self.server, 'storm_replay', None)
        if sr is None:
            self.json({'ready': False, 'error': 'Storm Replay service unavailable.'}, status=503)
            return
        params = parse_qs(query, max_num_fields=4)
        force = params.get('refresh', ['0'])[0].strip().lower() in ('1', 'true', 'yes')
        self.json(sr.catalog(force=force), compress=True)

    def storm_replay_frames_query(self, query):
        sr = getattr(self.server, 'storm_replay', None)
        if sr is None:
            self.json({'ready': False, 'error': 'Storm Replay service unavailable.'}, status=503)
            return
        params = parse_qs(query, max_num_fields=8)
        mode = params.get('mode', ['storm'])[0].strip().lower()
        storm_id = params.get('storm', [''])[0].strip() or None
        start_iso = params.get('start', [''])[0].strip() or None
        end_iso = params.get('end', [''])[0].strip() or None
        self.json(sr.build_replay(mode=mode, start_iso=start_iso, end_iso=end_iso, storm_id=storm_id), compress=True)

    def sat_change_zones_query(self):
        sc = getattr(self.server, 'sat_change', None)
        if sc is None:
            self.json({'ready': False, 'error': 'Satellite Change service unavailable.'}, status=503)
            return
        self.json({'ready': True, 'zones': sc.list_zones()})

    def sat_change_scan_query(self, query, *, compact=False):
        sc = getattr(self.server, 'sat_change', None)
        if sc is None:
            self.json({'ready': False, 'error': 'Satellite Change service unavailable.'}, status=503)
            return
        params = parse_qs(query, max_num_fields=8)
        zone = params.get('zone', [''])[0].strip() or None
        raw_bbox = params.get('bbox', [''])[0].strip()
        bbox = None
        if raw_bbox:
            parts = [p.strip() for p in raw_bbox.split(',')]
            if len(parts) != 4:
                self.json({'error': 'Provide bbox as west,south,east,north.'}, status=400)
                return
            bbox = [float(x) for x in parts]
        try:
            months = int(params.get('months', ['6'])[0])
        except ValueError:
            months = 6
        force = params.get('refresh', ['0'])[0].strip().lower() in ('1', 'true', 'yes')
        run_ai = params.get('ai', ['0'])[0].strip().lower() in ('1', 'true', 'yes')
        if compact:
            self.json(sc.api_summary(zone_id=zone, months=months, run_ai=run_ai), compress=True)
        else:
            self.json(sc.scan(zone_id=zone, bbox=bbox, months=months, force=force), compress=True)

    def post_sat_ai_triage(self):
        sc = getattr(self.server, 'sat_change', None)
        if sc is None:
            self.json({'ready': False, 'error': 'Satellite Change service unavailable.'}, status=503)
            return
        if self.headers.get('Origin') != self.full_web_origin():
            self.json({'error': 'Run AI triage from the dashboard.'}, status=403)
            return
        try:
            length = int(self.headers.get('Content-Length', '0'))
            raw = self.rfile.read(min(length, 4096)) if length > 0 else b'{}'
            body = json.loads(raw.decode('utf-8') or '{}')
            key = str(body.get('key') or '').strip()
            force = bool(body.get('force'))
            if not key or not re.fullmatch(r'[a-f0-9]{10,20}', key):
                self.json({'error': 'Provide a valid scan key.'}, status=400)
                return
            self.json(sc.ai_triage(key, force=force), compress=True)
        except ValueError:
            self.json({'error': 'Invalid JSON payload.'}, status=400)
        except Exception:
            self.json({'error': 'AI suspect triage failed temporarily.'}, status=503)

    def send_sat_change_overlay(self, query):
        sc = getattr(self.server, 'sat_change', None)
        if sc is None:
            self.send(503, 'Satellite Change service unavailable.')
            return
        params = parse_qs(query, max_num_fields=6)
        key = params.get('key', [''])[0].strip()
        mode = params.get('mode', ['all'])[0].strip().lower()
        data = sc.get_overlay_png(key, mode=mode)
        if not data:
            self.send(404, 'Satellite change overlay not found.')
            return
        self.send_response(200)
        self.send_header('Content-Type', 'image/png')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def send_sat_change_chip(self, query):
        sc = getattr(self.server, 'sat_change', None)
        if sc is None:
            self.send(503, 'Satellite Change service unavailable.')
            return
        params = parse_qs(query, max_num_fields=8)
        col = params.get('col', [''])[0].strip()
        item = params.get('item', [''])[0].strip()
        bbox = params.get('bbox', [''])[0].strip()
        kind = params.get('kind', ['visual'])[0].strip()
        try:
            data = sc.get_chip_png(col, item, bbox, kind=kind)
        except ValueError as err:
            self.send(400, str(err))
            return
        except Exception:
            self.send(502, 'Could not fetch satellite chip image.')
            return
        self.send_response(200)
        self.send_header('Content-Type', 'image/png')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'public, max-age=86400')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def live_rain_runoff_query(self, query):
        forecaster = getattr(self.server, 'flood_forecaster', None)
        if forecaster is None:
            self.json({'ready': False, 'error': 'Flood forecaster unavailable.'}, status=503)
            return
        params = parse_qs(query, max_num_fields=8)
        metric = params.get('metric', ['1h'])[0]
        min_mm = params.get('min_mm', ['11' if metric != 'today' else '20'])[0]
        count_only = params.get('count_only', ['0'])[0].strip().lower() in ('1', 'true', 'yes')
        self.json(forecaster.live_rain_runoff(metric=metric, min_mm=min_mm, count_only=count_only), compress=True)

    def road_impact_query(self, query, *, compact=False):
        ri = getattr(self.server, 'road_impact', None)
        forecaster = getattr(self.server, 'flood_forecaster', None)
        if ri is None or not ri.ready:
            self.json({'ready': False, 'error': 'Road impact service unavailable.'}, status=503)
            return
        params = parse_qs(query, max_num_fields=12)
        mode = params.get('mode', ['live'])[0].strip().lower()
        if mode == 'facilities':
            inc_sh = params.get('shelters', ['0'])[0].strip().lower() in ('1', 'true', 'yes')
            self.json(ri.baseline_facilities_geojson(include_shelters=inc_sh), compress=True)
            return
        if forecaster is None:
            self.json({'ready': False, 'error': 'Flood forecaster unavailable.'}, status=503)
            return

        if mode == 'simulate':
            wetness = params.get('wetness', ['live'])[0]
            horizon = params.get('horizon', ['3'])[0]
            raw_spots = params.get('spots', [''])[0].strip()
            spots = []
            for part in raw_spots.split(';')[:12]:
                bits = [b.strip() for b in part.split(',')]
                if len(bits) >= 2:
                    lo, la = point(bits[0], bits[1])
                    if lo is not None and la is not None:
                        try:
                            rn = float(bits[2]) if len(bits) >= 3 else 45.0
                        except ValueError:
                            rn = 45.0
                        spots.append({'lon': lo, 'lat': la, 'rain': rn})
            if not spots:
                res = ri.evaluate_flood_geojson({'type': 'FeatureCollection', 'features': []}, source_mode='simulate', source_label='Simulate Rain (no spots placed)')
            else:
                sim = forecaster.simulate_rain_multi(spots, wetness_mode=wetness, horizon=horizon)
                s_sum = sim.get('summary') or {}
                res = ri.evaluate_flood_geojson(
                    sim.get('geojson'),
                    source_mode='simulate',
                    source_label=f"Simulate Rain ({len(spots)} spot{'s' if len(spots) != 1 else ''})",
                    default_risk=s_sum.get('risk_level') or 'High',
                    max_depth_m=s_sum.get('max_depth_m'),
                )
        elif mode == 'forecast':
            horizon = params.get('horizon', ['3'])[0]
            fc = forecaster.districts_geojson(horizon=horizon, demo=False)
            res = ri.evaluate_flood_geojson(
                fc,
                source_mode='forecast',
                source_label=f"1–6h Flood Forecast ({'Now' if str(horizon) == '0' else f'+{horizon}h'})",
                default_risk='High',
            )
        else:
            metric = params.get('metric', ['1h'])[0]
            min_mm = params.get('min_mm', ['11' if metric != 'today' else '20'])[0]
            lr = forecaster.live_rain_runoff(metric=metric, min_mm=min_mm, count_only=False)
            res = ri.evaluate_flood_geojson(
                lr.get('geojson'),
                source_mode='live',
                source_label=f"Live Rain Runoff ({'Today' if metric == 'today' else 'Last 1h'} ≥ {min_mm} mm)",
                default_risk=lr.get('overall_risk') or 'Elevated',
            )

        if compact:
            res = {k: v for k, v in res.items() if k != 'geojson'}
        self.json(res, compress=True)

    def saved_feed(self, feed):
        saved = self.server.store.latest(feed)
        if not saved:
            self.json({'error': 'Waiting for the first saved feed.'}, status=503)
        else:
            self.json({'data': saved['payload'], 'collected_at': saved['collected_at']})

    def full_web_origin(self):
        host = self.headers.get('Host')
        local_hosts = {f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}'}
        return f'http://{host}' if host in local_hosts else self.server.public_base

    def web_asset(self, relative_path):
        relative_path = unquote(relative_path)
        if ('\\' in relative_path or ':' in relative_path or '\0' in relative_path
                or any(not part or part.startswith('.') for part in relative_path.split('/'))):
            self.send(404, 'Page not found.')
            return
        root = self.server.web_dist
        asset = (root / relative_path).resolve()
        if not asset.is_relative_to(root) or not asset.is_file():
            self.send(404, 'Page not found.')
            return
        kind = WEB_CONTENT_TYPES.get(asset.suffix) or mimetypes.guess_type(asset.name)[0] or 'application/octet-stream'
        hashed = bool(HASHED_WEB_ASSET.fullmatch(relative_path))
        cache_control = 'public, max-age=31536000, immutable' if hashed else 'no-cache'
        with asset.open('rb') as source:
            stat = os.fstat(source.fileno())
            compressible = (hashed and asset.suffix.lower() in COMPRESSIBLE_WEB_ASSETS
                            and 1024 <= stat.st_size <= 4 * 1024 * 1024)
            compressed = None
            if compressible and self.accepts_gzip():
                packed = compressed_web_asset(asset, stat.st_mtime_ns, stat.st_size)
                if len(packed) < stat.st_size:
                    compressed = packed
            self.send_response(200)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(compressed) if compressed else stat.st_size))
            if compressible:
                self.send_header('Vary', 'Accept-Encoding')
            if compressed:
                self.send_header('Content-Encoding', 'gzip')
            self.send_header('Cache-Control', cache_control)
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            try:
                if compressed:
                    self.wfile.write(compressed)
                else:
                    copyfileobj(source, self.wfile)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

    def full_get(self, path, query=''):
        if path in ('/full', '/full/'):
            if not (self.server.web_dist / 'index.html').is_file():
                self.send(503, 'Build GeoLibre Web before opening this dashboard.')
                return
            query = urlencode({
                'url': self.full_web_origin() + '/full/project.geolibre.json',
                'theme': 'dark',
                'panels': 'collapsed',
            })
            self.send_response(302)
            self.send_header('Location', '/full/index.html?' + query)
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        resource = path.removeprefix('/full')
        if resource == '/project.geolibre.json':
            self.json(full_web_view(self.server.full_project, self.full_web_origin()), compress=True)
        elif resource in FEEDS.values():
            self.saved_feed(resource.rsplit('/', 1)[1])
        elif resource in LOCAL_NEWS_MAP:
            self.news_map(LOCAL_NEWS_MAP[resource], query)
        elif resource in LOCAL_SOCIAL_MAP:
            self.social_map(LOCAL_SOCIAL_MAP[resource], query)
        elif resource in LOCAL_FORECAST_MAP:
            self.flood_forecast_map(LOCAL_FORECAST_MAP[resource], query)
        elif resource == '/potholes.geojson':
            self.pothole_map(public_origin=self.full_web_origin(), query=query)
        elif resource.startswith('/pothole-photo/'):
            self.send_pothole_photo(resource.removeprefix('/pothole-photo/'))
        elif resource == '/index.html' and (self.server.web_dist / 'index.html').is_file():
            index = (self.server.web_dist / 'index.html').read_text(encoding='utf-8')
            index = re.sub(
                r'content="width=device-width[^"]*"',
                'content="width=1024, viewport-fit=cover"',
                index,
                count=1,
            )
            panel = HERMES_PANEL.read_text(encoding='utf-8').replace(
                '__HERMES_CONFIGURED__', 'true' if self.server.hermes_chat.configured else 'false'
            )
            pothole_ui = POTHOLE_PANEL.read_text(encoding='utf-8') if POTHOLE_PANEL.is_file() else ''
            self.send(200, index.replace('</body>', panel + '\n' + pothole_ui + '\n</body>', 1), 'text/html; charset=utf-8', compress=True)
        elif resource == '/hermes-panel.js':
            self.send(200, HERMES_SCRIPT.read_text(encoding='utf-8'), 'text/javascript; charset=utf-8', compress=True)
        elif resource == '/pothole-panel.js' and POTHOLE_SCRIPT.is_file():
            self.send(200, POTHOLE_SCRIPT.read_text(encoding='utf-8'), 'text/javascript; charset=utf-8', compress=True)
        elif resource == '/forecast-bar.js' and FORECAST_BAR_SCRIPT.is_file():
            self.send(200, FORECAST_BAR_SCRIPT.read_text(encoding='utf-8'), 'text/javascript; charset=utf-8', compress=True)
        elif resource == '/dem-control.js' and DEM_CONTROL_SCRIPT.is_file():
            self.send(200, DEM_CONTROL_SCRIPT.read_text(encoding='utf-8'), 'text/javascript; charset=utf-8', compress=True)
        elif resource == '/storm-watch.js' and STORM_WATCH_SCRIPT.is_file():
            self.send(200, STORM_WATCH_SCRIPT.read_text(encoding='utf-8'), 'text/javascript; charset=utf-8', compress=True)
        elif resource == '/live-runoff.js' and LIVE_RUNOFF_SCRIPT.is_file():
            self.send(200, LIVE_RUNOFF_SCRIPT.read_text(encoding='utf-8'), 'text/javascript; charset=utf-8', compress=True)
        elif resource == '/road-impact.js' and ROAD_IMPACT_SCRIPT.is_file():
            self.send(200, ROAD_IMPACT_SCRIPT.read_text(encoding='utf-8'), 'text/javascript; charset=utf-8', compress=True)
        elif resource == '/flood-hotspots.js' and FLOOD_HOTSPOTS_SCRIPT.is_file():
            self.send(200, FLOOD_HOTSPOTS_SCRIPT.read_text(encoding='utf-8'), 'text/javascript; charset=utf-8', compress=True)
        elif resource == '/storm-replay.js' and STORM_REPLAY_SCRIPT.is_file():
            self.send(200, STORM_REPLAY_SCRIPT.read_text(encoding='utf-8'), 'text/javascript; charset=utf-8', compress=True)
        elif resource == '/sat-change.js' and SAT_CHANGE_SCRIPT.is_file():
            self.send(200, SAT_CHANGE_SCRIPT.read_text(encoding='utf-8'), 'text/javascript; charset=utf-8', compress=True)
        elif resource == '/selangor-dem.png' and DEM_OVERLAY_PNG.is_file():
            self.send_dem_png()
        elif resource == '/api/flood-hotspots/overlay.png':
            self.send_hotspots_png(query)
        elif resource == '/api/flood-hotspots/inspect':
            self.flood_hotspots_inspect_query(query)
        elif resource == '/api/flood-hotspots/summary':
            self.flood_hotspots_summary_query(query)
        elif resource == '/api/storm-replay/catalog':
            self.storm_replay_catalog_query(query)
        elif resource == '/api/storm-replay/frames':
            self.storm_replay_frames_query(query)
        elif resource == '/api/sat-change/zones':
            self.sat_change_zones_query()
        elif resource == '/api/sat-change/scan':
            self.sat_change_scan_query(query, compact=False)
        elif resource == '/api/sat-change/overlay.png':
            self.send_sat_change_overlay(query)
        elif resource == '/api/sat-change/chip.png':
            self.send_sat_change_chip(query)
        elif resource == '/api/elevation':
            self.elevation_query(query)
        elif resource == '/api/simulate-rain':
            self.simulate_rain_query(query)
        elif resource == '/api/live-rain-runoff':
            self.live_rain_runoff_query(query)
        elif resource == '/api/storm-watch':
            self.storm_watch_query(query)
        elif resource == '/api/road-impact':
            self.road_impact_query(query)
        elif resource == '/api/forecast-accuracy':
            self.forecast_accuracy_query()
        elif resource == '/geolibre-runtime-config.js':
            # GeoLibre deliberately excludes runtime config from the PWA precache.
            config = self.server.web_dist / 'geolibre-runtime-config.js'
            original = config.read_text(encoding='utf-8') if config.is_file() else ''
            self.send(200, original + '\n;\n' + DASHBOARD_STARTUP.read_text(encoding='utf-8'),
                      'text/javascript; charset=utf-8', compress=True)
        else:
            self.web_asset(resource[1:])

    def public_get(self, path, query):
        if path == '/':
            self.send(200, self.server.dashboard_html, 'text/html; charset=utf-8')
        elif path == '/full' or path.startswith('/full/'):
            self.full_get(path, query)
        elif path == '/project.geolibre.json':
            params = parse_qs(query, max_num_fields=8)
            focus = params.get('focus', [''])[0].split(',', 1)
            lon, lat = point(*focus) if len(focus) == 2 else (None, None)
            self.json(hosted_view(self.server.project, params.get('feed', [None])[0],
                                  [lon, lat] if lon is not None else None))
        elif path in MAP_PATHS:
            self.json(self.server.jps_map.layers()[MAP_PATHS[path]], geo=True)
        elif path in NEWS_MAP:
            self.news_map(NEWS_MAP[path], query)
        elif path in SOCIAL_MAP:
            self.social_map(SOCIAL_MAP[path], query)
        elif path in FORECAST_MAP:
            self.flood_forecast_map(FORECAST_MAP[path], query)
        elif path == '/selangor-dem.png' and DEM_OVERLAY_PNG.is_file():
            self.send_dem_png()
        elif path == '/api/elevation':
            self.elevation_query(query)
        elif path == '/api/simulate-rain':
            self.simulate_rain_query(query)
        elif path == '/api/live-rain-runoff':
            self.live_rain_runoff_query(query)
        elif path == '/api/forecast-accuracy':
            self.forecast_accuracy_query()
        elif path == '/api/storm-watch':
            self.storm_watch_query(query)
        elif path == '/api/road-impact':
            self.road_impact_query(query)
        elif path == '/api/flood-hotspots/overlay.png':
            self.send_hotspots_png(query)
        elif path == '/api/flood-hotspots/inspect':
            self.flood_hotspots_inspect_query(query)
        elif path == '/api/flood-hotspots/summary':
            self.flood_hotspots_summary_query(query)
        elif path == '/api/storm-replay/catalog':
            self.storm_replay_catalog_query(query)
        elif path == '/api/storm-replay/frames':
            self.storm_replay_frames_query(query)
        elif path == '/api/sat-change/zones':
            self.sat_change_zones_query()
        elif path == '/api/sat-change/scan':
            self.sat_change_scan_query(query, compact=False)
        elif path == '/api/sat-change/overlay.png':
            self.send_sat_change_overlay(query)
        elif path == '/api/sat-change/chip.png':
            self.send_sat_change_chip(query)
        elif path == '/api/forecast-accuracy':
            self.forecast_accuracy_query()
        elif path == '/map/potholes.geojson':
            self.pothole_map(public_origin=self.full_web_origin(), query=query)
        elif path.startswith('/map/pothole-photo/'):
            self.send_pothole_photo(path.removeprefix('/map/pothole-photo/'))
        else:
            self.send(404, 'Page not found.')

    def local_get(self, path, query):
        store = self.server.store
        if path == '/' or path == '/status.json':
            status = {'service': 'Selangor Monitoring', 'jps_feeds': {
                feed: {'collected_at': data['collected_at'], 'rows': len(data['payload'])}
                for feed, data in store.feeds().items()
            }, 'flood_news_last_check': self.server.collector.snapshot()['checked']}
            if self.server.x_collector is not None:
                status['x_flood'] = self.server.x_collector.snapshot()
            if self.server.pothole_collector is not None:
                status['potholes'] = self.server.pothole_collector.snapshot()
            if getattr(self.server, 'sat_change', None) is not None:
                status['satellite_change'] = self.server.sat_change.snapshot()
            self.json(status)
        elif path in FEEDS.values():
            self.saved_feed(path.rsplit('/', 1)[1])
        elif path in LOCAL_NEWS_MAP:
            self.news_map(LOCAL_NEWS_MAP[path], query)
        elif path in LOCAL_SOCIAL_MAP:
            self.social_map(LOCAL_SOCIAL_MAP[path], query)
        elif path in LOCAL_FORECAST_MAP:
            self.flood_forecast_map(LOCAL_FORECAST_MAP[path], query)
        elif path == '/potholes.geojson':
            self.pothole_map(public_origin=f'http://127.0.0.1:{PUBLIC_PORT}', query=query)
        elif path == '/api/jps-stations':
            args = parse_qs(query, max_num_fields=4)
            text = args.get('query', [''])[0].strip()
            metric = args.get('metric', ['water'])[0]
            if not 1 <= len(text) <= 100 or metric not in ('water', 'rain'):
                raise ValueError('Supply a station or district name and choose water or rain.')
            self.json({'rows': store.find_stations(text, metric, 25)})
        elif path == '/api/jps-water-ranking':
            args = parse_qs(query, max_num_fields=4)
            days = int(args.get('days', ['30'])[0])
            limit = int(args.get('limit', ['10'])[0])
            if not 3 <= days <= 366 or not 1 <= limit <= 20:
                raise ValueError('Choose 3 to 366 days and 1 to 20 stations.')
            end = utc_now().astimezone(MYT)
            start = end.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days - 1)
            ranking = store.water_level_ranking(start, end, limit)
            self.json({**ranking, 'window_start_myt': start, 'window_end_myt': end,
                       'minimum_days_with_readings': 3, 'method': 'median of daily median water levels, in metres'})
        elif path in ('/api/jps-history', '/api/flood-reports'):
            args, start, end, limit = history_parameters(query)
            if path == '/api/jps-history':
                station = args.get('station', [''])[0].strip()
                metric = args.get('metric', ['water'])[0]
                if not station or len(station) > 200 or metric not in FEEDS.keys() - {'territories'}:
                    raise ValueError('Supply a station name or code and a JPS metric.')
                rows = store.history(station, metric, start, end, limit)
                result = {'rows': rows}
                if metric == 'water':
                    result['trend_over_returned_readings'] = water_level_trend(rows)
                self.json(result)
            else:
                self.json({
                    'rows': store.reports(start, end, limit),
                    'map_action': '[[viz:news:ALL:all]]',
                    'note': 'Copy map_action verbatim onto its own line to give the visitor a Visualize on map button that plots BOTH recent (<=7d) and historical (>7d archived) flood news reports.',
                })
        elif path == '/api/x-flood-reports':
            args, start, end, limit = history_parameters(query, default_limit=10)
            if not 1 <= limit <= 30:
                raise ValueError('Choose 1 to 30 saved social media reports.')
            place = args.get('place', [''])[0].strip() or None
            if place is not None and not 2 <= len(place) <= 100:
                raise ValueError('Supply a place name between 2 and 100 characters.')
            language = args.get('language', [''])[0].strip().lower() or None
            if language is not None and language not in {'en', 'ms', 'zh', 'mixed'}:
                raise ValueError('Choose language en, ms, zh or mixed.')
            self.json({
                'source': 'X (Social Media) · unverified',
                'rows': store.social_reports(start, end, limit, place=place, language=language),
                'map_action': '[[viz:social:ALL:all]]',
                'note': 'Copy map_action verbatim onto its own line to give the visitor a Visualize on map button that plots BOTH recent (<=7d) and historical (>7d archived) unverified X flood reports.',
            })
        elif path == '/api/pothole-reports':
            args, start, end, limit = history_parameters(query, default_limit=15)
            if not 1 <= limit <= 30:
                raise ValueError('Choose 1 to 30 saved pothole reports.')
            raw_district = args.get('district', [''])[0].strip()
            district = station_district(raw_district.upper().removeprefix('WILAYAH PERSEKUTUAN ')) if raw_district else None
            if district is not None and district not in DISTRICTS:
                raise ValueError('Use a Selangor district, Kuala Lumpur, Putrajaya, or omit for all areas.')
            place = args.get('place', [''])[0].strip() or None
            if place is not None and not 2 <= len(place) <= 100:
                raise ValueError('Supply a road or place name between 2 and 100 characters.')
            severity = args.get('severity', [''])[0].strip() or None
            if severity is not None and severity.lower() not in {'minor', 'moderate', 'severe', 'unverified'}:
                raise ValueError('Choose severity Minor, Moderate, Severe, or Unverified.')
            source_kind = args.get('source_kind', [''])[0].strip().lower() or None
            if source_kind is not None and source_kind not in {'community', 'x_social', 'news'}:
                raise ValueError('Choose source_kind community, news, or x_social.')
            district_token = district.replace(' ', '_') if district else 'ALL'
            self.json({
                'rows': store.pothole_query(start, end, limit, district=district, place=place,
                                            severity=severity, source_kind=source_kind),
                'map_action': f'[[viz:potholes:{district_token}:all]]',
                'note': 'Copy map_action verbatim onto its own line to give the visitor a Visualize on map button that plots BOTH recent (<=14d) and historical (>14d archived) potholes.',
            })
        elif path in DASHBOARD_QUERY_PATHS:
            self.dashboard_query(path, query)
        else:
            self.send(404, 'Page not found.')

    def dashboard_query(self, path, query):
        store = self.server.store
        args = parse_qs(query, max_num_fields=12)
        if path in ('/api/district-overview', '/api/threshold-history'):
            district = station_district(args.get('district', [''])[0].strip().upper().removeprefix('WILAYAH PERSEKUTUAN '))
            if district not in DISTRICTS:
                raise ValueError('Use a Selangor district, Kuala Lumpur or Putrajaya.')
            if path == '/api/district-overview':
                limit = int(args.get('limit', ['5'])[0])
                if not 1 <= limit <= 15:
                    raise ValueError('Choose 1 to 15 results per section.')
                self.json(district_overview(store, district, utc_now(), limit))
            else:
                level = args.get('threshold', ['warning'])[0]
                limit = int(args.get('limit', ['10'])[0])
                if level not in WATER_THRESHOLDS or not 1 <= limit <= 30:
                    raise ValueError('Choose alert, warning or danger, and 1 to 30 events.')
                start, end = observation_window(args, 24)
                self.json(threshold_history(store, district, level, start, end, limit))
        elif path == '/api/flood-reports/place':
            _, start, end, limit = history_parameters(query, default_limit=10)
            place = args.get('place', [''])[0].strip()
            if not 2 <= len(place) <= 100 or not 1 <= limit <= 30:
                raise ValueError('Supply a place name and choose 1 to 30 saved reports.')
            self.json({'place': place, 'matched_by': 'saved place tags and aliases',
                       'rows': store.reports(start, end, limit, place=place),
                       'map_action': '[[viz:news:ALL:all]]'})
        elif path == '/api/rain-ranking':
            raw_district = args.get('district', [''])[0].strip()
            district = station_district(raw_district.upper().removeprefix('WILAYAH PERSEKUTUAN ')) if raw_district else None
            if district is not None and district not in DISTRICTS:
                raise ValueError('Use a Selangor district, Kuala Lumpur, Putrajaya, or omit for all areas.')
            period = args.get('period', ['hour'])[0].strip().lower()
            if period not in ('hour', 'today'):
                raise ValueError('Choose period hour or today.')
            limit = int(args.get('limit', ['8'])[0])
            if not 1 <= limit <= 15:
                raise ValueError('Choose 1 to 15 ranked rainfall stations.')
            self.json(rainfall_ranking(store, period, utc_now(), district=district, limit=limit))
        elif path == '/api/water-alerts':
            raw_district = args.get('district', [''])[0].strip()
            district = station_district(raw_district.upper().removeprefix('WILAYAH PERSEKUTUAN ')) if raw_district else None
            if district is not None and district not in DISTRICTS:
                raise ValueError('Use a Selangor district, Kuala Lumpur, Putrajaya, or omit for all areas.')
            min_level = args.get('threshold', ['alert'])[0].strip().lower()
            if min_level not in WATER_THRESHOLDS:
                raise ValueError('Choose threshold alert, warning, or danger.')
            limit = int(args.get('limit', ['15'])[0])
            if not 1 <= limit <= 30:
                raise ValueError('Choose 1 to 30 water alert gauges.')
            self.json(water_alerts_overview(store, min_level, utc_now(), district=district, limit=limit))
        elif path == '/api/threshold-ranking':
            raw_district = args.get('district', [''])[0].strip()
            district = station_district(raw_district.upper().removeprefix('WILAYAH PERSEKUTUAN ')) if raw_district else None
            if district is not None and district not in DISTRICTS:
                raise ValueError('Use a Selangor district, Kuala Lumpur, Putrajaya, or omit for all areas.')
            min_level = args.get('threshold', ['alert'])[0].strip().lower()
            if min_level not in WATER_THRESHOLDS:
                raise ValueError('Choose threshold alert, warning, or danger.')
            days = int(args.get('days', ['30'])[0])
            limit = int(args.get('limit', ['10'])[0])
            if not 1 <= days <= 366 or not 1 <= limit <= 20:
                raise ValueError('Choose 1 to 366 days and 1 to 20 ranked stations.')
            end = utc_now().astimezone(MYT)
            start = end.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days - 1)
            self.json(threshold_exceedance_summary(store, min_level, start, end, limit=limit, district=district))
        elif path == '/api/flood-forecast':
            if self.server.flood_forecaster is None:
                raise ValueError('Flood risk forecast service is unavailable.')
            horizon = args.get('horizon', ['3'])[0].strip()
            raw_district = args.get('district', [''])[0].strip()
            district = station_district(raw_district.upper().removeprefix('WILAYAH PERSEKUTUAN ')) if raw_district and raw_district.upper() != 'ALL' else None
            if district is not None and district not in DISTRICTS:
                raise ValueError('Use a Selangor district, Kuala Lumpur, Putrajaya, or omit for all areas.')
            self.json(self.server.flood_forecaster.api_summary(horizon=horizon, district=district))
        elif path == '/api/forecast-accuracy':
            self.forecast_accuracy_query()
        elif path == '/api/storm-watch':
            sw = getattr(self.server, 'storm_watch', None)
            if sw is None:
                raise ValueError('Storm Watch AI ensemble service is unavailable.')
            raw_district = args.get('district', [''])[0].strip()
            self.json(sw.api_summary(district=raw_district or None))
        elif path == '/api/road-impact':
            self.road_impact_query(query, compact=True)
        elif path == '/api/flood-hotspots':
            self.flood_hotspots_summary_query(query)
        elif path == '/api/sat-change':
            self.sat_change_scan_query(query, compact=True)
        elif path == '/api/map-visualize':
            mode = args.get('mode', [''])[0].strip().lower()
            raw_district = args.get('district', [''])[0].strip()
            district = station_district(raw_district.upper().removeprefix('WILAYAH PERSEKUTUAN ')) if raw_district and raw_district.upper() != 'ALL' else None
            if district is not None and district not in DISTRICTS:
                raise ValueError('Use a Selangor district, Kuala Lumpur, Putrajaya, or omit for all areas.')
            layers = [item.strip() for item in args.get('layer', []) if item.strip()]
            if any(item not in VALID_VIZ_LAYERS for item in layers):
                raise ValueError('Use valid layer names: ' + ', '.join(VALID_VIZ_LAYERS))
            stations = [item.strip().upper() for item in args.get('station', []) if item.strip()]
            if any(not re.fullmatch(r'[A-Z0-9_-]{1,40}', code) for code in stations):
                raise ValueError('Supply valid station codes.')
            period = args.get('period', ['hour'])[0].strip().lower()
            min_level = args.get('threshold', ['alert'])[0].strip().lower()
            limit = int(args.get('limit', ['5'])[0])
            metric = args.get('metric', ['rain'])[0].strip().lower()
            horizon = args.get('horizon', ['3'])[0].strip()
            inc_hist = args.get('include_historical', ['0'])[0].strip().lower() in ('1', 'true', 'yes', 'all')
            self.json(map_visualize_action(
                mode, district=district, layers=layers, period=period, min_level=min_level,
                limit=limit, metric=metric, stations=stations, horizon=horizon,
                include_historical=inc_hist,
            ))
        else:
            metric = args.get('metric', [None])[0]
            if metric not in (None, 'water', 'rain'):
                raise ValueError('Choose the water or rain metric.')
            if path == '/api/compare-stations':
                codes = list(dict.fromkeys(code.strip().upper() for code in args.get('station', [])))
                if not 2 <= len(codes) <= 5 or any(not 1 <= len(code) <= 80 for code in codes):
                    raise ValueError('Supply two to five exact station codes.')
                start, end = observation_window(args, 6)
                self.json(compare_stations(store, codes, metric or 'water', start, end))
            else:
                code = args.get('station', [''])[0].strip().upper()
                if not re.fullmatch(r'[A-Z0-9_-]{1,40}', code):
                    raise ValueError('Supply the exact JPS station code.')
                self.json(station_map_action(store, code, metric))

    def do_GET(self):
        request = urlsplit(self.path)
        try:
            if self.server.public_base:
                self.public_get(request.path, request.query)
            elif self.is_local():
                self.local_get(request.path, request.query)
            else:
                self.send(403, 'This address is for local use.')
        except ValueError as error:
            if request.path in LOCAL_QUERY_PATHS and not self.server.public_base:
                self.json({'error': str(error)}, status=400)
            else:
                self.log_error('Map data unavailable (%s)', type(error).__name__)
                self.json({'error': 'Map data is temporarily unavailable.'}, status=503)
        except Exception as error:
            self.log_error('Dashboard data unavailable (%s)', type(error).__name__)
            self.json({'error': 'Dashboard data is temporarily unavailable.'}, status=503)
