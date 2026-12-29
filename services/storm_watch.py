"""48-hour AI Ensemble Storm Watch powered by Google DeepMind WeatherNext 3 (0.1° hourly, 64-member FGN)
with automatic fallback & side-by-side comparison to free ECMWF AIFS ENS (51 members, 0.25° 6h) via dynamical.org,
plus official METMalaysia weather warnings (data.gov.my).
"""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import math
import threading
import time
import urllib.request

import numpy as np

from monitoring_store import MYT, utc_now
from selangor_dem import PROJECT_PATH, _rdp_simplify, _trace_mask_polygons

CACHE_PATH = Path(__file__).resolve().with_name('storm_watch_cache.json')
WN3_CACHE_PATH = Path(__file__).resolve().with_name('storm_watch_wn3_cache.json')
CACHE_SCHEMA_VERSION = 8
REFRESH_INTERVAL_SECONDS = 45 * 60
WARNING_REFRESH_SECONDS = 15 * 60

AIFS_ENS_URL = (
    'https://dynamical-ecmwf-aifs-ens.s3.us-west-2.amazonaws.com/'
    'ecmwf-aifs-ens-forecast/v0.1.0.icechunk'
)
WN3_STATS_BUCKET = 'weathernext_3_0_0_statistics'
WN3_STATS_PREFIX = 'zarr/predictions.zarr'
MET_WARNING_URL = 'https://api.data.gov.my/weather/warning?limit=20'

# Bounding box wider than Selangor so approaching storms over Straits of Malacca & Pahang are visible.
BBOX_LON_MIN = 99.50
BBOX_LON_MAX = 103.50
BBOX_LAT_MIN = 1.50
BBOX_LAT_MAX = 5.00

# Selangor + KL + Putrajaya core bounding box for peak-rainfall stats & chart.
SELANGOR_LON_MIN = 100.78
SELANGOR_LON_MAX = 101.98
SELANGOR_LAT_MIN = 2.58
SELANGOR_LAT_MAX = 3.88

DISTRICT_POINTS = [
    ('Sabak Bernam', 100.99, 3.77),
    ('Kuala Selangor', 101.25, 3.35),
    ('Hulu Selangor', 101.66, 3.55),
    ('Gombak', 101.70, 3.26),
    ('Klang', 101.44, 3.04),
    ('Shah Alam / Petaling', 101.55, 3.08),
    ('Kuala Lumpur', 101.69, 3.15),
    ('Putrajaya', 101.69, 2.93),
    ('Hulu Langat', 101.82, 3.02),
    ('Kuala Langat', 101.50, 2.82),
    ('Sepang', 101.71, 2.75),
]

# Smooth 8-band progressive radar colour ramp calibrated to tropical Malaysia 6-hour rainfall (mm / 6h).
# Trace drizzle (< 2.5 mm / 6h) stays unshaded; outer 2.5 mm fringe is whisper-faint so centralized
# storm cores visibly pop out brighter inside the rain footprint (Windy / radar style).
RAIN_BANDS_6H = [
    (2.5,  '#38bdf8', 0.09, 'Light'),        # whisper-faint light-rain fringe
    (3.5,  '#38bdf8', 0.14, 'Light'),        # centralized light-rain core
    (5.0,  '#22d3ee', 0.19, 'Light'),        # stronger light-to-moderate core
    (7.0,  '#facc15', 0.26, 'Moderate'),     # Moderate storm band
    (11.0, '#eab308', 0.30, 'Moderate'),     # strong Moderate core
    (15.0, '#fb923c', 0.36, 'Heavy'),        # Heavy storm band
    (24.0, '#ef4444', 0.42, 'Very Heavy'),   # intense storm core
    (35.0, '#b91c1c', 0.48, 'Very Heavy'),   # extreme monsoon core
]

# Smooth 8-band progressive radar colour ramp calibrated to WeatherNext 3 native 0.1° (~10 km) hourly rainfall (mm/hr).
RAIN_BANDS_1H = [
    (0.5,  '#38bdf8', 0.09, 'Light'),        # whisper-faint light-rain fringe
    (1.2,  '#38bdf8', 0.15, 'Light'),        # light-rain cell
    (2.5,  '#22d3ee', 0.21, 'Light'),        # active light-to-moderate core
    (5.0,  '#facc15', 0.28, 'Moderate'),     # JPS Moderate storm cell
    (10.0, '#eab308', 0.33, 'Moderate'),     # strong Moderate core
    (15.0, '#fb923c', 0.39, 'Heavy'),        # JPS Heavy thunderstorm cell
    (25.0, '#ef4444', 0.45, 'Very Heavy'),   # intense storm core
    (40.0, '#b91c1c', 0.50, 'Very Heavy'),   # extreme convective cell
]


def _jps_storm_category(mm_6h):
    """Classify 6-hour accumulated rain & estimated peak 1h convective burst into JPS terms."""
    v = float(mm_6h or 0.0)
    if v < 2.5:
        return 'Dry / Trace'
    if v < 7.0:
        return 'Light'
    if v < 15.0:
        return 'Moderate'
    if v < 30.0:
        return 'Heavy'
    return 'Very Heavy'


def _jps_storm_category_1h(mm_1h):
    """Classify 0.1° (~10 km) hourly rainfall average into JPS Malaysia local storm intensity tiers."""
    v = float(mm_1h or 0.0)
    if v < 0.5:
        return 'Dry / Trace'
    if v < 5.0:
        return 'Light'
    if v < 15.0:
        return 'Moderate'
    if v < 30.0:
        return 'Heavy'
    return 'Very Heavy'


def _est_peak_1h_from_10km(mm_1h):
    """Estimate local point-gauge peak from a 0.1° (~10 km) hourly grid cell average (~1.4x convective factor)."""
    v = max(0.0, float(mm_1h or 0.0))
    if v < 0.3:
        return 0.0
    return round(min(120.0, v * 1.4), 1)


def _est_peak_1h_range_from_10km(mm_1h):
    v = max(0.0, float(mm_1h or 0.0))
    if v < 0.5:
        return [0, max(1, int(round(v * 1.5)))]
    lo = max(1, int(round(min(100.0, v * 1.15))))
    hi = max(lo + 1, int(round(min(130.0, v * 1.65))))
    return [lo, hi]


def _prob_exceed_from_quantiles(q10, q25, q50, q75, q90, threshold):
    """Estimate P(X >= threshold) in [0..1] from 64-member quantiles (p10, p25, p50, p75, p90)."""
    # Vectorized numpy helper over 2D grids.
    qs = np.stack([q10, q25, q50, q75, q90], axis=0)
    ps = np.array([0.10, 0.25, 0.50, 0.75, 0.90], dtype=np.float32)
    out = np.zeros_like(q50, dtype=np.float32)
    # Above q90 -> extrapolate tail up to 0.10 * (q90 / threshold)
    m_hi = threshold > q90
    out[m_hi] = np.clip(0.10 * (q90[m_hi] / max(1e-4, threshold)), 0.0, 0.10)
    # Below q10 -> >= 90%
    m_lo = threshold <= q10
    out[m_lo] = 0.95
    # Piecewise linear CDF interpolation between adjacent quantile pairs
    for i in range(4):
        lo_q, hi_q = qs[i], qs[i + 1]
        in_seg = (~m_hi) & (~m_lo) & (threshold >= lo_q) & (threshold <= hi_q)
        if not np.any(in_seg):
            continue
        denom = np.maximum(1e-5, hi_q[in_seg] - lo_q[in_seg])
        frac = (threshold - lo_q[in_seg]) / denom
        cdf = ps[i] + frac * (ps[i + 1] - ps[i])
        out[in_seg] = np.clip(1.0 - cdf, 0.0, 1.0)
    return out


def _est_peak_1h_from_6h(mm_6h):
    """Estimate realistic local rain-gauge peak 1-hour intensity (mm/hr) from a 0.25-deg (~25 km) 6h grid average.

    Global 25 km models spatially smooth localized tropical thunderstorms (~3-8 km wide) and spread them
    over a 6h window. Calibrated against live Selangor JPS gauges (~2.1x convective downscaling factor,
    e.g. 7.7 mm/6h grid avg -> ~13-19 mm/hr JPS Moderate local peak).
    """
    v = max(0.0, float(mm_6h or 0.0))
    if v < 0.5:
        return 0.0
    return round(min(110.0, v * 2.1), 1)


def _est_peak_1h_range(mm_6h):
    """Return [low, high] estimated local JPS rain-gauge peak burst (mm/hr) from a 25 km 6h model average."""
    v = max(0.0, float(mm_6h or 0.0))
    if v < 2.5:
        return [0, max(1, int(round(v * 2.0)))]
    lo = max(1, int(round(min(95.0, v * 1.7))))
    hi = max(lo + 1, int(round(min(120.0, v * 2.5))))
    return [lo, hi]


def _upsample_bilinear(grid, factor=4):
    """Pure-NumPy smooth bilinear upsampling + gentle 3x3 box smoothing for silky radar contours."""
    h, w = grid.shape
    nh = (h - 1) * factor + 1
    nw = (w - 1) * factor + 1
    ys = np.linspace(0, h - 1, nh)
    xs = np.linspace(0, w - 1, nw)
    y0 = np.floor(ys).astype(int)
    x0 = np.floor(xs).astype(int)
    y1 = np.minimum(y0 + 1, h - 1)
    x1 = np.minimum(x0 + 1, w - 1)
    wy = (ys - y0)[:, None]
    wx = (xs - x0)[None, :]
    out = (
        grid[y0[:, None], x0[None, :]] * (1 - wy) * (1 - wx)
        + grid[y0[:, None], x1[None, :]] * (1 - wy) * wx
        + grid[y1[:, None], x0[None, :]] * wy * (1 - wx)
        + grid[y1[:, None], x1[None, :]] * wy * wx
    ).astype(np.float32)
    # Two light 3x3 smoothing passes remove 0.25-deg diamond grid artifacts cleanly.
    for _ in range(2):
        p = np.pad(out, 1, mode='edge')
        out = (
            p[0:nh, 0:nw] + 2 * p[0:nh, 1:nw + 1] + p[0:nh, 2:nw + 2]
            + 2 * p[1:nh + 1, 0:nw] + 4 * p[1:nh + 1, 1:nw + 1] + 2 * p[1:nh + 1, 2:nw + 2]
            + p[2:nh + 2, 0:nw] + 2 * p[2:nh + 2, 1:nw + 1] + p[2:nh + 2, 2:nw + 2]
        ) / 16.0
    return out


def _bilinear_sample(grid, lats_desc, lons_asc, lat, lon):
    """Sample a lat-descending, lon-ascending 2D grid at any (lat, lon)."""
    lat_max, lat_min = float(lats_desc[0]), float(lats_desc[-1])
    lon_min, lon_max = float(lons_asc[0]), float(lons_asc[-1])
    h, w = grid.shape
    if lat > lat_max or lat < lat_min or lon < lon_min or lon > lon_max:
        return 0.0
    rf = (lat_max - lat) / max(1e-6, lat_max - lat_min) * (h - 1)
    cf = (lon - lon_min) / max(1e-6, lon_max - lon_min) * (w - 1)
    r0 = max(0, min(h - 2, int(rf)))
    c0 = max(0, min(w - 2, int(cf)))
    dr = max(0.0, min(1.0, rf - r0))
    dc = max(0.0, min(1.0, cf - c0))
    val = (
        grid[r0, c0] * (1 - dr) * (1 - dc)
        + grid[r0, c0 + 1] * (1 - dr) * dc
        + grid[r0 + 1, c0] * dr * (1 - dc)
        + grid[r0 + 1, c0 + 1] * dr * dc
    )
    return float(val)


def _regrid_bilinear(src_grid, src_lats_desc, src_lons_asc, dst_lats_desc, dst_lons_asc):
    """Vectorized 2D bilinear regridding from a lat-descending, lon-ascending source grid onto target axes."""
    h, w = src_grid.shape
    lat_max, lat_min = float(src_lats_desc[0]), float(src_lats_desc[-1])
    lon_min, lon_max = float(src_lons_asc[0]), float(src_lons_asc[-1])
    rf = np.clip((lat_max - dst_lats_desc) / max(1e-6, lat_max - lat_min) * (h - 1), 0.0, h - 1.0)
    cf = np.clip((dst_lons_asc - lon_min) / max(1e-6, lon_max - lon_min) * (w - 1), 0.0, w - 1.0)
    r0 = np.minimum(np.floor(rf).astype(int), h - 2)
    c0 = np.minimum(np.floor(cf).astype(int), w - 2)
    dr = (rf - r0)[:, None]
    dc = (cf - c0)[None, :]
    out = (
        src_grid[r0[:, None], c0[None, :]] * (1.0 - dr) * (1.0 - dc)
        + src_grid[r0[:, None], c0[None, :] + 1] * (1.0 - dr) * dc
        + src_grid[r0[:, None] + 1, c0[None, :]] * dr * (1.0 - dc)
        + src_grid[r0[:, None] + 1, c0[None, :] + 1] * dr * dc
    )
    return out.astype(np.float32)


