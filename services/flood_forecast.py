"""Short-term (1-6h) Selangor flood risk nowcast combining JPS trends, rainfall, and Open-Meteo forecasts."""

from collections import defaultdict
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import ssl
import threading
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from monitoring_queries import SEVERITY, number, snapshot_record
from monitoring_store import MYT, point, station_code, station_district, station_snapshot, utc_now


ROOT = Path(__file__).resolve().parent
PROJECT_PATH = ROOT.parent / 'SelangorMonitoring.geolibre'
UTC = timezone.utc
VALID_HORIZONS = (0, 1, 3, 6)
WEATHER_CACHE_SECONDS = 30 * 60
SNAPSHOT_CACHE_SECONDS = 45

TLS = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
TLS.load_default_certs()

DISTRICT_CENTERS = {
    'SABAK BERNAM': (101.09, 3.68),
    'KUALA SELANGOR': (101.32, 3.38),
    'HULU SELANGOR': (101.60, 3.55),
    'GOMBAK': (101.67, 3.27),
    'KLANG': (101.44, 3.04),
    'PETALING': (101.58, 3.09),
    'KUALA LANGAT': (101.50, 2.81),
    'HULU LANGAT': (101.82, 3.05),
    'SEPANG': (101.71, 2.79),
    'KUALA LUMPUR': (101.69, 3.14),
    'PUTRAJAYA': (101.69, 2.93),
}

RISK_ORDER = {'Low': 0, 'Elevated': 1, 'High': 2, 'Critical': 3}
RISK_STYLES = {
    'Low': {
        'fill': '#134e4a', 'fill-opacity': 0.22, 'stroke': '#2dd4bf',
        'stroke-opacity': 0.55, 'stroke-width': 1.2, 'pin': '#14b8a6', 'pin-stroke': '#042f2e',
    },
    'Elevated': {
        'fill': '#ca8a04', 'fill-opacity': 0.34, 'stroke': '#facc15',
        'stroke-opacity': 0.85, 'stroke-width': 1.8, 'pin': '#eab308', 'pin-stroke': '#422006',
    },
    'High': {
        'fill': '#ea580c', 'fill-opacity': 0.42, 'stroke': '#fb923c',
        'stroke-opacity': 0.92, 'stroke-width': 2.2, 'pin': '#f97316', 'pin-stroke': '#431407',
    },
    'Critical': {
        'fill': '#dc2626', 'fill-opacity': 0.48, 'stroke': '#f87171',
        'stroke-opacity': 0.96, 'stroke-width': 2.5, 'pin': '#ef4444', 'pin-stroke': '#450a0a',
    },
}

DISCLAIMER = 'Experimental nowcast estimate (JPS trends + Open-Meteo rain). Follow official JPS & METMalaysia warnings.'


def normalize_horizon(raw):
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return 3
    return value if value in VALID_HORIZONS else min(VALID_HORIZONS, key=lambda h: abs(h - value))


def horizon_label(horizon):
    return 'Now (current)' if horizon == 0 else f'Next +{horizon}h'


