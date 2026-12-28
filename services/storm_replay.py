"""Past-Storm Time Machine Replay Engine backed by archived PostGIS JPS telemetry, Flood News & X reports.

Auto-detects significant recorded Selangor rain/flood events from `selangor_monitoring.jps_records` and builds
chronological GeoJSON playback frames (rain gauges, river Alert/Warning/Danger stations, and matching flood
news / X posts) for both recorded storms and recent collected windows (24h / 72h / 7d). Strictly reports only
observed archived timestamps and flags offline collection gaps transparently without fabricating missing hours.
"""

from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path
import threading
import time

from monitoring_store import MYT, point, utc_now


CATALOG_TTL_SECONDS = 5 * 60
PROJECT_PATH = Path(__file__).resolve().parent.parent / 'SelangorMonitoring.geolibre'


def _load_project_station_coords(project_path=PROJECT_PATH):
    """Load Selangor JPS station coordinates from SelangorMonitoring.geolibre (Selangor feeds omit lat/lon in jps_records)."""
    coords = {}
    try:
        proj = json.loads(Path(project_path).read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return coords
    for layer in proj.get('layers', []):
        if layer.get('id') in ('selangor-jps-water', 'selangor-jps-alerts', 'selangor-jps-rain'):
            for feat in (layer.get('geojson') or {}).get('features', []):
                props = feat.get('properties') or {}
                code = str(props.get('Station code') or '').strip().upper()
                xy = (feat.get('geometry') or {}).get('coordinates')
                if code and isinstance(xy, list) and len(xy) == 2 and code not in coords:
                    lo, la = point(xy[0], xy[1])
                    if lo is not None and la is not None:
                        coords[code] = (round(lo, 5), round(la, 5))
    return coords


def _num(val):
    if val is None or isinstance(val, bool):
        return None
    try:
        v = float(val)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _rain_color_and_tier(mm_1h):
    v = float(mm_1h or 0.0)
    if v >= 60.0:
        return '#ef4444', 'Very Heavy', 9.5
    if v >= 31.0:
        return '#f97316', 'Heavy', 8.2
    if v >= 11.0:
        return '#facc15', 'Moderate', 6.8
    if v >= 1.0:
        return '#38bdf8', 'Light', 5.2
    return '#93c5fd', 'Trace', 4.0


def _clean_threshold(th, th_normal=None, all_zero=False):
    if th is None or th <= -50.0 or th >= 500.0:
        return None
    # JPS uses 0 / 0.0 as a placeholder when a threshold is not defined (e.g. dam/normal > 0 with alert=0).
    if th == 0.0 and (all_zero or th_normal is None or th_normal >= 0.0):
        return None
    return float(th)


def _river_status(wl, th_alert, th_warn, th_danger, nat_status='', th_normal=None, nat_threshold=None):
    all_zero = (
        (th_alert is None or th_alert == 0.0)
        and (th_warn is None or th_warn == 0.0)
        and (th_danger is None or th_danger == 0.0)
    )
    a = _clean_threshold(th_alert, th_normal, all_zero)
    w = _clean_threshold(th_warn, th_normal, all_zero)
    d = _clean_threshold(th_danger, th_normal, all_zero)
    ns = str(nat_status or '').strip().lower()
    if ns == 'danger' and d is None and nat_threshold is not None:
        d = _clean_threshold(nat_threshold, th_normal, False)
    elif ns == 'warning' and w is None and nat_threshold is not None:
        w = _clean_threshold(nat_threshold, th_normal, False)
    elif ns == 'alert' and a is None and nat_threshold is not None:
        a = _clean_threshold(nat_threshold, th_normal, False)

    if ns == 'danger' or (d is not None and wl >= d):
        return 'Danger', 3, '#ef4444'
    if ns == 'warning' or (w is not None and wl >= w):
        return 'Warning', 2, '#f97316'
    if ns == 'alert' or (a is not None and wl >= a):
        return 'Alert', 1, '#facc15'
    return 'Normal', 0, '#2dd4bf'


class StormReplayService:
    """Read-only PostGIS Time Machine for replaying recorded Selangor storms and recent collected hours."""

    def __init__(self, store):
        self.store = store
        self.lock = threading.RLock()
        self._catalog_cache = None
        self._catalog_at = 0.0
        self._stuck_codes = set()
        self._stuck_at = 0.0
        self._station_coords = _load_project_station_coords()
        self._coords_db_loaded = False

    def _ensure_station_coords(self, conn):
        """Merge SelangorMonitoring.geolibre station coordinates with any PostGIS jps_records geom points."""
        with self.lock:
            if self._coords_db_loaded:
                return dict(self._station_coords)
        rows = conn.execute('''
            SELECT DISTINCT upper(station_code) AS code,
                   ST_X(geom) AS lon,
                   ST_Y(geom) AS lat
            FROM selangor_monitoring.jps_records
            WHERE geom IS NOT NULL AND station_code IS NOT NULL
        ''').fetchall()
        merged = dict(self._station_coords)
        for r in rows:
            code = r.get('code')
            if code and code not in merged:
                lo, la = point(r['lon'], r['lat'])
                if lo is not None and la is not None:
                    merged[code] = (round(lo, 5), round(la, 5))
        with self.lock:
            self._station_coords = merged
            self._coords_db_loaded = True
            return dict(self._station_coords)

    def _get_stuck_river_codes(self, conn):
        """Identify persistently frozen river gauges (range <= 1.5cm across >= 8 readings and >= 18h) so they don't pollute replays."""
        now_m = time.monotonic()
        with self.lock:
            if self._stuck_at > 0 and (now_m - self._stuck_at) < 1800:
                return set(self._stuck_codes)
        rows = conn.execute('''
            SELECT upper(station_code) AS code
            FROM selangor_monitoring.jps_records
            WHERE feed IN ('water', 'territories-water')
              AND observed_at >= now() - interval '30 days'
              AND (payload->>'waterLevel') ~ '^-?[0-9]+(\\.[0-9]+)?$'
              AND (payload->>'waterLevel')::double precision > -50.0
              AND (payload->>'waterLevel')::double precision < 500.0
              AND coalesce(payload->>'stationStatus', '') NOT IN ('0', '2', '3', 'OFF', 'OFFLINE')
            GROUP BY upper(station_code)
            HAVING count(*) >= 8
               AND extract(epoch FROM (max(observed_at) - min(observed_at))) >= 18 * 3600
               AND (max((payload->>'waterLevel')::double precision) - min((payload->>'waterLevel')::double precision)) <= 0.015
        ''').fetchall()
        codes = {r['code'] for r in rows if r.get('code')}
        with self.lock:
            self._stuck_codes = codes
            self._stuck_at = now_m
        return codes

    def catalog(self, force=False):
        """Return archive coverage stats + auto-detected top recorded Selangor storms."""
        if self.store is None:
            return {'ready': False, 'error': 'PostGIS store unavailable.'}
        now_m = time.monotonic()
        with self.lock:
            if not force and self._catalog_cache is not None and (now_m - self._catalog_at) < CATALOG_TTL_SECONDS:
                return self._catalog_cache

        with self.store.connect() as conn:
            cov_rows = conn.execute('''
                SELECT feed,
                       count(*) AS total_rows,
                       min(observed_at) AS first_utc,
                       max(observed_at) AS last_utc,
                       count(DISTINCT date_trunc('hour', observed_at)) AS distinct_hours,
                       count(DISTINCT (observed_at AT TIME ZONE 'Asia/Kuala_Lumpur')::date) AS distinct_days
                FROM selangor_monitoring.jps_records
                WHERE feed IN ('rain', 'water')
                GROUP BY feed
            ''').fetchall()
            cov = {}
            for r in cov_rows:
                cov[r['feed']] = {
                    'rows': int(r['total_rows'] or 0),
                    'hours': int(r['distinct_hours'] or 0),
                    'days': int(r['distinct_days'] or 0),
                    'first_myt': r['first_utc'].astimezone(MYT).strftime('%d %b %Y, %H:%M MYT') if r['first_utc'] else None,
                    'last_myt': r['last_utc'].astimezone(MYT).strftime('%d %b %Y, %H:%M MYT') if r['last_utc'] else None,
                }

            # Scan hourly rain intensity peaks across the archive to cluster contiguous recorded storms.
            # Require >= 15 active gauges in the hour so stray 1-station stale timestamps from an offline PC are never promoted as storms.
            hr_rows = conn.execute('''
                SELECT date_trunc('hour', observed_at) AS hr_utc,
                       count(DISTINCT upper(station_code)) FILTER (
                           WHERE (payload->>'hourlyRainfall') ~ '^[0-9]+(\\.[0-9]+)?$'
                             AND (payload->>'hourlyRainfall')::double precision >= 11.0
                       ) AS mod_gauges,
                       count(DISTINCT upper(station_code)) FILTER (
                           WHERE (payload->>'hourlyRainfall') ~ '^[0-9]+(\\.[0-9]+)?$'
                             AND (payload->>'hourlyRainfall')::double precision >= 31.0
                       ) AS heavy_gauges,
                       max(CASE WHEN (payload->>'hourlyRainfall') ~ '^[0-9]+(\\.[0-9]+)?$'
                                THEN (payload->>'hourlyRainfall')::double precision END) AS peak_1h_mm,
                       count(DISTINCT upper(station_code)) AS active_gauges
                FROM selangor_monitoring.jps_records
                WHERE feed IN ('rain', 'territories-rain')
                  AND observed_at IS NOT NULL
                  AND coalesce(payload->>'stationStatus', '') NOT IN ('0', '2', '3', 'OFF', 'OFFLINE')
                GROUP BY 1
                HAVING count(DISTINCT upper(station_code)) >= 15
                   AND (
                       max(CASE WHEN (payload->>'hourlyRainfall') ~ '^[0-9]+(\\.[0-9]+)?$'
                                THEN (payload->>'hourlyRainfall')::double precision END) >= 18.0
                       OR count(DISTINCT upper(station_code)) FILTER (
                              WHERE (payload->>'hourlyRainfall') ~ '^[0-9]+(\\.[0-9]+)?$'
                                AND (payload->>'hourlyRainfall')::double precision >= 11.0
                          ) >= 6
                   )
                ORDER BY 1 ASC
            ''').fetchall()

            # Group significant rain hours separated by <= 5 hours into coherent storm events (avoids duplicate overlapping afternoon/evening windows).
            clusters = []
            for r in hr_rows:
                hr = r['hr_utc']
                if not clusters or (hr - clusters[-1]['end_core']).total_seconds() > 5.0 * 3600:
                    clusters.append({
                        'start_core': hr,
                        'end_core': hr,
                        'peak_mm': float(r['peak_1h_mm'] or 0.0),
                        'max_mod': int(r['mod_gauges'] or 0),
                        'max_heavy': int(r['heavy_gauges'] or 0),
                        'core_hours': 1,
                    })
                else:
                    c = clusters[-1]
                    c['end_core'] = hr
                    c['peak_mm'] = max(c['peak_mm'], float(r['peak_1h_mm'] or 0.0))
                    c['max_mod'] = max(c['max_mod'], int(r['mod_gauges'] or 0))
                    c['max_heavy'] = max(c['max_heavy'], int(r['heavy_gauges'] or 0))
                    c['core_hours'] += 1

            # Score & pick top 12 storms (prefer strong multi-gauge storms & recent Selangor storms).
            clusters.sort(key=lambda c: (c['max_mod'] * 1.4 + c['peak_mm'] * 0.65 + c['max_heavy'] * 3.0), reverse=True)
            storms = []
            for idx, c in enumerate(clusters[:12]):
                win_start = c['start_core'] - timedelta(hours=2)
                win_end = c['end_core'] + timedelta(hours=4)
                st_myt = win_start.astimezone(MYT)
                en_myt = win_end.astimezone(MYT)
                # Find peak district during this storm window (matching online stationStatus filter).
                pk_row = conn.execute('''
                    SELECT district, station_name,
                           max((payload->>'hourlyRainfall')::double precision) AS peak_mm
                    FROM selangor_monitoring.jps_records
                    WHERE feed IN ('rain', 'territories-rain')
                      AND observed_at >= %s AND observed_at <= %s
                      AND (payload->>'hourlyRainfall') ~ '^[0-9]+(\\.[0-9]+)?$'
                      AND coalesce(payload->>'stationStatus', '') NOT IN ('0', '2', '3', 'OFF', 'OFFLINE')
                    GROUP BY district, station_name
                    ORDER BY peak_mm DESC
                    LIMIT 1
                ''', (win_start, win_end)).fetchone()
                peak_dist = (pk_row['district'].title() if pk_row and pk_row.get('district') else 'Selangor')
                peak_stn = (pk_row['station_name'] if pk_row else '')
                # Use the exact window peak (filtered to valid online gauges) so dropdown label always matches replay frames.
                win_peak_mm = float(pk_row['peak_mm']) if (pk_row and pk_row.get('peak_mm') is not None) else float(c['peak_mm'])

                # Count news + X reports published within this storm window.
                rep_counts = conn.execute('''
                    SELECT
                        (SELECT count(*) FROM selangor_monitoring.flood_reports
                         WHERE published_at >= %s AND published_at <= %s
                           AND geom IS NOT NULL AND NOT ST_IsEmpty(geom)) AS news_cnt,
                        (SELECT count(*) FROM selangor_monitoring.x_flood_reports
                         WHERE published_at >= %s AND published_at <= %s
                           AND geom IS NOT NULL AND NOT ST_IsEmpty(geom)) AS x_cnt
                ''', (win_start, win_end, win_start, win_end)).fetchone()

                date_lbl = st_myt.strftime('%d %b %Y')
                time_lbl = f"{st_myt.strftime('%H:%M')}–{en_myt.strftime('%H:%M MYT')}"
                storms.append({
                    'id': f"storm-{st_myt.strftime('%Y%m%d-%H%M')}",
                    'label': f"{date_lbl} · {peak_dist} (Peak {win_peak_mm:.1f} mm/h · {c['max_mod']} mod+ gauges)",
                    'short_label': f"{date_lbl} · {win_peak_mm:.0f} mm/h",
                    'date_myt': date_lbl,
                    'window_myt': time_lbl,
                    'start_utc': win_start.isoformat(),
                    'end_utc': win_end.isoformat(),
                    'peak_rain_mm': round(win_peak_mm, 1),
                    'peak_district': peak_dist,
                    'peak_station': peak_stn,
                    'max_mod_gauges': c['max_mod'],
                    'max_heavy_gauges': c['max_heavy'],
                    'news_count': int(rep_counts['news_cnt'] or 0) if rep_counts else 0,
                    'x_count': int(rep_counts['x_cnt'] or 0) if rep_counts else 0,
                })

            # Sort the top recorded storms newest -> oldest so recent storms appear first in the dropdown.
            storms.sort(key=lambda s: s['start_utc'], reverse=True)

        result = {
            'ready': True,
            'coverage': cov,
            'storms': storms,
            'note': 'Replays strictly archived PostGIS observations collected while the dashboard was running; offline gaps are labeled and never interpolated.',
        }
        with self.lock:
            self._catalog_cache = result
            self._catalog_at = now_m
        return result

    def build_replay(self, mode='storm', start_iso=None, end_iso=None, storm_id=None):
        """Build chronological GeoJSON playback frames for a recorded storm or recent window (24h / 72h / 7d)."""
        if self.store is None:
            return {'ready': False, 'error': 'PostGIS store unavailable.'}

        now_utc = utc_now()
        m = str(mode or 'storm').strip().lower()
        title = ''
        bucket_minutes = 60

        if m == 'storm':
            cat = self.catalog()
            storms = cat.get('storms') or []
            chosen = None
            if storm_id:
                chosen = next((s for s in storms if s['id'] == storm_id), None)
            if chosen is None and start_iso and end_iso:
                try:
                    t_start = datetime.fromisoformat(start_iso.replace('Z', '+00:00'))
                    t_end = datetime.fromisoformat(end_iso.replace('Z', '+00:00'))
                    title = f"Recorded window ({t_start.astimezone(MYT).strftime('%d %b %H:%M')}–{t_end.astimezone(MYT).strftime('%H:%M MYT')})"
                except ValueError:
                    chosen = storms[0] if storms else None
            elif chosen is None and storms:
                chosen = storms[0]

            if chosen is not None:
                t_start = datetime.fromisoformat(chosen['start_utc'])
                t_end = datetime.fromisoformat(chosen['end_utc'])
                title = f"{chosen['date_myt']} · {chosen['peak_district']} ({chosen['window_myt']})"
            elif not title:
                t_end = now_utc
                t_start = now_utc - timedelta(hours=24)
                title = 'Last 24h Collected Observations'
            bucket_minutes = 30
        elif m == '24h':
            t_end = now_utc
            t_start = now_utc - timedelta(hours=24)
            bucket_minutes = 30
            title = 'Last 24 Hours (Collected Observations)'
        elif m == '72h':
            t_end = now_utc
            t_start = now_utc - timedelta(hours=72)
            bucket_minutes = 60
            title = 'Last 72 Hours (Collected Observations)'
        else:  # 7d
            t_end = now_utc
            t_start = now_utc - timedelta(days=7)
            bucket_minutes = 120
            title = 'Last 7 Days (Collected Observations)'

        bucket_sec = bucket_minutes * 60

        with self.store.connect() as conn:
            stuck_codes = self._get_stuck_river_codes(conn)
            station_coords = self._ensure_station_coords(conn)

            # 1. Fetch rain observations in [t_start, t_end] (Selangor rain rows store NULL geom and resolve via station_coords)
            rain_rows = conn.execute('''
                SELECT upper(station_code) AS code,
                       station_name,
                       district,
                       observed_at,
                       ST_X(geom) AS lon,
                       ST_Y(geom) AS lat,
                       CASE WHEN (payload->>'hourlyRainfall') ~ '^[0-9]+(\\.[0-9]+)?$'
                            THEN (payload->>'hourlyRainfall')::double precision END AS r1h,
                       CASE WHEN (payload->>'todayRainfall') ~ '^[0-9]+(\\.[0-9]+)?$'
                            THEN (payload->>'todayRainfall')::double precision END AS rtoday
                FROM selangor_monitoring.jps_records
                WHERE feed IN ('rain', 'territories-rain')
                  AND observed_at >= %s AND observed_at <= %s
                  AND coalesce(payload->>'stationStatus', '') NOT IN ('0', '2', '3', 'OFF', 'OFFLINE')
                ORDER BY observed_at ASC
            ''', (t_start, t_end)).fetchall()

            # 2. Fetch water-level observations in [t_start, t_end] (Selangor water rows store NULL geom and resolve via station_coords)
            water_rows = conn.execute('''
                SELECT upper(station_code) AS code,
                       station_name,
                       district,
                       observed_at,
                       ST_X(geom) AS lon,
                       ST_Y(geom) AS lat,
                       CASE WHEN (payload->>'waterLevel') ~ '^-?[0-9]+(\\.[0-9]+)?$'
                            THEN (payload->>'waterLevel')::double precision END AS wl,
                       CASE WHEN (payload->>'wlth_normal') ~ '^-?[0-9]+(\\.[0-9]+)?$'
                            THEN (payload->>'wlth_normal')::double precision END AS th_n,
                       CASE WHEN (payload->>'wlth_alert') ~ '^-?[0-9]+(\\.[0-9]+)?$'
                            THEN (payload->>'wlth_alert')::double precision END AS th_a,
                       CASE WHEN (payload->>'wlth_warning') ~ '^-?[0-9]+(\\.[0-9]+)?$'
                            THEN (payload->>'wlth_warning')::double precision END AS th_w,
                       CASE WHEN (payload->>'wlth_danger') ~ '^-?[0-9]+(\\.[0-9]+)?$'
                            THEN (payload->>'wlth_danger')::double precision END AS th_d,
                       CASE WHEN (payload->>'threshold') ~ '^-?[0-9]+(\\.[0-9]+)?$'
                            THEN (payload->>'threshold')::double precision END AS nat_th,
                       payload->>'nationalStatus' AS nat_status
                FROM selangor_monitoring.jps_records
                WHERE feed IN ('water', 'territories-water')
                  AND observed_at >= %s AND observed_at <= %s
                  AND coalesce(payload->>'stationStatus', '') NOT IN ('0', '2', '3', 'OFF', 'OFFLINE')
                ORDER BY observed_at ASC
            ''', (t_start, t_end)).fetchall()

            # 3. Fetch matching archived Flood News & X Flood Reports within [t_start, t_end]
            news_rows = conn.execute('''
                SELECT headline, publisher, url, published_at,
                       ST_X(ST_Centroid(geom)) AS lon,
                       ST_Y(ST_Centroid(geom)) AS lat
                FROM selangor_monitoring.flood_reports
                WHERE published_at >= %s AND published_at <= %s
                  AND geom IS NOT NULL AND NOT ST_IsEmpty(geom)
                ORDER BY published_at ASC
                LIMIT 120
            ''', (t_start, t_end)).fetchall()

            x_rows = conn.execute('''
                SELECT url, language, published_at,
                       report->>'headline' AS headline,
                       ST_X(ST_Centroid(geom)) AS lon,
                       ST_Y(ST_Centroid(geom)) AS lat
                FROM selangor_monitoring.x_flood_reports
                WHERE published_at >= %s AND published_at <= %s
                  AND geom IS NOT NULL AND NOT ST_IsEmpty(geom)
                ORDER BY published_at ASC
                LIMIT 160
            ''', (t_start, t_end)).fetchall()

        def _bucket_epoch(dt):
            ts = int(dt.timestamp())
            return (ts // bucket_sec) * bucket_sec

        def _resolve_xy(row):
            lo, la = point(row['lon'], row['lat'])
            if lo is not None and la is not None:
                return lo, la
            xy = station_coords.get(row['code'])
            return xy if xy is not None else (None, None)

        rain_by_b = {}
        for r in rain_rows:
            r1h = r['r1h']
            if r1h is None or r1h < 0.0 or r1h > 250.0:
                continue
            lo, la = _resolve_xy(r)
            if lo is None or la is None:
                continue
            b = _bucket_epoch(r['observed_at'])
            bucket_map = rain_by_b.setdefault(b, {})
            prev = bucket_map.get(r['code'])
            # Preserve the PEAK hourly rainfall within each time bucket so brief storm peaks are never overwritten.
            if prev is None or float(r1h) >= float(prev['r1h']):
                entry = dict(r)
                entry['lon'] = lo
                entry['lat'] = la
                bucket_map[r['code']] = entry

        water_by_b = {}
        for r in water_rows:
            wl = r['wl']
            if wl is None or wl <= -50.0 or wl >= 500.0 or r['code'] in stuck_codes:
                continue
            lo, la = _resolve_xy(r)
            if lo is None or la is None:
                continue
            b = _bucket_epoch(r['observed_at'])
            bucket_map = water_by_b.setdefault(b, {})
            prev = bucket_map.get(r['code'])
            # Preserve the PEAK water stage within each time bucket so flood crests are never overwritten.
            if prev is None or float(wl) >= float(prev['wl']):
                entry = dict(r)
                entry['lon'] = lo
                entry['lat'] = la
                bucket_map[r['code']] = entry

        all_buckets = sorted(set(rain_by_b.keys()) | set(water_by_b.keys()))
        # Filter out sparse buckets with fewer than 5 total reporting stations (stray out-of-band timestamps).
        all_buckets = [b for b in all_buckets if (len(rain_by_b.get(b, {})) + len(water_by_b.get(b, {}))) >= 5]
        if not all_buckets:
            return {
                'ready': False,
                'mode': m,
                'title': title,
                'error': 'No JPS sensor observations were collected in this time window (the dashboard collector may have been turned off). Try a Recorded Storm instead.',
            }

        # Cap at 56 frames for super-responsive UI (subsampling evenly if a 7d window has >56 active buckets).
        if len(all_buckets) > 56:
            stride = math.ceil(len(all_buckets) / 56.0)
            all_buckets = all_buckets[::stride]

        # Pre-index reports for fast cumulative appearance during playback.
        events = []
        for nr in news_rows:
            lo, la = point(nr['lon'], nr['lat'])
            if lo is None or la is None:
                continue
            events.append({
                'kind': 'news',
                'ts': nr['published_at'].timestamp(),
                'published_myt': nr['published_at'].astimezone(MYT).strftime('%d %b %Y, %H:%M MYT'),
                'title': str(nr['headline'] or 'Flood news report')[:130],
                'source': str(nr['publisher'] or 'News'),
                'url': str(nr['url'] or ''),
                'lon': round(lo, 4),
                'lat': round(la, 4),
            })
        for xr in x_rows:
            lo, la = point(xr['lon'], xr['lat'])
            if lo is None or la is None:
                continue
            events.append({
                'kind': 'social',
                'ts': xr['published_at'].timestamp(),
                'published_myt': xr['published_at'].astimezone(MYT).strftime('%d %b %Y, %H:%M MYT'),
                'title': str(xr['headline'] or 'Unverified X flood post')[:130],
                'source': f"X ({xr['language'] or 'unverified'})",
                'url': str(xr['url'] or ''),
                'lon': round(lo, 4),
                'lat': round(la, 4),
            })

        timeline = []
        frames = []
        prev_bucket = None
        prev_water_levels = {}

        for step_idx, b_ts in enumerate(all_buckets):
            dt_utc = datetime.fromtimestamp(b_ts, tz=timezone.utc)
            dt_myt = dt_utc.astimezone(MYT)
            gap_h = None
            if prev_bucket is not None:
                delta_h = (b_ts - prev_bucket) / 3600.0
                if delta_h > max(2.0, (bucket_minutes / 60.0) * 2.5):
                    gap_h = round(delta_h, 1)
                    # Never compare river levels across an offline PC gap (prevents false tidal/multi-hour "Rising" surges).
                    prev_water_levels.clear()
            prev_bucket = b_ts

            r_dict = rain_by_b.get(b_ts, {})
            w_dict = water_by_b.get(b_ts, {})
            features = []

            peak_rain = 0.0
            peak_rain_stn = ''
            peak_rain_dist = ''
            raining_cnt = 0
            mod_cnt = 0
            heavy_cnt = 0

            for code, r in r_dict.items():
                rv = float(r['r1h'])
                if rv > peak_rain:
                    peak_rain = rv
                    peak_rain_stn = str(r['station_name'] or code)
                    peak_rain_dist = str(r['district'] or 'Selangor').title()
                if rv <= 0.0:
                    continue
                raining_cnt += 1
                if rv >= 11.0:
                    mod_cnt += 1
                if rv >= 31.0:
                    heavy_cnt += 1
                col, tier, rad = _rain_color_and_tier(rv)
                features.append({
                    'type': 'Feature',
                    'geometry': {'type': 'Point', 'coordinates': [round(float(r['lon']), 4), round(float(r['lat']), 4)]},
                    'properties': {
                        'kind': 'rain',
                        'code': code,
                        'name': str(r['station_name'] or code),
                        'district': str(r['district'] or 'Selangor').title(),
                        'mm_1h': round(rv, 1),
                        'mm_today': round(float(r['rtoday']), 1) if r['rtoday'] is not None else None,
                        'tier': tier,
                        'color': col,
                        'radius': rad,
                        'observed_myt': r['observed_at'].astimezone(MYT).strftime('%d %b %Y, %H:%M MYT'),
                    },
                })

            alert_cnt = 0
            warn_cnt = 0
            danger_cnt = 0
            top_river = None
            top_river_key = (-1, -999.0)

            for code, w in w_dict.items():
                wl = float(w['wl'])
                st_lbl, sev, col = _river_status(
                    wl, w['th_a'], w['th_w'], w['th_d'], w['nat_status'],
                    th_normal=w.get('th_n'), nat_threshold=w.get('nat_th'),
                )
                prev_wl = prev_water_levels.get(code)
                delta_m = round(wl - prev_wl, 2) if prev_wl is not None else 0.0
                prev_water_levels[code] = wl

                if sev == 1:
                    alert_cnt += 1
                elif sev == 2:
                    warn_cnt += 1
                elif sev == 3:
                    danger_cnt += 1

                # Keep all Alert/Warning/Danger stations + notably surging stations (+0.18m jump).
                margin = (wl - float(w['th_a'])) if w['th_a'] is not None else -99.0
                if (sev, margin) > top_river_key and sev >= 1:
                    top_river_key = (sev, margin)
                    top_river = {
                        'name': str(w['station_name'] or code),
                        'district': str(w['district'] or 'Selangor').title(),
                        'level_m': round(wl, 2),
                        'status': st_lbl,
                        'delta_m': delta_m,
                    }

                if sev >= 1 or delta_m >= 0.18:
                    is_surge = sev == 0
                    features.append({
                        'type': 'Feature',
                        'geometry': {'type': 'Point', 'coordinates': [round(float(w['lon']), 4), round(float(w['lat']), 4)]},
                        'properties': {
                            'kind': 'river',
                            'code': code,
                            'name': str(w['station_name'] or code),
                            'district': str(w['district'] or 'Selangor').title(),
                            'level_m': round(wl, 2),
                            'status': 'Rising' if is_surge else st_lbl,
                            'sev': sev,
                            'delta_m': delta_m,
                            'color': '#38bdf8' if is_surge else col,
                            'radius': 6.0 if is_surge else (7.5 + sev * 1.4),
                            'observed_myt': w['observed_at'].astimezone(MYT).strftime('%d %b %Y, %H:%M MYT'),
                        },
                    })

            # Show news & X flood reports published between t_start and current replay frame (+30m tolerance).
            cutoff_ts = b_ts + bucket_sec
            rep_so_far = 0
            for ev in events:
                if ev['ts'] <= cutoff_ts:
                    rep_so_far += 1
                    is_new = ev['ts'] >= (b_ts - bucket_sec)
                    features.append({
                        'type': 'Feature',
                        'geometry': {'type': 'Point', 'coordinates': [ev['lon'], ev['lat']]},
                        'properties': {
                            'kind': 'report',
                            'report_kind': ev['kind'],
                            'title': ev['title'],
                            'source': ev['source'],
                            'url': ev['url'],
                            'published_myt': ev['published_myt'],
                            'is_new': is_new,
                            'color': '#f43f5e' if ev['kind'] == 'news' else '#c084fc',
                        },
                    })

            timeline.append({
                'index': step_idx,
                'time_myt': dt_myt.strftime('%a %d %b, %H:%M MYT'),
                'short_time': dt_myt.strftime('%H:%M'),
                'short_date': dt_myt.strftime('%d %b'),
                'peak_rain_mm': round(peak_rain, 1),
                'peak_rain_station': peak_rain_stn,
                'peak_rain_district': peak_rain_dist,
                'raining_count': raining_cnt,
                'mod_rain_count': mod_cnt,
                'heavy_rain_count': heavy_cnt,
                'active_rain_gauges': len(r_dict),
                'active_water_gauges': len(w_dict),
                'river_alert_count': alert_cnt,
                'river_warning_count': warn_cnt,
                'river_danger_count': danger_cnt,
                'river_total_alerts': alert_cnt + warn_cnt + danger_cnt,
                'top_river': top_river,
                'reports_so_far': rep_so_far,
                'gap_before_hours': gap_h,
            })
            frames.append({'type': 'FeatureCollection', 'features': features})

        # Pick default start index near the buildup (or peak - 2 steps) for immediate visual impact!
        best_idx = 0
        if m == 'storm' and len(timeline) > 3:
            pk_i = max(range(len(timeline)), key=lambda i: (timeline[i]['mod_rain_count'], timeline[i]['peak_rain_mm']))
            best_idx = max(0, pk_i - 2)
        else:
            best_idx = len(timeline) - 1

        return {
            'ready': True,
            'mode': m,
            'title': title,
            'bucket_minutes': bucket_minutes,
            'default_step': best_idx,
            'total_steps': len(timeline),
            'timeline': timeline,
            'frames': frames,
        }


if __name__ == '__main__':
    import os
    from monitoring_store import MonitoringStore

    conn = os.environ.get('JPS_PILOT_DATABASE_URL') or "host=127.0.0.1 port=5432 dbname='Selangor Geolibre Dashboard' user=postgres"
    svc = StormReplayService(MonitoringStore(conn))
    cat = svc.catalog(force=True)
    print('Coverage:', cat['coverage'])
    print('Top recorded storms:', len(cat['storms']))
    for s in cat['storms'][:5]:
        print(' ', s['id'], '|', s['label'], f"| news={s['news_count']} x={s['x_count']}")
    rep = svc.build_replay(mode='storm')
    print(f"Replay '{rep['title']}': steps={rep['total_steps']} default_step={rep['default_step']}")
    for t in rep['timeline'][:8]:
        print(f"  {t['time_myt']} | peak={t['peak_rain_mm']:4.1f}mm/h ({t['mod_rain_count']} mod+) | rivers={t['river_total_alerts']} | reports={t['reports_so_far']} | gap={t['gap_before_hours']}")
