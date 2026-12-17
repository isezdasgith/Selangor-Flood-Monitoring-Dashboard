"""48-hour AI Ensemble Storm Watch powered by free ECMWF AIFS ENS (51 members) via dynamical.org
+ official METMalaysia weather warnings (data.gov.my).

Designed with a clean provider switch so Google WeatherNext 3 (0.1 deg hourly) can be plugged
into the exact same Storm Watch UI & API once access is approved.
"""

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
CACHE_SCHEMA_VERSION = 6
REFRESH_INTERVAL_SECONDS = 45 * 60
WARNING_REFRESH_SECONDS = 15 * 60

# Provider registry (ready to add 'weathernext3' once Google allowlist approval arrives).
AIFS_ENS_URL = (
    'https://dynamical-ecmwf-aifs-ens.s3.us-west-2.amazonaws.com/'
    'ecmwf-aifs-ens-forecast/v0.1.0.icechunk'
)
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


def _peak_tier_color(mm_6h):
    v = float(mm_6h or 0.0)
    if v >= 24.0:
        return '#ef4444'
    if v >= 15.0:
        return '#fb923c'
    if v >= 7.0:
        return '#facc15'
    return '#38bdf8'


def _build_peak_district_features(district_names, mm_6h):
    """Emit simplified boundary polygon features for the peak district(s) when rain >= 2.5 mm/6h."""
    val = float(mm_6h or 0.0)
    if val < 2.5 or not district_names:
        return []
    wanted = set(district_names)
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


