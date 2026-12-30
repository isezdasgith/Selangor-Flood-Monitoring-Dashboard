"""Hybrid 1-6h Selangor flood risk nowcast: 100% live JPS telemetry (QC/MFD + IDW local rain + 7d API + Pooled ML).

Methodological foundations:
- Nevo et al. (2022): Operational data validation + stage delta forecasting
- Snieder, Alobaidi & Khan (2025): Minimum Flood Duration (MFD) + calibrated threshold-exceedance classification
- Munoz et al. (2021): Regularized linear/logistic multi-state warning stability on short archives
- Asri & Mahmud (2025): 7-day exponentially decayed Antecedent Precipitation Index (API) & local rainfall-runoff
- NAHRIM / Selangor coastal hydrology: Low-elevation estuarine/tidal backwater flagging
"""

from collections import defaultdict
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import threading
import time

from flood_ml import PooledFloodML, compute_api_7d, idw_nearest_rain, is_coastal_gauge
from monitoring_queries import SEVERITY, number, snapshot_record
from monitoring_store import MYT, point, station_code, station_district, station_snapshot, utc_now
from selangor_dem import SelangorDEM, rings_to_geojson_geometry
from tide_service import TideService


ROOT = Path(__file__).resolve().parent
PROJECT_PATH = ROOT.parent / 'SelangorMonitoring.geolibre'
UTC = timezone.utc
VALID_HORIZONS = (0, 1, 3, 6)
SNAPSHOT_CACHE_SECONDS = 45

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
DRY_TIDAL_STYLE = {
    'fill': '#0284c7', 'fill-opacity': 0.30, 'stroke': '#38bdf8',
    'stroke-opacity': 0.85, 'stroke-width': 1.8, 'pin': '#0ea5e9', 'pin-stroke': '#082f49',
}
DRY_TIDAL_RAMP = (
    (1.00, '#7dd3fc', 0.08),
    (0.75, '#38bdf8', 0.13),
    (0.50, '#0ea5e9', 0.19),
    (0.28, '#0284c7', 0.26),
)


def _is_dry_tidal_alert(st):
    """True when a coastal/tidal gauge is elevated purely by ocean high tide with dry local weather."""
    if not (st.get('is_tidal') or st.get('coastal')):
        return False
    if str(st.get('station_code') or '').startswith('DEMO-'):
        return False
    if st.get('sensor_spike'):
        return False
    if float(st.get('rain_3h_mm') or 0.0) >= 5.0:
        return False
    if int(st.get('flash_flood_prob_pct') or 0) >= 15:
        return False
    if float(st.get('future_rain_lift_m') or 0.0) > 0.01:
        return False
    if float(st.get('upstream_lift_m') or 0.0) > 0.01:
        return False
    return True


def _dry_tidal_risk_label(st):
    cat = str(st.get('current_category') or '').lower()
    if cat == 'danger' or st.get('risk_level') == 'Critical':
        lvl = 'JPS Danger level'
    elif cat == 'warning' or st.get('risk_level') == 'High':
        lvl = 'JPS Warning level'
    else:
        lvl = 'JPS Alert level'
    return f'Ocean High Tide · {lvl} (Dry — not rain flooding)'

GRADIENT_RAMPS = {
    'Critical': (
        (1.00, '#38bdf8', 0.11),
        (0.80, '#facc15', 0.16),
        (0.60, '#fb923c', 0.22),
        (0.40, '#ef4444', 0.28),
        (0.22, '#dc2626', 0.38),
    ),
    'High': (
        (1.00, '#38bdf8', 0.10),
        (0.80, '#fde047', 0.15),
        (0.60, '#fb923c', 0.21),
        (0.40, '#f97316', 0.27),
        (0.22, '#ea580c', 0.35),
    ),
    'Elevated': (
        (1.00, '#2dd4bf', 0.09),
        (0.80, '#a3e635', 0.14),
        (0.60, '#fde047', 0.19),
        (0.40, '#facc15', 0.25),
        (0.22, '#eab308', 0.32),
    ),
    'Low': (
        (1.00, '#0d9488', 0.08),
        (0.58, '#14b8a6', 0.14),
        (0.28, '#2dd4bf', 0.20),
    ),
}

DISCLAIMER = 'Experimental early-warning estimate (live JPS sensors + local ML + 30m ESA Copernicus DEM terrain spread). Always follow official JPS & METMalaysia alerts.'


def normalize_horizon(raw):
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return 3
    return value if value in VALID_HORIZONS else min(VALID_HORIZONS, key=lambda h: abs(h - value))


def horizon_label(horizon):
    return 'Now (current)' if horizon == 0 else f'Next +{horizon}h'


def _api_wetness_label(api_mm):
    if api_mm is None:
        return 'Unavailable'
    if api_mm >= 100.0:
        return f'{api_mm:.1f} mm (Saturated)'
    if api_mm >= 55.0:
        return f'{api_mm:.1f} mm (Wet)'
    if api_mm >= 20.0:
        return f'{api_mm:.1f} mm (Moist)'
    return f'{api_mm:.1f} mm (Dry)'


