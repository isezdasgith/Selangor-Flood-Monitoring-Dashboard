"""Archive distinct JPS readings and news reports in the dashboard's database."""

from datetime import datetime, timezone, timedelta
from hashlib import sha256
from pathlib import Path
import math
import json
import re

from psycopg import connect
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from jps_web_relay import SOURCES, TERRITORIES, TERRITORY_FIELDS

MYT = timezone(timedelta(hours=8))
SCHEMA = Path(__file__).with_name('monitoring_schema.sql')
PILOT_IMPORT = 'river_pilot_import'
OBSERVATION_FEEDS = {'rain', 'water'}
EVENT_FEEDS = {'alerts', 'sirens'}
TERRITORY_OBSERVATIONS = {'territories-rain', 'territories-water'}
FEEDS = {path.rsplit('/', 1)[1]: path for path in SOURCES}
DISTRICTS = {
    'GOMBAK', 'HULU LANGAT', 'HULU SELANGOR', 'KLANG', 'KUALA LANGAT',
    'KUALA SELANGOR', 'PETALING', 'SABAK BERNAM', 'SEPANG', 'KUALA LUMPUR', 'PUTRAJAYA',
}
STATION_FIELDS = ('id', 'stationId', 'stationCode', 'stationName', 'districtName', 'lastUpdate', 'dateTime',
                  'latitude', 'longitude', 'stationStatus', 'stationType', 'nationalStatus')
FIELDS = {
    'rain': ('hourlyRainfall', 'todayRainfall'),
    'water': ('waterLevel', 'wlth_normal', 'wlth_alert', 'wlth_warning', 'wlth_danger'),
    'alerts': ('hourlyRainfall', 'rainfallStatus', 'rainfallMessageEnglish', 'waterLevel1', 'waterLevel2',
               'waterLevel1Status', 'waterLevel2Status', 'waterLevel1MessageEnglish', 'waterLevel2MessageEnglish'),
    'sirens': ('messageEnglish', 'sirenStatus'),
    'sirenStations': ('messageEnglish', 'sirenStatus', 'status', 'sirenTH_warning', 'sirenTH_danger'),
}
FEED_UPSERT = '''
    INSERT INTO selangor_monitoring.feed_state (feed, collected_at, payload) VALUES (%s, %s, %s)
    ON CONFLICT (feed) DO UPDATE SET collected_at = EXCLUDED.collected_at, payload = EXCLUDED.payload
    WHERE selangor_monitoring.feed_state.collected_at <= EXCLUDED.collected_at
'''
JPS_UPSERT = '''
    INSERT INTO selangor_monitoring.jps_records
        (feed, record_key, district, station_code, station_name, observed_at, first_collected_at, payload, geom)
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, ST_SetSRID(ST_MakePoint(%s, %s), 4326))
    ON CONFLICT (feed, record_key) DO UPDATE SET
        geom = COALESCE(selangor_monitoring.jps_records.geom, EXCLUDED.geom)
    WHERE selangor_monitoring.jps_records.geom IS NULL AND EXCLUDED.geom IS NOT NULL
'''
NEWS_UPSERT = '''
    INSERT INTO selangor_monitoring.flood_reports
        (url, publisher, headline, published_at, first_collected_at, report, geom)
    VALUES (%s, %s, %s, %s, %s, %s, ST_SetSRID(ST_GeomFromGeoJSON(%s::text), 4326))
    ON CONFLICT (url) DO UPDATE SET publisher = EXCLUDED.publisher, headline = EXCLUDED.headline,
        published_at = EXCLUDED.published_at, report = EXCLUDED.report, geom = EXCLUDED.geom
    WHERE selangor_monitoring.flood_reports.report IS DISTINCT FROM EXCLUDED.report
'''
X_UPSERT = '''
    INSERT INTO selangor_monitoring.x_flood_reports
        (post_id, url, language, published_at, first_collected_at, report, geom)
    VALUES (%s, %s, %s, %s, %s, %s, ST_SetSRID(ST_GeomFromGeoJSON(%s::text), 4326))
    ON CONFLICT (post_id) DO UPDATE SET url = EXCLUDED.url, language = EXCLUDED.language,
        published_at = EXCLUDED.published_at, report = EXCLUDED.report, geom = EXCLUDED.geom
    WHERE selangor_monitoring.x_flood_reports.report IS DISTINCT FROM EXCLUDED.report
'''
POTHOLE_UPSERT = '''
    INSERT INTO selangor_monitoring.pothole_reports
        (report_id, source_kind, url, road_name, district, severity, verification_status,
         ai_confidence, ai_reason, language, published_at, first_collected_at,
         photo_mime, photo_bytes, report, geom)
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, ST_SetSRID(ST_MakePoint(%s, %s), 4326))
    ON CONFLICT (report_id) DO UPDATE SET
        road_name = EXCLUDED.road_name, district = EXCLUDED.district, severity = EXCLUDED.severity,
        verification_status = EXCLUDED.verification_status, ai_confidence = EXCLUDED.ai_confidence,
        ai_reason = EXCLUDED.ai_reason, report = EXCLUDED.report,
        geom = COALESCE(EXCLUDED.geom, selangor_monitoring.pothole_reports.geom)
    WHERE selangor_monitoring.pothole_reports.report IS DISTINCT FROM EXCLUDED.report
'''