def _wind_arrow_features(u_grid, v_grid, lats_desc, lons_asc, rain_grid):
    """Build a clean, evenly spaced field of wind direction arrows (~13 km spacing) across Selangor."""
    features = []
    # Sample on a smooth 0.12-deg (~13 km) grid inside Selangor so ~25-35 crisp arrows show the full flow.
    step_deg = 0.12
    lat = SELANGOR_LAT_MAX + 0.04
    while lat >= SELANGOR_LAT_MIN - 0.04:
        lon = SELANGOR_LON_MIN - 0.04
        while lon <= SELANGOR_LON_MAX + 0.04:
            u = _bilinear_sample(u_grid, lats_desc, lons_asc, lat, lon)
            v = _bilinear_sample(v_grid, lats_desc, lons_asc, lat, lon)
            speed = math.hypot(u, v)
            if speed >= 0.4:
                length = min(0.082, max(0.042, 0.036 + speed * 0.0075))
                ux, uy = u / speed, v / speed
                # Center arrow on (lon, lat) for balanced visual rhythm.
                half = length * 0.5
                lon1, lat1 = lon - ux * half, lat - uy * half
                lon2, lat2 = lon + ux * half, lat + uy * half
                head_len = length * 0.38
                ang = math.atan2(uy, ux)
                w1_lon = lon2 - head_len * math.cos(ang - 0.55)
                w1_lat = lat2 - head_len * math.sin(ang - 0.55)
                w2_lon = lon2 - head_len * math.cos(ang + 0.55)
                w2_lat = lat2 - head_len * math.sin(ang + 0.55)
                rain_here = _bilinear_sample(rain_grid, lats_desc, lons_asc, lat, lon)
                features.append({
                    'type': 'Feature',
                    'geometry': {
                        'type': 'MultiLineString',
                        'coordinates': [
                            [[round(lon1, 4), round(lat1, 4)], [round(lon2, 4), round(lat2, 4)]],
                            [[round(w1_lon, 4), round(w1_lat, 4)], [round(lon2, 4), round(lat2, 4)], [round(w2_lon, 4), round(w2_lat, 4)]],
                        ],
                    },
                    'properties': {
                        'kind': 'wind',
                        'speed_kmh': round(speed * 3.6, 1),
                        'in_rain': rain_here >= 2.5,
                    },
                })
            lon += step_deg
        lat -= step_deg
    return features


def _ring_signed_area(ring):
    """Shoelace signed area in (lon, lat): <0 is outer wet boundary from _trace_mask_polygons, >0 is a dry hole."""
    s = 0.0
    for i in range(len(ring) - 1):
        s += ring[i][0] * ring[i + 1][1] - ring[i + 1][0] * ring[i][1]
    return 0.5 * s


def _point_in_ring(pt, ring):
    x, y = pt[0], pt[1]
    inside = False
    n = len(ring) - 1
    for i in range(n):
        x1, y1 = ring[i]
        x2, y2 = ring[i + 1]
        if (y1 > y) != (y2 > y):
            x_int = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if x < x_int:
                inside = not inside
    return inside


def _rings_to_geometry(rings):
    """Convert Marching-Squares rings into valid RFC 7946 Polygon/MultiPolygon with dry holes properly cut out."""
    outers = []
    holes = []
    for r in rings:
        if len(r) < 4:
            continue
        area = _ring_signed_area(r)
        if area < 0:
            # Flip outer to CCW (positive area) per GeoJSON RFC 7946.
            outers.append([list(reversed(r))])
        elif area > 0:
            # Flip hole to CW (negative area) per GeoJSON RFC 7946.
            holes.append(list(reversed(r)))
    if not outers:
        return None
    # Sort outers smallest-first so each hole attaches to its tightest enclosing outer polygon.
    outers.sort(key=lambda poly: abs(_ring_signed_area(poly[0])))
    for h in holes:
        sample_pt = h[0]
        for poly in outers:
            if _point_in_ring(sample_pt, poly[0]):
                poly.append(h)
                break
    if len(outers) == 1:
        return {'type': 'Polygon', 'coordinates': outers[0]}
    return {'type': 'MultiPolygon', 'coordinates': outers}


_DISTRICT_POLYGONS_CACHE = None


def _point_in_polygon_with_holes(pt, rings):
    """True when pt=(lon, lat) lies inside outer ring rings[0] and outside any hole rings[1:]."""
    if not rings or not _point_in_ring(pt, rings[0]):
        return False
    for hole in rings[1:]:
        if _point_in_ring(pt, hole):
            return False
    return True


def _load_selangor_district_polygons():
    """Load exact Selangor + KL + Putrajaya district polygons from SelangorMonitoring.geolibre."""
    global _DISTRICT_POLYGONS_CACHE
    if _DISTRICT_POLYGONS_CACHE is not None:
        return _DISTRICT_POLYGONS_CACHE
    result = []
    try:
        doc = json.loads(Path(PROJECT_PATH).read_text(encoding='utf-8-sig'))
        for layer in doc.get('layers', []):
            if layer.get('id') != 'selangor-district-boundaries':
                continue
            for feat in (layer.get('geojson') or {}).get('features', []):
                props = feat.get('properties') or {}
                raw_name = str(props.get('District') or props.get('name') or '').strip()
                if not raw_name:
                    continue
                display_name = 'Shah Alam / Petaling' if raw_name == 'Petaling' else raw_name
                geom = feat.get('geometry') or {}
                gtype = geom.get('type')
                polys = []
                if gtype == 'Polygon':
                    polys = [geom.get('coordinates') or []]
                elif gtype == 'MultiPolygon':
                    polys = geom.get('coordinates') or []
                if not polys:
                    continue
                # Precompute polygon bbox for fast point-in-polygon rejection.
                all_lons = [pt[0] for p in polys if p for pt in p[0]]
                all_lats = [pt[1] for p in polys if p for pt in p[0]]
                if not all_lons or not all_lats:
                    continue
                result.append({
                    'name': display_name,
                    'polys': polys,
                    'bbox': (min(all_lons), max(all_lons), min(all_lats), max(all_lats)),
                })
            break
    except Exception:
        result = []
    _DISTRICT_POLYGONS_CACHE = result
    return result


def _build_selangor_district_masks(smooth_lats, smooth_lons):
    """Build exact per-district boolean masks on the upsampled radar grid (strictly inside Selangor borders)."""
    h, w = len(smooth_lats), len(smooth_lons)
    districts = _load_selangor_district_polygons()
    if not districts:
        return {}, np.zeros((h, w), dtype=bool)
    masks = {}
    union_mask = np.zeros((h, w), dtype=bool)
    for d in districts:
        lo_min, lo_max, la_min, la_max = d['bbox']
        m = np.zeros((h, w), dtype=bool)
        r_idxs = np.where((smooth_lats >= la_min) & (smooth_lats <= la_max))[0]
        c_idxs = np.where((smooth_lons >= lo_min) & (smooth_lons <= lo_max))[0]
        for r in r_idxs:
            lat = float(smooth_lats[r])
            for c in c_idxs:
                lon = float(smooth_lons[c])
                for rings in d['polys']:
                    if _point_in_polygon_with_holes((lon, lat), rings):
                        m[r, c] = True
                        break
        masks[d['name']] = m
        union_mask |= m
    return masks, union_mask


def _peak_tier_color(val, unit_mode='mm_6h'):
    v = float(val or 0.0)
    if unit_mode == 'mm_1h':
        if v >= 25.0:
            return '#ef4444'
        if v >= 15.0:
            return '#fb923c'
        if v >= 5.0:
            return '#facc15'
        return '#38bdf8'
    if v >= 24.0:
        return '#ef4444'
    if v >= 15.0:
        return '#fb923c'
    if v >= 7.0:
        return '#facc15'
    return '#38bdf8'


def _build_peak_district_features(district_names, val_mm, unit_mode='mm_6h'):
    """Emit simplified boundary polygon features for the peak district(s) above the trace cutoff."""
    val = float(val_mm or 0.0)
    cutoff = 0.5 if unit_mode == 'mm_1h' else 2.5
    if val < cutoff or not district_names:
        return []
    wanted = set(district_names)
    if unit_mode == 'mm_1h':
        color = '#ef4444' if val >= 25.0 else ('#fb923c' if val >= 15.0 else ('#facc15' if val >= 5.0 else '#3b82f6'))
    else:
        color = '#ef4444' if val >= 30.0 else ('#fb923c' if val >= 15.0 else ('#facc15' if val >= 7.0 else '#3b82f6'))
    feats = []
    for d in _load_selangor_district_polygons():
        if d['name'] not in wanted:
            continue
        simp_polys = []
        for rings in d['polys']:
            if not rings or len(rings[0]) < 4:
                continue
            outer = _rdp_simplify(rings[0], eps=0.0022)
            if len(outer) >= 4:
                simp_polys.append([[[round(p[0], 4), round(p[1], 4)] for p in outer]])
        if not simp_polys:
            continue
        geom = (
            {'type': 'Polygon', 'coordinates': simp_polys[0]}
            if len(simp_polys) == 1
            else {'type': 'MultiPolygon', 'coordinates': simp_polys}
        )
        feats.append({
            'type': 'Feature',
            'geometry': geom,
            'properties': {
                'kind': 'peak-district',
                'district': d['name'],
                'color': color,
            },
        })
    return feats


def _build_frame_geojson(
    rain_grid, u_grid, v_grid, lats_desc, lons_asc,
    smooth_rain=None, peak_point=None, peak_districts=None,
    unit_mode='mm_6h', factor=4,
):
    """Convert one 2D rainfall + wind grid into smooth radar-contour + wind-arrow + peak-district GeoJSON."""
    smooth = smooth_rain if smooth_rain is not None else _upsample_bilinear(rain_grid, factor=factor)
    lon0 = float(lons_asc[0])
    lat0 = float(lats_desc[0])
    step_lon = float(lons_asc[-1] - lons_asc[0]) / (smooth.shape[1] - 1)
    step_lat = float(lats_desc[0] - lats_desc[-1]) / (smooth.shape[0] - 1)
    bands = RAIN_BANDS_1H if unit_mode == 'mm_1h' else RAIN_BANDS_6H
    cutoff = 0.5 if unit_mode == 'mm_1h' else 2.5

    features = []
    for idx, (thresh, color, opacity, tier) in enumerate(bands):
        rings = _trace_mask_polygons(
            smooth >= thresh,
            lon0, lat0, step_lon, step_lat,
            min_cells=4,
            max_rings=14,
        )
        if not rings:
            continue
        geom = _rings_to_geometry(rings)
        if not geom:
            continue
        features.append({
            'type': 'Feature',
            'geometry': geom,
            'properties': {
                'kind': 'rain',
                'band': idx,
                'tier': tier,
                'fill': color,
                'fill_opacity': opacity,
                'mm_6h_min': thresh if unit_mode == 'mm_6h' else round(thresh * 3.0, 1),
                'mm_1h_min': thresh if unit_mode == 'mm_1h' else None,
            },
        })

    features.extend(_wind_arrow_features(u_grid, v_grid, lats_desc, lons_asc, rain_grid))
    pk_val = float(peak_point.get('val_mm', peak_point.get('mm_6h', 0.0)) or 0.0) if peak_point else 0.0
    if peak_point and pk_val >= cutoff:
        features.extend(_build_peak_district_features(peak_districts or [peak_point.get('district')], pk_val, unit_mode=unit_mode))
        unit_lbl = 'mm/h' if unit_mode == 'mm_1h' else 'mm'
        features.append({
            'type': 'Feature',
            'geometry': {
                'type': 'Point',
                'coordinates': [round(float(peak_point['lon']), 4), round(float(peak_point['lat']), 4)],
            },
            'properties': {
                'kind': 'peak',
                'label': f"{pk_val:.1f} {unit_lbl}",
                'district': str(peak_point.get('district') or ''),
                'color': _peak_tier_color(pk_val, unit_mode=unit_mode),
            },
        })
    return {'type': 'FeatureCollection', 'features': features}


def fetch_metmalaysia_warnings():
    """Fetch live official METMalaysia warnings affecting Selangor, KL, Putrajaya, or Straits of Melaka."""
    try:
        req = urllib.request.Request(
            MET_WARNING_URL,
            headers={'User-Agent': 'SelangorMonitoringDashboard/1.0', 'Accept': 'application/json'},
        )
        raw = urllib.request.urlopen(req, timeout=10).read()
        rows = json.loads(raw)
        if not isinstance(rows, list):
            return []
    except Exception:
        return []

    keywords = (
        'selangor', 'kuala lumpur', 'putrajaya', 'klang', 'petaling', 'gombak',
        'hulu langat', 'hulu selangor', 'kuala langat', 'kuala selangor', 'sabak bernam',
        'sepang', 'straits of melaka', 'selat melaka',
    )
    now_iso = utc_now().astimezone(MYT).strftime('%Y-%m-%dT%H:%M:%S')
    matched = []
    seen = set()
    for row in rows:
        valid_to = str(row.get('valid_to') or '')
        if valid_to and valid_to < now_iso:
            continue
        text_en = str(row.get('text_en') or '').strip()
        heading_en = str(row.get('heading_en') or '').strip()
        title_en = str((row.get('warning_issue') or {}).get('title_en') or heading_en).strip()
        blob = f"{title_en} {heading_en} {text_en}".lower()
        hits = [kw for kw in keywords if kw in blob]
        if not hits:
            continue
        key = (title_en, str((row.get('warning_issue') or {}).get('issued') or ''))
        if key in seen:
            continue
        seen.add(key)
        is_land = any(k in blob for k in ('selangor', 'kuala lumpur', 'putrajaya', 'klang', 'petaling', 'gombak', 'hulu langat', 'sepang'))
        matched.append({
            'title': title_en or 'METMalaysia Weather Warning',
            'heading': heading_en,
            'scope': 'Selangor / Klang Valley' if is_land else 'Straits of Melaka (Coastal)',
            'issued': (row.get('warning_issue') or {}).get('issued'),
            'valid_to': valid_to,
            'summary': text_en[:320] + ('…' if len(text_en) > 320 else ''),
        })
    return matched[:4]