def _load_project_geometries(project_path=PROJECT_PATH):
    try:
        proj = json.loads(Path(project_path).read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return {}, {}
    geometries = {}
    station_coords = {}
    for layer in proj.get('layers', []):
        lid = layer.get('id')
        if lid in ('selangor-district-boundaries', 'selangor-district-rainfall-live-layer') and not geometries:
            for feat in (layer.get('geojson') or {}).get('features', []):
                name = station_district((feat.get('properties') or {}).get('District'))
                if name and feat.get('geometry'):
                    geometries[name] = feat['geometry']
        elif lid in ('selangor-jps-water', 'selangor-jps-alerts', 'selangor-jps-rain'):
            for feat in (layer.get('geojson') or {}).get('features', []):
                props = feat.get('properties') or {}
                code = str(props.get('Station code') or '').strip().upper()
                coords = (feat.get('geometry') or {}).get('coordinates')
                if code and isinstance(coords, list) and len(coords) == 2 and code not in station_coords:
                    lon, lat = point(coords[0], coords[1])
                    if lon is not None and lat is not None:
                        station_coords[code] = [round(lon, 5), round(lat, 5)]
    return geometries, station_coords


def _detect_single_reading_spike(samples):
    """Detect an unconfirmed single-sample telemetry jump (e.g., +1.87 m in 18 min after flat readings)."""
    if len(samples) < 3:
        return None
    dt_min = (samples[-1][0] - samples[-2][0]) / 60.0
    delta = samples[-1][1] - samples[-2][1]
    prior_vals = [v for _, v in samples[:-1]]
    prior_span = max(prior_vals) - min(prior_vals)
    if 0 < dt_min <= 45.0 and abs(delta) >= 1.0 and prior_span <= 0.25:
        return {
            'delta_m': round(delta, 2),
            'dt_min': max(1, int(round(dt_min))),
            'baseline_m': round(samples[-2][1], 2),
        }
    return None


def _ols_slope_m_per_hr(samples):
    """Compute ordinary least-squares water-level slope (m/hr) from [(ts_sec, level_m), ...]."""
    if len(samples) < 2:
        return None
    span_hours = (samples[-1][0] - samples[0][0]) / 3600.0
    if span_hours < 0.35:
        return None
    t0 = samples[0][0]
    xs = [(t - t0) / 3600.0 for t, _ in samples]
    ys = [v for _, v in samples]
    mx = sum(xs) / len(xs)
    my = sum(ys) / len(ys)
    denom = sum((x - mx) ** 2 for x in xs)
    if denom <= 1e-6:
        return 0.0
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / denom
    # Clamp implausible telemetry jumps.
    if abs(slope) > 2.5:
        return None
    return max(-1.5, min(1.5, round(slope, 3)))


def _threshold_margin(level, thresholds):
    normal = thresholds.get('normal')
    alert = thresholds.get('alert')
    if level is None or alert is None:
        return None
    if normal is not None and alert > normal:
        return (level - normal) / (alert - normal)
    if level >= alert:
        return 1.0
    return None


def _next_threshold_eta(level, thresholds, slope):
    if level is None or slope is None or slope < 0.025:
        return None, None
    for name in ('alert', 'warning', 'danger'):
        limit = thresholds.get(name)
        if limit is not None and level < limit:
            eta = (limit - level) / slope
            if 0.05 <= eta <= 12.0:
                return name, round(eta, 1)
            return None, None
    return None, None


class FloodForecaster:
    """Computes cached 1-6h experimental flood risk forecasts from PostgreSQL JPS data + Open-Meteo."""

    def __init__(self, store, *, project_path=PROJECT_PATH, weather_fetcher=None):
        self.store = store
        self.geometries, self.project_station_coords = _load_project_geometries(project_path)
        self.weather_fetcher = weather_fetcher or self._fetch_open_meteo
        self.lock = threading.Lock()
        self._weather = None
        self._weather_fetched_mono = 0.0
        self._computed = {}
        self._computed_at = {}
        self._db_station_coords = {}
        self._db_coords_fetched_mono = 0.0

    def _fetch_open_meteo(self):
        districts = list(DISTRICT_CENTERS.keys())
        lats = ','.join(f'{DISTRICT_CENTERS[d][1]:.4f}' for d in districts)
        lons = ','.join(f'{DISTRICT_CENTERS[d][0]:.4f}' for d in districts)
        url = 'https://api.open-meteo.com/v1/forecast?' + urlencode({
            'latitude': lats,
            'longitude': lons,
            'hourly': 'precipitation,weather_code',
            'forecast_days': 2,
            'timezone': 'GMT',
            'cell_selection': 'nearest',
        })
        req = Request(url, headers={'User-Agent': 'SelangorMonitoringDashboard/2.0 (flood-forecast)'})
        with urlopen(req, context=TLS, timeout=12) as response:
            body = json.loads(response.read(512 * 1024))
        rows = body if isinstance(body, list) else [body]
        if len(rows) != len(districts):
            raise ValueError('Incomplete Open-Meteo batch response.')
        parsed = {'fetched_at': utc_now().isoformat(), 'districts': {}}
        for district, row in zip(districts, rows):
            hourly = row.get('hourly') or {}
            times = hourly.get('time') or []
            precip = hourly.get('precipitation') or []
            parsed['districts'][district] = [
                {'time_utc': t, 'mm': float(p) if p is not None else 0.0}
                for t, p in zip(times, precip)
            ]
        return parsed

    def _get_weather(self):
        now_mono = time.monotonic()
        with self.lock:
            if self._weather is not None and now_mono - self._weather_fetched_mono < WEATHER_CACHE_SECONDS:
                return self._weather
        try:
            fresh = self.weather_fetcher()
            with self.lock:
                self._weather = fresh
                self._weather_fetched_mono = time.monotonic()
            if self.store is not None:
                try:
                    self.store.save_feed_json('flood_forecast_weather', fresh, utc_now())
                except Exception:
                    pass
            return fresh
        except Exception:
            with self.lock:
                if self._weather is not None:
                    return self._weather
            if self.store is not None:
                try:
                    saved = self.store.feed_json('flood_forecast_weather')
                    if isinstance(saved, dict) and isinstance(saved.get('districts'), dict):
                        with self.lock:
                            self._weather = saved
                            self._weather_fetched_mono = time.monotonic() - (WEATHER_CACHE_SECONDS - 180)
                        return saved
                except Exception:
                    pass
            return {'fetched_at': None, 'districts': {}}

    @staticmethod
    def _rain_window_mm(weather, district, now_utc, horizon):
        hours = max(1, horizon)
        series = (weather.get('districts') or {}).get(district) or []
        if not series:
            return None
        floor = now_utc.replace(minute=0, second=0, microsecond=0)
        end = floor + timedelta(hours=hours)
        total = 0.0
        matched = 0
        for item in series:
            try:
                ts = datetime.fromisoformat(str(item['time_utc']).replace('Z', '+00:00'))
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=UTC)
            except ValueError:
                continue
            if floor <= ts < end:
                total += max(0.0, float(item.get('mm') or 0.0))
                matched += 1
        return round(total, 1) if matched else None

    def _build_forecast(self, horizon, now_utc=None):
        now_utc = now_utc or utc_now()
        now_myt = now_utc.astimezone(MYT)
        feeds = self.store.feeds() if self.store is not None else {}
        weather = self._get_weather()

        # 1. Fetch last 3.5 hours of water-level history in one query for rate-of-rise trends.
        series_by_code = defaultdict(list)
        if self.store is not None:
            try:
                rows = self.store.recent_water_series(now_utc - timedelta(hours=3, minutes=30), now_utc)
                for row in rows:
                    val = number(row.get('water_level'))
                    obs = row.get('observed_at')
                    if val is not None and obs is not None:
                        series_by_code[row['code']].append((obs.timestamp(), val))
            except Exception:
                pass

        # 2. Gather current rainfall by district.
        rain_today_by_district = defaultdict(list)
        rain_hour_by_district = defaultdict(list)
        for row in station_snapshot(feeds, 'rain'):
            dist = station_district(row.get('districtName'))
            if not dist:
                continue
            rec = snapshot_record(row, 'rain', now_utc)
            if rec['freshness'] != 'current':
                continue
            if rec['rain_since_midnight_mm'] is not None:
                rain_today_by_district[dist].append(rec['rain_since_midnight_mm'])
            if rec['rain_last_hour_mm'] is not None:
                rain_hour_by_district[dist].append(rec['rain_last_hour_mm'])

        # 3. Evaluate every current JPS water-level station (with coordinate fallback from alerts, DB, and project file).
        known_coords = dict(self.project_station_coords)
        now_mono = time.monotonic()
        if self.store is not None and (not self._db_station_coords or now_mono - self._db_coords_fetched_mono > 600):
            try:
                self._db_station_coords = self.store.water_station_coordinates()
                self._db_coords_fetched_mono = now_mono
            except Exception:
                pass
        known_coords.update(self._db_station_coords)
        for row in (feeds.get('alerts') or {}).get('payload', []):
            c = station_code(row).upper()
            lon, lat = point(row.get('longitude'), row.get('latitude'))
            if c and lon is not None and lat is not None:
                known_coords[c] = [round(lon, 5), round(lat, 5)]

        latest_water = {}
        for row in station_snapshot(feeds, 'water'):
            dist = station_district(row.get('districtName'))
            code = station_code(row)
            if not dist or not code:
                continue
            rec = snapshot_record(row, 'water', now_utc)
            rec['district'] = dist
            lon, lat = point(row.get('longitude'), row.get('latitude'))
            rec['coordinates'] = (
                [round(lon, 5), round(lat, 5)] if (lon is not None and lat is not None)
                else known_coords.get(code.upper())
            )
            prior = latest_water.get(code.upper())
            if prior is None or (rec['observed_at_myt'] and (not prior['observed_at_myt'] or rec['observed_at_myt'] > prior['observed_at_myt'])):
                latest_water[code.upper()] = rec

        forecast_rain_by_district = {
            dist: self._rain_window_mm(weather, dist, now_utc, horizon)
            for dist in DISTRICT_CENTERS
        }

        stations_out = []
        stations_by_district = defaultdict(list)
        for code_upper, rec in latest_water.items():
            if rec['freshness'] != 'current' or rec['water_level_m'] is None:
                continue
            dist = rec['district']
            level = rec['water_level_m']
            thresholds = rec['thresholds_m']
            cat = rec['category'] or 'normal'
            station_samples = series_by_code.get(code_upper, [])
            spike = _detect_single_reading_spike(station_samples)
            slope = None if spike else _ols_slope_m_per_hr(station_samples)
            rain_h = forecast_rain_by_district.get(dist)
            rain_h_val = rain_h if rain_h is not None else 0.0
            dist_today_max = max(rain_today_by_district.get(dist, [0.0]))
            dist_hour_max = max(rain_hour_by_district.get(dist, [0.0]))
            margin = None if spike else _threshold_margin(level, thresholds)

            if spike:
                proj_level = spike['baseline_m']
                risk = 'Low'
                next_thresh, eta_hrs = None, None
                eta_text = 'Awaiting second consecutive reading to confirm'
                trend_text = f"Unconfirmed {spike['delta_m']:+.2f} m jump in {spike['dt_min']}m (prev {spike['baseline_m']:.2f} m)"
            else:
                # Conservative projected water level at +horizon hours.
                effective_hours = min(float(horizon), 4.0) * 0.85 if horizon > 0 else 0.0
                trend_lift = max(0.0, slope or 0.0) * effective_hours
                span = (thresholds['alert'] - thresholds['normal']) if (thresholds.get('alert') is not None and thresholds.get('normal') is not None and thresholds['alert'] > thresholds['normal']) else None
                rain_lift = 0.0
                if horizon > 0 and span is not None and rain_h_val >= 5.0:
                    rain_lift = min(0.35 * span, (rain_h_val / 45.0) * 0.35 * span)
                proj_level = round(level + trend_lift + rain_lift, 2)

                def _crosses(name):
                    limit = thresholds.get(name)
                    return limit is not None and proj_level >= limit

                # Determine experimental risk tier.
                if (cat == 'danger'
                        or (horizon > 0 and _crosses('danger'))
                        or (cat == 'warning' and ((slope is not None and slope >= 0.12) or (horizon > 0 and rain_h_val >= 20.0)))):
                    risk = 'Critical'
                elif (cat == 'warning'
                        or (horizon > 0 and _crosses('warning'))
                        or (cat == 'alert' and ((slope is not None and slope >= 0.05) or (horizon > 0 and rain_h_val >= 12.0)))
                        or (margin is not None and margin >= 0.85 and horizon > 0 and rain_h_val >= 18.0)):
                    risk = 'High'
                elif (cat == 'alert'
                        or (horizon > 0 and _crosses('alert'))
                        or (slope is not None and slope >= 0.08 and (rain_h_val >= 6.0 or dist_hour_max >= 10.0))
                        or (margin is not None and margin >= 0.72 and horizon > 0 and rain_h_val >= 12.0)):
                    risk = 'Elevated'
                else:
                    risk = 'Low'

                next_thresh, eta_hrs = _next_threshold_eta(level, thresholds, slope)
                if cat in ('alert', 'warning', 'danger'):
                    eta_text = f'Currently at {cat.title()}' + (f' · {next_thresh.title()} in ~{eta_hrs}h' if next_thresh and eta_hrs else '')
                elif next_thresh and eta_hrs:
                    eta_text = f'{next_thresh.title()} in ~{eta_hrs} hrs'
                else:
                    eta_text = 'No threshold crossing projected'

                if slope is None:
                    trend_text = 'Insufficient 3h samples'
                elif slope >= 0.02:
                    trend_text = f'Rising +{slope:.2f} m/hr'
                elif slope <= -0.02:
                    trend_text = f'Falling {slope:.2f} m/hr'
                else:
                    trend_text = f'Steady ({slope:+.2f} m/hr)'

            item = {
                'station_code': rec['station_code'],
                'station_name': rec['station_name'] or rec['station_code'],
                'district': dist.title(),
                'district_key': dist,
                'coordinates': rec['coordinates'],
                'risk_level': risk,
                'risk_rank': RISK_ORDER[risk],
                'current_category': 'normal' if spike else cat,
                'sensor_spike': spike,
                'water_level_m': round(level, 2),
                'projected_level_m': proj_level,
                'slope_m_hr': slope,
                'trend_text': trend_text,
                'eta_text': eta_text,
                'next_threshold': next_thresh,
                'eta_hours': eta_hrs,
                'thresholds_m': thresholds,
                'forecast_rain_mm': rain_h,
                'district_today_max_mm': round(dist_today_max, 1),
                'observed_at_myt': rec['observed_at_myt'].strftime('%d %b %Y, %H:%M MYT') if rec['observed_at_myt'] else 'Unknown',
            }
            stations_out.append(item)
            stations_by_district[dist].append(item)

        # Deduplicate co-located legacy/(F2) stations when ranking.
        stations_out.sort(key=lambda s: (s['risk_rank'], SEVERITY.get(s['current_category'], 0), s['slope_m_hr'] or -9.0), reverse=True)
        dedup_stations = []
        seen_coords = []
        for st in stations_out:
            coords = st['coordinates']
            if coords and any(abs(coords[0] - c[0]) < 0.002 and abs(coords[1] - c[1]) < 0.002 for c in seen_coords):
                continue
            if coords:
                seen_coords.append(coords)
            dedup_stations.append(st)

        # 4. Aggregate district-level flood risk across all 11 districts.
        districts_out = []
        for dist in DISTRICT_CENTERS:
            dist_stations = stations_by_district.get(dist, [])
            rain_h = forecast_rain_by_district.get(dist)
            rain_h_val = rain_h if rain_h is not None else 0.0
            today_vals = rain_today_by_district.get(dist, [])
            today_max = round(max(today_vals), 1) if today_vals else 0.0
            today_avg = round(sum(today_vals) / len(today_vals), 1) if today_vals else 0.0
            hour_max = round(max(rain_hour_by_district.get(dist, [0.0])), 1)

            top_station = max(dist_stations, key=lambda s: (s['risk_rank'], s['slope_m_hr'] or -9.0)) if dist_stations else None
            fastest_rising = max(
                (s for s in dist_stations if (s['slope_m_hr'] or 0.0) >= 0.03),
                key=lambda s: s['slope_m_hr'],
                default=None,
            )
            station_risk = top_station['risk_level'] if top_station else 'Low'

            # Urban flash-flood rain override for predicted heavy rain + wet ground.
            rain_risk = 'Low'
            if horizon > 0:
                if rain_h_val >= 35.0 or (rain_h_val >= 25.0 and today_max >= 40.0):
                    rain_risk = 'High'
                elif rain_h_val >= 18.0 or (rain_h_val >= 12.0 and today_max >= 30.0) or (hour_max >= 20.0 and rain_h_val >= 8.0):
                    rain_risk = 'Elevated'
            elif hour_max >= 25.0:
                rain_risk = 'Elevated'

            risk = station_risk if RISK_ORDER[station_risk] >= RISK_ORDER[rain_risk] else rain_risk
            active_counts = {
                'danger': sum(1 for s in dist_stations if s['current_category'] == 'danger'),
                'warning': sum(1 for s in dist_stations if s['current_category'] == 'warning'),
                'alert': sum(1 for s in dist_stations if s['current_category'] == 'alert'),
            }

            drivers = []
            if active_counts['danger']:
                drivers.append(f"{active_counts['danger']} gauge(s) at Danger")
            if active_counts['warning']:
                drivers.append(f"{active_counts['warning']} gauge(s) at Warning")
            if active_counts['alert']:
                drivers.append(f"{active_counts['alert']} gauge(s) at Alert")
            if fastest_rising:
                drivers.append(f"{fastest_rising['station_name']} rising +{fastest_rising['slope_m_hr']:.2f} m/hr")
            if rain_h is not None and rain_h >= 5.0:
                drivers.append(f"{rain_h:.1f} mm rain forecast ({horizon_label(horizon)})")
            if today_max >= 25.0:
                drivers.append(f"up to {today_max:.1f} mm fallen today")
            if not drivers:
                drivers.append('River gauges normal and light/no heavy rain forecast')

            districts_out.append({
                'district': dist.title(),
                'district_key': dist,
                'risk_level': risk,
                'risk_rank': RISK_ORDER[risk],
                'drivers': '; '.join(drivers),
                'active_gauges': active_counts,
                'monitored_water_gauges': len(dist_stations),
                'top_station': top_station,
                'fastest_rising': fastest_rising,
                'forecast_rain_mm': rain_h,
                'today_rain_max_mm': today_max,
                'today_rain_avg_mm': today_avg,
                'hour_rain_max_mm': hour_max,
            })

        districts_out.sort(key=lambda d: (d['risk_rank'], d['forecast_rain_mm'] or 0.0, d['today_rain_max_mm']), reverse=True)
        return {
            'horizon_hours': horizon,
            'horizon_label': horizon_label(horizon),
            'updated_myt': now_myt.strftime('%d %b %Y, %H:%M MYT'),
            'weather_fetched_at': weather.get('fetched_at'),
            'disclaimer': DISCLAIMER,
            'districts': districts_out,
            'stations': dedup_stations,
        }

    def compute(self, horizon=3):
        h = normalize_horizon(horizon)
        now_mono = time.monotonic()
        with self.lock:
            if h in self._computed and now_mono - self._computed_at.get(h, 0.0) < SNAPSHOT_CACHE_SECONDS:
                return self._computed[h]
        result = self._build_forecast(h)
        with self.lock:
            self._computed[h] = result
            self._computed_at[h] = time.monotonic()
        return result

    def districts_geojson(self, horizon=3):
        data = self.compute(horizon)
        h = data['horizon_hours']
        features = []
        for item in data['districts']:
            geom = self.geometries.get(item['district_key'])
            if not geom:
                continue
            style = RISK_STYLES[item['risk_level']]
            ac = item['active_gauges']
            alerts_summary = (
                f"{ac['danger']} Danger · {ac['warning']} Warning · {ac['alert']} Alert"
                if any(ac.values()) else f"0 active alerts ({item['monitored_water_gauges']} live gauges normal)"
            )
            rising = item['fastest_rising']
            rising_text = f"{rising['station_name']} (+{rising['slope_m_hr']:.2f} m/hr)" if rising else 'None rising rapidly'
            rain_label = f"{item['forecast_rain_mm']:.1f} mm (Open-Meteo)" if item['forecast_rain_mm'] is not None else 'Unavailable'
            props = {
                'Location': f"{item['district']} · Flood Risk Forecast",
                'District': item['district'],
                'Outlook horizon': data['horizon_label'],
                'Risk level': f"{item['risk_level']} (Experimental)",
                'Risk drivers': item['drivers'],
                'Active JPS river alerts': alerts_summary,
                'Fastest rising gauge': rising_text,
                'Forecast rain': rain_label,
                'Today rainfall (max / avg)': f"{item['today_rain_max_mm']:.1f} mm / {item['today_rain_avg_mm']:.1f} mm",
                'Updated (MYT)': data['updated_myt'],
                'Disclaimer': data['disclaimer'],
                'fill': style['fill'],
                'fill-opacity': style['fill-opacity'],
                'stroke': style['stroke'],
                'stroke-opacity': style['stroke-opacity'],
                'stroke-width': style['stroke-width'],
            }
            features.append({
                'type': 'Feature',
                'id': 'forecast-dist-' + hashlib.sha256(item['district_key'].encode()).hexdigest()[:12],
                'geometry': geom,
                'properties': props,
            })
        return {'type': 'FeatureCollection', 'features': features}

    def stations_geojson(self, horizon=3):
        data = self.compute(horizon)
        h = data['horizon_hours']
        features = []
        for st in data['stations']:
            if not st['coordinates']:
                continue
            is_notable = st['risk_rank'] >= 1 or (st['slope_m_hr'] is not None and st['slope_m_hr'] >= 0.05) or bool(st.get('sensor_spike'))
            if not is_notable:
                continue
            style = RISK_STYLES[st['risk_level']]
            th = st['thresholds_m']
            th_parts = [f"{k.title()} {th[k]:.2f}m" for k in ('alert', 'warning', 'danger') if th.get(k) is not None]
            rain_label = f"{st['forecast_rain_mm']:.1f} mm (Open-Meteo)" if st['forecast_rain_mm'] is not None else 'Unavailable'
            risk_label = (
                'Low (Unconfirmed sensor jump)' if st.get('sensor_spike')
                else f"{st['risk_level']} (Experimental)"
            )
            props = {
                'Location': f"{st['station_name']} · {st['district']}",
                'Station code': st['station_code'],
                'District': st['district'],
                'Outlook horizon': data['horizon_label'],
                'Risk level': risk_label,
                'Current level': f"{st['water_level_m']:.2f} m ({st['trend_text']})",
                'Projected level': f"{st['projected_level_m']:.2f} m ({data['horizon_label']})",
                'Est. threshold ETA': st['eta_text'],
                'Forecast rain': rain_label,
                'Today rainfall (district max)': f"{st['district_today_max_mm']:.1f} mm",
                'Thresholds': ' · '.join(th_parts) if th_parts else 'Not published',
                'Observed (MYT)': st['observed_at_myt'],
                'Disclaimer': data['disclaimer'],
                'marker-color': style['pin'],
                'fill': style['pin'],
                'stroke': style['pin-stroke'],
            }
            features.append({
                'type': 'Feature',
                'id': 'forecast-st-' + hashlib.sha256(st['station_code'].encode()).hexdigest()[:12],
                'geometry': {'type': 'Point', 'coordinates': st['coordinates']},
                'properties': props,
            })
        return {'type': 'FeatureCollection', 'features': features}

    def api_summary(self, horizon=3, district=None):
        data = self.compute(horizon)
        target = station_district(district) if district else None
        districts = [d for d in data['districts'] if not target or d['district_key'] == target]
        stations = [
            s for s in data['stations']
            if (not target or s['district_key'] == target)
            and (s['risk_rank'] >= 1 or (s['slope_m_hr'] is not None and s['slope_m_hr'] >= 0.04))
        ][:12]
        district_token = target.replace(' ', '_') if target else 'ALL'
        return {
            'horizon_hours': data['horizon_hours'],
            'horizon_label': data['horizon_label'],
            'updated_myt': data['updated_myt'],
            'disclaimer': data['disclaimer'],
            'districts': [
                {
                    'district': d['district'],
                    'risk_level': d['risk_level'],
                    'drivers': d['drivers'],
                    'active_gauges': d['active_gauges'],
                    'forecast_rain_mm': d['forecast_rain_mm'],
                    'today_rain_max_mm': d['today_rain_max_mm'],
                    'fastest_rising_gauge': (
                        f"{d['fastest_rising']['station_name']} ({d['fastest_rising']['station_code']}, +{d['fastest_rising']['slope_m_hr']:.2f} m/hr)"
                        if d['fastest_rising'] else None
                    ),
                }
                for d in districts
            ],
            'at_risk_or_rising_stations': [
                {
                    'station_code': s['station_code'],
                    'station_name': s['station_name'],
                    'district': s['district'],
                    'risk_level': s['risk_level'],
                    'current_category': s['current_category'],
                    'water_level_m': s['water_level_m'],
                    'projected_level_m': s['projected_level_m'],
                    'trend': s['trend_text'],
                    'eta': s['eta_text'],
                    'forecast_rain_mm': s['forecast_rain_mm'],
                    'observed_at_myt': s['observed_at_myt'],
                }
                for s in stations
            ],
            'map_action': f"[[viz:flood_forecast:{data['horizon_hours']}:{district_token}]]",
        }