def _load_project_geometries(project_path=PROJECT_PATH):
    try:
        proj = json.loads(Path(project_path).read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return {}, {}, []
    geometries = {}
    station_coords = {}
    river_segments = []
    for layer in proj.get('layers', []):
        lid = layer.get('id')
        if lid == 'selangor-district-boundaries' and not geometries:
            for feat in (layer.get('geojson') or {}).get('features', []):
                name = station_district((feat.get('properties') or {}).get('District'))
                if name and feat.get('geometry'):
                    geometries[name] = feat['geometry']
        elif lid == 'selangor-jps-rivers':
            for feat in (layer.get('geojson') or {}).get('features', []):
                geom = feat.get('geometry') or {}
                gtype = geom.get('type')
                lines = [geom.get('coordinates') or []] if gtype == 'LineString' else (
                    geom.get('coordinates') or [] if gtype == 'MultiLineString' else []
                )
                for line in lines:
                    if len(line) < 2:
                        continue
                    step = max(1, len(line) // 6)
                    for idx in range(0, len(line) - 1, step):
                        p1 = line[idx]
                        p2 = line[min(len(line) - 1, idx + step)]
                        dx = p2[0] - p1[0]
                        dy = p2[1] - p1[1]
                        if dx * dx + dy * dy < 1e-8:
                            continue
                        river_segments.append(((p1[0] + p2[0]) * 0.5, (p1[1] + p2[1]) * 0.5, math.atan2(dy, dx)))
        elif lid in ('selangor-jps-water', 'selangor-jps-alerts', 'selangor-jps-rain'):
            for feat in (layer.get('geojson') or {}).get('features', []):
                props = feat.get('properties') or {}
                code = str(props.get('Station code') or '').strip().upper()
                coords = (feat.get('geometry') or {}).get('coordinates')
                if code and isinstance(coords, list) and len(coords) == 2 and code not in station_coords:
                    lon, lat = point(coords[0], coords[1])
                    if lon is not None and lat is not None:
                        station_coords[code] = [round(lon, 5), round(lat, 5)]
    return geometries, station_coords, river_segments


def _nearest_river_angle(lon, lat, river_segments, max_km=2.5):
    """Find local river channel bearing (radians) near a gauge so gradients align with the river."""
    if not river_segments:
        return None
    cos_lat = math.cos(math.radians(lat))
    best_d2 = max_km * max_km
    best_angle = None
    for rx, ry, ang in river_segments:
        dx = (rx - lon) * 111.32 * cos_lat
        dy = (ry - lat) * 110.57
        d2 = dx * dx + dy * dy
        if d2 < best_d2:
            best_d2 = d2
            best_angle = ang
    return best_angle


def _compute_flash_flood_prob(local_1h, local_3h, slope_1h, slope_3h, accel, api_7d, s_norm, horizon):
    """Rain-driven rapid flash-flood probability (0-99%), distinct from dry coastal high tides."""
    r1 = max(0.0, float(local_1h or 0.0))
    r3 = max(0.0, float(local_3h or 0.0))
    sl = max(0.0, float(slope_1h if slope_1h is not None else (slope_3h or 0.0)))
    ac = max(0.0, float(accel or 0.0))
    api = max(0.0, float(api_7d or 0.0))
    sn = max(0.0, min(1.5, float(s_norm or 0.0)))

    # Without active local rainfall, rapid river rise is tidal/upstream routing rather than local flash flood.
    if r1 < 2.0 and r3 < 5.0:
        base = min(7, max(1, int(round(1.0 + r1 * 1.5 + r3 * 0.5 + sl * 4.0))))
        return base, f'{base}% (Low — no active local storm)'

    wet_mult = 1.32 if api >= 90.0 else (1.16 if api >= 45.0 else 1.0)
    rain_score = (r1 / 22.0) * 1.35 + (r3 / 42.0) * 0.95
    surge_score = (sl / 0.22) * 1.05 + (ac / 0.15) * 0.45 + sn * 0.55
    horizon_boost = 0.15 if horizon >= 3 else 0.0
    z = -2.35 + (rain_score + surge_score) * wet_mult + horizon_boost
    prob = int(round(100.0 / (1.0 + math.exp(-max(-10.0, min(10.0, z))))))
    prob = max(2, min(98, prob))
    if prob >= 75:
        lbl = 'Very high — intense rain + rapid surge'
    elif prob >= 50:
        lbl = 'High — heavy rain driving fast rise'
    elif prob >= 25:
        lbl = 'Moderate — active rain in catchment'
    else:
        lbl = 'Low — light rain so far'
    return prob, f'{prob}% ({lbl})'


def _hydraulic_spread_km(risk_level, proj_level, thresholds, slope_m_hr, coastal, flash_prob):
    """Estimate outer Gaussian spread radius (km) from excess river stage (sqrt scaling) & floodplain flatness."""
    alert = thresholds.get('alert')
    normal = thresholds.get('normal')
    danger = thresholds.get('danger')
    if alert is not None and proj_level is not None:
        base = normal if (normal is not None and normal < alert) else alert - 1.0
        top = danger if (danger is not None and danger > alert) else alert + max(0.5, alert - base)
        span = max(0.4, top - base)
        excess = max(0.0, (proj_level - alert) / span)
    else:
        excess = 0.0
    momentum = 0.25 * max(0.0, float(slope_m_hr or 0.0))
    rain_push = 0.35 * max(0.0, (flash_prob - 25.0) / 75.0)
    terrain_flatness = 1.42 if coastal else 0.88
    raw = (1.55 + 2.75 * math.sqrt(max(0.0, excess + momentum + rain_push))) * terrain_flatness
    bounds = {
        'Critical': (4.4, 7.2),
        'High': (3.2, 5.6),
        'Elevated': (2.3, 4.1),
        'Low': (1.4, 2.2),
    }
    lo, hi = bounds.get(risk_level, (1.4, 2.2))
    return round(max(lo, min(hi, raw)), 1)


def _gaussian_ellipse_polygon(lon, lat, radius_km, angle_rad=None, steps=36):
    """Build a smooth GeoJSON Polygon ellipse oriented along the river channel (anisotropic Gaussian contour)."""
    along = radius_km * (1.42 if angle_rad is not None else 1.0)
    across = radius_km * (0.82 if angle_rad is not None else 1.0)
    ang = angle_rad or 0.0
    ca, sa = math.cos(ang), math.sin(ang)
    cos_lat = max(0.2, math.cos(math.radians(lat)))
    ring = []
    for i in range(steps):
        t = (2.0 * math.pi * i) / steps
        lx = along * math.cos(t)
        ly = across * math.sin(t)
        rx = lx * ca - ly * sa
        ry = lx * sa + ly * ca
        plon = round(lon + rx / (111.32 * cos_lat), 5)
        plat = round(lat + ry / 110.57, 5)
        ring.append([plon, plat])
    ring.append(ring[0])
    return {'type': 'Polygon', 'coordinates': [ring]}


RISING_WATCH_FAST_SLOPE = 0.12        # m/hr (12 cm/hr): genuine surge even on a low river
RISING_WATCH_NEAR_ALERT_SLOPE = 0.06  # m/hr (6 cm/hr): steady climb when already >= 60% of the way to Alert
RISING_WATCH_NEAR_ALERT_FRAC = 0.60


def _fraction_to_alert(st):
    """Return how far (0.0..1.0+) a gauge sits between its Normal baseline and official Alert limit."""
    th = st.get('thresholds_m') or {}
    alert = th.get('alert')
    lvl = st.get('water_level_m')
    if alert is None or lvl is None:
        return None
    normal = th.get('normal')
    if normal is not None and normal < alert:
        base = normal
    else:
        danger = th.get('danger')
        span = (danger - alert) if (danger is not None and danger > alert) else 1.5
        base = alert - max(1.0, span)
    denom = alert - base
    if denom <= 0.05:
        return 1.0 if lvl >= alert else 0.0
    return (lvl - base) / denom


def _is_notable_watch_station(st, include_spikes=False):
    """Adaptive visibility filter: always show Elevated+, or Low gauges with a real non-tidal surge / high-water climb."""
    if st.get('risk_rank', 0) >= 1:
        return True
    if include_spikes and st.get('sensor_spike'):
        return True
    # For empirically tidal gauges below Alert, use the non-tidal (rain/surge) slope so normal dry tides don't clutter the map.
    slope = st.get('non_tidal_slope_m_hr') if st.get('is_tidal') else st.get('slope_m_hr')
    if slope is None:
        return False
    if slope >= RISING_WATCH_FAST_SLOPE:
        return True
    if slope >= RISING_WATCH_NEAR_ALERT_SLOPE:
        frac = _fraction_to_alert(st)
        if frac is not None and frac >= RISING_WATCH_NEAR_ALERT_FRAC:
            return True
    return False


def _jps_rain_intensity_label(mm_hr):
    """Official Public InfoBanjir / JPS Selangor hourly rainfall intensity scale."""
    v = float(mm_hr or 0.0)
    if v <= 0.0:
        return 'No rain'
    if v <= 10.0:
        return 'Light (JPS 1–10 mm/h)'
    if v <= 30.0:
        return 'Moderate (JPS 11–30 mm/h)'
    if v <= 60.0:
        return 'Heavy (JPS 31–60 mm/h)'
    return 'Very Heavy (JPS >60 mm/h)'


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


def _mfd_confirmed(samples, threshold_val):
    """Minimum Flood Duration (Snieder et al., 2025): confirm >=2 consecutive readings at/above threshold."""
    if threshold_val is None or len(samples) < 2:
        return None
    return samples[-1][1] >= threshold_val and samples[-2][1] >= threshold_val


def _ols_slope_m_per_hr(samples):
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
    if abs(slope) > 2.5:
        return None
    return max(-1.5, min(1.5, round(slope, 3)))


def _recent_1h_slope(samples):
    if len(samples) < 2:
        return None
    cutoff = samples[-1][0] - 4500.0  # last ~75 min
    recent = [s for s in samples if s[0] >= cutoff]
    if len(recent) < 2:
        return None
    return _ols_slope_m_per_hr(recent)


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


def _normalized_stage_nd(level, thresholds):
    normal = thresholds.get('normal')
    alert = thresholds.get('alert')
    danger = thresholds.get('danger')
    if level is None or alert is None:
        return None
    base = normal if (normal is not None and normal < alert) else alert - 1.0
    top = danger if (danger is not None and danger > alert) else alert + max(0.5, alert - base)
    return round(max(-1.5, min(2.5, (level - base) / max(0.5, top - base))), 3)


def _infer_selangor_basin(station_name, district_key, coords):
    """Map a Selangor JPS river gauge to its primary hydrological river basin for upstream->downstream linking."""
    nm = str(station_name or '').upper()
    dk = str(district_key or '').upper()
    lat = coords[1] if coords and len(coords) >= 2 else None

    if any(k in nm for k in ('BULOH', 'PAYA JARAS', 'SAUJANA AMAN', 'SASARAN')):
        return 'BULOH'
    if any(k in nm for k in ('KLANG', 'GOMBAK', 'BATU', 'BUNUS', 'KERAYONG', 'KEROH', 'TOBA', 'DAMANSARA', 'PENCHALA', 'AMPANG', 'SRI MUDA', 'TTDI', 'T.T.D.I', 'USJ', 'PUCHONG', 'SUBANG')):
        return 'KLANG'
    if any(k in nm for k in ('LANGAT', 'SEMENYIH', 'LUI', 'RINCHING', 'BERANANG', 'KAJANG', 'PANGSUN', 'BANTING', 'DENGKIL', 'BANGI', 'BALAK')):
        return 'LANGAT'
    if any(k in nm for k in ('SELANGOR', 'BATANG KALI', 'SERENDAH', 'ULU YAM', 'KERLING', 'AMPANG PECAH', 'RANTAU PANJANG', 'TELUK PENYAMUN', 'RASA', 'KUALA KUBU')):
        return 'SELANGOR'
    if any(k in nm for k in ('BERNAM', 'AIR TAWAR', 'SG. BESAR', 'SG BESAR', 'SABAK', 'PARIT', 'TEBOK')):
        return 'BERNAM'
    if any(k in nm for k in ('SEPANG', 'PELEK')):
        return 'SEPANG'

    if dk in ('GOMBAK', 'KUALA LUMPUR', 'PETALING', 'KLANG'):
        return 'KLANG'
    if dk in ('HULU LANGAT', 'PUTRAJAYA', 'KUALA LANGAT'):
        return 'LANGAT'
    if dk == 'HULU SELANGOR':
        return 'BERNAM' if (lat is not None and lat >= 3.66) else 'SELANGOR'
    if dk == 'KUALA SELANGOR':
        return 'SELANGOR'
    if dk == 'SABAK BERNAM':
        return 'BERNAM'
    if dk == 'SEPANG':
        return 'SEPANG' if (lat is not None and lat < 2.84) else 'LANGAT'
    return dk or 'OTHER'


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
    """Computes cached 1-6h hybrid flood risk forecasts from live PostGIS JPS telemetry + IDW/API + Pooled ML + Storm Watch + upstream river linking."""

    def __init__(self, store, *, project_path=PROJECT_PATH, storm_watch=None, tide_service=None):
        self.store = store
        self.storm_watch = storm_watch
        self.tide = tide_service or TideService(auto_fetch=True)
        self.geometries, self.project_station_coords, self.river_segments = _load_project_geometries(project_path)
        self.ml = PooledFloodML()
        self.dem = SelangorDEM()
        self.lock = threading.Lock()
        self._computed = {}
        self._computed_at = {}
        self._db_station_coords = {}
        self._db_coords_fetched_mono = 0.0
        self._stuck_sensors = {}
        self._stuck_checked_mono = 0.0

    def _detect_stuck_sensors(self, now_utc):
        """WMO / Nevo et al. (2022) flatline QC: flag sensors stuck within <= 1 cm across >= 18h (>= 8 readings)."""
        now_mono = time.monotonic()
        if self.store is None:
            return {}
        if now_mono - self._stuck_checked_mono < 600.0 and self._stuck_checked_mono > 0.0:
            return self._stuck_sensors
        # Look back 7 days so frozen sensors stay caught even right after a weekend PC restart.
        since = now_utc - timedelta(days=7)
        stuck = {}
        try:
            with self.store.connect() as db:
                rows = db.execute('''
                    SELECT UPPER(station_code) AS code,
                           COUNT(*) AS n,
                           EXTRACT(EPOCH FROM (MAX(observed_at) - MIN(observed_at))) / 3600.0 AS span_h,
                           MIN((payload->>'waterLevel')::double precision) AS min_v,
                           MAX((payload->>'waterLevel')::double precision) AS max_v
                    FROM selangor_monitoring.jps_records
                    WHERE feed IN ('water', 'territories-water')
                      AND observed_at >= %s AND observed_at <= %s
                      AND payload->>'waterLevel' ~ '^-?[0-9]+(\\.[0-9]+)?$'
                      AND (payload->>'waterLevel')::double precision > -900
                    GROUP BY UPPER(station_code)
                    HAVING COUNT(*) >= 8
                       AND EXTRACT(EPOCH FROM (MAX(observed_at) - MIN(observed_at))) >= 18 * 3600
                       AND (MAX((payload->>'waterLevel')::double precision) - MIN((payload->>'waterLevel')::double precision)) <= 0.01
                ''', (since, now_utc)).fetchall()
            for r in rows:
                stuck[r['code']] = {
                    'readings': int(r['n']),
                    'span_hours': round(float(r['span_h']), 1),
                    'stuck_val': round(float(r['max_v']), 2),
                }
        except Exception:
            return self._stuck_sensors
        self._stuck_sensors = stuck
        self._stuck_checked_mono = now_mono
        return stuck

    def accuracy_summary(self):
        """Return chronological holdout verification scorecard + live Port Klang tide status."""
        return {
            'ready': True,
            'model': self.ml.scorecard(),
            'tide': self.tide.current_summary(),
        }

    def _recent_district_rain_3h(self, now_utc):
        """Observed 3-hour cumulative catchment rainfall per district from JPS rain gauges."""
        if self.store is None:
            return {}
        since = now_utc - timedelta(hours=3)
        try:
            with self.store.connect() as db:
                rows = db.execute('''
                    SELECT district, date_trunc('hour', observed_at) AS hr,
                           AVG(CASE WHEN payload->>'hourlyRainfall' ~ '^[0-9]+(\\.[0-9]+)?$'
                               THEN (payload->>'hourlyRainfall')::double precision END) AS avg_hr,
                           MAX(CASE WHEN payload->>'hourlyRainfall' ~ '^[0-9]+(\\.[0-9]+)?$'
                               THEN (payload->>'hourlyRainfall')::double precision END) AS max_hr
                    FROM selangor_monitoring.jps_records
                    WHERE feed IN ('rain', 'territories-rain')
                      AND observed_at >= %s AND observed_at <= %s
                      AND district IS NOT NULL
                    GROUP BY district, date_trunc('hour', observed_at)
                ''', (since, now_utc)).fetchall()
        except Exception:
            return {}
        totals = defaultdict(float)
        for r in rows:
            dist = station_district(r['district'])
            if dist:
                totals[dist] += 0.6 * float(r['avg_hr'] or 0.0) + 0.4 * float(r['max_hr'] or 0.0)
        return {k: round(v, 1) for k, v in totals.items()}

    def _build_forecast(self, horizon, now_utc=None):
        now_utc = now_utc or utc_now()
        now_myt = now_utc.astimezone(MYT)
        now_ts = now_utc.timestamp()
        self.tide.ensure_fresh()
        tide_summary = self.tide.current_summary(now_utc)
        stuck_sensors = self._detect_stuck_sensors(now_utc)
        feeds = self.store.feeds() if self.store is not None else {}
        rain_3h_by_district = self._recent_district_rain_3h(now_utc)

        # 1. Fetch last 3.5 hours of water-level history in one query for rate-of-rise & MFD.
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

        # 2. Build coordinate lookup (project file + PostgreSQL + alerts).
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

        # 3. Gather current rainfall & 7-day API per rain gauge (for spatial IDW coupling) and per district.
        rain_today_by_district = defaultdict(list)
        rain_hour_by_district = defaultdict(list)
        api_by_district = defaultdict(list)
        rain_points = []
        for row in station_snapshot(feeds, 'rain'):
            dist = station_district(row.get('districtName'))
            code = station_code(row)
            if not dist:
                continue
            rec = snapshot_record(row, 'rain', now_utc)
            if rec['freshness'] != 'current':
                continue
            r_1h = rec['rain_last_hour_mm']
            r_today = rec['rain_since_midnight_mm']
            api_7d = compute_api_7d(row.get('previousReadings'), r_today or 0.0) if row.get('previousReadings') is not None else r_today
            if r_today is not None:
                rain_today_by_district[dist].append(r_today)
            if r_1h is not None:
                rain_hour_by_district[dist].append(r_1h)
            if api_7d is not None:
                api_by_district[dist].append(api_7d)
            lon, lat = point(row.get('longitude'), row.get('latitude'))
            xy = [round(lon, 5), round(lat, 5)] if (lon is not None and lat is not None) else known_coords.get((code or '').upper())
            if xy:
                rain_points.append({
                    'name': rec['station_name'] or code or dist,
                    'district': dist.title(),
                    'xy': xy,
                    'rain_1h': r_1h,
                    'rain_today': r_today,
                    'api_7d': api_7d,
                })

        # 4. Evaluate every current JPS water-level station.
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
            stuck = stuck_sensors.get(code_upper) if cat in ('alert', 'warning', 'danger') else None
            slope_3h = None if (spike or stuck) else _ols_slope_m_per_hr(station_samples)
            slope_1h = None if (spike or stuck) else _recent_1h_slope(station_samples)
            slope = slope_3h if slope_3h is not None else slope_1h
            accel = (round(slope_1h - slope_3h, 3) if (slope_1h is not None and slope_3h is not None) else 0.0)

            # Spatial IDW local rainfall + 7-day API from 3 nearest live rain gauges.
            local_rain = idw_nearest_rain(rec['coordinates'], rain_points, k=3, max_km=18.0)
            dist_today_max = max(rain_today_by_district.get(dist, [0.0]))
            dist_hour_max = max(rain_hour_by_district.get(dist, [0.0]))
            dist_api_avg = round(sum(api_by_district[dist]) / len(api_by_district[dist]), 1) if api_by_district[dist] else None
            local_1h = local_rain['rain_1h'] if (local_rain and local_rain['rain_1h'] is not None) else dist_hour_max
            local_today = local_rain['rain_today'] if (local_rain and local_rain['rain_today'] is not None) else dist_today_max
            local_api = local_rain['api_7d'] if (local_rain and local_rain['api_7d'] is not None) else dist_api_avg

            dist_3h_rain = rain_3h_by_district.get(dist, 0.0)
            local_3h = round(max(local_1h or 0.0, dist_3h_rain), 1)
            tc = self.ml.tidal_coupling(code_upper)
            is_tidal = bool(tc and self.tide.ready)
            coastal = is_tidal or is_coastal_gauge(dist, thresholds, level)
            if is_tidal:
                tide_delta_exp = tc['alpha'] * self.tide.delta(now_ts, horizon, lag_hours=tc['lag_h']) if horizon > 0 else 0.0
                tide_slope_exp = tc['alpha'] * self.tide.slope_1h(now_ts, lag_hours=tc['lag_h'])
                raw_s1 = slope_1h if slope_1h is not None else (slope or 0.0)
                non_tidal_s1 = max(-1.5, min(1.5, round(raw_s1 - tide_slope_exp, 3)))
            else:
                tide_delta_exp = 0.0
                tide_slope_exp = 0.0
                non_tidal_s1 = slope_1h if slope_1h is not None else (slope or 0.0)
            margin = None if spike else _threshold_margin(level, thresholds)
            s_norm = None if spike else _normalized_stage_nd(level, thresholds)
            mfd_ok = _mfd_confirmed(station_samples, thresholds.get('alert')) if cat in ('alert', 'warning', 'danger') else None

            ml_pred = None
            sw_info = None
            future_rain_lift = 0.0
            if spike:
                proj_level = spike['baseline_m']
                risk = 'Low'
                next_thresh, eta_hrs = None, None
                eta_text = 'Awaiting second consecutive reading to confirm'
                trend_text = f"Unconfirmed {spike['delta_m']:+.2f} m jump in {spike['dt_min']}m (prev {spike['baseline_m']:.2f} m)"
                mfd_text = 'Unconfirmed sudden jump (monitoring)'
            elif stuck:
                proj_level = round(level, 2)
                risk = 'Low'
                next_thresh, eta_hrs = None, None
                eta_text = 'Sensor reading frozen — excluded from flood alerts'
                trend_text = f"Flatlined at {stuck['stuck_val']:.2f} m ({stuck['readings']} identical readings over {stuck['span_hours']:.0f}h)"
                mfd_text = f"Suspected stuck/frozen JPS sensor ({stuck['span_hours']:.0f}h flatline)"
            else:
                # Tide-aware, exponentially saturating bidirectional physics projection:
                # - Starts coastal/tidal gauges from exact Port Klang astronomical tide delta (no linear tide blowup)
                # - Allows receding rivers to fall conservatively (fixes old max(0, slope) upward bias)
                # - Saturates rising trends smoothly with tau=1.2h and damps dry background noise
                eff_h = 1.2 * (1.0 - math.exp(-float(horizon) / 1.2)) if horizon > 0 else 0.0
                sl_use = non_tidal_s1 if is_tidal else (
                    0.5 * (slope_1h if slope_1h is not None else (slope or 0.0)) + 0.5 * (slope or 0.0)
                )
                is_dry_local = (local_1h or 0.0) < 2.0 and local_3h < 5.0
                if horizon <= 0:
                    non_tidal_lift = 0.0
                elif sl_use < 0.0:
                    rec_drop = 0.50 * sl_use * eff_h
                    normal_lim = thresholds.get('normal')
                    if normal_lim is not None and level + tide_delta_exp + rec_drop < normal_lim:
                        rec_drop = min(0.0, normal_lim - (level + tide_delta_exp))
                    non_tidal_lift = rec_drop
                else:
                    damp = 0.30 if (coastal and is_dry_local) else (0.40 if is_dry_local else 0.68)
                    non_tidal_lift = damp * sl_use * eff_h

                span = (thresholds['alert'] - thresholds['normal']) if (
                    thresholds.get('alert') is not None and thresholds.get('normal') is not None and thresholds['alert'] > thresholds['normal']
                ) else None
                api_factor = 1.25 if (local_api or 0.0) >= 85.0 else (1.12 if (local_api or 0.0) >= 45.0 else 1.0)
                rain_lift = 0.0
                if horizon > 0 and span is not None and ((local_1h or 0.0) >= 6.0 or local_3h >= 15.0):
                    forcing = 0.65 * local_3h + 0.85 * (local_1h or 0.0)
                    rain_lift = min(0.32 * span, (forcing / 50.0) * 0.28 * span * api_factor)

                # Nevo et al. (2022) Hindcast + Forecast coupling: pull upcoming Storm Watch rain for +1h/+3h/+6h.
                # Kept conservative: only >= 7.0 mm/6h (JPS Moderate+) adds future river lift so light showers never cause false alarms.
                if horizon > 0 and self.storm_watch is not None and rec['coordinates']:
                    try:
                        sw_info = self.storm_watch.forecast_rain_at(
                            rec['coordinates'][0], rec['coordinates'][1],
                            horizon_hours=horizon, district=dist,
                        )
                    except Exception:
                        sw_info = None
                if sw_info and span is not None and float(sw_info.get('p50_mm_6h') or 0.0) >= 7.0:
                    sw_p50 = float(sw_info['p50_mm_6h'])
                    h_scale = {1: 0.30, 3: 0.70, 6: 1.00}.get(horizon, 0.70)
                    sw_frac = min(0.42, ((sw_p50 - 5.5) / 28.0) * 0.42) * h_scale * api_factor
                    future_rain_lift = min(0.42 * span, sw_frac * span)

                physics_proj = level + tide_delta_exp + non_tidal_lift + rain_lift + future_rain_lift

                # Tide-aware split Ridge + calibrated Logistic Alert probability (v2).
                if horizon > 0 and s_norm is not None and thresholds.get('alert') is not None:
                    base = thresholds['normal'] if (thresholds.get('normal') is not None and thresholds['normal'] < thresholds['alert']) else thresholds['alert'] - 1.0
                    span_na = max(0.3, thresholds['alert'] - base)
                    dist_to_alert = max(-3.0, min(2.5, (level - thresholds['alert']) / span_na))
                    tidal_dist_to_alert = max(-3.0, min(2.5, (level + tide_delta_exp - thresholds['alert']) / span_na))
                    ml_pred = self.ml.predict(horizon, {
                        's_norm': s_norm,
                        'dist_to_alert': dist_to_alert,
                        'tidal_dist_to_alert': tidal_dist_to_alert,
                        'non_tidal_slope_1h': non_tidal_s1,
                        'slope_1h': slope_1h if slope_1h is not None else (slope or 0.0),
                        'slope_3h': slope_3h if slope_3h is not None else (slope or 0.0),
                        'accel': accel,
                        'local_rain_1h': local_1h or 0.0,
                        'local_rain_3h': local_3h,
                        'local_rain_today': local_today or 0.0,
                        'api_7d': local_api or 0.0,
                        'tide_delta_expected': tide_delta_exp,
                        'is_tidal': 1.0 if is_tidal else 0.0,
                        'coastal_flag': 1.0 if coastal else 0.0,
                    })

                if ml_pred and ml_pred.get('delta_m') is not None:
                    ml_proj = level + ml_pred['delta_m'] + future_rain_lift
                    # Skill-verified v2 split ML beats persistence by 34-61%, so weight it 75/25 with damped physics.
                    proj_level = round(0.25 * physics_proj + 0.75 * ml_proj, 2)
                else:
                    proj_level = round(physics_proj, 2)

                def _crosses(name):
                    limit = thresholds.get(name)
                    return limit is not None and proj_level >= limit

                ml_prob = ml_pred.get('alert_prob_pct') if ml_pred else None
                wet_boost = (local_api or 0.0) >= 85.0
                surge_slope = non_tidal_s1 if is_tidal else (slope or 0.0)
                receding_clear = (
                    horizon > 0
                    and thresholds.get('alert') is not None
                    and proj_level <= thresholds['alert'] - 0.15
                    and (local_1h or 0.0) < 5.0
                    and local_3h < 12.0
                    and future_rain_lift <= 0.0
                    and (ml_prob is None or ml_prob < 40.0)
                )
                if (cat == 'danger'
                        or (horizon > 0 and _crosses('danger'))
                        or (cat == 'warning' and (surge_slope >= 0.12 or (local_1h or 0.0) >= 20.0))):
                    risk = 'Critical'
                elif ((cat == 'warning' and not receding_clear)
                        or (horizon > 0 and _crosses('warning'))
                        or (cat == 'alert' and not receding_clear and (surge_slope >= 0.05 or (local_1h or 0.0) >= 12.0 or local_3h >= 25.0))
                        or (margin is not None and margin >= 0.85 and horizon > 0 and ((local_1h or 0.0) >= 15.0 or (wet_boost and local_3h >= 20.0)))):
                    risk = 'High'
                elif ((cat == 'alert' and not receding_clear)
                        or (horizon > 0 and _crosses('alert'))
                        or (ml_prob is not None and ml_prob >= 65.0 and horizon > 0)
                        or (surge_slope >= 0.08 and ((local_1h or 0.0) >= 8.0 or local_3h >= 15.0))
                        or (margin is not None and margin >= 0.72 and horizon > 0 and ((local_1h or 0.0) >= 12.0 or local_3h >= 22.0))):
                    risk = 'Elevated'
                else:
                    risk = 'Low'

                if horizon > 0 and proj_level is not None:
                    # Align Time-to-next-limit with the actual model-projected trajectory so it never contradicts Predicted level.
                    eta_slope = (proj_level - level) / float(horizon)
                else:
                    # At Now (0h), only estimate a linear crossing ETA if the river itself is actually rising right now.
                    eta_slope = slope if (slope is not None and slope > 0.02) else 0.0
                next_thresh, eta_hrs = _next_threshold_eta(level, thresholds, eta_slope)
                if cat in ('alert', 'warning', 'danger'):
                    eta_text = f'Currently at {cat.title()}' + (f' · {next_thresh.title()} in ~{eta_hrs}h' if next_thresh and eta_hrs else '')
                elif next_thresh and eta_hrs:
                    eta_text = f'{next_thresh.title()} in ~{eta_hrs} hrs'
                elif horizon > 0 and thresholds.get('alert') is not None and proj_level >= thresholds['alert']:
                    eta_text = f'Projected to reach Alert within +{horizon}h'
                else:
                    eta_text = 'No threshold crossing projected'

                if slope is None:
                    trend_text = 'Insufficient 3h samples'
                elif slope >= 0.02:
                    accel_note = ' · accelerating' if accel >= 0.05 else ''
                    trend_text = f'Rising +{slope:.2f} m/hr{accel_note}'
                elif slope <= -0.02:
                    trend_text = f'Falling {slope:.2f} m/hr'
                else:
                    trend_text = f'Steady ({slope:+.2f} m/hr)'

                if cat in ('alert', 'warning', 'danger'):
                    mfd_text = 'Confirmed (stayed high for 2+ readings)' if mfd_ok else ('1 reading so far (monitoring)' if mfd_ok is False else 'Confirmed by latest JPS feed')
                else:
                    mfd_text = 'Normal (below Alert)'

            local_rain_text = (
                f"{local_1h:.1f} mm/h · {local_today:.1f} mm today (nearest {local_rain['nearest_km']} km)"
                if local_rain else f"{dist_hour_max:.1f} mm/h · {dist_today_max:.1f} mm today (district max)"
            )
            if is_tidal:
                t_state = tide_summary.get('state', 'Tidal') if tide_summary.get('ready') else 'Tidal'
                t_h_str = f"{tide_summary['height_m']:+.2f} m MSL" if tide_summary.get('ready') else ''
                shift_str = f" · expected {tide_delta_exp:+.2f} m tidal shift (+{horizon}h)" if horizon > 0 else ''
                tide_note = f"Port Klang {t_state.lower()} ({t_h_str}) · gauge coupling r={tc['r']:.2f} (lag {tc['lag_h']:+.1f}h){shift_str}"
                if (local_1h or 0.0) < 2.0 and local_3h < 5.0:
                    catchment_note = 'Tidal river gauge — driven mainly by Port Klang ocean tide right now (dry local catchment)'
                else:
                    catchment_note = 'Tidal river gauge — active rain + ocean tide (compound flood watch)'
            elif coastal:
                tide_note = (
                    f"Port Klang {tide_summary.get('state', 'tide').lower()} ({tide_summary['height_m']:+.2f} m MSL)"
                    if tide_summary.get('ready') else 'Coastal zone'
                )
                catchment_note = 'Coastal / tidal area — water can rise during high tide even with little rain'
            else:
                tide_note = 'Inland river (non-tidal)'
                catchment_note = 'Inland river area'

            flash_prob, flash_text = _compute_flash_flood_prob(
                local_1h, local_3h, slope_1h, slope_3h, accel, local_api, s_norm, horizon
            )
            spread_km = _hydraulic_spread_km(risk, proj_level, thresholds, slope, coastal, flash_prob)
            river_angle = (
                _nearest_river_angle(rec['coordinates'][0], rec['coordinates'][1], self.river_segments)
                if rec['coordinates'] else None
            )
            if spike:
                sw_info = None
                future_rain_lift = 0.0
            if sw_info:
                sw_p50_v = float(sw_info.get('p50_mm_6h') or 0.0)
                rng = sw_info.get('est_local_range') or [0, 0]
                if sw_p50_v >= 7.0:
                    storm_watch_text = (
                        f"Incoming {sw_info.get('category')} ({sw_info.get('rel_label')}) · "
                        f"est. ~{rng[0]}–{rng[1]} mm/hr ({sw_p50_v:.1f} mm/6h avg)"
                    )
                elif sw_p50_v >= 2.5:
                    storm_watch_text = f"Light rain ({sw_info.get('rel_label')}, {sw_p50_v:.1f} mm/6h avg · minimal river impact)"
                else:
                    storm_watch_text = 'Dry / Trace next 6h (Storm Watch)'
            else:
                storm_watch_text = 'Not loaded' if horizon > 0 else 'Select +1h, +3h, or +6h'

            dem_elev = (
                self.dem.elevation_at(rec['coordinates'][0], rec['coordinates'][1])
                if (self.dem.ready and rec['coordinates']) else None
            )
            basin_name = _infer_selangor_basin(rec['station_name'] or rec['station_code'], dist, rec['coordinates'])
            excess_m = (
                max(0.0, proj_level - thresholds['alert'])
                if (thresholds.get('alert') is not None and proj_level is not None) else max(0.0, (slope or 0.0) * max(1, horizon) * 0.5)
            )

            item = {
                'station_code': rec['station_code'],
                'station_name': rec['station_name'] or rec['station_code'],
                'district': dist.title(),
                'district_key': dist,
                'basin': basin_name,
                'coordinates': rec['coordinates'],
                'risk_level': risk,
                'risk_rank': RISK_ORDER[risk],
                'current_category': 'normal' if (spike or stuck) else cat,
                'sensor_spike': spike,
                'sensor_stuck': stuck,
                'mfd_text': mfd_text,
                'water_level_m': round(level, 2),
                'projected_level_m': proj_level,
                's_norm_pct': round(max(0.0, s_norm) * 100.0) if s_norm is not None else None,
                'slope_m_hr': slope,
                'non_tidal_slope_m_hr': non_tidal_s1,
                'is_tidal': is_tidal,
                'tide_delta_m': round(tide_delta_exp, 2),
                'tide_note': tide_note,
                'accel_m_hr': accel,
                'trend_text': trend_text,
                'eta_text': eta_text,
                'next_threshold': next_thresh,
                'eta_hours': eta_hrs,
                'thresholds_m': thresholds,
                'rain_3h_mm': local_3h,
                'local_rain_text': local_rain_text,
                'storm_watch_rain': sw_info,
                'storm_watch_text': storm_watch_text,
                'future_rain_lift_m': round(future_rain_lift, 2),
                'upstream_lift_m': 0.0,
                'upstream_note': None,
                'flash_flood_prob_pct': flash_prob,
                'flash_flood_text': flash_text,
                'spread_km': spread_km,
                'excess_m': round(excess_m, 2),
                'dem_elev_m': dem_elev,
                'river_angle': river_angle,
                'api_7d_mm': local_api,
                'api_text': _api_wetness_label(local_api),
                'coastal': coastal,
                'catchment_note': catchment_note,
                'ml_pred': ml_pred,
                'district_today_max_mm': round(dist_today_max, 1),
                'observed_at_myt': rec['observed_at_myt'].strftime('%d %b %Y, %H:%M MYT') if rec['observed_at_myt'] else 'Unknown',
            }
            stations_out.append(item)
            stations_by_district[dist].append(item)

        # 4b. Pass 2: Basin-matched Upstream -> Downstream river wave routing (Nevo et al. 2022 spatial lag).
        # Links active surging/alert upstream JPS gauges to lower-elevation downstream gauges in the SAME river basin.
        if horizon > 0:
            upstream_sources = [
                u for u in stations_out
                if not u.get('sensor_spike')
                and u.get('coordinates')
                and u.get('dem_elev_m') is not None
                and (
                    u['current_category'] in ('alert', 'warning', 'danger')
                    or _is_notable_watch_station(u, include_spikes=False)
                )
            ]
            if upstream_sources:
                for dst in stations_out:
                    if dst.get('sensor_spike') or not dst.get('coordinates') or dst.get('dem_elev_m') is None:
                        continue
                    d_lon, d_lat = dst['coordinates']
                    d_elev = float(dst['dem_elev_m'])
                    d_basin = dst.get('basin')
                    th = dst['thresholds_m']
                    span = (th['alert'] - th['normal']) if (
                        th.get('alert') is not None and th.get('normal') is not None and th['alert'] > th['normal']
                    ) else 1.5
                    cos_l = max(0.2, math.cos(math.radians(d_lat)))

                    best_wave = 0.0
                    best_meta = None
                    for u in upstream_sources:
                        if u['station_code'] == dst['station_code'] or u.get('basin') != d_basin:
                            continue
                        elev_diff = float(u['dem_elev_m']) - d_elev
                        if elev_diff < 4.0:
                            continue
                        u_lon, u_lat = u['coordinates']
                        dist_km = math.hypot((u_lon - d_lon) * 111.32 * cos_l, (u_lat - d_lat) * 110.57)
                        if dist_km < 2.5 or dist_km > 32.0:
                            continue
                        lag_hr = dist_km / 6.0  # typical Selangor flood-wave celerity ~6 km/hr
                        if lag_hr > horizon * 1.45:
                            continue
                        u_sev = {'danger': 1.0, 'warning': 0.72, 'alert': 0.42, 'normal': 0.18}.get(u['current_category'], 0.18)
                        u_sl = min(0.85, max(0.0, float(u.get('slope_m_hr') or 0.0) / 0.45))
                        dist_decay = math.exp(-dist_km / 22.0)
                        arr_w = min(1.0, max(0.25, (horizon + 0.5) / max(0.8, lag_hr)))
                        wave = min(0.42, (0.55 * u_sev + 0.45 * u_sl) * dist_decay * arr_w * 0.55)
                        if wave > best_wave:
                            best_wave = wave
                            best_meta = (u, dist_km, elev_diff, lag_hr)

                    if best_meta and best_wave >= 0.04:
                        u, dist_km, elev_diff, lag_hr = best_meta
                        up_lift = round(min(1.2, best_wave * span), 2)
                        dst['upstream_lift_m'] = up_lift
                        dst['projected_level_m'] = round(dst['projected_level_m'] + up_lift, 2)
                        dst['upstream_note'] = (
                            f"{u['station_name']} ({dist_km:.1f} km upstream on {d_basin.title()} basin, "
                            f"+{elev_diff:.0f}m higher · {u['current_category'].title()}, {u['trend_text']}, ~{lag_hr:.1f}h wave lag)"
                        )
                        # Re-evaluate threshold crossings after adding upstream flood wave.
                        pl = dst['projected_level_m']
                        new_risk = dst['risk_level']
                        if th.get('danger') is not None and pl >= th['danger']:
                            new_risk = 'Critical'
                        elif th.get('warning') is not None and pl >= th['warning'] and RISK_ORDER[new_risk] < RISK_ORDER['High']:
                            new_risk = 'High'
                        elif th.get('alert') is not None and pl >= th['alert'] and RISK_ORDER[new_risk] < RISK_ORDER['Elevated']:
                            new_risk = 'Elevated'
                        dst['risk_level'] = new_risk
                        dst['risk_rank'] = RISK_ORDER[new_risk]
                        if th.get('alert') is not None:
                            dst['excess_m'] = round(max(0.0, pl - th['alert']), 2)
                        dst['spread_km'] = _hydraulic_spread_km(
                            new_risk, pl, th, dst.get('slope_m_hr'), dst['coastal'], dst['flash_flood_prob_pct']
                        )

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

        # 5. Aggregate district-level flood risk across all 11 districts (pure JPS telemetry).
        districts_out = []
        for dist in DISTRICT_CENTERS:
            dist_stations = stations_by_district.get(dist, [])
            rain_3h = rain_3h_by_district.get(dist, 0.0)
            today_vals = rain_today_by_district.get(dist, [])
            today_max = round(max(today_vals), 1) if today_vals else 0.0
            today_avg = round(sum(today_vals) / len(today_vals), 1) if today_vals else 0.0
            hour_max = round(max(rain_hour_by_district.get(dist, [0.0])), 1)
            api_vals = api_by_district.get(dist, [])
            api_avg = round(sum(api_vals) / len(api_vals), 1) if api_vals else None

            top_station = max(dist_stations, key=lambda s: (s['risk_rank'], s['slope_m_hr'] or -9.0)) if dist_stations else None
            fastest_rising = max(
                (s for s in dist_stations if (s['slope_m_hr'] or 0.0) >= RISING_WATCH_NEAR_ALERT_SLOPE),
                key=lambda s: s['slope_m_hr'],
                default=None,
            )
            station_risk = top_station['risk_level'] if top_station else 'Low'

            # Urban flash-flood rain override aligned with Public InfoBanjir / JPS Selangor hourly intensity scale
            # (Light 1-10, Moderate 11-30, Heavy 31-60, Very Heavy >60 mm/h; thunderstorm watch >20 mm/h).
            rain_risk = 'Low'
            wet_ground = (api_avg or 0.0) >= 75.0 or today_max >= 35.0
            if hour_max > 60.0 or (hour_max >= 45.0 and wet_ground):
                rain_risk = 'Critical'
            elif hour_max >= 31.0 or (hour_max >= 20.0 and wet_ground) or rain_3h >= 60.0:
                rain_risk = 'High'
            elif hour_max >= 20.0 or (hour_max >= 11.0 and wet_ground) or rain_3h >= 30.0:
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
            if hour_max >= 10.0:
                drivers.append(f"{hour_max:.1f} mm/hr peak JPS rain")
            if rain_3h >= 10.0:
                drivers.append(f"{rain_3h:.1f} mm observed over past 3h")
            if api_avg is not None and api_avg >= 60.0:
                drivers.append(f"wet catchment (7d API {api_avg:.0f} mm)")
            if today_max >= 25.0:
                drivers.append(f"up to {today_max:.1f} mm fallen today")
            if not drivers:
                drivers.append('River gauges normal and no heavy JPS rainfall observed')

            max_ml_prob = max(
                (s['ml_pred']['alert_prob_pct'] for s in dist_stations if s.get('ml_pred') and s['ml_pred'].get('alert_prob_pct') is not None),
                default=None,
            )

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
                'rain_3h_mm': rain_3h,
                'today_rain_max_mm': today_max,
                'today_rain_avg_mm': today_avg,
                'hour_rain_max_mm': hour_max,
                'api_7d_avg_mm': api_avg,
                'api_text': _api_wetness_label(api_avg),
                'max_ml_alert_prob_pct': max_ml_prob,
            })

        districts_out.sort(key=lambda d: (d['risk_rank'], d['hour_rain_max_mm'], d['today_rain_max_mm']), reverse=True)
        heavy_rain_hotspots = sorted(
            (
                rp for rp in rain_points
                if (rp.get('rain_1h') or 0.0) >= 20.0
                or ((rp.get('rain_1h') or 0.0) >= 15.0 and (rp.get('api_7d') or 0.0) >= 75.0)
            ),
            key=lambda rp: rp.get('rain_1h') or 0.0,
            reverse=True,
        )[:12]
        return {
            'horizon_hours': horizon,
            'horizon_label': horizon_label(horizon),
            'updated_myt': now_myt.strftime('%d %b %Y, %H:%M MYT'),
            'ml_model_trained_at': (self.ml.artifact or {}).get('trained_at_myt'),
            'tide_summary': tide_summary,
            'disclaimer': DISCLAIMER,
            'districts': districts_out,
            'stations': dedup_stations,
            'heavy_rain_hotspots': heavy_rain_hotspots,
            'rain_points': rain_points,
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

    def _demo_storm_stations(self, horizon, now_myt):
        """Read-only simulated Klang Valley storm across 4 iconic Selangor/KL gauges (uses real 30m DEM!)."""
        h = normalize_horizon(horizon)
        specs = [
            {
                'code': 'DEMO-SRIMUDA',
                'name': 'TAMAN SRI MUDA (SIMULATED DEMO)',
                'district': 'Klang',
                'coords': [101.5390, 3.0255],
                'coastal': True,
                'thresholds': {'normal': 2.0, 'alert': 3.5, 'warning': 4.2, 'danger': 4.8},
                # (level, proj, risk, slope, rain_1h, rain_3h, api_7d, ml_prob)
                'by_h': {
                    0: (3.65, 3.65, 'Elevated', 0.34, 34.0, 52.0, 96.0, None),
                    1: (3.65, 4.28, 'High',     0.38, 38.0, 64.0, 98.0, 91.5),
                    3: (3.65, 5.15, 'Critical', 0.44, 46.0, 88.0, 108.0, 98.2),
                    6: (3.65, 4.42, 'High',     0.22, 18.0, 72.0, 104.0, 76.4),
                },
            },
            {
                'code': 'DEMO-KL-JAMEK',
                'name': 'SG. KLANG @ MASJID JAMEK (SIMULATED DEMO)',
                'district': 'Kuala Lumpur',
                'coords': [101.6960, 3.1489],
                'coastal': False,
                'thresholds': {'normal': 28.0, 'alert': 30.0, 'warning': 31.0, 'danger': 32.0},
                'by_h': {
                    0: (29.40, 29.40, 'Low',      0.24, 28.0, 42.0, 78.0, None),
                    1: (29.40, 30.25, 'Elevated', 0.30, 32.0, 54.0, 82.0, 74.0),
                    3: (29.40, 31.45, 'High',     0.36, 38.0, 74.0, 92.0, 89.6),
                    6: (29.40, 30.30, 'Elevated', 0.14, 12.0, 58.0, 88.0, 54.2),
                },
            },
            {
                'code': 'DEMO-KAJANG',
                'name': 'PEKAN KAJANG (SIMULATED DEMO)',
                'district': 'Hulu Langat',
                'coords': [101.7855, 2.9927],
                'coastal': False,
                'thresholds': {'normal': 22.8, 'alert': 24.4, 'warning': 25.0, 'danger': 25.8},
                'by_h': {
                    0: (24.55, 24.55, 'Elevated', 0.28, 26.0, 46.0, 92.0, None),
                    1: (24.55, 25.15, 'High',     0.32, 34.0, 60.0, 96.0, 88.4),
                    3: (24.55, 26.05, 'Critical', 0.38, 42.0, 82.0, 105.0, 96.5),
                    6: (24.55, 25.10, 'High',     0.18, 14.0, 66.0, 100.0, 68.0),
                },
            },
            {
                'code': 'DEMO-SERENDAH',
                'name': 'SERENDAH (SIMULATED DEMO)',
                'district': 'Hulu Selangor',
                'coords': [101.6061, 3.3647],
                'coastal': False,
                'thresholds': {'normal': 34.2, 'alert': 35.8, 'warning': 36.1, 'danger': 36.4},
                'by_h': {
                    0: (35.30, 35.30, 'Low',      0.18, 20.0, 32.0, 68.0, None),
                    1: (35.30, 35.88, 'Elevated', 0.24, 26.0, 44.0, 74.0, 69.5),
                    3: (35.30, 36.28, 'High',     0.28, 30.0, 58.0, 84.0, 85.0),
                    6: (35.30, 35.55, 'Low',      0.08,  8.0, 40.0, 78.0, 34.0),
                },
            },
        ]
        demo_out = []
        for sp in specs:
            lvl, proj, risk, slope, r1, r3, api7, ml_p = sp['by_h'][h]
            th = sp['thresholds']
            s_norm = _normalized_stage_nd(lvl, th)
            fp, fp_text = _compute_flash_flood_prob(r1, r3, slope, slope * 0.85, 0.08, api7, s_norm, h)
            spread_km = _hydraulic_spread_km(risk, proj, th, slope, sp['coastal'], fp)
            lon, lat = sp['coords']
            river_angle = _nearest_river_angle(lon, lat, self.river_segments)
            dem_elev = self.dem.elevation_at(lon, lat) if self.dem.ready else None
            excess_m = max(0.0, proj - th['alert'])
            next_th, eta_h = _next_threshold_eta(lvl, th, slope)
            eta_txt = f"{next_th.title()} in ~{eta_h} hrs (simulated)" if (next_th and eta_h) else 'Simulated storm peak'
            demo_out.append({
                'station_code': sp['code'],
                'station_name': sp['name'],
                'district': sp['district'],
                'district_key': sp['district'].upper(),
                'coordinates': sp['coords'],
                'risk_level': risk,
                'risk_rank': RISK_ORDER[risk],
                'current_category': 'alert' if lvl >= th['alert'] else 'normal',
                'sensor_spike': None,
                'mfd_text': 'Simulated demo (not a live JPS alert)',
                'water_level_m': round(lvl, 2),
                'projected_level_m': round(proj, 2),
                's_norm_pct': round(max(0.0, s_norm) * 100.0) if s_norm is not None else None,
                'slope_m_hr': slope,
                'accel_m_hr': 0.08,
                'trend_text': f'Rising +{slope:.2f} m/hr · accelerating',
                'eta_text': eta_txt,
                'next_threshold': next_th,
                'eta_hours': eta_h,
                'thresholds_m': th,
                'rain_3h_mm': r3,
                'local_rain_text': f'{r1:.1f} mm/h · {r3 + 12.0:.1f} mm today (simulated storm)',
                'flash_flood_prob_pct': fp,
                'flash_flood_text': fp_text,
                'spread_km': spread_km,
                'excess_m': round(excess_m, 2),
                'dem_elev_m': dem_elev,
                'river_angle': river_angle,
                'api_7d_mm': api7,
                'api_text': _api_wetness_label(api7),
                'coastal': sp['coastal'],
                'catchment_note': 'Simulated monsoon storm on real 30m ESA Copernicus DEM terrain',
                'ml_pred': {'alert_prob_pct': ml_p} if ml_p is not None else None,
                'district_today_max_mm': r3 + 12.0,
                'observed_at_myt': now_myt.strftime('%d %b %Y, %H:%M MYT') + ' (DEMO)',
            })
        return demo_out

    def districts_geojson(self, horizon=3, demo=False):
        """Emit 30m Copernicus DEM terrain-following flood gradients (with smooth Gaussian fallback)."""
        data = self.compute(horizon)
        features = []

        # Draw lower-risk halos first so High / Critical hotspots glow cleanly on top.
        notable = [
            st for st in data['stations']
            if st['coordinates'] and not st.get('sensor_spike')
            and _is_notable_watch_station(st, include_spikes=False)
        ]
        if demo:
            notable.extend(self._demo_storm_stations(horizon, utc_now().astimezone(MYT)))
        notable.sort(key=lambda s: (s['risk_rank'], s['spread_km']))

        for st in notable:
            lon, lat = st['coordinates']
            dry_tidal = _is_dry_tidal_alert(st)
            ramp = DRY_TIDAL_RAMP if dry_tidal else GRADIENT_RAMPS.get(st['risk_level'], GRADIENT_RAMPS['Low'])
            max_km = st['spread_km']
            ml = st.get('ml_pred')
            if ml and ml.get('alert_prob_pct') is not None:
                ml_text = f"{ml['alert_prob_pct']:.1f}% chance of Alert or higher"
            elif data['horizon_hours'] == 0:
                ml_text = 'Select +1h, +3h, or +6h to view'
            else:
                ml_text = 'Unavailable (no official JPS limits)'

            dem_res = None
            if self.dem.ready:
                dem_res = self.dem.terrain_spread_bands(
                    lon, lat,
                    risk_level=st['risk_level'],
                    excess_m=st.get('excess_m') or 0.0,
                    max_radius_km=max_km,
                    coastal=st['coastal'],
                    river_angle=st.get('river_angle'),
                )
            use_dem = bool(dem_res and dem_res.get('bands') and (dem_res.get('flooded_area_km2') or 0.0) >= 0.06)

            if use_dem:
                spread_desc = (
                    f"~{dem_res['flooded_area_km2']:.1f} km² low-lying terrain "
                    f"(30m ESA Copernicus DEM · river channel ~{dem_res['ground_elev_m']:.1f} m ASL)"
                )
            else:
                align_note = 'aligned along river' if st.get('river_angle') is not None else 'radial spread'
                elev_note = f" · ground ~{st['dem_elev_m']:.1f} m ASL" if st.get('dem_elev_m') is not None else ''
                spread_desc = f"~{max_km:.1f} km reach ({align_note}{elev_note})"

            cause_text = (
                'Ocean high tide (dry — 0 mm rain, not rain flooding)'
                if dry_tidal else (
                    'Compound: ocean high tide + active rainfall'
                    if (st.get('is_tidal') or st.get('coastal')) and float(st.get('rain_3h_mm') or 0.0) >= 5.0
                    else 'Active rainfall / rising river'
                )
            )
            zone_tag = 'Coastal High-Tide Zone (Dry)' if dry_tidal else 'Terrain Risk Zone'
            base_props = {
                'Location': f"{st['station_name']} · {st['district']} ({zone_tag})",
                'District': st['district'],
                'Time outlook': data['horizon_label'],
                'Risk level': _dry_tidal_risk_label(st) if dry_tidal else f"{st['risk_level']} (Experimental)",
                'Cause': cause_text,
                'dry_tidal': dry_tidal,
                'Estimated spread': spread_desc,
                'AI Alert chance': ml_text,
                'Flash flood chance': st['flash_flood_text'],
                'Current level': f"{st['water_level_m']:.2f} m ({st['trend_text']})",
                'Predicted level': f"{st['projected_level_m']:.2f} m ({data['horizon_label']})",
                'Nearby rain (3 closest)': st['local_rain_text'],
                'Upcoming Storm Watch': st.get('storm_watch_text') or 'Not loaded',
                'Upstream river wave': st.get('upstream_note') or f"None active ({st.get('basin', 'River').title()} basin)",
                'Port Klang tide': st.get('tide_note') or 'Inland river (non-tidal)',
                '7-day ground wetness': st['api_text'],
                'Area note': st['catchment_note'],
                'Last updated': st['observed_at_myt'],
                'Note': data['disclaimer'],
            }

            if use_dem:
                for band_idx, _th, rings in dem_res['bands']:
                    ramp_idx = min(band_idx, len(ramp) - 1)
                    _frac, color, opacity = ramp[ramp_idx]
                    geom = rings_to_geojson_geometry(rings)
                    if not geom:
                        continue
                    props = dict(base_props)
                    props.update({
                        'fill': color,
                        'fill-opacity': opacity,
                        'stroke': color,
                        'stroke-opacity': 0.0,
                        'stroke-width': 0,
                    })
                    features.append({
                        'type': 'Feature',
                        'id': f"dem-{hashlib.sha256(st['station_code'].encode()).hexdigest()[:10]}-b{band_idx}",
                        'geometry': geom,
                        'properties': props,
                    })
            else:
                for ring_idx, (frac, color, opacity) in enumerate(ramp):
                    geom = _gaussian_ellipse_polygon(lon, lat, max_km * frac, st.get('river_angle'))
                    props = dict(base_props)
                    props.update({
                        'fill': color,
                        'fill-opacity': opacity,
                        'stroke': color,
                        'stroke-opacity': 0.0,
                        'stroke-width': 0,
                    })
                    features.append({
                        'type': 'Feature',
                        'id': f"grad-{hashlib.sha256(st['station_code'].encode()).hexdigest()[:10]}-r{ring_idx}",
                        'geometry': geom,
                        'properties': props,
                    })

        # Add localized flash-flood terrain contours if live JPS rain gauges record heavy downpours (>=18 mm/hr).
        # Nearby heavy-rain gauges (within 11 km) are clustered onto ONE shared 30m DEM grid so overlapping
        # storm cells merge, compound water depth, and couple with nearby live JPS river gauges automatically.
        hotspots = [rp for rp in (data.get('heavy_rain_hotspots') or []) if rp.get('xy')]
        if hotspots:
            live_stations = data.get('stations') or []
            rank_to_risk = {v: k for k, v in RISK_ORDER.items()}
            dur_factor = {0: 1.0, 1: 1.25, 3: 1.85, 6: 2.35}.get(data['horizon_hours'], 1.85)

            # Single-linkage spatial clustering (11 km) keeps separate distant storms fast & high-resolution.
            clusters = []
            visited_hp = [False] * len(hotspots)
            for idx_i in range(len(hotspots)):
                if visited_hp[idx_i]:
                    continue
                visited_hp[idx_i] = True
                queue_hp = [idx_i]
                cluster = []
                while queue_hp:
                    cur = queue_hp.pop()
                    cluster.append(hotspots[cur])
                    lo1, la1 = hotspots[cur]['xy']
                    cos_l = max(0.2, math.cos(math.radians(la1)))
                    for idx_j in range(len(hotspots)):
                        if visited_hp[idx_j]:
                            continue
                        lo2, la2 = hotspots[idx_j]['xy']
                        dkm = math.hypot((lo2 - lo1) * 111.32 * cos_l, (la2 - la1) * 110.57)
                        if dkm <= 11.0:
                            visited_hp[idx_j] = True
                            queue_hp.append(idx_j)
                clusters.append(cluster)

            for cluster in clusters:
                sources = []
                peak_rank = RISK_ORDER['Elevated']
                peak_r1 = 0.0
                peak_today = 0.0
                peak_api = 0.0
                peak_fp = 0
                peak_fp_text = ''
                river_notes = []

                for rp in cluster:
                    lon, lat = rp['xy']
                    r1 = float(rp.get('rain_1h') or 0.0)
                    r_today = float(rp.get('rain_today') or 0.0)
                    api = float(rp.get('api_7d') or 0.0)
                    peak_r1 = max(peak_r1, r1)
                    peak_today = max(peak_today, r_today)
                    peak_api = max(peak_api, api)

                    # Couple with any nearby live JPS river gauge within 4.5 km.
                    cos_l = max(0.2, math.cos(math.radians(lat)))
                    river_stress = 0.0
                    for st in live_stations:
                        coords = st.get('coordinates')
                        if not coords:
                            continue
                        dkm = math.hypot((coords[0] - lon) * 111.32 * cos_l, (coords[1] - lat) * 110.57)
                        if dkm < 4.5:
                            cat_sc = {'danger': 1.0, 'warning': 0.7, 'alert': 0.4, 'normal': 0.0}.get(st.get('current_category'), 0.0)
                            sl_sc = max(0.0, float(st.get('slope_m_hr') or 0.0)) * 1.2
                            stress = min(1.2, cat_sc + sl_sc)
                            if stress > river_stress:
                                river_stress = stress
                                if cat_sc > 0 or (st.get('slope_m_hr') or 0.0) >= RISING_WATCH_NEAR_ALERT_SLOPE:
                                    note = f"{st['station_name']} ({st['current_category']})"
                                    if note not in river_notes:
                                        river_notes.append(note)

                    wet_mult = 1.32 if api >= 95.0 else (1.16 if api >= 55.0 else (1.02 if api >= 25.0 else 0.88))
                    synth_slope = min(0.85, max(0.0, (r1 / 55.0) * 0.40 * wet_mult + 0.18 * river_stress))
                    s_norm_proxy = min(1.15, 0.22 + (r1 / 75.0) * 0.50 * wet_mult + 0.30 * river_stress)
                    fp, fp_text = _compute_flash_flood_prob(
                        r1, round(r1 * dur_factor, 1), synth_slope, synth_slope * 0.85, synth_slope * 0.25, api, s_norm_proxy, horizon
                    )
                    if fp > peak_fp:
                        peak_fp = fp
                        peak_fp_text = fp_text

                    tier = 'Critical' if (r1 > 60.0 or (r1 >= 45.0 and (api >= 85.0 or river_stress >= 0.4))) else (
                        'High' if (r1 >= 31.0 or (r1 >= 22.0 and (api >= 75.0 or river_stress >= 0.3))) else 'Elevated'
                    )
                    peak_rank = max(peak_rank, RISK_ORDER[tier])

                    dem_elev_rp = self.dem.elevation_at(lon, lat) if self.dem.ready else None
                    coastal_flat = dem_elev_rp is not None and dem_elev_rp <= 10.0
                    rain_angle = _nearest_river_angle(lon, lat, self.river_segments)
                    rain_excess = round(min(2.2, (r1 / 45.0) * 0.85 * wet_mult + 0.45 * river_stress), 2)
                    storm_km = round(min(5.2, max(1.6, (1.35 + 0.042 * r1) * (1.18 if coastal_flat else 0.92) * (0.9 + 0.04 * min(data['horizon_hours'], 4)))), 1)
                    sources.append({
                        'lon': lon,
                        'lat': lat,
                        'risk_level': tier,
                        'excess_m': rain_excess,
                        'max_radius_km': storm_km,
                        'coastal': coastal_flat,
                        'river_angle': rain_angle,
                    })

                dem_res = self.dem.multi_point_terrain_spread(sources) if self.dem.ready else None
                merged_basins = (dem_res or {}).get('merged_basins', 0)
                if merged_basins > 0 and peak_rank < RISK_ORDER['Critical']:
                    peak_rank += 1
                overall_tier = rank_to_risk[peak_rank]
                if merged_basins > 0:
                    peak_fp = min(99, peak_fp + 6 * merged_basins)
                    peak_fp_text = f"{peak_fp}% (Compounded — {len(cluster)} heavy rain gauges merging)"

                use_dem = bool(dem_res and dem_res.get('bands') and (dem_res.get('total_area_km2') or 0.0) >= 0.015)
                lead = max(cluster, key=lambda r: float(r.get('rain_1h') or 0.0))
                districts_hit = ', '.join(sorted({r['district'] for r in cluster if r.get('district')})) or lead['district']
                if len(cluster) == 1:
                    loc_label = f"{lead['name']} · {lead['district']} (Live Heavy Rain Hotspot)"
                    area_note = 'Active live JPS rainfall cell (30m DEM downhill runoff)'
                else:
                    loc_label = f"{lead['name']} + {len(cluster) - 1} nearby gauge(s) · {districts_hit} (Live Storm Cluster)"
                    area_note = (
                        f"Merged runoff across {len(cluster)} live JPS rain gauges"
                        + (f" ({merged_basins} basin overlap)" if merged_basins else "")
                    )
                if river_notes:
                    area_note += f" · Coupled with {', '.join(river_notes[:2])}"

                if use_dem:
                    first_spot = (dem_res.get('spots') or [{}])[0]
                    elev_val = first_spot.get('valley_elev_m') or first_spot.get('ground_elev_m')
                    elev_part = f" · valley ~{elev_val:.1f} m ASL" if elev_val is not None else ''
                    spread_txt = f"~{dem_res['total_area_km2']:.1f} km² low-lying runoff zone (30m DEM{elev_part})"
                else:
                    spread_txt = f"~{max(s['max_radius_km'] for s in sources):.1f} km rainfall impact zone"

                base_props = {
                    'Location': loc_label,
                    'District': districts_hit,
                    'Time outlook': data['horizon_label'],
                    'Risk level': f"{overall_tier} · Live Heavy Rain Flash-Flood Watch",
                    'Estimated spread': spread_txt,
                    'AI Alert chance': f"Live JPS storm ({len(cluster)} active gauge{'s' if len(cluster) > 1 else ''})",
                    'Flash flood chance': peak_fp_text,
                    'Current level': f"Up to {peak_r1:.1f} mm/hr · {_jps_rain_intensity_label(peak_r1)} ({peak_today:.1f} mm today)",
                    'Predicted level': 'Live surface runoff / flash-flood risk',
                    'Nearby rain (3 closest)': ', '.join(f"{r['name']} ({float(r.get('rain_1h') or 0.0):.1f} mm/h)" for r in cluster[:3]),
                    '7-day ground wetness': _api_wetness_label(peak_api),
                    'Area note': area_note,
                    'Last updated': data['updated_myt'],
                    'Note': data['disclaimer'],
                }
                ramp = GRADIENT_RAMPS[overall_tier]
                cluster_key = '|'.join(sorted(r['name'] for r in cluster))
                if use_dem:
                    for band_idx, _th, rings in dem_res['bands']:
                        _frac, color, opacity = ramp[min(band_idx, len(ramp) - 1)]
                        geom = rings_to_geojson_geometry(rings)
                        if not geom:
                            continue
                        props = dict(base_props)
                        props.update({
                            'fill': color,
                            'fill-opacity': round(opacity * 0.90, 3),
                            'stroke': color,
                            'stroke-opacity': 0.0,
                            'stroke-width': 0,
                        })
                        features.append({
                            'type': 'Feature',
                            'id': f"rain-dem-{hashlib.sha256(cluster_key.encode()).hexdigest()[:10]}-b{band_idx}",
                            'geometry': geom,
                            'properties': props,
                        })
                else:
                    for src in sources:
                        for ring_idx, (frac, color, opacity) in enumerate(ramp):
                            geom = _gaussian_ellipse_polygon(src['lon'], src['lat'], src['max_radius_km'] * frac, src['river_angle'])
                            props = dict(base_props)
                            props.update({
                                'fill': color,
                                'fill-opacity': round(opacity * 0.85, 3),
                                'stroke': color,
                                'stroke-opacity': 0.0,
                                'stroke-width': 0,
                            })
                            src_key = f"{cluster_key}-{src['lon']}"
                            features.append({
                                'type': 'Feature',
                                'id': f"rain-grad-{hashlib.sha256(src_key.encode()).hexdigest()[:10]}-r{ring_idx}",
                                'geometry': geom,
                                'properties': props,
                            })

        return {'type': 'FeatureCollection', 'features': features}

    def simulate_rain(self, lon, lat, extra_rain_mm_hr=45.0, wetness_mode='live', horizon=3):
        """Backward-compatible single-point wrapper around multi-point interacting rainfall simulator."""
        return self.simulate_rain_multi(
            [{'lon': lon, 'lat': lat, 'rain': extra_rain_mm_hr}],
            wetness_mode=wetness_mode,
            horizon=horizon,
        )

    def simulate_rain_multi(self, spots, wetness_mode='live', horizon=3):
        """Read-only multi-point rainfall simulator combining live JPS rain, 7d API, live rivers, and 30m DEM.

        Routes hillside rainfall downhill (D8) into real valleys, couples with nearby live JPS river gauges,
        and merges/compounds overlapping storm basins on one shared 30m Copernicus DEM grid.
        """
        h = normalize_horizon(horizon)
        cleaned_spots = []
        for sp in (spots or [])[:12]:
            try:
                lo = float(sp['lon'])
                la = float(sp['lat'])
                rn = max(0.0, min(150.0, float(sp.get('rain', 45.0))))
            except (TypeError, ValueError, KeyError):
                continue
            if 100.70 <= lo <= 102.05 and 2.50 <= la <= 3.96:
                cleaned_spots.append({'lon': lo, 'lat': la, 'rain': rn})
        if not cleaned_spots:
            return {'error': 'No valid Selangor coordinates provided.', 'geojson': {'type': 'FeatureCollection', 'features': []}}

        data = self.compute(h)
        rain_points = data.get('rain_points') or []
        live_stations = data.get('stations') or []
        wet_presets = {'dry': 10.0, 'moist': 38.0, 'wet': 78.0, 'saturated': 125.0}
        mode = str(wetness_mode or 'live').strip().lower()
        dur_factor = {0: 1.0, 1: 1.25, 3: 1.85, 6: 2.35}.get(h, 1.85)

        sources = []
        spot_meta = []
        for idx, sp in enumerate(cleaned_spots, 1):
            lon, lat, extra = sp['lon'], sp['lat'], sp['rain']
            local = idw_nearest_rain([lon, lat], rain_points, k=3, max_km=20.0)
            live_1h = float(local['rain_1h']) if (local and local.get('rain_1h') is not None) else 0.0
            live_today = float(local['rain_today']) if (local and local.get('rain_today') is not None) else 0.0
            live_api = float(local['api_7d']) if (local and local.get('api_7d') is not None) else 15.0
            effective_api = wet_presets[mode] if mode in wet_presets else live_api

            # Check nearby live JPS river gauges within 4.5 km so simulated rain interacts with real river state!
            cos_lat = max(0.2, math.cos(math.radians(lat)))
            river_stress = 0.0
            river_note = None
            best_riv_km = 4.5
            for st in live_stations:
                coords = st.get('coordinates')
                if not coords:
                    continue
                dkm = math.hypot((coords[0] - lon) * 111.32 * cos_lat, (coords[1] - lat) * 110.57)
                if dkm < best_riv_km:
                    cat_score = {'danger': 1.0, 'warning': 0.7, 'alert': 0.4, 'normal': 0.0}.get(st.get('current_category'), 0.0)
                    slope_score = max(0.0, float(st.get('slope_m_hr') or 0.0)) * 1.2
                    stress = cat_score + slope_score
                    if stress > river_stress or river_note is None:
                        best_riv_km = dkm
                        river_stress = max(river_stress, min(1.2, stress))
                        if cat_score > 0 or (st.get('slope_m_hr') or 0.0) >= 0.05:
                            river_note = f"{st['station_name']} ({st['current_category']}, {dkm:.1f} km)"

            total_1h = round(live_1h + extra, 1)
            total_3h = round(total_1h * dur_factor, 1)
            wet_mult = 1.32 if effective_api >= 95.0 else (1.16 if effective_api >= 55.0 else (1.02 if effective_api >= 25.0 else 0.88))

            synth_slope = min(0.85, max(0.0, (total_1h / 55.0) * 0.40 * wet_mult + 0.18 * river_stress))
            s_norm_proxy = min(1.15, 0.22 + (total_1h / 75.0) * 0.50 * wet_mult + 0.30 * river_stress)
            fp, fp_text = _compute_flash_flood_prob(
                total_1h, total_3h, synth_slope, synth_slope * 0.85, synth_slope * 0.25, effective_api, s_norm_proxy, h
            )

            if total_1h > 60.0 or (total_1h >= 45.0 and (effective_api >= 85.0 or river_stress >= 0.4)):
                risk = 'Critical'
            elif total_1h >= 31.0 or (total_1h >= 22.0 and (effective_api >= 75.0 or river_stress >= 0.3)):
                risk = 'High'
            elif total_1h >= 11.0:
                risk = 'Elevated'
            else:
                risk = 'Low'

            elev_m = self.dem.elevation_at(lon, lat) if self.dem.ready else None
            coastal_flat = elev_m is not None and elev_m <= 10.0
            rain_angle = _nearest_river_angle(lon, lat, self.river_segments)
            excess_m = round(min(2.2, (total_1h / 45.0) * 0.85 * wet_mult + 0.45 * river_stress), 2)
            max_km = round(min(5.2, max(1.3, (1.35 + 0.042 * total_1h) * (1.18 if coastal_flat else 0.92) * (0.9 + 0.04 * min(h, 4)))), 1)

            sources.append({
                'lon': lon,
                'lat': lat,
                'risk_level': risk,
                'excess_m': excess_m,
                'max_radius_km': max_km,
                'coastal': coastal_flat,
                'river_angle': rain_angle,
            })
            spot_meta.append({
                'index': idx,
                'lon': round(lon, 5),
                'lat': round(lat, 5),
                'risk_level': risk,
                'live_rain_1h_mm': round(live_1h, 1),
                'live_rain_today_mm': round(live_today, 1),
                'extra_rain_mm_hr': round(extra, 1),
                'total_rain_1h_mm': total_1h,
                'live_api_text': _api_wetness_label(live_api),
                'effective_api_text': _api_wetness_label(effective_api),
                'flash_flood_prob_pct': fp,
                'flash_flood_text': fp_text,
                'nearby_river_interaction': river_note,
                'ground_elev_m': round(elev_m, 1) if elev_m is not None else None,
            })

        # Pick peak risk tier across all interacting points (boosted if multiple basins merge!).
        peak_rank = max(RISK_ORDER[m['risk_level']] for m in spot_meta)
        dem_res = self.dem.multi_point_terrain_spread(sources) if self.dem.ready else None
        merged_basins = (dem_res or {}).get('merged_basins', 0)
        if merged_basins > 0 and peak_rank < RISK_ORDER['Critical']:
            peak_rank += 1
        rank_to_risk = {v: k for k, v in RISK_ORDER.items()}
        overall_risk = rank_to_risk[peak_rank]
        peak_fp = min(99, max(m['flash_flood_prob_pct'] for m in spot_meta) + (6 * merged_basins))

        use_dem = bool(dem_res and dem_res.get('bands') and (dem_res.get('total_area_km2') or 0.0) >= 0.015)
        ramp = GRADIENT_RAMPS[overall_risk]
        features = []

        if use_dem:
            for band_idx, _th, rings in dem_res['bands']:
                _frac, color, opacity = ramp[min(band_idx, len(ramp) - 1)]
                geom = rings_to_geojson_geometry(rings)
                if not geom:
                    continue
                features.append({
                    'type': 'Feature',
                    'geometry': geom,
                    'properties': {'kind': 'flood', 'fill': color, 'fill_opacity': opacity, 'band': band_idx},
                })
            # Include D8 downhill runoff paths (dashed cyan lines showing water draining off hills into valleys).
            for fpath in dem_res.get('flow_paths') or []:
                features.append({
                    'type': 'Feature',
                    'geometry': {'type': 'LineString', 'coordinates': fpath},
                    'properties': {'kind': 'flow'},
                })
            for meta, sr in zip(spot_meta, dem_res.get('spots') or []):
                meta['valley_elev_m'] = sr['valley_elev_m']
                meta['spot_area_km2'] = sr['area_km2']
                meta['drained_downhill'] = sr['drained_downhill']
        else:
            for src in sources:
                compact_r = min(0.55, src['max_radius_km'] * 0.24)
                for ring_idx, (frac, color, opacity) in enumerate(GRADIENT_RAMPS[src['risk_level']]):
                    features.append({
                        'type': 'Feature',
                        'geometry': _gaussian_ellipse_polygon(src['lon'], src['lat'], compact_r * frac, src['river_angle']),
                        'properties': {'kind': 'flood', 'fill': color, 'fill_opacity': opacity, 'band': ring_idx},
                    })

        # Add numbered drop pins for every placed spot.
        for meta in spot_meta:
            pin_style = RISK_STYLES[meta['risk_level']]
            features.append({
                'type': 'Feature',
                'geometry': {'type': 'Point', 'coordinates': [meta['lon'], meta['lat']]},
                'properties': {
                    'kind': 'center',
                    'label': str(meta['index']),
                    'color': pin_style['pin'],
                    'stroke': '#ffffff',
                },
            })

        total_area = dem_res['total_area_km2'] if use_dem else round(sum(math.pi * (min(0.55, s['max_radius_km'] * 0.24) * 0.65) ** 2 for s in sources), 2)
        first = spot_meta[0]
        river_interactions = [m['nearby_river_interaction'] for m in spot_meta if m.get('nearby_river_interaction')]
        downhill_count = sum(1 for m in spot_meta if m.get('drained_downhill'))

        return {
            'summary': {
                'spot_count': len(spot_meta),
                'horizon_label': horizon_label(h),
                'risk_level': overall_risk,
                'flash_flood_prob_pct': peak_fp,
                'flooded_area_km2': total_area,
                'max_depth_m': (dem_res or {}).get('max_depth_m'),
                'merged_basins': merged_basins,
                'downhill_routed_spots': downhill_count,
                'river_interactions': river_interactions,
                'terrain_dem_used': use_dem,
                'wetness_mode': mode,
                # Backward-compatible fields from first/latest spot
                'lon': first['lon'],
                'lat': first['lat'],
                'ground_elev_m': first['ground_elev_m'],
                'valley_elev_m': first.get('valley_elev_m'),
                'live_rain_1h_mm': first['live_rain_1h_mm'],
                'extra_rain_mm_hr': first['extra_rain_mm_hr'],
                'total_rain_1h_mm': first['total_rain_1h_mm'],
                'live_api_text': first['live_api_text'],
                'effective_api_text': first['effective_api_text'],
                'spots': spot_meta,
            },
            'geojson': {'type': 'FeatureCollection', 'features': features},
        }

    def live_rain_runoff(self, metric='1h', min_mm=11.0, count_only=False):
        """Compute live 30m DEM terrain runoff directly from all currently raining JPS rain gauges.

        Uses each gauge's exact actual measured rainfall (Last 1h mm/hr or Today total mm),
        live 7-day ground wetness (API), and nearby live JPS river gauges, clustering neighbouring
        raining gauges onto one shared 30m Copernicus DEM grid so runoff merges and compounds naturally.
        """
        m = 'today' if str(metric or '').strip().lower() == 'today' else '1h'
        try:
            thresh = max(1.0, min(150.0, float(min_mm)))
        except (TypeError, ValueError):
            thresh = 11.0 if m == '1h' else 20.0

        data = self.compute(0)
        rain_points = data.get('rain_points') or []
        live_stations = data.get('stations') or []

        def _val(rp):
            return float(rp.get('rain_today') or 0.0) if m == 'today' else float(rp.get('rain_1h') or 0.0)

        def _dedupe_gauges(items):
            kept = []
            for rp in items:
                lo, la = rp['xy']
                cos_l = max(0.2, math.cos(math.radians(la)))
                if any(
                    math.hypot((lo - a['xy'][0]) * 111.32 * cos_l, (la - a['xy'][1]) * 110.57) < 0.45
                    for a in kept
                ):
                    continue
                kept.append(rp)
            return kept

        # Filter to gauges with valid coords and reading >= threshold, sorted highest first.
        valid_rps = [
            rp for rp in rain_points
            if rp.get('xy') and 100.70 <= rp['xy'][0] <= 102.05 and 2.50 <= rp['xy'][1] <= 3.96
        ]
        candidates = [rp for rp in valid_rps if _val(rp) >= thresh]
        candidates.sort(key=lambda rp: (_val(rp), float(rp.get('rain_today') or 0.0)), reverse=True)

        # Deduplicate co-located (F2)/legacy gauges within 0.45 km (keeping the stronger actual reading).
        active = _dedupe_gauges(candidates)[:28]

        # Quick deduplicated summary counts across all gauges for the front-page live badge.
        r1_sorted = sorted(
            (rp for rp in valid_rps if float(rp.get('rain_1h') or 0.0) >= 5.0),
            key=lambda rp: float(rp.get('rain_1h') or 0.0),
            reverse=True,
        )
        r1_deduped = _dedupe_gauges(r1_sorted)
        mod_count = sum(1 for rp in r1_deduped if float(rp.get('rain_1h') or 0.0) >= 11.0)
        heavy_count = sum(1 for rp in r1_deduped if float(rp.get('rain_1h') or 0.0) >= 31.0)
        light_plus_count = len(r1_deduped)
        peak_rp = active[0] if active else None

        if count_only:
            return {
                'ready': True,
                'metric': m,
                'min_mm': thresh,
                'active_gauge_count': len(active),
                'badge_count_1h_mod': mod_count,
                'badge_count_1h_heavy': heavy_count,
                'badge_count_1h_5mm': light_plus_count,
                'peak_gauge': (
                    {
                        'name': peak_rp['name'],
                        'district': peak_rp['district'],
                        'value_mm': round(_val(peak_rp), 1),
                        'rain_1h': round(float(peak_rp.get('rain_1h') or 0.0), 1),
                        'rain_today': round(float(peak_rp.get('rain_today') or 0.0), 1),
                    }
                    if peak_rp else None
                ),
                'updated_myt': data['updated_myt'],
            }

        if not active:
            return {
                'ready': True,
                'metric': m,
                'min_mm': thresh,
                'unit': 'mm today' if m == 'today' else 'mm/hr',
                'updated_myt': data['updated_myt'],
                'active_gauge_count': 0,
                'cluster_count': 0,
                'merged_basins': 0,
                'total_area_km2': 0.0,
                'overall_risk': 'Low',
                'clusters': [],
                'top_gauges': [],
                'geojson': {'type': 'FeatureCollection', 'features': []},
            }

        # Single-linkage spatial clustering (9.5 km) so neighbouring raining gauges share ONE 30m DEM grid
        # and their downhill runoff merges & compounds naturally!
        clusters = []
        visited = [False] * len(active)
        for i in range(len(active)):
            if visited[i]:
                continue
            visited[i] = True
            q = [i]
            grp = []
            while q:
                cur = q.pop()
                grp.append(active[cur])
                lo1, la1 = active[cur]['xy']
                cos_l = max(0.2, math.cos(math.radians(la1)))
                for j in range(len(active)):
                    if visited[j]:
                        continue
                    lo2, la2 = active[j]['xy']
                    if math.hypot((lo2 - lo1) * 111.32 * cos_l, (la2 - la1) * 110.57) <= 9.5:
                        visited[j] = True
                        q.append(j)
            clusters.append(grp)

        rank_to_risk = {v: k for k, v in RISK_ORDER.items()}
        features = []
        cluster_summaries = []
        all_gauge_rows = []
        total_area = 0.0
        total_merged = 0
        overall_peak_rank = 0

        for cid, grp in enumerate(clusters, 1):
            sources = []
            grp_peak_rank = 0
            grp_river_notes = []
            grp_gauge_meta = []

            for rp in grp:
                lon, lat = rp['xy']
                r1 = float(rp.get('rain_1h') or 0.0)
                rtod = float(rp.get('rain_today') or 0.0)
                api = float(rp.get('api_7d') or 15.0)
                val = rtod if m == 'today' else r1
                # Convert Today cumulative rain cleanly into an effective runoff intensity equivalent
                # (e.g., 60 mm accumulated today ~ 35 mm/h runoff stress on soaked soil).
                eff_mm_hr = (rtod * 0.58) if m == 'today' else r1

                # Couple with nearby live JPS river gauges within 4.5 km.
                cos_l = max(0.2, math.cos(math.radians(lat)))
                river_stress = 0.0
                for st in live_stations:
                    coords = st.get('coordinates')
                    if not coords:
                        continue
                    dkm = math.hypot((coords[0] - lon) * 111.32 * cos_l, (coords[1] - lat) * 110.57)
                    if dkm < 4.5:
                        cat_sc = {'danger': 1.0, 'warning': 0.7, 'alert': 0.4, 'normal': 0.0}.get(st.get('current_category'), 0.0)
                        sl_sc = max(0.0, float(st.get('slope_m_hr') or 0.0)) * 1.2
                        stress = min(1.2, cat_sc + sl_sc)
                        if stress > river_stress:
                            river_stress = stress
                            if cat_sc > 0 or (st.get('slope_m_hr') or 0.0) >= RISING_WATCH_NEAR_ALERT_SLOPE:
                                note = f"{st['station_name']} ({st['current_category']})"
                                if note not in grp_river_notes:
                                    grp_river_notes.append(note)

                wet_mult = 1.28 if api >= 95.0 else (1.14 if api >= 55.0 else (1.0 if api >= 25.0 else 0.88))

                # Risk classification aligned to official Public InfoBanjir / JPS Selangor scale.
                if eff_mm_hr > 60.0 or (eff_mm_hr >= 45.0 and (api >= 85.0 or river_stress >= 0.4)):
                    risk = 'Critical'
                elif eff_mm_hr >= 31.0 or (eff_mm_hr >= 22.0 and (api >= 75.0 or river_stress >= 0.3)):
                    risk = 'High'
                elif eff_mm_hr >= 11.0:
                    risk = 'Elevated'
                else:
                    risk = 'Low'
                grp_peak_rank = max(grp_peak_rank, RISK_ORDER[risk])

                elev_m = self.dem.elevation_at(lon, lat) if self.dem.ready else None
                coastal_flat = elev_m is not None and elev_m <= 10.0
                rain_angle = _nearest_river_angle(lon, lat, self.river_segments)
                # Honest physics scaling: light/moderate rain (5-20 mm/h) stays compact & localized;
                # heavy/very heavy rain (31-60+ mm/h) drives deeper & wider valley accumulation.
                excess_m = round(min(2.1, (eff_mm_hr / 48.0) * 0.78 * wet_mult + 0.40 * river_stress), 2)
                max_km = round(min(4.8, max(0.95, (0.85 + 0.045 * eff_mm_hr) * (1.14 if coastal_flat else 0.90))), 2)

                sources.append({
                    'lon': lon,
                    'lat': lat,
                    'risk_level': risk,
                    'excess_m': excess_m,
                    'max_radius_km': max_km,
                    'coastal': coastal_flat,
                    'river_angle': rain_angle,
                })
                row = {
                    'name': rp['name'],
                    'district': rp['district'],
                    'lon': round(lon, 5),
                    'lat': round(lat, 5),
                    'rain_1h': round(r1, 1),
                    'rain_today': round(rtod, 1),
                    'value_mm': round(val, 1),
                    'api_7d': round(api, 1),
                    'api_text': _api_wetness_label(api),
                    'jps_category': (
                        f"Today Total ({round(rtod, 1)} mm · {round(r1, 1)} mm/h now)"
                        if m == 'today'
                        else _jps_rain_intensity_label(r1)
                    ),
                    'risk_level': risk,
                    'elev_m': round(elev_m, 1) if elev_m is not None else None,
                }
                grp_gauge_meta.append(row)
                all_gauge_rows.append(row)

            dem_res = self.dem.multi_point_terrain_spread(sources) if self.dem.ready else None
            merged = int((dem_res or {}).get('merged_basins', 0))
            if merged > 0 and grp_peak_rank < RISK_ORDER['Critical'] and max(s['excess_m'] for s in sources) >= 0.45:
                grp_peak_rank += 1
            cluster_risk = rank_to_risk[grp_peak_rank]
            overall_peak_rank = max(overall_peak_rank, grp_peak_rank)
            total_merged += merged

            use_dem = bool(dem_res and dem_res.get('bands') and (dem_res.get('total_area_km2') or 0.0) >= 0.015)
            area_km2 = round(float(dem_res['total_area_km2']), 2) if use_dem else round(sum(math.pi * (min(0.45, s['max_radius_km'] * 0.22) * 0.65) ** 2 for s in sources), 2)
            total_area += area_km2

            lead = grp_gauge_meta[0]
            districts_txt = ', '.join(sorted({g['district'] for g in grp_gauge_meta if g.get('district')})) or lead['district']
            unit_lbl = 'mm today' if m == 'today' else 'mm/hr'
            gauges_summary = ', '.join(f"{g['name']} ({g['value_mm']} {unit_lbl})" for g in grp_gauge_meta[:5])
            if len(grp_gauge_meta) > 5:
                gauges_summary += f" +{len(grp_gauge_meta) - 5} more"
            first_spot = ((dem_res or {}).get('spots') or [{}])[0]
            valley_elev = first_spot.get('valley_elev_m') or lead.get('elev_m')
            cluster_title = (
                f"{lead['name']} ({lead['district']})"
                if len(grp_gauge_meta) == 1
                else f"{districts_txt} Rain Cluster ({len(grp_gauge_meta)} live gauges)"
            )
            c_props = {
                'kind': 'flood',
                'cluster_id': cid,
                'cluster_title': cluster_title,
                'districts': districts_txt,
                'risk_level': cluster_risk,
                'gauge_count': len(grp_gauge_meta),
                'peak_mm': lead['value_mm'],
                'unit': unit_lbl,
                'jps_category': lead['jps_category'],
                'area_km2': area_km2,
                'merged_basins': merged,
                'valley_elev_m': valley_elev,
                'wetness': lead['api_text'],
                'river_note': ', '.join(grp_river_notes[:2]) if grp_river_notes else 'No Alert+ river within 4.5 km',
                'gauges_text': gauges_summary,
                'updated_myt': data['updated_myt'],
            }

            ramp = GRADIENT_RAMPS[cluster_risk]
            if use_dem:
                for band_idx, _th, rings in dem_res['bands']:
                    _frac, color, opacity = ramp[min(band_idx, len(ramp) - 1)]
                    geom = rings_to_geojson_geometry(rings)
                    if not geom:
                        continue
                    props = dict(c_props)
                    props.update({'fill': color, 'fill_opacity': round(opacity * 0.92, 3), 'band': band_idx})
                    features.append({'type': 'Feature', 'geometry': geom, 'properties': props})
                for fpath in dem_res.get('flow_paths') or []:
                    features.append({
                        'type': 'Feature',
                        'geometry': {'type': 'LineString', 'coordinates': fpath},
                        'properties': {'kind': 'flow', 'cluster_id': cid},
                    })
            else:
                for src in sources:
                    for ring_idx, (frac, color, opacity) in enumerate(GRADIENT_RAMPS[src['risk_level']]):
                        props = dict(c_props)
                        props.update({'fill': color, 'fill_opacity': round(opacity * 0.85, 3), 'band': ring_idx})
                        features.append({
                            'type': 'Feature',
                            'geometry': _gaussian_ellipse_polygon(src['lon'], src['lat'], src['max_radius_km'] * frac, src['river_angle']),
                            'properties': props,
                        })

            for g in grp_gauge_meta:
                pin_style = RISK_STYLES[g['risk_level']]
                features.append({
                    'type': 'Feature',
                    'geometry': {'type': 'Point', 'coordinates': [g['lon'], g['lat']]},
                    'properties': {
                        'kind': 'gauge',
                        'name': g['name'],
                        'district': g['district'],
                        'value_mm': g['value_mm'],
                        'rain_1h': g['rain_1h'],
                        'rain_today': g['rain_today'],
                        'unit': unit_lbl,
                        'label': f"{g['value_mm']:.0f}",
                        'jps_category': g['jps_category'],
                        'risk_level': g['risk_level'],
                        'elev_m': g['elev_m'],
                        'wetness': g['api_text'],
                        'color': pin_style['pin'],
                        'updated_myt': data['updated_myt'],
                    },
                })

            cluster_summaries.append({
                'id': cid,
                'title': cluster_title,
                'districts': districts_txt,
                'risk_level': cluster_risk,
                'gauge_count': len(grp_gauge_meta),
                'peak_mm': lead['value_mm'],
                'area_km2': area_km2,
                'merged_basins': merged,
                'center': [lead['lon'], lead['lat']],
            })

        all_gauge_rows.sort(key=lambda g: g['value_mm'], reverse=True)
        return {
            'ready': True,
            'metric': m,
            'min_mm': thresh,
            'unit': 'mm today' if m == 'today' else 'mm/hr',
            'updated_myt': data['updated_myt'],
            'active_gauge_count': len(active),
            'cluster_count': len(cluster_summaries),
            'merged_basins': total_merged,
            'total_area_km2': round(total_area, 2),
            'overall_risk': rank_to_risk[overall_peak_rank],
            'clusters': cluster_summaries,
            'top_gauges': all_gauge_rows[:10],
            'geojson': {'type': 'FeatureCollection', 'features': features},
        }

    def stations_geojson(self, horizon=3, demo=False):
        data = self.compute(horizon)
        features = []
        pool = list(data['stations'])
        if demo:
            pool.extend(self._demo_storm_stations(horizon, utc_now().astimezone(MYT)))
        for st in pool:
            if not st['coordinates']:
                continue
            if not _is_notable_watch_station(st, include_spikes=True):
                continue
            dry_tidal = _is_dry_tidal_alert(st)
            style = DRY_TIDAL_STYLE if dry_tidal else RISK_STYLES[st['risk_level']]
            th = st['thresholds_m']
            th_parts = [f"{k.title()} {th[k]:.2f}m" for k in ('alert', 'warning', 'danger') if th.get(k) is not None]
            risk_label = (
                'Low (Unconfirmed sensor jump)' if st.get('sensor_spike')
                else (_dry_tidal_risk_label(st) if dry_tidal else f"{st['risk_level']} (Experimental)")
            )
            cause_text = (
                'Ocean high tide (dry — no local rain flooding)'
                if dry_tidal else (
                    'Unconfirmed single-reading sensor jump' if st.get('sensor_spike') else (
                        'Compound: ocean high tide + active rainfall'
                        if (st.get('is_tidal') or st.get('coastal')) and float(st.get('rain_3h_mm') or 0.0) >= 5.0
                        else 'Active rainfall / rising river'
                    )
                )
            )
            ml = st.get('ml_pred')
            if ml and ml.get('alert_prob_pct') is not None:
                ml_text = f"{ml['alert_prob_pct']:.1f}% chance of Alert or higher"
            elif data['horizon_hours'] == 0:
                ml_text = 'Select +1h, +3h, or +6h to view'
            else:
                ml_text = 'Unavailable (no official JPS limits for this gauge)'
            stage_text = f"{st['water_level_m']:.2f} m ({st['trend_text']})"
            if st.get('s_norm_pct') is not None:
                stage_text += f" · {st['s_norm_pct']}% to Danger"
            props = {
                'Location': f"{st['station_name']} · {st['district']}",
                'Station code': st['station_code'],
                'District': st['district'],
                'Time outlook': data['horizon_label'],
                'Risk level': risk_label,
                'Cause': cause_text,
                'dry_tidal': dry_tidal,
                'Reading check': st['mfd_text'],
                'AI Alert chance': ml_text,
                'Flash flood chance': st['flash_flood_text'],
                'Estimated spread': (
                    f"~{st['spread_km']:.1f} km max reach (30m DEM · ground ~{st['dem_elev_m']:.1f} m ASL)"
                    if st.get('dem_elev_m') is not None else f"~{st['spread_km']:.1f} km radius"
                ),
                'Current level': stage_text,
                'Predicted level': f"{st['projected_level_m']:.2f} m ({data['horizon_label']})",
                'Time to next limit': st['eta_text'],
                'Nearby rain (3 closest)': st['local_rain_text'],
                'Past 3h area rain': f"{st['rain_3h_mm']:.1f} mm (JPS)",
                'Upcoming Storm Watch': st.get('storm_watch_text') or 'Not loaded',
                'Upstream river wave': st.get('upstream_note') or f"None active ({st.get('basin', 'River').title()} basin)",
                'Port Klang tide': st.get('tide_note') or 'Inland river (non-tidal)',
                '7-day ground wetness': st['api_text'],
                'Area note': st['catchment_note'],
                'Official JPS limits': ' · '.join(th_parts) if th_parts else 'Not published',
                'Last updated': st['observed_at_myt'],
                'Note': data['disclaimer'],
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
            and _is_notable_watch_station(s, include_spikes=True)
        ][:12]
        district_token = target.replace(' ', '_') if target else 'ALL'
        return {
            'horizon_hours': data['horizon_hours'],
            'horizon_label': data['horizon_label'],
            'updated_myt': data['updated_myt'],
            'ml_model_trained_at': data.get('ml_model_trained_at'),
            'port_klang_tide': data.get('tide_summary'),
            'model_verification': self.ml.scorecard(),
            'disclaimer': data['disclaimer'],
            'districts': [
                {
                    'district': d['district'],
                    'risk_level': d['risk_level'],
                    'drivers': d['drivers'],
                    'active_gauges': d['active_gauges'],
                    'rain_3h_mm': d['rain_3h_mm'],
                    'hour_rain_max_mm': d['hour_rain_max_mm'],
                    'today_rain_max_mm': d['today_rain_max_mm'],
                    'api_7d_avg_mm': d['api_7d_avg_mm'],
                    'max_ml_alert_prob_pct': d['max_ml_alert_prob_pct'],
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
                    'mfd_status': s['mfd_text'],
                    'ml_alert_prob_pct': (s['ml_pred'] or {}).get('alert_prob_pct'),
                    'flash_flood_prob_pct': s['flash_flood_prob_pct'],
                    'estimated_spread_km': s['spread_km'],
                    'current_category': s['current_category'],
                    'water_level_m': s['water_level_m'],
                    'projected_level_m': s['projected_level_m'],
                    'trend': s['trend_text'],
                    'eta': s['eta_text'],
                    'local_rain': s['local_rain_text'],
                    'storm_watch_incoming': s.get('storm_watch_text'),
                    'upstream_river_wave': s.get('upstream_note'),
                    'basin': s.get('basin'),
                    'api_7d': s['api_text'],
                    'coastal_zone': s['coastal'],
                    'dry_tidal': _is_dry_tidal_alert(s),
                    'rain_3h_mm': s['rain_3h_mm'],
                    'observed_at_myt': s['observed_at_myt'],
                }
                for s in stations
            ],
            'map_action': f"[[viz:flood_forecast:{data['horizon_hours']}:{district_token}]]",
        }