def fetch_ecmwf_aifs_ens_snapshot():
    """Fetch the latest 51-member ECMWF AIFS ENS forecast slice for Selangor from dynamical.org."""
    import icechunk
    import xarray as xr

    storage = icechunk.http_storage(AIFS_ENS_URL)
    repo = icechunk.Repository.open(storage)
    session = repo.readonly_session('main')
    ds = xr.open_zarr(session.store, chunks=None)

    init_np = ds['init_time'].values[-1]
    # Convert numpy datetime64 to timezone-aware UTC datetime.
    init_epoch = int((init_np - np.datetime64('1970-01-01T00:00:00')) / np.timedelta64(1, 's'))
    init_utc = datetime.fromtimestamp(init_epoch, tz=timezone.utc)
    now_utc = utc_now()

    # Fetch up to +60h from init_time so we always have a full 48h future window even 6-9h after init.
    leads_all = ds['lead_time'].values
    leads_sel = [l for l in leads_all if np.timedelta64(6, 'h') <= l <= np.timedelta64(66, 'h')]
    lat_vals = ds['latitude'].values
    lat_slice = slice(BBOX_LAT_MAX, BBOX_LAT_MIN) if lat_vals[0] > lat_vals[-1] else slice(BBOX_LAT_MIN, BBOX_LAT_MAX)

    sub = ds[['precipitation_surface', 'wind_u_10m', 'wind_v_10m']].sel(
        init_time=init_np,
        lead_time=leads_sel,
        latitude=lat_slice,
        longitude=slice(BBOX_LON_MIN, BBOX_LON_MAX),
    )

    lats = sub['latitude'].values.astype(np.float64)
    lons = sub['longitude'].values.astype(np.float64)
    # Ensure latitude is strictly descending (north -> south) for marching squares.
    flip_lat = bool(lats[0] < lats[-1])
    if flip_lat:
        lats = lats[::-1]

    # precipitation_surface is 6-hour average rate in kg m-2 s-1 (= mm/s).
    # Multiply by 3600 * 6 = 21600 to get exact 6-hour accumulated rainfall in mm.
    p_raw = np.nan_to_num(sub['precipitation_surface'].values, nan=0.0)
    u_raw = np.nan_to_num(sub['wind_u_10m'].values, nan=0.0)
    v_raw = np.nan_to_num(sub['wind_v_10m'].values, nan=0.0)
    if flip_lat:
        p_raw = p_raw[:, :, ::-1, :]
        u_raw = u_raw[:, :, ::-1, :]
        v_raw = v_raw[:, :, ::-1, :]

    p_mm6h = np.maximum(0.0, p_raw * 21600.0).astype(np.float32)  # (lead, member, lat, lon)
    n_members = int(p_mm6h.shape[1])

    # Pre-compute ensemble stats for each 6h lead.
    raw_frames = []
    for idx, lead_td in enumerate(leads_sel):
        lead_h = int(lead_td / np.timedelta64(1, 'h'))
        valid_utc = init_utc + timedelta(hours=lead_h)
        # Keep steps from up to 2h ago through +54h ahead so "Now / next step" is always present.
        offset_h = (valid_utc - now_utc).total_seconds() / 3600.0
        if offset_h < -3.0 or offset_h > 54.0:
            continue
        p_step = p_mm6h[idx]  # (51, lat, lon)
        raw_frames.append({
            'valid_utc': valid_utc,
            'lead_from_init_h': lead_h,
            'p10': np.percentile(p_step, 10, axis=0),
            'p25': np.percentile(p_step, 25, axis=0),
            'p50': np.percentile(p_step, 50, axis=0),
            'p75': np.percentile(p_step, 75, axis=0),
            'p90': np.percentile(p_step, 90, axis=0),
            'mean': np.mean(p_step, axis=0),
            # Per-cell fraction of the 51 members predicting >= 5 mm/6h (meaningful rain)
            'agree_mod': np.mean(p_step >= 5.0, axis=0),
            'agree_heavy': np.mean(p_step >= 15.0, axis=0),
            'u': np.mean(u_raw[idx], axis=0),
            'v': np.mean(v_raw[idx], axis=0),
        })

    if not raw_frames:
        raise RuntimeError('No future forecast frames found in latest ECMWF AIFS ENS run.')

    # Smoothly insert midpoint 3-hour interpolated frames between 6-hour frames for fluid animation.
    interp_frames = []
    for i, cur in enumerate(raw_frames):
        interp_frames.append(cur)
        if i + 1 < len(raw_frames):
            nxt = raw_frames[i + 1]
            mid_utc = cur['valid_utc'] + timedelta(hours=3)
            mid = {'valid_utc': mid_utc, 'lead_from_init_h': cur['lead_from_init_h'] + 3, 'interpolated': True}
            for k in ('p10', 'p25', 'p50', 'p75', 'p90', 'mean', 'agree_mod', 'agree_heavy', 'u', 'v'):
                mid[k] = 0.5 * (cur[k] + nxt[k])
            interp_frames.append(mid)

    # Drop past interpolated frames older than 1.5h so there is at most one "Now" frame at index 0.
    interp_frames = [
        fr for fr in interp_frames
        if (fr['valid_utc'] - now_utc).total_seconds() >= -5400.0
    ][:16]

    # Build exact polygon masks on the upsampled smooth radar grid (factor=4) so the chart bars,
    # peak-district readout, and visible radar colours inside Selangor's border ALWAYS match 100%
    # (never leaking offshore Straits of Malacca or neighbouring Pahang/Perak rain into Selangor stats).
    factor = 4
    sh = (len(lats) - 1) * factor + 1
    sw = (len(lons) - 1) * factor + 1
    smooth_lats = np.linspace(float(lats[0]), float(lats[-1]), sh)
    smooth_lons = np.linspace(float(lons[0]), float(lons[-1]), sw)
    district_masks, sel_exact_mask = _build_selangor_district_masks(smooth_lats, smooth_lons)
    centroid_by_name = {dname: (dlon, dlat) for dname, dlon, dlat in DISTRICT_POINTS}

    timeline = []
    frames_p50 = []
    frames_p90 = []
    for step_idx, fr in enumerate(interp_frames):
        valid_myt = fr['valid_utc'].astimezone(MYT)
        rel_h = max(0, int(round((fr['valid_utc'] - now_utc).total_seconds() / 3600.0)))
        rel_tag = 'Now' if rel_h <= 1 else f'+{rel_h}h'

        sm_p10 = _upsample_bilinear(fr['p10'], factor=factor)
        sm_p50 = _upsample_bilinear(fr['p50'], factor=factor)
        sm_p90 = _upsample_bilinear(fr['p90'], factor=factor)
        sm_mean = _upsample_bilinear(fr['mean'], factor=factor)
        sm_ag_m = _upsample_bilinear(fr['agree_mod'], factor=factor)
        sm_ag_h = _upsample_bilinear(fr['agree_heavy'], factor=factor)

        # Compute Selangor district breakdown + exact peak pixel inside each district's real boundary.
        district_stats = []
        for dname, dlon, dlat in DISTRICT_POINTS:
            dmask = district_masks.get(dname)
            c_p50 = _bilinear_sample(sm_p50, smooth_lats, smooth_lons, dlat, dlon)
            c_p90 = _bilinear_sample(sm_p90, smooth_lats, smooth_lons, dlat, dlon)
            c_p10 = _bilinear_sample(sm_p10, smooth_lats, smooth_lons, dlat, dlon)
            c_mean = _bilinear_sample(sm_mean, smooth_lats, smooth_lons, dlat, dlon)
            c_ag_m = _bilinear_sample(sm_ag_m, smooth_lats, smooth_lons, dlat, dlon)
            c_ag_h = _bilinear_sample(sm_ag_h, smooth_lats, smooth_lons, dlat, dlon)

            lon_p50, lat_p50 = dlon, dlat
            lon_p90, lat_p90 = dlon, dlat
            if dmask is not None and dmask.any():
                rs, cs = np.where(dmask)
                vals_p50 = sm_p50[rs, cs]
                vals_p90 = sm_p90[rs, cs]
                i50 = int(np.argmax(vals_p50))
                i90 = int(np.argmax(vals_p90))
                if float(vals_p50[i50]) >= c_p50:
                    d_p50 = float(vals_p50[i50])
                    lon_p50 = round(float(smooth_lons[cs[i50]]), 4)
                    lat_p50 = round(float(smooth_lats[rs[i50]]), 4)
                else:
                    d_p50 = c_p50
                if float(vals_p90[i90]) >= c_p90:
                    d_p90 = float(vals_p90[i90])
                    lon_p90 = round(float(smooth_lons[cs[i90]]), 4)
                    lat_p90 = round(float(smooth_lats[rs[i90]]), 4)
                else:
                    d_p90 = c_p90
                d_p10 = max(c_p10, float(np.max(sm_p10[rs, cs])))
                d_mean = max(c_mean, float(np.max(sm_mean[rs, cs])))
                d_ag_m = max(c_ag_m, float(np.max(sm_ag_m[rs, cs])))
                d_ag_h = max(c_ag_h, float(np.max(sm_ag_h[rs, cs])))
            else:
                d_p50, d_p90, d_p10, d_mean, d_ag_m, d_ag_h = c_p50, c_p90, c_p10, c_mean, c_ag_m, c_ag_h

            district_stats.append({
                'district': dname,
                'lon': lon_p50,
                'lat': lat_p50,
                'lon_p90': lon_p90,
                'lat_p90': lat_p90,
                'p10_mm_6h': round(d_p10, 1),
                'p50_mm_6h': round(d_p50, 1),
                'p90_mm_6h': round(d_p90, 1),
                'mean_mm_6h': round(d_mean, 1),
                'p50_est_1h': _est_peak_1h_from_6h(d_p50),
                'p90_est_1h': _est_peak_1h_from_6h(d_p90),
                'agree_mod_pct': int(round(d_ag_m * 100.0)),
                'agree_heavy_pct': int(round(d_ag_h * 100.0)),
            })

        def _short_dname(n):
            return 'Petaling' if n == 'Shah Alam / Petaling' else ('KL' if n == 'Kuala Lumpur' else n)

        def _format_peak_group(names):
            if len(names) == 1:
                return names[0]
            short = [_short_dname(n) for n in names[:3]]
            if len(short) == 2:
                return f"{short[0]} & {short[1]}"
            return f"{short[0]}, {short[1]} & {short[2]}"

        peak_p50_raw = max(district_stats, key=lambda x: (x['p50_mm_6h'], x['p90_mm_6h']))
        peak_p90_raw = max(district_stats, key=lambda x: (x['p90_mm_6h'], x['p50_mm_6h']))
        tied_p50 = [
            d['district'] for d in sorted(district_stats, key=lambda x: (x['p50_mm_6h'], x['p90_mm_6h']), reverse=True)
            if peak_p50_raw['p50_mm_6h'] - d['p50_mm_6h'] <= 0.1
        ][:3]
        tied_p90 = [
            d['district'] for d in sorted(district_stats, key=lambda x: (x['p90_mm_6h'], x['p50_mm_6h']), reverse=True)
            if peak_p90_raw['p90_mm_6h'] - d['p90_mm_6h'] <= 0.1
        ][:3]
        peak_p50_d = {
            **peak_p50_raw,
            'district': _format_peak_group(tied_p50),
            'districts': tied_p50,
            'lon': peak_p50_raw['lon'],
            'lat': peak_p50_raw['lat'],
        }
        peak_p90_d = {
            **peak_p90_raw,
            'district': _format_peak_group(tied_p90),
            'districts': tied_p90,
            'lon': peak_p90_raw['lon_p90'],
            'lat': peak_p90_raw['lat_p90'],
        }

        # State-wide peak is the exact peak across Selangor's real district polygons (guaranteed == peak district!).
        sel_p10 = max(d['p10_mm_6h'] for d in district_stats)
        sel_p50 = peak_p50_d['p50_mm_6h']
        sel_p90 = peak_p90_d['p90_mm_6h']
        sel_mean = max(d['mean_mm_6h'] for d in district_stats)
        sel_ag_mod = peak_p50_d['agree_mod_pct']
        sel_ag_heavy = peak_p90_d['agree_heavy_pct']

        timeline.append({
            'index': step_idx,
            'rel_hours': rel_h,
            'rel_label': rel_tag,
            'valid_myt': valid_myt.strftime('%a %d %b, %H:%M MYT'),
            'short_time': valid_myt.strftime('%H:%M'),
            'interpolated': bool(fr.get('interpolated', False)),
            'selangor_p10_mm_6h': round(sel_p10, 1),
            'selangor_p50_mm_6h': round(sel_p50, 1),
            'selangor_p90_mm_6h': round(sel_p90, 1),
            'selangor_mean_mm_6h': round(sel_mean, 1),
            'p50_est_1h': _est_peak_1h_from_6h(sel_p50),
            'p90_est_1h': _est_peak_1h_from_6h(sel_p90),
            'p50_est_1h_range': _est_peak_1h_range(sel_p50),
            'p90_est_1h_range': _est_peak_1h_range(sel_p90),
            'p50_category': _jps_storm_category(sel_p50),
            'p90_category': _jps_storm_category(sel_p90),
            'agree_mod_pct': sel_ag_mod,
            'agree_heavy_pct': sel_ag_heavy,
            'peak_p50': peak_p50_d,
            'peak_p90': peak_p90_d,
            'all_districts': district_stats,
            'top_districts': sorted(district_stats, key=lambda x: x['p90_mm_6h'], reverse=True)[:5],
        })

        frames_p50.append(_build_frame_geojson(
            fr['p50'], fr['u'], fr['v'], lats, lons,
            smooth_rain=sm_p50,
            peak_point={'lon': peak_p50_d['lon'], 'lat': peak_p50_d['lat'], 'mm_6h': sel_p50, 'district': peak_p50_d['district']},
            peak_districts=tied_p50,
        ))
        frames_p90.append(_build_frame_geojson(
            fr['p90'], fr['u'], fr['v'], lats, lons,
            smooth_rain=sm_p90,
            peak_point={'lon': peak_p90_d['lon'], 'lat': peak_p90_d['lat'], 'mm_6h': sel_p90, 'district': peak_p90_d['district']},
            peak_districts=tied_p90,
        ))

    # Store compact coarse grids for the first 5 steps (~0-12h) so FloodForecaster can query exact
    # upcoming rainfall at any JPS river station (lon, lat) in <0.05 ms without blocking on network.
    short_grids = {
        'lats': [round(float(x), 3) for x in lats],
        'lons': [round(float(x), 3) for x in lons],
        'p50': [[[round(float(v), 2) for v in row] for row in fr['p50']] for fr in interp_frames[:5]],
        'p90': [[[round(float(v), 2) for v in row] for row in fr['p90']] for fr in interp_frames[:5]],
    }

    # Full compact 6h-aligned grids for multi-model blending (Combined WeatherNext 3 + ECMWF AIFS).
    def _pack_grid(arr, nd=2):
        return [[round(float(v), nd) for v in row] for row in arr]

    blend_grids = {
        'lats': [round(float(x), 3) for x in lats],
        'lons': [round(float(x), 3) for x in lons],
        'steps': [
            {
                'valid_utc': fr['valid_utc'].isoformat(),
                'p10': _pack_grid(fr['p10'], 2),
                'p50': _pack_grid(fr['p50'], 2),
                'p90': _pack_grid(fr['p90'], 2),
                'mean': _pack_grid(fr['mean'], 2),
                'agree_mod': _pack_grid(fr['agree_mod'], 3),
                'agree_heavy': _pack_grid(fr['agree_heavy'], 3),
                'u': _pack_grid(fr['u'], 2),
                'v': _pack_grid(fr['v'], 2),
            }
            for fr in interp_frames
        ],
    }

    return {
        'schema_version': CACHE_SCHEMA_VERSION,
        'provider': 'ecmwf_aifs_ens',
        'unit_mode': 'mm_6h',
        'model_name': f'ECMWF AIFS ENS ({n_members}-member AI Ensemble)',
        'resolution': '0.25° (~25 km smoothed · 6h runs)',
        'source_badge': 'Free open data · dynamical.org',
        'source_note': 'Free open data via dynamical.org (CC BY 4.0)',
        'init_time_utc': init_utc.isoformat(),
        'init_time_myt': init_utc.astimezone(MYT).strftime('%d %b %Y, %H:%M MYT'),
        'fetched_at_utc': now_utc.isoformat(),
        'fetched_at_myt': now_utc.astimezone(MYT).strftime('%d %b %Y, %H:%M MYT'),
        'ensemble_members': n_members,
        'timeline': timeline,
        'short_grids': short_grids,
        'blend_grids': blend_grids,
        'frames': {
            'p50': frames_p50,
            'p90': frames_p90,
        },
    }