def utc_now():
    return datetime.now(timezone.utc)


def source_time(value):
    if not isinstance(value, str):
        return None
    value = value.strip()
    if re.match(r'^\d{2}/\d{2}/\d{4}[ T]', value):
        value = f'{value[6:10]}-{value[3:5]}-{value[:2]}T{value[11:]}'
    if not re.match(r'^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}', value):
        return None
    try:
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        return None
    return (stamp if stamp.tzinfo else stamp.replace(tzinfo=MYT)).astimezone(timezone.utc)


def station_district(raw):
    return re.sub(r'^ULU ', 'HULU ', str(raw or '').strip().upper())


def station_code(row):
    return str(row.get('stationCode') or row.get('stationId') or row.get('id') or '').strip()


def point(lon, lat):
    try:
        lon, lat = float(lon), float(lat)
    except (TypeError, ValueError, OverflowError):
        return None, None
    if not (math.isfinite(lon) and math.isfinite(lat) and 100.75 <= lon <= 102.02 and 2.55 <= lat <= 3.94):
        return None, None
    return lon, lat


def scalar(value):
    return isinstance(value, (str, int)) or value is None or (isinstance(value, float) and math.isfinite(value))


def water_level_trend(rows):
    stations = {((row['station_code'] or row['station_name']).casefold(), row['district']) for row in rows}
    if len(stations) != 1:
        return None
    observations = []
    for row in rows:
        try:
            metres = float(row['payload'].get('waterLevel'))
        except (ValueError, TypeError, OverflowError):
            continue
        if row['observed_at'] is not None and math.isfinite(metres):
            observations.append((row['observed_at'], metres))
    if len(observations) < 2:
        return None
    oldest, newest = min(observations), max(observations)
    if newest[0] == oldest[0]:
        return None
    change = round(newest[1] - oldest[1], 4)
    return {
        'direction': 'fell' if change < 0 else 'rose' if change > 0 else 'unchanged',
        'change_m': change,
        'oldest': {'observed_at': oldest[0], 'water_level_m': oldest[1]},
        'newest': {'observed_at': newest[0], 'water_level_m': newest[1]},
    }


def allowed_fields(row, fields):
    return {key: row[key] for key in fields if key in row and scalar(row[key])}


def clean_feed(feed, payload):
    if feed in EVENT_FEEDS and payload is None:
        return []
    rows = payload.get('stations') if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        raise ValueError('Unexpected JPS data')
    if feed == 'territories':
        cleaned = [allowed_fields(row, TERRITORY_FIELDS) for row in rows
                   if isinstance(row, dict) and str(row.get('f', '')).strip().upper() in TERRITORIES]
        kinds = {kind.strip() for row in cleaned if row.get('a') for kind in str(row.get('i', '')).split(',')}
        if not {'RF', 'WL'}.issubset(kinds):
            raise ValueError('Public InfoBanjir territory data is incomplete')
        return cleaned
    cleaned = []
    for row in rows:
        if not isinstance(row, dict) or station_district(row.get('districtName')) not in DISTRICTS:
            continue
        clean = allowed_fields(row, STATION_FIELDS + FIELDS[feed])
        if feed == 'rain' and isinstance(row.get('previousReadings'), list):
            clean['previousReadings'] = [allowed_fields(item, ('date', 'dataDate', 'dateTime', 'readingDate', 'dailyRainfall'))
                                         for item in row['previousReadings'][:7] if isinstance(item, dict)]
        cleaned.append(clean)
    if not cleaned and (rows or feed not in EVENT_FEEDS):
        raise ValueError('JPS returned no usable records in this region')
    return cleaned