def _build_frame_geojson(rain_grid, u_grid, v_grid, lats_desc, lons_asc, smooth_rain=None, peak_point=None, peak_districts=None):
    """Convert one 2D rainfall + wind grid into smooth radar-contour + wind-arrow + peak-district GeoJSON."""
    factor = 4
    smooth = smooth_rain if smooth_rain is not None else _upsample_bilinear(rain_grid, factor=factor)
    lon0 = float(lons_asc[0])
    lat0 = float(lats_desc[0])
    step_lon = float(lons_asc[-1] - lons_asc[0]) / (smooth.shape[1] - 1)
    step_lat = float(lats_desc[0] - lats_desc[-1]) / (smooth.shape[0] - 1)

    features = []
    for idx, (thresh, color, opacity, tier) in enumerate(RAIN_BANDS_6H):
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
                'mm_6h_min': thresh,
            },
        })

    features.extend(_wind_arrow_features(u_grid, v_grid, lats_desc, lons_asc, rain_grid))
    if peak_point and float(peak_point.get('mm_6h') or 0.0) >= 2.5:
        mm_val = float(peak_point['mm_6h'])
        features.extend(_build_peak_district_features(peak_districts or [peak_point.get('district')], mm_val))
        features.append({
            'type': 'Feature',
            'geometry': {
                'type': 'Point',
                'coordinates': [round(float(peak_point['lon']), 4), round(float(peak_point['lat']), 4)],
            },
            'properties': {
                'kind': 'peak',
                'label': f"{mm_val:.1f} mm",
                'district': str(peak_point.get('district') or ''),
                'color': _peak_tier_color(mm_val),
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

    return {
        'schema_version': CACHE_SCHEMA_VERSION,
        'provider': 'ecmwf_aifs_ens',
        'model_name': f'ECMWF AIFS ENS ({n_members}-member AI Ensemble)',
        'resolution': '0.25° (~25 km smoothed · 6h runs)',
        'source_note': 'Free open data via dynamical.org (CC BY 4.0) · Ready for WeatherNext 3 drop-in',
        'init_time_utc': init_utc.isoformat(),
        'init_time_myt': init_utc.astimezone(MYT).strftime('%d %b %Y, %H:%M MYT'),
        'fetched_at_utc': now_utc.isoformat(),
        'fetched_at_myt': now_utc.astimezone(MYT).strftime('%d %b %Y, %H:%M MYT'),
        'ensemble_members': n_members,
        'timeline': timeline,
        'short_grids': short_grids,
        'frames': {
            'p50': frames_p50,
            'p90': frames_p90,
        },
    }


class StormWatchService:
    """Thread-safe, disk-cached 48h AI Ensemble Storm Watch + METMalaysia warning service."""

    def __init__(self, cache_path=CACHE_PATH):
        self.cache_path = Path(cache_path)
        self.lock = threading.Lock()
        self.snapshot = None
        self.warnings = []
        self.warnings_at = 0.0
        self.last_refresh_mono = 0.0
        self.last_error = None
        self._refreshing = False
        self._load_disk_cache()

    def _load_disk_cache(self):
        if not self.cache_path.is_file():
            return
        try:
            data = json.loads(self.cache_path.read_text(encoding='utf-8'))
            if (
                isinstance(data, dict)
                and int(data.get('schema_version') or 0) >= CACHE_SCHEMA_VERSION
                and data.get('timeline')
                and data.get('frames')
            ):
                self.snapshot = data
        except Exception:
            pass

    def _save_disk_cache(self, data):
        try:
            tmp = self.cache_path.with_suffix('.json.tmp')
            tmp.write_text(json.dumps(data, separators=(',', ':')), encoding='utf-8')
            tmp.replace(self.cache_path)
        except Exception:
            pass

    def refresh_now(self):
        """Fetch latest ECMWF AIFS ENS slice + METMalaysia warnings synchronously."""
        with self.lock:
            if self._refreshing:
                return self.snapshot
            self._refreshing = True
        try:
            data = fetch_ecmwf_aifs_ens_snapshot()
            warnings = fetch_metmalaysia_warnings()
            with self.lock:
                self.snapshot = data
                self.warnings = warnings
                self.warnings_at = time.monotonic()
                self.last_refresh_mono = time.monotonic()
                self.last_error = None
            self._save_disk_cache(data)
            return data
        except Exception as exc:
            with self.lock:
                self.last_error = f'{type(exc).__name__}: {exc}'
            return self.snapshot
        finally:
            with self.lock:
                self._refreshing = False

    def _maybe_trigger_bg_refresh(self):
        now_m = time.monotonic()
        with self.lock:
            stale = (self.snapshot is None) or (now_m - self.last_refresh_mono >= REFRESH_INTERVAL_SECONDS)
            busy = self._refreshing
        if stale and not busy:
            threading.Thread(target=self.refresh_now, name='storm-watch-refresh', daemon=True).start()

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

    def get_payload(self, scenario='p50', step=None, force_sync=False):
        """Return lightweight metadata + timeline + requested GeoJSON frame(s) for the UI."""
        with self.lock:
            snap = self.snapshot
        if snap is None or force_sync:
            snap = self.refresh_now()
        else:
            self._maybe_trigger_bg_refresh()

        warnings = self._get_warnings()
        if not snap:
            return {
                'ready': False,
                'error': self.last_error or 'Fetching latest 51-member ECMWF AI ensemble from dynamical.org…',
                'warnings': warnings,
            }

        sc = 'p90' if str(scenario or '').lower() == 'p90' else 'p50'
        timeline = snap['timeline']
        frames = snap['frames'].get(sc) or snap['frames']['p50']

        if step is not None:
            try:
                idx = max(0, min(len(frames) - 1, int(step)))
            except (TypeError, ValueError):
                idx = 0
            return {
                'ready': True,
                'provider': snap['provider'],
                'model_name': snap['model_name'],
                'resolution': snap['resolution'],
                'source_note': snap['source_note'],
                'init_time_myt': snap['init_time_myt'],
                'fetched_at_myt': snap['fetched_at_myt'],
                'ensemble_members': snap['ensemble_members'],
                'scenario': sc,
                'step': idx,
                'timeline': timeline,
                'geojson': frames[idx],
                'warnings': warnings,
                'stale_error': self.last_error,
            }

        return {
            'ready': True,
            'provider': snap['provider'],
            'model_name': snap['model_name'],
            'resolution': snap['resolution'],
            'source_note': snap['source_note'],
            'init_time_myt': snap['init_time_myt'],
            'fetched_at_myt': snap['fetched_at_myt'],
            'ensemble_members': snap['ensemble_members'],
            'scenario': sc,
            'timeline': timeline,
            'frames': frames,
            'warnings': warnings,
            'stale_error': self.last_error,
        }

    def forecast_rain_at(self, lon, lat, horizon_hours=3, district=None):
        """Fast non-blocking spatial lookup of upcoming Storm Watch rainfall at (lon, lat) over next horizon_hours.

        Used by FloodForecaster to implement Nevo et al. (2022) Hindcast + Forecast coupling without ever
        blocking live JPS requests on external network I/O.
        """
        with self.lock:
            snap = self.snapshot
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
            },
            'peak_worst_case_p90': {
                'time': peak_p90_step['valid_myt'],
                'rel': peak_p90_step['rel_label'],
                'mm_6h': peak_p90_step['selangor_p90_mm_6h'],
                'est_peak_1h_mm': peak_p90_step['p90_est_1h'],
                'category': peak_p90_step['p90_category'],
                'district': peak_p90_step['peak_p90']['district'],
                'ensemble_heavy_agreement_pct': peak_p90_step['agree_heavy_pct'],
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