def _make_gcs_zarr_store(bucket, prefix):
    """Build a lightweight Windows-safe Zarr v3 Store backed directly by google-cloud-storage Range reads."""
    from zarr.abc.store import Store, RangeByteRequest, OffsetByteRequest, SuffixByteRequest

    class _SyncGCSZarrStore(Store):
        supports_writes = False
        supports_deletes = False
        supports_listing = False

        def __init__(self, bkt, pref):
            super().__init__(read_only=True)
            self._bucket = bkt
            self._prefix = pref.strip('/')

        def __eq__(self, other):
            return isinstance(other, _SyncGCSZarrStore) and self._bucket.name == other._bucket.name and self._prefix == other._prefix

        def _blob_name(self, key):
            k = key.lstrip('/')
            return f'{self._prefix}/{k}' if self._prefix else k

        def _fetch_sync(self, key, byte_range):
            blob = self._bucket.blob(self._blob_name(key))
            try:
                if byte_range is None:
                    return blob.download_as_bytes()
                if isinstance(byte_range, RangeByteRequest):
                    return blob.download_as_bytes(start=byte_range.start, end=byte_range.end - 1)
                if isinstance(byte_range, OffsetByteRequest):
                    return blob.download_as_bytes(start=byte_range.offset)
                if isinstance(byte_range, SuffixByteRequest):
                    blob.reload()
                    sz = blob.size or 0
                    start = max(0, sz - byte_range.suffix)
                    return blob.download_as_bytes(start=start, end=max(0, sz - 1))
                return blob.download_as_bytes()
            except Exception as exc:
                if getattr(exc, 'code', None) == 404 or '404' in str(exc):
                    return None
                raise

        async def get(self, key, prototype, byte_range=None):
            raw = await asyncio.to_thread(self._fetch_sync, key, byte_range)
            if raw is None:
                return None
            return prototype.buffer.from_bytes(raw)

        async def get_partial_values(self, prototype, key_ranges):
            return await asyncio.gather(*(self.get(k, prototype, r) for k, r in key_ranges))

        async def exists(self, key):
            return await asyncio.to_thread(self._bucket.blob(self._blob_name(key)).exists)

        async def set(self, key, value):
            raise NotImplementedError

        async def delete(self, key):
            raise NotImplementedError

        async def list(self):
            if False:
                yield ''

        async def list_prefix(self, pref):
            if False:
                yield ''

        async def list_dir(self, pref):
            if False:
                yield ''

    return _SyncGCSZarrStore(bucket, prefix)