def territory_records(rows):
    for row in rows:
        code = str(row.get('a') or '').strip()
        if not code:
            continue
        district = str(row['f']).strip().upper().removeprefix('WILAYAH PERSEKUTUAN ')
        fields = {'stationCode': code, 'stationName': row.get('b'), 'districtName': district,
                  'latitude': row.get('c'), 'longitude': row.get('d')}
        kinds = {kind.strip() for kind in str(row.get('i', '')).split(',')}
        if 'RF' in kinds:
            yield 'territories-rain', {**fields, 'lastUpdate': row.get('y'), 'hourlyRainfall': row.get('u'),
                                      'todayRainfall': row.get('w'), 'stationStatus': row.get('hh')}
        if 'WL' in kinds:
            status_fields = ('gg', 'jj', 'kk')
            online = int(any(row.get(key) == 'ON' for key in status_fields)) if any(key in row for key in status_fields) else None
            yield 'territories-water', {**fields, 'lastUpdate': row.get('q'), 'waterLevel': row.get('m'),
                                       'stationStatus': online, 'nationalStatus': row.get('n'), 'threshold': row.get('o')}


def station_snapshot(feeds, metric):
    main = (feeds.get(metric) or {}).get('payload', [])
    territories = (feeds.get('territories') or {}).get('payload', [])
    return main + [row for feed, row in territory_records(territories) if feed == 'territories-' + metric]