def fetch_weathernext3_snapshot():
    """Fetch the latest Google DeepMind WeatherNext 3 (0.1° hourly, 64-member FGN) slice for Selangor from GCS Zarr v3."""
    from google.cloud import storage
    import zarr.api.asynchronous as zarr_async
    from weathernext_login import load_credentials

    creds = load_credentials(allow_interactive=False)
    if creds is None:
        raise RuntimeError('WeatherNext 3 credentials not configured (run: py services/weathernext_login.py).')

    now_utc = utc_now()
    epoch_2024 = datetime(2024, 1, 1, tzinfo=timezone.utc)
    var_names = (
        'total_precipitation_1hr_p10',
        'total_precipitation_1hr_p25',
        'total_precipitation_1hr_p50',
        'total_precipitation_1hr_p75',
        'total_precipitation_1hr_p90',
        'total_precipitation_1hr_mean',
        'u_component_of_wind_10m_mean',
        'v_component_of_wind_10m_mean',
    )

    async def _fetch_all_async():
        client = storage.Client(credentials=creds, project=None)
        bucket = client.bucket(WN3_STATS_BUCKET)
        store = _make_gcs_zarr_store(bucket, WN3_STATS_PREFIX)
        root = await zarr_async.open_group(store, mode='r', use_consolidated=True)
        g = await root.getitem('res_0p1')

        is_proc_arr = await g.getitem('is_processed')
        init_arr = await g.getitem('init_time')
        lat_arr = await g.getitem('lat')
        lon_arr = await g.getitem('lon')

        approx_idx = max(0, int((now_utc - epoch_2024).total_seconds() // 3600))
        total_inits = int(is_proc_arr.shape[0])
        lo_scan = max(0, min(total_inits - 1, approx_idx - 72))
        hi_scan = min(total_inits, approx_idx + 12)

        win_proc, lats_all, lons_all = await asyncio.gather(
            is_proc_arr.getitem(slice(lo_scan, hi_scan)),
            lat_arr.getitem(slice(None)),
            lon_arr.getitem(slice(None)),
        )
        hits = np.flatnonzero(np.asarray(win_proc))
        if len(hits) == 0:
            full_proc = await is_proc_arr.getitem(slice(None))
            full_hits = np.flatnonzero(np.asarray(full_proc))
            if len(full_hits) == 0:
                raise RuntimeError('No processed WeatherNext 3 initializations found in GCS store.')
            latest_idx = int(full_hits[-1])
        else:
            latest_idx = int(lo_scan + hits[-1])

        init_hours = int(np.asarray(await init_arr.getitem(latest_idx)).item())
        lats_all = np.asarray(lats_all, dtype=np.float64)
        lons_all = np.asarray(lons_all, dtype=np.float64)
        lat_idx = np.flatnonzero((lats_all >= 2.0) & (lats_all <= 4.35))
        lon_idx = np.flatnonzero((lons_all >= 100.0) & (lons_all <= 102.85))
        la0, la1 = int(lat_idx[0]), int(lat_idx[-1]) + 1
        lo0, lo1 = int(lon_idx[0]), int(lon_idx[-1]) + 1

        async def _get_var(vn):
            arr_obj = await g.getitem(vn)
            raw = await arr_obj.getitem((latest_idx, slice(0, 48), slice(la0, la1), slice(lo0, lo1)))
            return vn, np.nan_to_num(np.asarray(raw, dtype=np.float32), nan=0.0)

        results = await asyncio.gather(*(_get_var(vn) for vn in var_names))
        return init_hours, lats_all[la0:la1], lons_all[lo0:lo1], dict(results)

    init_hours, lats_raw, lons, fetched = asyncio.run(_fetch_all_async())
    init_utc = epoch_2024 + timedelta(hours=init_hours)
    flip_lat = bool(lats_raw[0] < lats_raw[-1])
    lats = lats_raw[::-1] if flip_lat else lats_raw
    if flip_lat:
        for vn in list(fetched.keys()):
            fetched[vn] = fetched[vn][:, ::-1, :]

    p10_all = np.maximum(0.0, fetched['total_precipitation_1hr_p10'] * 1000.0)
    p25_all = np.maximum(0.0, fetched['total_precipitation_1hr_p25'] * 1000.0)
    p50_all = np.maximum(0.0, fetched['total_precipitation_1hr_p50'] * 1000.0)
    p75_all = np.maximum(0.0, fetched['total_precipitation_1hr_p75'] * 1000.0)
    p90_all = np.maximum(0.0, fetched['total_precipitation_1hr_p90'] * 1000.0)
    mean_all = np.maximum(0.0, fetched['total_precipitation_1hr_mean'] * 1000.0)
    u_all = fetched['u_component_of_wind_10m_mean']
    v_all = fetched['v_component_of_wind_10m_mean']

    # Rolling 6-hour sum grids for FloodForecaster compatibility (sum of current + next 5 hours).
    n_leads = p50_all.shape[0]
    p50_6h_all = np.zeros_like(p50_all)
    p90_6h_all = np.zeros_like(p90_all)
    for i in range(n_leads):
        hi = min(n_leads, i + 6)
        p50_6h_all[i] = np.sum(p50_all[i:hi], axis=0)
        p90_6h_all[i] = np.sum(p90_all[i:hi], axis=0)

    # Keep hourly steps from ~45 min ago through all remaining leads (up to 48h).
    kept_idxs = []
    for i in range(n_leads):
        valid_utc = init_utc + timedelta(hours=i + 1)
        if (valid_utc - now_utc).total_seconds() >= -2700.0:
            kept_idxs.append(i)
    if not kept_idxs:
        kept_idxs = list(range(max(0, n_leads - 24), n_leads))

    # Build exact 11-district polygon masks on the upsampled 0.1° -> 0.05° (factor=2, ~5 km) smooth radar grid.
    factor = 2
    sh = (len(lats) - 1) * factor + 1
    sw = (len(lons) - 1) * factor + 1
    smooth_lats = np.linspace(float(lats[0]), float(lats[-1]), sh)
    smooth_lons = np.linspace(float(lons[0]), float(lons[-1]), sw)
    district_masks, _ = _build_selangor_district_masks(smooth_lats, smooth_lons)

    def _short_dname(n):
        return 'Petaling' if n == 'Shah Alam / Petaling' else ('KL' if n == 'Kuala Lumpur' else n)

    def _format_peak_group(names):
        if len(names) == 1:
            return names[0]
        short = [_short_dname(n) for n in names[:3]]
        return f'{short[0]} & {short[1]}' if len(short) == 2 else f'{short[0]}, {short[1]} & {short[2]}'

    timeline = []
    frames_p50 = []
    frames_p90 = []
    short_p50_6h = []
    short_p90_6h = []

    for step_idx, raw_i in enumerate(kept_idxs):
        valid_utc = init_utc + timedelta(hours=raw_i + 1)
        valid_myt = valid_utc.astimezone(MYT)
        rel_h = max(0, int(round((valid_utc - now_utc).total_seconds() / 3600.0)))
        rel_tag = 'Now' if rel_h <= 0 else f'+{rel_h}h'

        q10, q25, q50, q75, q90, qmean = p10_all[raw_i], p25_all[raw_i], p50_all[raw_i], p75_all[raw_i], p90_all[raw_i], mean_all[raw_i]
        ag_m = _prob_exceed_from_quantiles(q10, q25, q50, q75, q90, threshold=1.0)
        ag_h = _prob_exceed_from_quantiles(q10, q25, q50, q75, q90, threshold=5.0)

        sm_p10 = _upsample_bilinear(q10, factor=factor)
        sm_p50 = _upsample_bilinear(q50, factor=factor)
        sm_p90 = _upsample_bilinear(q90, factor=factor)
        sm_mean = _upsample_bilinear(qmean, factor=factor)
        sm_ag_m = _upsample_bilinear(ag_m, factor=factor)
        sm_ag_h = _upsample_bilinear(ag_h, factor=factor)

        district_stats = []
        for dname, dlon, dlat in DISTRICT_POINTS:
            dmask = district_masks.get(dname)
            c_p50 = _bilinear_sample(sm_p50, smooth_lats, smooth_lons, dlat, dlon)
            c_p90 = _bilinear_sample(sm_p90, smooth_lats, smooth_lons, dlat, dlon)
            c_p10 = _bilinear_sample(sm_p10, smooth_lats, smooth_lons, dlat, dlon)
            c_mean = _bilinear_sample(sm_mean, smooth_lats, smooth_lons, dlat, dlon)
            c_ag_m = _bilinear_sample(sm_ag_m, smooth_lats, smooth_lons, dlat, dlon)
            c_ag_h = _bilinear_sample(sm_ag_h, smooth_lats, smooth_lons, dlat, dlon)
            lon_p50, lat_p50 = dlon, dlat
            lon_p90, lat_p90 = dlon, dlat
            if dmask is not None and dmask.any():
                rs, cs = np.where(dmask)
                vp50 = sm_p50[rs, cs]
                vp90 = sm_p90[rs, cs]
                i50 = int(np.argmax(vp50))
                i90 = int(np.argmax(vp90))
                if float(vp50[i50]) >= c_p50:
                    d_p50 = float(vp50[i50])
                    lon_p50 = round(float(smooth_lons[cs[i50]]), 4)
                    lat_p50 = round(float(smooth_lats[rs[i50]]), 4)
                else:
                    d_p50 = c_p50
                if float(vp90[i90]) >= c_p90:
                    d_p90 = float(vp90[i90])
                    lon_p90 = round(float(smooth_lons[cs[i90]]), 4)
                    lat_p90 = round(float(smooth_lats[rs[i90]]), 4)
                else:
                    d_p90 = c_p90
                d_p10 = max(c_p10, float(np.max(sm_p10[rs, cs])))
                d_mean = max(c_mean, float(np.max(sm_mean[rs, cs])))
                d_ag_m = max(c_ag_m, float(np.max(sm_ag_m[rs, cs])))
                d_ag_h = max(c_ag_h, float(np.max(sm_ag_h[rs, cs])))
            else:
                d_p50, d_p90, d_p10, d_mean, d_ag_m, d_ag_h = c_p50, c_p90, c_p10, c_mean, c_ag_m, c_ag_h

            d_p50_6h = _bilinear_sample(p50_6h_all[raw_i], lats, lons, lat_p50, lon_p50)
            d_p90_6h = _bilinear_sample(p90_6h_all[raw_i], lats, lons, lat_p90, lon_p90)
            district_stats.append({
                'district': dname,
                'lon': lon_p50,
                'lat': lat_p50,
                'lon_p90': lon_p90,
                'lat_p90': lat_p90,
                'p10_mm_1h': round(d_p10, 1),
                'p50_mm_1h': round(d_p50, 1),
                'p90_mm_1h': round(d_p90, 1),
                'mean_mm_1h': round(d_mean, 1),
                'p10_mm_6h': round(d_p10 * 3.0, 1),
                'p50_mm_6h': round(d_p50_6h, 1),
                'p90_mm_6h': round(d_p90_6h, 1),
                'mean_mm_6h': round(d_mean * 3.0, 1),
                'p50_est_1h': _est_peak_1h_from_10km(d_p50),
                'p90_est_1h': _est_peak_1h_from_10km(d_p90),
                'agree_mod_pct': int(round(d_ag_m * 100.0)),
                'agree_heavy_pct': int(round(d_ag_h * 100.0)),
            })

        peak_p50_raw = max(district_stats, key=lambda x: (x['p50_mm_1h'], x['p90_mm_1h']))
        peak_p90_raw = max(district_stats, key=lambda x: (x['p90_mm_1h'], x['p50_mm_1h']))
        tied_p50 = [
            d['district'] for d in sorted(district_stats, key=lambda x: (x['p50_mm_1h'], x['p90_mm_1h']), reverse=True)
            if peak_p50_raw['p50_mm_1h'] - d['p50_mm_1h'] <= 0.1
        ][:3]
        tied_p90 = [
            d['district'] for d in sorted(district_stats, key=lambda x: (x['p90_mm_1h'], x['p50_mm_1h']), reverse=True)
            if peak_p90_raw['p90_mm_1h'] - d['p90_mm_1h'] <= 0.1
        ][:3]
        peak_p50_d = {
            **peak_p50_raw,
            'district': _format_peak_group(tied_p50),
            'districts': tied_p50,
            'lon': peak_p50_raw['lon'],
            'lat': peak_p50_raw['lat'],
        }
        peak_p90_d = {
            **peak_p90_raw,
            'district': _format_peak_group(tied_p90),
            'districts': tied_p90,
            'lon': peak_p90_raw['lon_p90'],
            'lat': peak_p90_raw['lat_p90'],
        }

        sel_p10_1h = max(d['p10_mm_1h'] for d in district_stats)
        sel_p50_1h = peak_p50_d['p50_mm_1h']
        sel_p90_1h = peak_p90_d['p90_mm_1h']
        sel_mean_1h = max(d['mean_mm_1h'] for d in district_stats)
        sel_p50_6h = max(d['p50_mm_6h'] for d in district_stats)
        sel_p90_6h = max(d['p90_mm_6h'] for d in district_stats)

        timeline.append({
            'index': step_idx,
            'rel_hours': rel_h,
            'rel_label': rel_tag,
            'valid_myt': valid_myt.strftime('%a %d %b, %H:%M MYT'),
            'short_time': valid_myt.strftime('%H:%M'),
            'interpolated': False,
            'selangor_p10_mm_1h': round(sel_p10_1h, 1),
            'selangor_p50_mm_1h': round(sel_p50_1h, 1),
            'selangor_p90_mm_1h': round(sel_p90_1h, 1),
            'selangor_mean_mm_1h': round(sel_mean_1h, 1),
            'selangor_p10_mm_6h': round(sel_p10_1h * 3.0, 1),
            'selangor_p50_mm_6h': round(sel_p50_6h, 1),
            'selangor_p90_mm_6h': round(sel_p90_6h, 1),
            'selangor_mean_mm_6h': round(sel_mean_1h * 3.0, 1),
            'p50_est_1h': _est_peak_1h_from_10km(sel_p50_1h),
            'p90_est_1h': _est_peak_1h_from_10km(sel_p90_1h),
            'p50_est_1h_range': _est_peak_1h_range_from_10km(sel_p50_1h),
            'p90_est_1h_range': _est_peak_1h_range_from_10km(sel_p90_1h),
            'p50_category': _jps_storm_category_1h(sel_p50_1h),
            'p90_category': _jps_storm_category_1h(sel_p90_1h),
            'agree_mod_pct': peak_p50_d['agree_mod_pct'],
            'agree_heavy_pct': peak_p90_d['agree_heavy_pct'],
            'peak_p50': peak_p50_d,
            'peak_p90': peak_p90_d,
            'all_districts': district_stats,
            'top_districts': sorted(district_stats, key=lambda x: x['p90_mm_1h'], reverse=True)[:5],
        })

        frames_p50.append(_build_frame_geojson(
            q50, u_all[raw_i], v_all[raw_i], lats, lons,
            smooth_rain=sm_p50,
            peak_point={'lon': peak_p50_d['lon'], 'lat': peak_p50_d['lat'], 'val_mm': sel_p50_1h, 'district': peak_p50_d['district']},
            peak_districts=tied_p50,
            unit_mode='mm_1h',
            factor=factor,
        ))
        frames_p90.append(_build_frame_geojson(
            q90, u_all[raw_i], v_all[raw_i], lats, lons,
            smooth_rain=sm_p90,
            peak_point={'lon': peak_p90_d['lon'], 'lat': peak_p90_d['lat'], 'val_mm': sel_p90_1h, 'district': peak_p90_d['district']},
            peak_districts=tied_p90,
            unit_mode='mm_1h',
            factor=factor,
        ))

        if step_idx < 10:
            short_p50_6h.append([[round(float(v), 2) for v in row] for row in p50_6h_all[raw_i]])
            short_p90_6h.append([[round(float(v), 2) for v in row] for row in p90_6h_all[raw_i]])

    short_grids = {
        'lats': [round(float(x), 3) for x in lats],
        'lons': [round(float(x), 3) for x in lons],
        'p50': short_p50_6h,
        'p90': short_p90_6h,
    }

    # Build trailing 6-hour accumulated grids aligned to 3-hour UTC boundaries (00, 03, 06, ...)
    # so Combined (WeatherNext 3 + ECMWF AIFS) compares the exact same 6h time window [T-6h, T].
    # Uses exact linearity of mean_6h = sum(mean_1h) and variance-propagated 6h quantiles (rho=0.55
    # hourly temporal correlation, factor ~0.65) so 6h p50/p90 stay physically calibrated.
    def _pack_wn3(arr, nd=2):
        return [[round(float(v), nd) for v in row] for row in arr]

    blend_steps = []
    for raw_i in kept_idxs:
        valid_utc = init_utc + timedelta(hours=raw_i + 1)
        if valid_utc.hour % 3 != 0:
            continue
        lo_i = max(0, raw_i - 5)
        win_len = raw_i - lo_i + 1
        scale = 6.0 / float(win_len) if win_len < 6 else 1.0
        s_mean = np.sum(mean_all[lo_i:raw_i + 1], axis=0) * scale
        s_p10 = np.sum(p10_all[lo_i:raw_i + 1], axis=0) * scale
        s_p25 = np.sum(p25_all[lo_i:raw_i + 1], axis=0) * scale
        s_p50 = np.sum(p50_all[lo_i:raw_i + 1], axis=0) * scale
        s_p75 = np.sum(p75_all[lo_i:raw_i + 1], axis=0) * scale
        s_p90 = np.sum(p90_all[lo_i:raw_i + 1], axis=0) * scale

        # Right-skewed variance-propagated 6h quantiles around exact 6h mean (Monte Carlo verified at rho=0.55):
        # Upper tail contracts toward exact 6h mean by ~0.65; lower tail (q10/q25) stays anchored near s_p10/s_p25
        # instead of pulling up to 0.35*s_mean on spotty convective days.
        q50_6h = np.minimum(s_mean, np.maximum(s_p50, 0.72 * s_mean))
        q10_6h = np.maximum(0.0, np.minimum(q50_6h, s_p10 + 0.15 * np.maximum(0.0, q50_6h - s_p10)))
        q25_6h = np.maximum(q10_6h, np.minimum(q50_6h, s_p25 + 0.30 * np.maximum(0.0, q50_6h - s_p25)))
        q75_6h = np.maximum(q50_6h, s_mean + 0.65 * np.maximum(0.0, s_p75 - s_mean))
        q90_6h = np.maximum(q75_6h, s_mean + 0.65 * np.maximum(0.0, s_p90 - s_mean))

        ag_m_6h = _prob_exceed_from_quantiles(q10_6h, q25_6h, q50_6h, q75_6h, q90_6h, threshold=5.0)
        ag_h_6h = _prob_exceed_from_quantiles(q10_6h, q25_6h, q50_6h, q75_6h, q90_6h, threshold=15.0)
        u_6h = np.mean(u_all[lo_i:raw_i + 1], axis=0)
        v_6h = np.mean(v_all[lo_i:raw_i + 1], axis=0)

        blend_steps.append({
            'valid_utc': valid_utc.isoformat(),
            'p10': _pack_wn3(q10_6h, 2),
            'p50': _pack_wn3(q50_6h, 2),
            'p90': _pack_wn3(q90_6h, 2),
            'mean': _pack_wn3(s_mean, 2),
            'agree_mod': _pack_wn3(ag_m_6h, 3),
            'agree_heavy': _pack_wn3(ag_h_6h, 3),
            'u': _pack_wn3(u_6h, 2),
            'v': _pack_wn3(v_6h, 2),
        })

    blend_grids = {
        'lats': [round(float(x), 3) for x in lats],
        'lons': [round(float(x), 3) for x in lons],
        'steps': blend_steps,
    }

    return {
        'schema_version': CACHE_SCHEMA_VERSION,
        'provider': 'weathernext3',
        'unit_mode': 'mm_1h',
        'model_name': 'Google WeatherNext 3 (64-member FGN)',
        'resolution': '0.1° (~10 km · hourly runs)',
        'source_badge': 'Google DeepMind · GCS Zarr',
        'source_note': 'Google DeepMind WeatherNext 3 experimental real-time dataset (GCS Zarr v3)',
        'init_time_utc': init_utc.isoformat(),
        'init_time_myt': init_utc.astimezone(MYT).strftime('%d %b %Y, %H:%M MYT'),
        'fetched_at_utc': now_utc.isoformat(),
        'fetched_at_myt': now_utc.astimezone(MYT).strftime('%d %b %Y, %H:%M MYT'),
        'ensemble_members': 64,
        'timeline': timeline,
        'short_grids': short_grids,
        'blend_grids': blend_grids,
        'frames': {
            'p50': frames_p50,
            'p90': frames_p90,
        },
    }


def _weathernext3_configured():
    try:
        from weathernext_login import load_credentials
        return load_credentials(allow_interactive=False) is not None
    except Exception:
        return False


def _eval_piecewise_cdf(x, q0, q10, q50, q90, q99):
    """Evaluate a right-continuous piecewise-linear CDF F(x) anchored at exact quantiles (q0, q10, q50, q90, q99)."""
    def _seg(xv, a, b, fa, fb):
        span = b - a
        t = np.where(span > 1e-7, np.clip((xv - a) / np.maximum(span, 1e-7), 0.0, 1.0), np.where(xv >= b, 1.0, 0.0))
        return fa + (fb - fa) * t

    f = np.zeros_like(x, dtype=np.float32)
    f = np.where(x >= q0, _seg(x, q0, q10, 0.00, 0.10), f)
    f = np.where(x >= q10, _seg(x, q10, q50, 0.10, 0.50), f)
    f = np.where(x >= q50, _seg(x, q50, q90, 0.50, 0.90), f)
    f = np.where(x >= q90, _seg(x, q90, q99, 0.90, 1.00), f)
    f = np.where(x >= q99, 1.0, f)
    return f


def _mixture_quantiles_grid(w_q10, w_q50, w_q90, a_q10, a_q50, a_q90, w_weight):
    """Compute true mixture-distribution quantiles (p10, p50, p90) for F_mix(x) = w * F_wn3(x) + (1-w) * F_aifs(x).

    Unlike naive linear quantile averaging (which blurs storm peaks when models disagree on track), solving
    F_mix(x_p) = p via vectorized bisection preserves realistic p90 tail risk and widens p10-p90 uncertainty
    whenever WeatherNext 3 and ECMWF AIFS disagree at a grid cell.
    """
    ww = float(np.clip(w_weight, 0.0, 1.0))
    aw = 1.0 - ww

    def _anchors(q10, q50, q90):
        c10 = np.maximum(0.0, np.asarray(q10, dtype=np.float32))
        c50 = np.maximum(c10, np.asarray(q50, dtype=np.float32))
        c90 = np.maximum(c50, np.asarray(q90, dtype=np.float32))
        c0 = np.maximum(0.0, c10 - 0.35 * (c50 - c10))
        c99 = np.where(c90 <= 1e-6, 0.0, c90 + np.maximum(0.10, 0.55 * (c90 - c50)))
        return c0, c10, c50, c90, c99

    w0, w10, w50, w90, w99 = _anchors(w_q10, w_q50, w_q90)
    a0, a10, a50, a90, a99 = _anchors(a_q10, a_q50, a_q90)
    hi_init = np.maximum(w99, a99)

    out = []
    for prob in (0.10, 0.50, 0.90):
        lo = np.zeros_like(hi_init, dtype=np.float32)
        hi = hi_init.copy()
        for _ in range(22):
            mid = 0.5 * (lo + hi)
            f_mix = (
                ww * _eval_piecewise_cdf(mid, w0, w10, w50, w90, w99)
                + aw * _eval_piecewise_cdf(mid, a0, a10, a50, a90, a99)
            )
            hi = np.where(f_mix >= prob, mid, hi)
            lo = np.where(f_mix < prob, mid, lo)
        out.append(hi)

    m10 = np.maximum(0.0, out[0])
    m50 = np.maximum(m10, out[1])
    m90 = np.maximum(m50, out[2])
    return m10, m50, m90


def _spatial_agreement_metrics(sm_w, sm_a, district_masks, sel_exact_mask, smooth_lats, smooth_lons, wet_thresh=2.5):
    """Measure peak district, peak separation (km), wet-zone overlap (%), and pattern correlation across Selangor."""
    def _model_peak(grid):
        best_val = -1.0
        best_dist = 'Selangor'
        best_lon, best_lat = 101.55, 3.12
        for dname, dlon, dlat in DISTRICT_POINTS:
            dmask = district_masks.get(dname)
            if dmask is not None and dmask.any():
                rs, cs = np.where(dmask)
                vals = grid[rs, cs]
                idx = int(np.argmax(vals))
                v = float(vals[idx])
                if v > best_val:
                    best_val = v
                    best_dist = 'Petaling' if dname == 'Shah Alam / Petaling' else ('KL' if dname == 'Kuala Lumpur' else dname)
                    best_lon = float(smooth_lons[cs[idx]])
                    best_lat = float(smooth_lats[rs[idx]])
            else:
                v = _bilinear_sample(grid, smooth_lats, smooth_lons, dlat, dlon)
                if v > best_val:
                    best_val = v
                    best_dist = 'Petaling' if dname == 'Shah Alam / Petaling' else ('KL' if dname == 'Kuala Lumpur' else dname)
                    best_lon, best_lat = dlon, dlat
        return max(0.0, best_val), best_dist, best_lon, best_lat

    w_val, w_dist, w_lon, w_lat = _model_peak(sm_w)
    a_val, a_dist, a_lon, a_lat = _model_peak(sm_a)

    cos_l = math.cos(math.radians(0.5 * (w_lat + a_lat)))
    peak_dist_km = math.hypot((w_lon - a_lon) * 111.32 * cos_l, (w_lat - a_lat) * 110.57)

    overlap_pct = 0.0
    spatial_r = 0.0
    if sel_exact_mask is not None and sel_exact_mask.any():
        wv = sm_w[sel_exact_mask]
        av = sm_a[sel_exact_mask]
        w_wet = wv >= wet_thresh
        a_wet = av >= wet_thresh
        union = int(np.sum(w_wet | a_wet))
        inter = int(np.sum(w_wet & a_wet))
        overlap_pct = (100.0 * inter / union) if union > 0 else 100.0
        w_std = float(np.std(wv))
        a_std = float(np.std(av))
        if w_std > 1e-4 and a_std > 1e-4:
            spatial_r = float(np.corrcoef(wv, av)[0, 1])

    same_loc = (w_dist == a_dist) or (peak_dist_km <= 28.0) or (overlap_pct >= 40.0) or (spatial_r >= 0.50)
    return {
        'wn3_mm': round(w_val, 1),
        'aifs_mm': round(a_val, 1),
        'wn3_district': w_dist,
        'aifs_district': a_dist,
        'peak_dist_km': round(peak_dist_km, 1),
        'overlap_pct': int(round(overlap_pct)),
        'spatial_r': round(spatial_r, 2),
        'same_location': bool(same_loc),
    }


def _classify_model_agreement(wn3_mm6, aifs_mm6, same_location=True):
    """Compare Selangor peak 6h rainfall intensity AND spatial location between WeatherNext 3 and ECMWF AIFS ENS."""
    w = float(wn3_mm6 or 0.0)
    a = float(aifs_mm6 or 0.0)
    hi = max(w, a)
    lo = min(w, a)
    diff = w - a
    abs_diff = abs(diff)
    if hi < 2.5:
        return 'agree_dry', 'Both models agree · Dry / Trace'
    intensity_agrees = (abs_diff <= 1.8) or (lo >= 2.0 and abs_diff <= max(4.0, 0.45 * hi))
    if intensity_agrees:
        if same_location:
            return 'agree_rain', 'Both models agree · Same area'
        return 'agree_diff_loc', 'Both expect rain · Locations differ'
    if diff > 0:
        return 'split_wn3', 'Models split · WeatherNext 3 wetter'
    return 'split_aifs', 'Models split · ECMWF AIFS wetter'


def _short_init_hhmm(iso_str):
    try:
        dt = datetime.fromisoformat(str(iso_str)).astimezone(MYT)
        return dt.strftime('%d %b %H:%M')
    except Exception:
        return '—'


def build_combined_snapshot(wn3_snap, aifs_snap):
    """Build a 115-member Combined Multi-Model Ensemble (WeatherNext 3 + ECMWF AIFS ENS) on a common 6h basis.

    Aligns both models onto matching 3-hour UTC timestamps [T-6h, T] and WeatherNext 3's 0.1° (~10 km) grid
    (upsampled to 0.05° smooth contours), applying horizon-aware weights (65/35 for 0-24h, 50/50 for >24h)
    and computing inter-model agreement at every forecast step. Zero extra network calls required.
    """
    if not wn3_snap or not aifs_snap:
        return None
    w_bg = wn3_snap.get('blend_grids') or {}
    a_bg = aifs_snap.get('blend_grids') or {}
    w_steps = w_bg.get('steps') or []
    a_steps = a_bg.get('steps') or []
    if not w_steps or not a_steps:
        return None

    w_lats = np.asarray(w_bg['lats'], dtype=np.float64)
    w_lons = np.asarray(w_bg['lons'], dtype=np.float64)
    a_lats = np.asarray(a_bg['lats'], dtype=np.float64)
    a_lons = np.asarray(a_bg['lons'], dtype=np.float64)

    def _hour_key(iso_s):
        return int(round(datetime.fromisoformat(iso_s).timestamp() / 3600.0))

    a_by_hr = {_hour_key(st['valid_utc']): st for st in a_steps}
    now_utc = utc_now()

    matched_pairs = []
    for ws in w_steps:
        hk = _hour_key(ws['valid_utc'])
        ast = a_by_hr.get(hk) or a_by_hr.get(hk - 1) or a_by_hr.get(hk + 1)
        if ast is None:
            continue
        valid_utc = datetime.fromisoformat(ws['valid_utc'])
        if (valid_utc - now_utc).total_seconds() < -5400.0:
            continue
        matched_pairs.append((valid_utc, ws, ast))
    matched_pairs = matched_pairs[:16]
    if not matched_pairs:
        return None

    factor = 2
    sh = (len(w_lats) - 1) * factor + 1
    sw = (len(w_lons) - 1) * factor + 1
    smooth_lats = np.linspace(float(w_lats[0]), float(w_lats[-1]), sh)
    smooth_lons = np.linspace(float(w_lons[0]), float(w_lons[-1]), sw)
    district_masks, sel_exact_mask = _build_selangor_district_masks(smooth_lats, smooth_lons)

    wn3_m = int(wn3_snap.get('ensemble_members') or 64)
    aifs_m = int(aifs_snap.get('ensemble_members') or 51)
    total_m = wn3_m + aifs_m

    def _short_dname(n):
        return 'Petaling' if n == 'Shah Alam / Petaling' else ('KL' if n == 'Kuala Lumpur' else n)

    def _format_peak_group(names):
        if len(names) == 1:
            return names[0]
        short = [_short_dname(n) for n in names[:3]]
        return f'{short[0]} & {short[1]}' if len(short) == 2 else f'{short[0]}, {short[1]} & {short[2]}'

    timeline = []
    frames_p50 = []
    frames_p90 = []
    short_p50 = []
    short_p90 = []

    for step_idx, (valid_utc, ws, ast) in enumerate(matched_pairs):
        valid_myt = valid_utc.astimezone(MYT)
        rel_h = max(0, int(round((valid_utc - now_utc).total_seconds() / 3600.0)))
        rel_tag = 'Now' if rel_h <= 1 else f'+{rel_h}h'
        w_wn3 = 0.65 if rel_h <= 24 else 0.50
        w_aifs = 1.0 - w_wn3

        w_p10 = np.asarray(ws['p10'], dtype=np.float32)
        w_p50 = np.asarray(ws['p50'], dtype=np.float32)
        w_p90 = np.asarray(ws['p90'], dtype=np.float32)
        w_mean = np.asarray(ws['mean'], dtype=np.float32)
        w_ag_m = np.asarray(ws['agree_mod'], dtype=np.float32)
        w_ag_h = np.asarray(ws['agree_heavy'], dtype=np.float32)
        w_u = np.asarray(ws['u'], dtype=np.float32)
        w_v = np.asarray(ws['v'], dtype=np.float32)

        a_p10 = _regrid_bilinear(np.asarray(ast['p10'], dtype=np.float32), a_lats, a_lons, w_lats, w_lons)
        a_p50 = _regrid_bilinear(np.asarray(ast['p50'], dtype=np.float32), a_lats, a_lons, w_lats, w_lons)
        a_p90 = _regrid_bilinear(np.asarray(ast['p90'], dtype=np.float32), a_lats, a_lons, w_lats, w_lons)
        a_mean = _regrid_bilinear(np.asarray(ast['mean'], dtype=np.float32), a_lats, a_lons, w_lats, w_lons)
        a_ag_m = _regrid_bilinear(np.asarray(ast['agree_mod'], dtype=np.float32), a_lats, a_lons, w_lats, w_lons)
        a_ag_h = _regrid_bilinear(np.asarray(ast['agree_heavy'], dtype=np.float32), a_lats, a_lons, w_lats, w_lons)
        a_u = _regrid_bilinear(np.asarray(ast['u'], dtype=np.float32), a_lats, a_lons, w_lats, w_lons)
        a_v = _regrid_bilinear(np.asarray(ast['v'], dtype=np.float32), a_lats, a_lons, w_lats, w_lons)

        # True Mixture-Distribution Quantiles (BMA mixture CDF: w_wn3 * F_wn3 + w_aifs * F_aifs)
        # Preserves local p90 worst-case storm peaks and widens p10-p90 spread when models disagree on track.
        c_p10, c_p50, c_p90 = _mixture_quantiles_grid(w_p10, w_p50, w_p90, a_p10, a_p50, a_p90, w_wn3)
        c_mean = w_wn3 * w_mean + w_aifs * a_mean
        c_ag_m = (wn3_m * w_ag_m + aifs_m * a_ag_m) / float(total_m)
        c_ag_h = (wn3_m * w_ag_h + aifs_m * a_ag_h) / float(total_m)
        c_u = w_wn3 * w_u + w_aifs * a_u
        c_v = w_wn3 * w_v + w_aifs * a_v

        sm_p10 = _upsample_bilinear(c_p10, factor=factor)
        sm_p50 = _upsample_bilinear(c_p50, factor=factor)
        sm_p90 = _upsample_bilinear(c_p90, factor=factor)
        sm_mean = _upsample_bilinear(c_mean, factor=factor)
        sm_ag_m = _upsample_bilinear(c_ag_m, factor=factor)
        sm_ag_h = _upsample_bilinear(c_ag_h, factor=factor)

        # Individual-model Selangor peaks & spatial overlap on the exact same Selangor mask for honest comparison.
        sm_w50 = _upsample_bilinear(w_p50, factor=factor)
        sm_a50 = _upsample_bilinear(a_p50, factor=factor)
        sm_w90 = _upsample_bilinear(w_p90, factor=factor)
        sm_a90 = _upsample_bilinear(a_p90, factor=factor)
        sm_w_ag_m = _upsample_bilinear(w_ag_m, factor=factor)
        sm_a_ag_m = _upsample_bilinear(a_ag_m, factor=factor)
        sm_w_ag_h = _upsample_bilinear(w_ag_h, factor=factor)
        sm_a_ag_h = _upsample_bilinear(a_ag_h, factor=factor)
        sp50 = _spatial_agreement_metrics(sm_w50, sm_a50, district_masks, sel_exact_mask, smooth_lats, smooth_lons, wet_thresh=2.5)
        sp90 = _spatial_agreement_metrics(sm_w90, sm_a90, district_masks, sel_exact_mask, smooth_lats, smooth_lons, wet_thresh=5.0)
        wn3_sel_p50, aifs_sel_p50 = sp50['wn3_mm'], sp50['aifs_mm']
        wn3_sel_p90, aifs_sel_p90 = sp90['wn3_mm'], sp90['aifs_mm']

        p50_ag_st, p50_ag_lbl = _classify_model_agreement(wn3_sel_p50, aifs_sel_p50, same_location=sp50['same_location'])
        p90_ag_st, p90_ag_lbl = _classify_model_agreement(wn3_sel_p90, aifs_sel_p90, same_location=sp90['same_location'])

        district_stats = []
        for dname, dlon, dlat in DISTRICT_POINTS:
            dmask = district_masks.get(dname)
            cp50 = _bilinear_sample(sm_p50, smooth_lats, smooth_lons, dlat, dlon)
            cp90 = _bilinear_sample(sm_p90, smooth_lats, smooth_lons, dlat, dlon)
            cp10 = _bilinear_sample(sm_p10, smooth_lats, smooth_lons, dlat, dlon)
            cmean = _bilinear_sample(sm_mean, smooth_lats, smooth_lons, dlat, dlon)
            cag_m = _bilinear_sample(sm_ag_m, smooth_lats, smooth_lons, dlat, dlon)
            cag_h = _bilinear_sample(sm_ag_h, smooth_lats, smooth_lons, dlat, dlon)
            lon_p50, lat_p50 = dlon, dlat
            lon_p90, lat_p90 = dlon, dlat
            if dmask is not None and dmask.any():
                rs, cs = np.where(dmask)
                vp50 = sm_p50[rs, cs]
                vp90 = sm_p90[rs, cs]
                i50 = int(np.argmax(vp50))
                i90 = int(np.argmax(vp90))
                if float(vp50[i50]) >= cp50:
                    d_p50 = float(vp50[i50])
                    lon_p50 = round(float(smooth_lons[cs[i50]]), 4)
                    lat_p50 = round(float(smooth_lats[rs[i50]]), 4)
                else:
                    d_p50 = cp50
                if float(vp90[i90]) >= cp90:
                    d_p90 = float(vp90[i90])
                    lon_p90 = round(float(smooth_lons[cs[i90]]), 4)
                    lat_p90 = round(float(smooth_lats[rs[i90]]), 4)
                else:
                    d_p90 = cp90
                d_p10 = max(cp10, float(np.max(sm_p10[rs, cs])))
                d_mean = max(cmean, float(np.max(sm_mean[rs, cs])))
                d_ag_m = max(cag_m, float(np.max(sm_ag_m[rs, cs])))
                d_ag_h = max(cag_h, float(np.max(sm_ag_h[rs, cs])))
            else:
                d_p50, d_p90, d_p10, d_mean, d_ag_m, d_ag_h = cp50, cp90, cp10, cmean, cag_m, cag_h

            district_stats.append({
                'district': dname,
                'lon': lon_p50,
                'lat': lat_p50,
                'lon_p90': lon_p90,
                'lat_p90': lat_p90,
                'p10_mm_6h': round(d_p10, 1),
                'p50_mm_6h': round(d_p50, 1),
                'p90_mm_6h': round(d_p90, 1),
                'mean_mm_6h': round(d_mean, 1),
                'p50_est_1h': _est_peak_1h_from_6h(d_p50),
                'p90_est_1h': _est_peak_1h_from_6h(d_p90),
                'agree_mod_pct': int(round(d_ag_m * 100.0)),
                'agree_heavy_pct': int(round(d_ag_h * 100.0)),
            })

        peak_p50_raw = max(district_stats, key=lambda x: (x['p50_mm_6h'], x['p90_mm_6h']))
        peak_p90_raw = max(district_stats, key=lambda x: (x['p90_mm_6h'], x['p50_mm_6h']))
        tied_p50 = [
            d['district'] for d in sorted(district_stats, key=lambda x: (x['p50_mm_6h'], x['p90_mm_6h']), reverse=True)
            if peak_p50_raw['p50_mm_6h'] - d['p50_mm_6h'] <= 0.1
        ][:3]
        tied_p90 = [
            d['district'] for d in sorted(district_stats, key=lambda x: (x['p90_mm_6h'], x['p50_mm_6h']), reverse=True)
            if peak_p90_raw['p90_mm_6h'] - d['p90_mm_6h'] <= 0.1
        ][:3]
        peak_p50_d = {
            **peak_p50_raw,
            'district': _format_peak_group(tied_p50),
            'districts': tied_p50,
            'lon': peak_p50_raw['lon'],
            'lat': peak_p50_raw['lat'],
        }
        peak_p90_d = {
            **peak_p90_raw,
            'district': _format_peak_group(tied_p90),
            'districts': tied_p90,
            'lon': peak_p90_raw['lon_p90'],
            'lat': peak_p90_raw['lat_p90'],
        }

        sel_p10 = max(d['p10_mm_6h'] for d in district_stats)
        sel_p50 = peak_p50_d['p50_mm_6h']
        sel_p90 = peak_p90_d['p90_mm_6h']
        sel_mean = max(d['mean_mm_6h'] for d in district_stats)

        # Sample each model's exact 6h member agreement at the Combined peak location so member counts add up transparently.
        wn3_ag_m_pk = _bilinear_sample(sm_w_ag_m, smooth_lats, smooth_lons, peak_p50_d['lat'], peak_p50_d['lon'])
        aifs_ag_m_pk = _bilinear_sample(sm_a_ag_m, smooth_lats, smooth_lons, peak_p50_d['lat'], peak_p50_d['lon'])
        wn3_ag_h_pk = _bilinear_sample(sm_w_ag_h, smooth_lats, smooth_lons, peak_p90_d['lat'], peak_p90_d['lon'])
        aifs_ag_h_pk = _bilinear_sample(sm_a_ag_h, smooth_lats, smooth_lons, peak_p90_d['lat'], peak_p90_d['lon'])

        timeline.append({
            'index': step_idx,
            'rel_hours': rel_h,
            'rel_label': rel_tag,
            'valid_myt': valid_myt.strftime('%a %d %b, %H:%M MYT'),
            'short_time': valid_myt.strftime('%H:%M'),
            'interpolated': False,
            'selangor_p10_mm_6h': round(sel_p10, 1),
            'selangor_p50_mm_6h': round(sel_p50, 1),
            'selangor_p90_mm_6h': round(sel_p90, 1),
            'selangor_mean_mm_6h': round(sel_mean, 1),
            'p50_est_1h': _est_peak_1h_from_6h(sel_p50),
            'p90_est_1h': _est_peak_1h_from_6h(sel_p90),
            'p50_est_1h_range': _est_peak_1h_range(sel_p50),
            'p90_est_1h_range': _est_peak_1h_range(sel_p90),
            'p50_category': _jps_storm_category(sel_p50),
            'p90_category': _jps_storm_category(sel_p90),
            'agree_mod_pct': peak_p50_d['agree_mod_pct'],
            'agree_heavy_pct': peak_p90_d['agree_heavy_pct'],
            'model_compare': {
                'method': 'mixture_cdf',
                'wn3_p50_mm_6h': round(wn3_sel_p50, 1),
                'aifs_p50_mm_6h': round(aifs_sel_p50, 1),
                'wn3_p90_mm_6h': round(wn3_sel_p90, 1),
                'aifs_p90_mm_6h': round(aifs_sel_p90, 1),
                'wn3_p50_district': sp50['wn3_district'],
                'aifs_p50_district': sp50['aifs_district'],
                'wn3_p90_district': sp90['wn3_district'],
                'aifs_p90_district': sp90['aifs_district'],
                'wn3_agree_mod_n': int(round(wn3_ag_m_pk * wn3_m)),
                'aifs_agree_mod_n': int(round(aifs_ag_m_pk * aifs_m)),
                'wn3_agree_heavy_n': int(round(wn3_ag_h_pk * wn3_m)),
                'aifs_agree_heavy_n': int(round(aifs_ag_h_pk * aifs_m)),
                'p50_peak_dist_km': sp50['peak_dist_km'],
                'p90_peak_dist_km': sp90['peak_dist_km'],
                'p50_overlap_pct': sp50['overlap_pct'],
                'p90_overlap_pct': sp90['overlap_pct'],
                'w_wn3_pct': int(round(w_wn3 * 100)),
                'w_aifs_pct': int(round(w_aifs * 100)),
                'p50_status': p50_ag_st,
                'p50_label': p50_ag_lbl,
                'p90_status': p90_ag_st,
                'p90_label': p90_ag_lbl,
            },
            'peak_p50': peak_p50_d,
            'peak_p90': peak_p90_d,
            'all_districts': district_stats,
            'top_districts': sorted(district_stats, key=lambda x: x['p90_mm_6h'], reverse=True)[:5],
        })

        frames_p50.append(_build_frame_geojson(
            c_p50, c_u, c_v, w_lats, w_lons,
            smooth_rain=sm_p50,
            peak_point={'lon': peak_p50_d['lon'], 'lat': peak_p50_d['lat'], 'mm_6h': sel_p50, 'district': peak_p50_d['district']},
            peak_districts=tied_p50,
            unit_mode='mm_6h',
            factor=factor,
        ))
        frames_p90.append(_build_frame_geojson(
            c_p90, c_u, c_v, w_lats, w_lons,
            smooth_rain=sm_p90,
            peak_point={'lon': peak_p90_d['lon'], 'lat': peak_p90_d['lat'], 'mm_6h': sel_p90, 'district': peak_p90_d['district']},
            peak_districts=tied_p90,
            unit_mode='mm_6h',
            factor=factor,
        ))

        if step_idx < 5:
            short_p50.append([[round(float(v), 2) for v in row] for row in c_p50])
            short_p90.append([[round(float(v), 2) for v in row] for row in c_p90])

    init_summary = f"WN3 {_short_init_hhmm(wn3_snap.get('init_time_utc'))} · AIFS {_short_init_hhmm(aifs_snap.get('init_time_utc'))} MYT"

    return {
        'schema_version': CACHE_SCHEMA_VERSION,
        'provider': 'combined',
        'unit_mode': 'mm_6h',
        'model_name': 'Combined (WeatherNext 3 + ECMWF AIFS)',
        'resolution': f'{total_m} AI members · 6h aligned',
        'source_badge': f'WeatherNext 3 ({wn3_m}) + ECMWF AIFS ({aifs_m})',
        'source_note': 'Multi-Model Ensemble blending Google WeatherNext 3 (0.1°) + ECMWF AIFS ENS (0.25°)',
        'init_time_utc': wn3_snap.get('init_time_utc') or aifs_snap.get('init_time_utc'),
        'init_time_myt': init_summary,
        'fetched_at_utc': now_utc.isoformat(),
        'fetched_at_myt': now_utc.astimezone(MYT).strftime('%d %b %Y, %H:%M MYT'),
        'ensemble_members': total_m,
        'timeline': timeline,
        'short_grids': {
            'lats': [round(float(x), 3) for x in w_lats],
            'lons': [round(float(x), 3) for x in w_lons],
            'p50': short_p50,
            'p90': short_p90,
        },
        'frames': {
            'p50': frames_p50,
            'p90': frames_p90,
        },
    }


class StormWatchService:
    """Thread-safe, disk-cached multi-model 48h AI Ensemble Storm Watch (Combined + WeatherNext 3 + ECMWF AIFS ENS)."""

    def __init__(self, cache_path=CACHE_PATH, wn3_cache_path=WN3_CACHE_PATH):
        self.cache_paths = {
            'ecmwf_aifs_ens': Path(cache_path),
            'weathernext3': Path(wn3_cache_path),
        }
        self.lock = threading.RLock()
        self.snapshots = {'combined': None, 'weathernext3': None, 'ecmwf_aifs_ens': None}
        self.warnings = []
        self.warnings_at = 0.0
        self.last_refresh_mono = {'weathernext3': 0.0, 'ecmwf_aifs_ens': 0.0}
        self.last_errors = {'combined': None, 'weathernext3': None, 'ecmwf_aifs_ens': None}
        self._refreshing = {'weathernext3': False, 'ecmwf_aifs_ens': False}
        self._wn3_ready_flag = _weathernext3_configured()
        self._load_disk_cache('weathernext3')
        self._load_disk_cache('ecmwf_aifs_ens')
        with self.lock:
            self._rebuild_combined_locked()

    def _rebuild_combined_locked(self):
        wn3 = self.snapshots.get('weathernext3')
        aifs = self.snapshots.get('ecmwf_aifs_ens')
        if wn3 and aifs:
            try:
                comb = build_combined_snapshot(wn3, aifs)
                if comb:
                    self.snapshots['combined'] = comb
                    self.last_errors['combined'] = None
                    return comb
            except Exception as exc:
                self.last_errors['combined'] = f'{type(exc).__name__}: {exc}'
        return None

    @property
    def snapshot(self):
        with self.lock:
            return (
                self.snapshots.get('combined')
                or self.snapshots.get('weathernext3')
                or self.snapshots.get('ecmwf_aifs_ens')
            )

    def _preferred_provider(self, requested='auto'):
        req = str(requested or 'auto').strip().lower()
        if req in ('combined', 'consensus', 'blend', 'mme'):
            return 'combined'
        if req in ('ecmwf', 'aifs', 'ecmwf_aifs_ens'):
            return 'ecmwf_aifs_ens'
        if req in ('wn3', 'weathernext', 'weathernext3'):
            return 'weathernext3'
        # Auto: prefer Combined (WeatherNext 3 + ECMWF AIFS) whenever WeatherNext 3 is signed in (or cached).
        if self._wn3_ready_flag or self.snapshots.get('weathernext3') is not None:
            return 'combined'
        return 'ecmwf_aifs_ens'

    def available_providers(self):
        if self._wn3_ready_flag or self.snapshots.get('weathernext3') is not None:
            return ['combined', 'weathernext3', 'ecmwf_aifs_ens']
        return ['ecmwf_aifs_ens']

    def _load_disk_cache(self, provider):
        cpath = self.cache_paths.get(provider)
        if not cpath or not cpath.is_file():
            return
        try:
            data = json.loads(cpath.read_text(encoding='utf-8'))
            if (
                isinstance(data, dict)
                and int(data.get('schema_version') or 0) >= CACHE_SCHEMA_VERSION
                and data.get('timeline')
                and data.get('frames')
            ):
                self.snapshots[provider] = data
        except Exception:
            pass

    def _save_disk_cache(self, provider, data):
        cpath = self.cache_paths.get(provider)
        if not cpath:
            return
        try:
            tmp = cpath.with_suffix('.json.tmp')
            tmp.write_text(json.dumps(data, separators=(',', ':')), encoding='utf-8')
            tmp.replace(cpath)
        except Exception:
            pass

    def refresh_now(self, provider='auto'):
        """Fetch latest ensemble slice for requested provider (falling back cleanly if one model is unavailable)."""
        prov = self._preferred_provider(provider)
        if prov == 'combined':
            with ThreadPoolExecutor(max_workers=2) as pool:
                f_wn3 = pool.submit(self.refresh_now, 'weathernext3')
                f_aifs = pool.submit(self.refresh_now, 'ecmwf_aifs_ens')
                wn3_d = f_wn3.result()
                aifs_d = f_aifs.result()
            with self.lock:
                comb = self._rebuild_combined_locked()
                if comb:
                    return comb
                return wn3_d or aifs_d or self.snapshots.get('weathernext3') or self.snapshots.get('ecmwf_aifs_ens')

        with self.lock:
            if self._refreshing.get(prov):
                return self.snapshots.get(prov)
            self._refreshing[prov] = True
        try:
            if prov == 'weathernext3':
                data = fetch_weathernext3_snapshot()
                self._wn3_ready_flag = True
            else:
                data = fetch_ecmwf_aifs_ens_snapshot()
            warnings = fetch_metmalaysia_warnings()
            with self.lock:
                self.snapshots[prov] = data
                self.warnings = warnings
                self.warnings_at = time.monotonic()
                self.last_refresh_mono[prov] = time.monotonic()
                self.last_errors[prov] = None
                self._rebuild_combined_locked()
            self._save_disk_cache(prov, data)
            return data
        except Exception as exc:
            with self.lock:
                self.last_errors[prov] = f'{type(exc).__name__}: {exc}'
                existing = self.snapshots.get(prov)
            if str(provider).lower() == 'auto' and prov == 'weathernext3' and existing is None:
                return self.refresh_now(provider='ecmwf_aifs_ens')
            return existing
        finally:
            with self.lock:
                self._refreshing[prov] = False

    def _maybe_trigger_bg_refresh(self, provider):
        if provider == 'combined':
            self._maybe_trigger_bg_refresh('weathernext3')
            self._maybe_trigger_bg_refresh('ecmwf_aifs_ens')
            return
        now_m = time.monotonic()
        with self.lock:
            stale = (self.snapshots.get(provider) is None) or (now_m - self.last_refresh_mono.get(provider, 0.0) >= REFRESH_INTERVAL_SECONDS)
            busy = self._refreshing.get(provider, False)
        if stale and not busy:
            threading.Thread(target=self.refresh_now, args=(provider,), name=f'storm-watch-{provider}', daemon=True).start()

    def _get_warnings(self):
        now_m = time.monotonic()
        with self.lock:
            if now_m - self.warnings_at < WARNING_REFRESH_SECONDS and self.warnings_at > 0:
                return list(self.warnings)
        w = fetch_metmalaysia_warnings()
        with self.lock:
            self.warnings = w
            self.warnings_at = time.monotonic()
        return list(w)

    def get_payload(self, scenario='p50', step=None, force_sync=False, provider='auto'):
        """Return lightweight metadata + timeline + requested GeoJSON frame(s) for the UI."""
        prov = self._preferred_provider(provider)
        with self.lock:
            snap = self.snapshots.get(prov)
        if prov == 'combined':
            if force_sync:
                snap = self.refresh_now(provider='combined')
            elif snap is None:
                # Fetch whichever base model is missing (in parallel if both missing), then build combined.
                missing = []
                with self.lock:
                    if self.snapshots.get('weathernext3') is None:
                        missing.append('weathernext3')
                    if self.snapshots.get('ecmwf_aifs_ens') is None:
                        missing.append('ecmwf_aifs_ens')
                if len(missing) == 2:
                    snap = self.refresh_now(provider='combined')
                elif len(missing) == 1:
                    self.refresh_now(provider=missing[0])
                    with self.lock:
                        snap = self._rebuild_combined_locked() or self.snapshots.get('weathernext3') or self.snapshots.get('ecmwf_aifs_ens')
                else:
                    with self.lock:
                        snap = self._rebuild_combined_locked() or self.snapshots.get('weathernext3') or self.snapshots.get('ecmwf_aifs_ens')
            else:
                self._maybe_trigger_bg_refresh('combined')
        else:
            if snap is None or force_sync:
                snap = self.refresh_now(provider=provider if provider != 'auto' else prov)
                if snap is None and str(provider).lower() == 'auto' and prov == 'weathernext3':
                    prov = 'ecmwf_aifs_ens'
                    snap = self.snapshots.get(prov) or self.refresh_now(provider=prov)
            else:
                self._maybe_trigger_bg_refresh(prov)

        warnings = self._get_warnings()
        if not snap:
            return {
                'ready': False,
                'provider': prov,
                'available_providers': self.available_providers(),
                'error': self.last_errors.get(prov) or 'Fetching latest AI ensemble forecast…',
                'warnings': warnings,
            }

        sc = 'p90' if str(scenario or '').lower() == 'p90' else 'p50'
        timeline = snap['timeline']
        frames = snap['frames'].get(sc) or snap['frames']['p50']
        actual_prov = snap.get('provider') or prov
        common = {
            'ready': True,
            'provider': actual_prov,
            'available_providers': self.available_providers(),
            'unit_mode': snap.get('unit_mode') or ('mm_1h' if actual_prov == 'weathernext3' else 'mm_6h'),
            'model_name': snap['model_name'],
            'resolution': snap['resolution'],
            'source_badge': snap.get('source_badge') or ('Google DeepMind · GCS Zarr' if actual_prov == 'weathernext3' else 'Free open data · dynamical.org'),
            'source_note': snap['source_note'],
            'init_time_myt': snap['init_time_myt'],
            'fetched_at_myt': snap['fetched_at_myt'],
            'ensemble_members': snap['ensemble_members'],
            'scenario': sc,
            'timeline': timeline,
            'warnings': warnings,
            'stale_error': self.last_errors.get(actual_prov),
        }

        if step is not None:
            try:
                idx = max(0, min(len(frames) - 1, int(step)))
            except (TypeError, ValueError):
                idx = 0
            return {**common, 'step': idx, 'geojson': frames[idx]}

        return {**common, 'frames': frames}

    def forecast_rain_at(self, lon, lat, horizon_hours=3, district=None):
        """Fast non-blocking spatial lookup of upcoming Storm Watch rainfall at (lon, lat) over next horizon_hours.

        Used by FloodForecaster to implement Nevo et al. (2022) Hindcast + Forecast coupling without ever
        blocking live JPS requests on external network I/O. Prefers the 115-member Combined multi-model blend.
        """
        with self.lock:
            snap = (
                self.snapshots.get('combined')
                or self.snapshots.get('weathernext3')
                or self.snapshots.get('ecmwf_aifs_ens')
            )
        if not snap or not snap.get('timeline'):
            return None
        try:
            h = max(1, int(horizon_hours))
        except (TypeError, ValueError):
            h = 3
        timeline = snap['timeline']
        # Select steps whose valid window overlaps the requested +1h/+3h/+6h outlook.
        max_rel = 2.0 if h <= 1 else (h + 1.5)
        idxs = [i for i, t in enumerate(timeline) if float(t.get('rel_hours') or 0.0) <= max_rel]
        if not idxs:
            idxs = [0]

        sg = snap.get('short_grids')
        best_p50 = 0.0
        best_p90 = 0.0
        best_idx = idxs[0]

        if sg and sg.get('lats') and sg.get('lons') and sg.get('p50') and lon is not None and lat is not None:
            g_lats = np.asarray(sg['lats'], dtype=np.float64)
            g_lons = np.asarray(sg['lons'], dtype=np.float64)
            for idx in idxs:
                if idx >= len(sg['p50']):
                    continue
                g50 = np.asarray(sg['p50'][idx], dtype=np.float32)
                g90 = np.asarray(sg['p90'][idx], dtype=np.float32)
                v50 = _bilinear_sample(g50, g_lats, g_lons, float(lat), float(lon))
                v90 = _bilinear_sample(g90, g_lats, g_lons, float(lat), float(lon))
                if v50 > best_p50 or (v50 == best_p50 and v90 > best_p90):
                    best_p50, best_p90, best_idx = v50, v90, idx
        else:
            # Graceful fallback for cached snapshots before short_grids is populated: match district or GeoJSON bands.
            dist_low = str(district or '').strip().lower()
            frames_p50 = (snap.get('frames') or {}).get('p50') or []
            for idx in idxs:
                t = timeline[idx]
                v50, v90 = 0.0, 0.0
                dlist = t.get('all_districts') or t.get('top_districts') or []
                match = next((d for d in dlist if dist_low and dist_low in str(d.get('district') or '').lower()), None)
                if match:
                    v50 = float(match.get('p50_mm_6h') or 0.0)
                    v90 = float(match.get('p90_mm_6h') or 0.0)
                elif lon is not None and lat is not None and idx < len(frames_p50):
                    for feat in (frames_p50[idx].get('features') or []):
                        props = feat.get('properties') or {}
                        if props.get('kind') != 'rain':
                            continue
                        geom = feat.get('geometry') or {}
                        polys = [geom['coordinates']] if geom.get('type') == 'Polygon' else (geom.get('coordinates') or [] if geom.get('type') == 'MultiPolygon' else [])
                        if any(_point_in_polygon_with_holes((float(lon), float(lat)), p) for p in polys):
                            v50 = max(v50, float(props.get('mm_6h_min') or 0.0))
                if v50 > best_p50 or (v50 == best_p50 and v90 > best_p90):
                    best_p50, best_p90, best_idx = v50, v90, idx

        t_best = timeline[best_idx]
        return {
            'p50_mm_6h': round(best_p50, 1),
            'p90_mm_6h': round(best_p90, 1),
            'est_local_1h_mm': _est_peak_1h_from_6h(best_p50),
            'est_local_range': _est_peak_1h_range(best_p50),
            'category': _jps_storm_category(best_p50),
            'valid_myt': t_best.get('valid_myt'),
            'rel_label': t_best.get('rel_label'),
            'agree_mod_pct': int(t_best.get('agree_mod_pct') or 0),
        }

    def api_summary(self, district=None):
        """Compact summary for Hermes AI chat assistant."""
        data = self.get_payload(scenario='p50', step=0)
        if not data.get('ready'):
            return {'ready': False, 'error': data.get('error')}
        timeline = data['timeline']
        peak_p50_step = max(timeline, key=lambda t: t['selangor_p50_mm_6h'])
        peak_p90_step = max(timeline, key=lambda t: t['selangor_p90_mm_6h'])
        target_low = str(district or '').strip().lower()
        district_forecast = None
        if target_low:
            rows = []
            for t in timeline[::2]:  # every 6h
                match = next((d for d in t['top_districts'] if target_low in d['district'].lower()), None)
                if match:
                    rows.append({
                        'time': t['valid_myt'],
                        'rel': t['rel_label'],
                        'likely_p50_mm_6h': match['p50_mm_6h'],
                        'worst_p90_mm_6h': match['p90_mm_6h'],
                        'agree_mod_pct': match['agree_mod_pct'],
                    })
            district_forecast = rows
        return {
            'ready': True,
            'model': data['model_name'],
            'resolution': data['resolution'],
            'init_time_myt': data['init_time_myt'],
            'note': 'Regional 48h AI ensemble rainfall outlook (separate from live JPS 1-6h river flood forecast).',
            'peak_likely_p50': {
                'time': peak_p50_step['valid_myt'],
                'rel': peak_p50_step['rel_label'],
                'mm_6h': peak_p50_step['selangor_p50_mm_6h'],
                'est_peak_1h_mm': peak_p50_step['p50_est_1h'],
                'category': peak_p50_step['p50_category'],
                'district': peak_p50_step['peak_p50']['district'],
                'ensemble_agreement_pct': peak_p50_step['agree_mod_pct'],
                'model_agreement': (peak_p50_step.get('model_compare') or {}).get('p50_label'),
                'wn3_mm_6h': (peak_p50_step.get('model_compare') or {}).get('wn3_p50_mm_6h'),
                'wn3_district': (peak_p50_step.get('model_compare') or {}).get('wn3_p50_district'),
                'aifs_mm_6h': (peak_p50_step.get('model_compare') or {}).get('aifs_p50_mm_6h'),
                'aifs_district': (peak_p50_step.get('model_compare') or {}).get('aifs_p50_district'),
            },
            'peak_worst_case_p90': {
                'time': peak_p90_step['valid_myt'],
                'rel': peak_p90_step['rel_label'],
                'mm_6h': peak_p90_step['selangor_p90_mm_6h'],
                'est_peak_1h_mm': peak_p90_step['p90_est_1h'],
                'category': peak_p90_step['p90_category'],
                'district': peak_p90_step['peak_p90']['district'],
                'ensemble_heavy_agreement_pct': peak_p90_step['agree_heavy_pct'],
                'model_agreement': (peak_p90_step.get('model_compare') or {}).get('p90_label'),
                'wn3_mm_6h': (peak_p90_step.get('model_compare') or {}).get('wn3_p90_mm_6h'),
                'wn3_district': (peak_p90_step.get('model_compare') or {}).get('wn3_p90_district'),
                'aifs_mm_6h': (peak_p90_step.get('model_compare') or {}).get('aifs_p90_mm_6h'),
                'aifs_district': (peak_p90_step.get('model_compare') or {}).get('aifs_p90_district'),
            },
            'next_48h_steps': [
                {
                    'rel': t['rel_label'],
                    'time': t['valid_myt'],
                    'p50_mm_6h': t['selangor_p50_mm_6h'],
                    'p90_mm_6h': t['selangor_p90_mm_6h'],
                    'category_p50': t['p50_category'],
                    'peak_district': t['peak_p50']['district'],
                    'agree_mod_pct': t['agree_mod_pct'],
                }
                for t in timeline[::2]
            ],
            'district_forecast': district_forecast,
            'metmalaysia_warnings': data['warnings'],
        }


if __name__ == '__main__':
    svc = StormWatchService()
    res = svc.get_payload(scenario='p50', step=0, force_sync=True)
    print('MODEL:', res.get('model_name'), '| INIT:', res.get('init_time_myt'))
    print('WARNINGS:', len(res.get('warnings') or []))
    for w in res.get('warnings') or []:
        print('  WARN:', w['scope'], '|', w['title'])
    print('TIMELINE STEPS:', len(res.get('timeline') or []))
    for t in (res.get('timeline') or [])[:8]:
        print(
            f"  {t['rel_label']:4s} ({t['valid_myt']}): "
            f"p50={t['selangor_p50_mm_6h']:4.1f}mm/6h ({t['p50_category']}) | "
            f"p90={t['selangor_p90_mm_6h']:4.1f}mm/6h ({t['p90_category']}) | "
            f"agree={t['agree_mod_pct']}% | peak={t['peak_p50']['district']}"
        )
    print('STEP 0 GEOJSON FEATS:', len((res.get('geojson') or {}).get('features') or []))