def record_parameters(feed, row, collected):
    observed = source_time(row.get('lastUpdate')) or source_time(row.get('dateTime'))
    district = station_district(row.get('districtName'))
    code = station_code(row)
    identity = str(row.get('id') or code or row.get('stationName') or '').strip()
    unique = [identity, district, code.upper(), observed.isoformat() if observed else None]
    if feed in EVENT_FEEDS or observed is None:
        unique.append(row)
    key = sha256(json.dumps(unique, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    lon, lat = point(row.get('longitude'), row.get('latitude'))
    return (feed, key, district, code, str(row.get('stationName') or code), observed, collected, Jsonb(row), lon, lat)


def news_geometry(report, areas):
    geometries = []
    for place in report['places']:
        if place.get('area'):
            geometry = areas.get(place['area'])
            if geometry:
                geometries.append(geometry)
        elif place.get('coordinates'):
            geometries.append({'type': 'Point', 'coordinates': place['coordinates']})
    return json.dumps({'type': 'GeometryCollection', 'geometries': geometries}) if geometries else None


def pilot_record(row):
    return {
        'id': row['station_id'].split('|')[1], 'stationCode': row['station_code'],
        'stationName': row['station_name'], 'districtName': row['district'],
        'lastUpdate': row['observed_at'].isoformat(), 'latitude': row['latitude'], 'longitude': row['longitude'],
        'waterLevel': row['water_level'], 'stationStatus': row['station_status'],
        'wlth_normal': row['normal_level'], 'wlth_alert': row['alert_level'],
        'wlth_warning': row['warning_level'], 'wlth_danger': row['danger_level'],
    }


class MonitoringStore:
    def __init__(self, conninfo):
        self.conninfo = conninfo

    def connect(self):
        return connect(self.conninfo, connect_timeout=5, row_factory=dict_row)

    def initialize(self):
        with self.connect() as database:
            database.execute('SELECT pg_advisory_xact_lock(87818782)')
            database.execute(SCHEMA.read_text(encoding='utf-8'), prepare=False)
            if database.execute("SELECT to_regclass('public.jps_river_readings') AS pilot").fetchone()['pilot']:
                marker = database.execute('SELECT 1 FROM selangor_monitoring.feed_state WHERE feed = %s',
                                          (PILOT_IMPORT,)).fetchone()
                if marker is None:
                    with database.cursor(name='old_river_pilot') as old, database.cursor() as cursor:
                        old.execute('SELECT * FROM public.jps_river_readings ORDER BY observed_at')
                        count = 0
                        while rows := old.fetchmany(500):
                            cursor.executemany(JPS_UPSERT, [record_parameters('water', pilot_record(row), None) for row in rows])
                            count += len(rows)
                        cursor.execute(FEED_UPSERT, (PILOT_IMPORT, utc_now(), Jsonb({'rows': count})))

    def save_feed(self, feed, rows, collected):
        records = territory_records(rows) if feed == 'territories' else ((feed, row) for row in rows)
        params = [record_parameters(kind, row, collected) for kind, row in records]
        with self.connect() as database, database.cursor() as cursor:
            if params:
                cursor.executemany(JPS_UPSERT, params)
            cursor.execute(FEED_UPSERT, (feed, collected, Jsonb(rows)))

    def save_news(self, data, archived, areas, collected):
        reports = {**archived, **data['reports']}
        chosen = data['reports'].keys()
        state = {key: value for key, value in data.items() if key != 'reports'}
        state['report_urls'] = list(chosen)
        with self.connect() as database, database.cursor() as cursor:
            if reports:
                cursor.executemany(NEWS_UPSERT, [
                    (url, report['source'], report['headline'], source_time(report['published']), collected,
                     Jsonb(report), news_geometry(report, areas)) for url, report in reports.items()
                ])
            cursor.execute(FEED_UPSERT, ('flood_news', collected, Jsonb(state)))

    def latest(self, feed):
        with self.connect() as database:
            return database.execute('SELECT collected_at, payload FROM selangor_monitoring.feed_state WHERE feed = %s',
                                    (feed,)).fetchone()

    def feeds(self):
        with self.connect() as database:
            return {row['feed']: row for row in database.execute(
                'SELECT feed, collected_at, payload FROM selangor_monitoring.feed_state WHERE feed = ANY(%s)',
                (list(FEEDS),)).fetchall()}

    def news_state(self):
        with self.connect() as database:
            row = database.execute("SELECT payload FROM selangor_monitoring.feed_state WHERE feed = 'flood_news'").fetchone()
            if row is None:
                return None
            state = row['payload']
            urls = state.pop('report_urls')
            reports = database.execute('SELECT url, report FROM selangor_monitoring.flood_reports WHERE url = ANY(%s)',
                                       (urls,)).fetchall()
            return {**state, 'reports': {row['url']: row['report'] for row in reports}}

    def all_news_reports(self):
        with self.connect() as database:
            rows = database.execute('''
                SELECT url, report
                FROM selangor_monitoring.flood_reports
                ORDER BY published_at DESC, url DESC
            ''').fetchall()
            return [row['report'] for row in rows]

    def x_state(self):
        with self.connect() as database:
            row = database.execute("SELECT payload FROM selangor_monitoring.feed_state WHERE feed = 'x_flood_state'").fetchone()
            return row['payload'] if row else None

    def save_x_state(self, state, collected):
        with self.connect() as database:
            database.execute(FEED_UPSERT, ('x_flood_state', collected, Jsonb(state)))

    def save_x_reports(self, reports, areas, collected):
        if not reports:
            return
        params = []
        for post_id, report in reports.items():
            published = source_time(report.get('published'))
            if published is None:
                continue
            params.append((
                str(post_id), report['url'], str(report.get('language') or 'unknown'),
                published, collected, Jsonb(report), news_geometry(report, areas),
            ))
        if not params:
            return
        with self.connect() as database, database.cursor() as cursor:
            cursor.executemany(X_UPSERT, params)

    def recent_x_reports(self, since):
        with self.connect() as database:
            rows = database.execute('''
                SELECT post_id, report
                FROM selangor_monitoring.x_flood_reports
                WHERE (%s::timestamptz IS NULL OR published_at >= %s::timestamptz)
                ORDER BY published_at DESC, post_id DESC
            ''', (since, since)).fetchall()
            return [row['report'] for row in rows]

    def feed_json(self, key):
        with self.connect() as database:
            row = database.execute('SELECT payload FROM selangor_monitoring.feed_state WHERE feed = %s', (key,)).fetchone()
            return row['payload'] if row else None

    def save_feed_json(self, key, payload, collected):
        with self.connect() as database:
            database.execute(FEED_UPSERT, (key, collected, Jsonb(payload)))

    def save_pothole_reports(self, items, collected):
        if not items:
            return
        params = []
        for item in items:
            published = source_time(item.get('published')) or collected
            coords = item.get('coordinates') or (None, None)
            lon, lat = point(coords[0], coords[1]) if len(coords) == 2 else (None, None)
            params.append((
                str(item['report_id']),
                str(item.get('source_kind') or 'x_social'),
                str(item.get('url') or ''),
                str(item.get('road_name') or ''),
                str(item.get('district') or ''),
                str(item.get('severity') or 'Unverified'),
                str(item.get('verification_status') or 'Unverified'),
                item.get('ai_confidence'),
                item.get('ai_reason'),
                str(item.get('language') or 'unknown'),
                published,
                collected,
                item.get('photo_mime'),
                item.get('photo_bytes'),
                Jsonb({k: v for k, v in item.items() if k != 'photo_bytes'}),
                lon,
                lat,
            ))
        with self.connect() as database, database.cursor() as cursor:
            cursor.executemany(POTHOLE_UPSERT, params)

    def recent_potholes(self, since):
        with self.connect() as database:
            rows = database.execute('''
                SELECT report_id, report
                FROM selangor_monitoring.pothole_reports
                WHERE (%s::timestamptz IS NULL OR published_at >= %s::timestamptz)
                ORDER BY published_at DESC, report_id DESC
            ''', (since, since)).fetchall()
            return [row['report'] for row in rows]

    def recent_water_series(self, since, until):
        with self.connect() as database:
            return database.execute('''
                SELECT UPPER(station_code) AS code, observed_at, payload->>'waterLevel' AS water_level
                FROM selangor_monitoring.jps_records
                WHERE feed IN ('water', 'territories-water')
                  AND observed_at >= %s AND observed_at <= %s
                  AND payload->>'waterLevel' IS NOT NULL
                ORDER BY UPPER(station_code), observed_at ASC
            ''', (since, until)).fetchall()

    def water_station_coordinates(self):
        with self.connect() as database:
            rows = database.execute('''
                SELECT DISTINCT ON (UPPER(station_code))
                    UPPER(station_code) AS code, ST_X(geom) AS lon, ST_Y(geom) AS lat
                FROM selangor_monitoring.jps_records
                WHERE feed IN ('water', 'territories-water', 'alerts')
                  AND geom IS NOT NULL AND station_code <> ''
                ORDER BY UPPER(station_code), first_collected_at DESC NULLS LAST
            ''').fetchall()
            return {r['code']: [round(float(r['lon']), 5), round(float(r['lat']), 5)] for r in rows}

    def pothole_photo(self, report_id):
        with self.connect() as database:
            return database.execute('''
                SELECT photo_mime, photo_bytes
                FROM selangor_monitoring.pothole_reports
                WHERE report_id = %s AND photo_bytes IS NOT NULL
            ''', (report_id,)).fetchone()

    def pothole_query(self, start, end, limit, *, district=None, place=None, severity=None, source_kind=None):
        with self.connect() as database:
            return database.execute('''
                SELECT report_id, source_kind, url, road_name, district, severity,
                       verification_status, ai_confidence, ai_reason, language,
                       published_at, first_collected_at,
                       report ->> 'headline' AS headline,
                       report ->> 'description' AS description,
                       report -> 'coordinates' AS coordinates
                FROM selangor_monitoring.pothole_reports
                WHERE (%s::timestamptz IS NULL OR published_at >= %s::timestamptz)
                  AND (%s::timestamptz IS NULL OR published_at <= %s::timestamptz)
                  AND (%s::text IS NULL OR upper(district) = upper(%s))
                  AND (%s::text IS NULL OR lower(severity) = lower(%s))
                  AND (%s::text IS NULL OR lower(source_kind) = lower(%s))
                  AND (%s::text IS NULL OR (
                      strpos(lower(road_name), lower(%s)) > 0
                      OR strpos(lower(district), lower(%s)) > 0
                      OR strpos(lower(coalesce(report ->> 'headline', '')), lower(%s)) > 0
                      OR strpos(lower(coalesce(report ->> 'description', '')), lower(%s)) > 0
                  ))
                ORDER BY published_at DESC, report_id DESC LIMIT %s
            ''', (start, start, end, end, district, district, severity, severity,
                  source_kind, source_kind, place, place, place, place, place, limit)).fetchall()

    def history(self, station, metric, start, end, limit):
        feeds = [metric, 'territories-' + metric] if metric in OBSERVATION_FEEDS else [metric]
        with self.connect() as database:
            return database.execute('''
                SELECT feed, station_code, station_name, district, observed_at, first_collected_at, payload
                FROM selangor_monitoring.jps_records
                WHERE feed = ANY(%s) AND (upper(station_code) = upper(%s) OR upper(station_name) = upper(%s))
                    AND (%s::timestamptz IS NULL OR observed_at >= %s::timestamptz)
                    AND (%s::timestamptz IS NULL OR observed_at <= %s::timestamptz)
                ORDER BY observed_at DESC NULLS LAST, first_collected_at DESC, record_key LIMIT %s
            ''', (feeds, station, station, start, start, end, end, limit)).fetchall()

    def find_stations(self, query, metric, limit):
        # Use the current station catalog, with the same territory normalization as history.
        matches = {}
        query = query.casefold()
        for row in station_snapshot(self.feeds(), metric):
            code = station_code(row)
            name = str(row.get('stationName') or code)
            district = station_district(row.get('districtName'))
            if code and any(query in value.casefold() for value in (code, name, district)):
                matches.setdefault((code.upper(), district), {
                    'station_code': code, 'station_name': name, 'district': district,
                })
        return sorted(matches.values(), key=lambda row: (
            query not in (row['station_code'].casefold(), row['station_name'].casefold()),
            row['district'], row['station_name'], row['station_code'],
        ))[:limit]

    def observations(self, metric, start, end, *, district=None, codes=None):
        with self.connect() as database:
            return database.execute('''
                SELECT DISTINCT ON (upper(station_code), district, observed_at)
                    upper(station_code) AS station_code, station_name, district, observed_at, payload
                FROM selangor_monitoring.jps_records
                WHERE feed = ANY(%s) AND station_code <> '' AND observed_at >= %s AND observed_at <= %s
                    AND (%s::text IS NULL OR district = %s)
                    AND (%s::text[] IS NULL OR upper(station_code) = ANY(%s))
                ORDER BY upper(station_code), district, observed_at, first_collected_at DESC NULLS LAST, record_key
            ''', ([metric, 'territories-' + metric], start, end, district, district, codes, codes)).fetchall()

    def water_level_ranking(self, start, end, limit):
        with self.connect() as database:
            return database.execute('''
                WITH readings AS (
                    SELECT upper(station_code) AS station_code, station_name, district, observed_at,
                           CASE WHEN trim(payload ->> 'waterLevel') ~ '^[+-]?([0-9]{1,12}([.][0-9]{1,12})?|[.][0-9]{1,12})$'
                                 AND trim(payload ->> 'waterLevel')::double precision > -50.0
                                 AND trim(payload ->> 'waterLevel')::double precision < 500.0
                                THEN trim(payload ->> 'waterLevel')::double precision END AS metres
                    FROM selangor_monitoring.jps_records
                    WHERE feed IN ('water', 'territories-water') AND station_code <> ''
                        AND observed_at >= %s AND observed_at <= %s
                        AND upper(trim(coalesce(payload ->> 'stationStatus', ''))) NOT IN ('0', '2', '3', 'OFF', 'OFFLINE')
                ), per_day AS (
                    SELECT station_code, district, (observed_at AT TIME ZONE 'Asia/Kuala_Lumpur')::date AS day,
                           (array_agg(station_name ORDER BY observed_at DESC, station_name))[1] AS station_name,
                           percentile_cont(0.5) WITHIN GROUP (ORDER BY metres) AS median_metres,
                           count(*) AS reading_count, min(observed_at) AS first_at, max(observed_at) AS last_at
                    FROM readings WHERE metres IS NOT NULL GROUP BY station_code, district, day
                ), stations AS (
                    SELECT station_code, district, (array_agg(station_name ORDER BY day DESC))[1] AS station_name,
                           percentile_cont(0.5) WITHIN GROUP (ORDER BY median_metres) AS median_water_level_m,
                           count(*) AS days_with_readings, sum(reading_count)::bigint AS reading_count,
                           min(first_at) AS first_observed_at, max(last_at) AS last_observed_at
                    FROM per_day GROUP BY station_code, district
                ), ranked AS (
                    SELECT * FROM stations WHERE days_with_readings >= 3
                    ORDER BY median_water_level_m DESC, days_with_readings DESC, station_code, district LIMIT %s
                )
                SELECT count(*) AS stations_with_readings,
                       count(*) FILTER (WHERE days_with_readings >= 3) AS eligible_stations,
                       min(first_observed_at) AS earliest_observed_at, max(last_observed_at) AS latest_observed_at,
                       (SELECT coalesce(jsonb_agg(to_jsonb(ranked) ORDER BY median_water_level_m DESC,
                               days_with_readings DESC, station_code, district), '[]'::jsonb) FROM ranked) AS rows
                FROM stations
            ''', (start, end, limit)).fetchone()

    def threshold_exceedance_ranking(self, start, end, min_level, limit, district=None):
        min_rank = {'alert': 1, 'warning': 2, 'danger': 3}[min_level]
        with self.connect() as database:
            return database.execute('''
                WITH raw_readings AS (
                    SELECT DISTINCT ON (upper(station_code), district, observed_at)
                           upper(station_code) AS station_code,
                           station_name,
                           district,
                           observed_at,
                           ST_X(geom) AS lon,
                           ST_Y(geom) AS lat,
                           CASE WHEN trim(payload ->> 'waterLevel') ~ '^[+-]?([0-9]{1,12}([.][0-9]{1,12})?|[.][0-9]{1,12})$'
                                 AND trim(payload ->> 'waterLevel')::double precision > -50.0
                                 AND trim(payload ->> 'waterLevel')::double precision < 500.0
                                THEN trim(payload ->> 'waterLevel')::double precision END AS wl,
                           CASE WHEN trim(payload ->> 'wlth_alert') ~ '^[+-]?([0-9]{1,12}([.][0-9]{1,12})?|[.][0-9]{1,12})$'
                                 AND trim(payload ->> 'wlth_alert')::double precision > 0.0
                                THEN trim(payload ->> 'wlth_alert')::double precision END AS th_alert,
                           CASE WHEN trim(payload ->> 'wlth_warning') ~ '^[+-]?([0-9]{1,12}([.][0-9]{1,12})?|[.][0-9]{1,12})$'
                                 AND trim(payload ->> 'wlth_warning')::double precision > 0.0
                                THEN trim(payload ->> 'wlth_warning')::double precision END AS th_warning,
                           CASE WHEN trim(payload ->> 'wlth_danger') ~ '^[+-]?([0-9]{1,12}([.][0-9]{1,12})?|[.][0-9]{1,12})$'
                                 AND trim(payload ->> 'wlth_danger')::double precision > 0.0
                                THEN trim(payload ->> 'wlth_danger')::double precision END AS th_danger,
                           lower(trim(coalesce(payload ->> 'nationalStatus', ''))) AS nat_status
                    FROM selangor_monitoring.jps_records
                    WHERE feed IN ('water', 'territories-water')
                      AND station_code <> ''
                      AND observed_at >= %s AND observed_at <= %s
                      AND (%s::text IS NULL OR district = %s)
                      AND upper(trim(coalesce(payload ->> 'stationStatus', ''))) NOT IN ('0', '2', '3', 'OFF', 'OFFLINE')
                    ORDER BY upper(station_code), district, observed_at, first_collected_at DESC NULLS LAST, record_key
                ), classified AS (
                    SELECT *,
                           (observed_at AT TIME ZONE 'Asia/Kuala_Lumpur')::date AS day_myt,
                           CASE
                               WHEN nat_status = 'danger' OR (th_danger IS NOT NULL AND wl >= th_danger) THEN 3
                               WHEN nat_status = 'warning' OR (th_warning IS NOT NULL AND wl >= th_warning) THEN 2
                               WHEN nat_status = 'alert' OR (th_alert IS NOT NULL AND wl >= th_alert) THEN 1
                               WHEN nat_status = 'normal' OR th_alert IS NOT NULL OR th_warning IS NOT NULL OR th_danger IS NOT NULL THEN 0
                               ELSE NULL
                           END AS sev_rank,
                           CASE
                               WHEN th_alert IS NOT NULL AND %s = 1 THEN round((wl - th_alert)::numeric, 3)::double precision
                               WHEN th_warning IS NOT NULL AND %s = 2 THEN round((wl - th_warning)::numeric, 3)::double precision
                               WHEN th_danger IS NOT NULL AND %s = 3 THEN round((wl - th_danger)::numeric, 3)::double precision
                               ELSE NULL
                           END AS margin_m
                    FROM raw_readings
                    WHERE wl IS NOT NULL
                ), per_station AS (
                    SELECT station_code,
                           district,
                           (array_agg(station_name ORDER BY observed_at DESC, station_name))[1] AS station_name,
                           (array_agg(lon ORDER BY observed_at DESC) FILTER (WHERE lon IS NOT NULL))[1] AS lon,
                           (array_agg(lat ORDER BY observed_at DESC) FILTER (WHERE lat IS NOT NULL))[1] AS lat,
                           count(*)::int AS total_readings,
                           count(DISTINCT day_myt)::int AS days_with_readings,
                           count(*) FILTER (WHERE sev_rank >= %s)::int AS exceeded_readings,
                           count(DISTINCT day_myt) FILTER (WHERE sev_rank >= %s)::int AS days_at_or_above,
                           count(*) FILTER (WHERE sev_rank = 1)::int AS alert_readings,
                           count(*) FILTER (WHERE sev_rank = 2)::int AS warning_readings,
                           count(*) FILTER (WHERE sev_rank = 3)::int AS danger_readings,
                           max(sev_rank) AS max_sev_rank,
                           max(wl) FILTER (WHERE sev_rank >= %s) AS peak_water_level_m,
                           max(margin_m) FILTER (WHERE sev_rank >= %s) AS peak_margin_m,
                           max(observed_at) FILTER (WHERE sev_rank >= %s) AS last_exceeded_at,
                           min(wl) AS min_wl_all,
                           max(wl) AS max_wl_all,
                           min(observed_at) AS first_observed_at,
                           max(observed_at) AS last_observed_at
                    FROM classified
                    WHERE sev_rank IS NOT NULL
                    GROUP BY station_code, district
                ), ranked AS (
                    SELECT station_code,
                           station_name,
                           district,
                           lon,
                           lat,
                           days_at_or_above,
                           days_with_readings,
                           exceeded_readings,
                           total_readings,
                           round((100.0 * exceeded_readings / nullif(total_readings, 0))::numeric, 1)::double precision AS exceeded_pct,
                           alert_readings,
                           warning_readings,
                           danger_readings,
                           CASE max_sev_rank WHEN 3 THEN 'danger' WHEN 2 THEN 'warning' WHEN 1 THEN 'alert' ELSE 'normal' END AS highest_status,
                           peak_water_level_m,
                           peak_margin_m,
                           last_exceeded_at
                    FROM per_station
                    WHERE exceeded_readings > 0
                      AND NOT (
                          total_readings >= 8
                          AND extract(epoch FROM (last_observed_at - first_observed_at)) >= 18 * 3600
                          AND coalesce(max_wl_all - min_wl_all, 0) <= 0.015
                      )
                    ORDER BY days_at_or_above DESC, exceeded_pct DESC, danger_readings DESC, warning_readings DESC, exceeded_readings DESC, station_code
                    LIMIT %s
                )
                SELECT count(*)::int AS assessed_stations,
                       count(*) FILTER (WHERE exceeded_readings > 0)::int AS stations_with_exceedances,
                       min(first_observed_at) AS earliest_observed_at,
                       max(last_observed_at) AS latest_observed_at,
                       (SELECT coalesce(jsonb_agg(to_jsonb(ranked) ORDER BY days_at_or_above DESC, exceeded_pct DESC,
                               danger_readings DESC, warning_readings DESC, exceeded_readings DESC, station_code), '[]'::jsonb)
                        FROM ranked) AS rows
                FROM per_station
            ''', (start, end, district, district, min_rank, min_rank, min_rank, min_rank, min_rank, min_rank, min_rank, min_rank, limit)).fetchone()

    def reports(self, start, end, limit, place=None):
        with self.connect() as database:
            return database.execute('''
                SELECT url, publisher, headline, published_at, first_collected_at,
                       report ->> 'description' AS description, report -> 'places' AS places
                FROM selangor_monitoring.flood_reports
                WHERE (%s::timestamptz IS NULL OR published_at >= %s::timestamptz)
                  AND (%s::timestamptz IS NULL OR published_at <= %s::timestamptz)
                  AND (%s::text IS NULL OR EXISTS (
                      SELECT 1
                      FROM jsonb_array_elements(CASE WHEN jsonb_typeof(report -> 'places') = 'array'
                          THEN report -> 'places' ELSE '[]'::jsonb END) AS tags(tag)
                      WHERE strpos(lower(coalesce(tag ->> 'name', '')), lower(%s)) > 0
                         OR strpos(lower(coalesce(tag ->> 'area', '')), lower(%s)) > 0
                         OR EXISTS (
                              SELECT 1
                              FROM jsonb_array_elements_text(CASE WHEN jsonb_typeof(tag -> 'aliases') = 'array'
                                  THEN tag -> 'aliases' ELSE '[]'::jsonb END) AS aliases(name)
                              WHERE strpos(lower(name), lower(%s)) > 0
                         )
                  ))
                ORDER BY published_at DESC, url LIMIT %s
            ''', (start, start, end, end, place, place, place, place, limit)).fetchall()

    def social_reports(self, start, end, limit, place=None, language=None):
        with self.connect() as database:
            return database.execute('''
                SELECT post_id, url, language, published_at, first_collected_at,
                       report ->> 'headline' AS headline,
                       report ->> 'description' AS description,
                       report ->> 'linked_source' AS linked_source,
                       report -> 'places' AS places,
                       report -> 'location_review' AS location_review
                FROM selangor_monitoring.x_flood_reports
                WHERE (%s::timestamptz IS NULL OR published_at >= %s::timestamptz)
                  AND (%s::timestamptz IS NULL OR published_at <= %s::timestamptz)
                  AND (%s::text IS NULL OR language = %s)
                  AND (%s::text IS NULL OR (
                      strpos(lower(coalesce(report ->> 'headline', '')), lower(%s)) > 0
                      OR strpos(lower(coalesce(report ->> 'description', '')), lower(%s)) > 0
                      OR EXISTS (
                          SELECT 1
                          FROM jsonb_array_elements(CASE WHEN jsonb_typeof(report -> 'places') = 'array'
                              THEN report -> 'places' ELSE '[]'::jsonb END) AS tags(tag)
                          WHERE strpos(lower(coalesce(tag ->> 'name', '')), lower(%s)) > 0
                             OR strpos(lower(coalesce(tag ->> 'area', '')), lower(%s)) > 0
                             OR EXISTS (
                                  SELECT 1
                                  FROM jsonb_array_elements_text(CASE WHEN jsonb_typeof(tag -> 'aliases') = 'array'
                                      THEN tag -> 'aliases' ELSE '[]'::jsonb END) AS aliases(name)
                                  WHERE strpos(lower(name), lower(%s)) > 0
                             )
                      )
                  ))
                ORDER BY published_at DESC, post_id DESC LIMIT %s
            ''', (start, start, end, end, language, language, place, place, place, place, place, place, limit)).fetchall()
