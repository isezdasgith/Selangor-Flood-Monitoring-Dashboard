"""Selangor Structural Flood-Prone Hotspots Engine (HAND + TWI + Live PostGIS Flood History).

Computes a peer-reviewed multi-factor flood susceptibility surface directly from the local 30m ESA
Copernicus DEM (`selangor_dem.npz`) fused with real PostGIS operational archives:
  1. HAND (Height Above Nearest Drainage, Nobre et al., 2011) via flow-path elevation inheritance
     anchored to Selangor's DEM stream network + JPS waterways.
  2. TWI (Topographic Wetness Index = ln(a / tan beta), Beven & Kirkby, 1979) with a coastal flat
     slope floor (tan beta >= 0.0045) so flat coastal plains do not saturate the index.
  3. Live PostGIS Observed Flood History: JPS Alert/Warning/Danger river exceedance episodes (with
     stuck-sensor flatline filtering) + archived Selangor flood news & X report locations.

Produces Selangor-clipped RGBA PNG overlays (`combined`, `terrain`, `history`), per-district chronic
risk rankings, top hotspot pins, and sub-millisecond point inspection (`score`, `HAND`, `TWI`,
nearby historical JPS alerts & news reports).
"""

from collections import deque
from datetime import datetime
import json
import math
from pathlib import Path
import struct
import threading
import time
import zlib

import numpy as np
from psycopg import connect
from psycopg.rows import dict_row

from monitoring_store import MYT, utc_now
from selangor_dem import (
    DEM_CACHE_PATH,
    PROJECT_PATH,
    SelangorDEM,
    _point_in_ring,
    _rasterize_selangor_mask,
)


ROOT = Path(__file__).resolve().parent
TERRAIN_CACHE_PATH = ROOT / 'selangor_hotspots_terrain.npz'
TERRAIN_CACHE_VERSION = 2
HOTSPOT_STRIDE = 5  # ~150m grid (~986 x 893 px) — crisp at Selangor zoom levels, builds in ~3-5s
HISTORY_REFRESH_SECONDS = 30 * 60


def _encode_rgba_png_bytes(rgba_uint8):
    """Encode an (H, W, 4) uint8 array into PNG bytes using pure stdlib zlib + struct."""
    h, w, c = rgba_uint8.shape
    assert c == 4
    raw = np.concatenate([np.zeros((h, 1), dtype=np.uint8), rgba_uint8.reshape(h, w * 4)], axis=1).tobytes()
    compressed = zlib.compress(raw, level=5)

    def chunk(tag, data):
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', crc)

    ihdr = struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0)
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', ihdr) + chunk(b'IDAT', compressed) + chunk(b'IEND', b'')


def _load_district_polygons(project_path=PROJECT_PATH):
    """Load Selangor + KL + Putrajaya district boundary polygons from SelangorMonitoring.geolibre."""
    out = []
    try:
        doc = json.loads(Path(project_path).read_text(encoding='utf-8-sig'))
        for layer in doc.get('layers', []):
            if layer.get('id') != 'selangor-district-boundaries':
                continue
            for feat in (layer.get('geojson') or {}).get('features', []):
                props = feat.get('properties') or {}
                raw_name = str(props.get('District') or props.get('name') or '').strip()
                if not raw_name:
                    continue
                name = 'Shah Alam / Petaling' if raw_name == 'Petaling' else raw_name
                geom = feat.get('geometry') or {}
                gtype = geom.get('type')
                polys = [geom['coordinates']] if gtype == 'Polygon' else (geom.get('coordinates') or [] if gtype == 'MultiPolygon' else [])
                if not polys:
                    continue
                all_lons = [pt[0] for p in polys if p for pt in p[0]]
                all_lats = [pt[1] for p in polys if p for pt in p[0]]
                if not all_lons or not all_lats:
                    continue
                out.append({
                    'name': name,
                    'polys': polys,
                    'bbox': (min(all_lons), max(all_lons), min(all_lats), max(all_lats)),
                })
            break
    except Exception:
        pass
    return out


def _rasterize_district_ids(width, height, lon_min, lon_max, lat_min, lat_max, districts):
    """Scanline-rasterize each district to a 1-based uint8 ID grid (0 = outside Selangor)."""
    dx = (lon_max - lon_min) / width
    dy = (lat_max - lat_min) / height
    dist_id = np.zeros((height, width), dtype=np.uint8)
    for idx, d in enumerate(districts, start=1):
        for rings in d['polys']:
            if not rings or len(rings[0]) < 3:
                continue
            pts = [((lon - lon_min) / dx, (lat_max - lat) / dy) for lon, lat in rings[0]]
            ys = [p[1] for p in pts]
            r0 = max(0, int(math.floor(min(ys))))
            r1 = min(height, int(math.ceil(max(ys))) + 1)
            n = len(pts)
            for row in range(r0, r1):
                y = row + 0.5
                xs = []
                for i in range(n - 1):
                    x1, y1 = pts[i]
                    x2, y2 = pts[i + 1]
                    if (y1 <= y < y2) or (y2 <= y < y1):
                        xs.append(x1 + (y - y1) * (x2 - x1) / (y2 - y1))
                if len(xs) >= 2:
                    xs.sort()
                    for j in range(0, len(xs) - 1, 2):
                        c0 = max(0, int(math.floor(xs[j])))
                        c1 = min(width, int(math.ceil(xs[j + 1])))
                        if c1 > c0:
                            dist_id[row, c0:c1] = idx
    return dist_id


def _rasterize_jps_waterways(width, height, lon_min, lon_max, lat_min, lat_max, project_path=PROJECT_PATH):
    """Rasterize known Selangor river lines from the GeoLibre project (if embedded) as drainage anchors."""
    mask = np.zeros((height, width), dtype=bool)
    try:
        doc = json.loads(Path(project_path).read_text(encoding='utf-8-sig'))
    except Exception:
        return mask
    dx = (lon_max - lon_min) / width
    dy = (lat_max - lat_min) / height

    def draw_line(coords):
        for i in range(len(coords) - 1):
            x0 = (coords[i][0] - lon_min) / dx
            y0 = (lat_max - coords[i][1]) / dy
            x1 = (coords[i + 1][0] - lon_min) / dx
            y1 = (lat_max - coords[i + 1][1]) / dy
            steps = max(1, int(math.ceil(max(abs(x1 - x0), abs(y1 - y0)))))
            for s in range(steps + 1):
                t = s / steps
                c = int(round(x0 + (x1 - x0) * t))
                r = int(round(y0 + (y1 - y0) * t))
                if 0 <= r < height and 0 <= c < width:
                    mask[r, c] = True

    for layer in doc.get('layers', []):
        lid = str(layer.get('id') or '').lower()
        if 'river' not in lid and 'waterway' not in lid:
            continue
        for feat in (layer.get('geojson') or {}).get('features', []):
            geom = feat.get('geometry') or {}
            gt = geom.get('type')
            if gt == 'LineString':
                draw_line(geom.get('coordinates') or [])
            elif gt == 'MultiLineString':
                for ln in geom.get('coordinates') or []:
                    draw_line(ln)
    return mask


def _compute_d8_and_hand(elev, cell_m, seed_rivers=None):
    """Compute flow-path HAND (Nobre et al., 2011) and TWI (Beven & Kirkby, 1979) in pure NumPy/Python."""
    h, w = elev.shape
    # Light 3x3 smoothing suppresses single-pixel rooftop/bridge noise while preserving river channels.
    p = np.pad(elev, 1, mode='edge')
    z = (
        p[0:h, 0:w] + 2.0 * p[0:h, 1:w + 1] + p[0:h, 2:w + 2]
        + 2.0 * p[1:h + 1, 0:w] + 4.0 * p[1:h + 1, 1:w + 1] + 2.0 * p[1:h + 1, 2:w + 2]
        + p[2:h + 2, 0:w] + 2.0 * p[2:h + 2, 1:w + 1] + p[2:h + 2, 2:w + 2]
    ) / 16.0

    # Compute local slope (tan beta) with coastal-flat floor to prevent TWI explosion on flat plains.
    dz_dy, dz_dx = np.gradient(z, cell_m)
    slope_mag = np.hypot(dz_dx, dz_dy).astype(np.float32)

    # Gentle hydrological conditioning on flat cells: BFS distance from sea/outlet/known rivers breaks ties cleanly.
    outlet_mask = z <= 0.35
    if seed_rivers is not None and seed_rivers.any():
        outlet_mask = outlet_mask | seed_rivers
    # Also include outer border as drainage outlets so rivers leaving Selangor drain out naturally.
    outlet_mask[0, :] = True
    outlet_mask[-1, :] = True
    outlet_mask[:, 0] = True
    outlet_mask[:, -1] = True

    # Fast 4-pass chamfer distance (in pixels) to nearest outlet/river for flat-tie breaking (~15 ms in NumPy).
    dist = np.where(outlet_mask, 0.0, 1e4).astype(np.float32)
    for _ in range(2):
        # Forward sweep (top-left -> bottom-right)
        for r in range(1, h):
            dist[r] = np.minimum(dist[r], dist[r - 1] + 1.0)
        for c in range(1, w):
            dist[:, c] = np.minimum(dist[:, c], dist[:, c - 1] + 1.0)
        # Backward sweep (bottom-right -> top-left)
        for r in range(h - 2, -1, -1):
            dist[r] = np.minimum(dist[r], dist[r + 1] + 1.0)
        for c in range(w - 2, -1, -1):
            dist[:, c] = np.minimum(dist[:, c], dist[:, c + 1] + 1.0)

    # Tiny tie-breaker (< 0.02 m across flat plains) ensures flat cells drain monotonically toward rivers/coast.
    z_cond = z + np.minimum(0.25, dist * 0.0008).astype(np.float32)

    # Vectorized D8 steepest-descent receiver index (-1 = pit or outlet).
    n_cells = h * w
    best_drop = np.zeros((h, w), dtype=np.float32)
    recv = np.full((h, w), -1, dtype=np.int32)
    inv_diag = np.float32(1.0 / math.sqrt(2.0))
    idx_grid = np.arange(n_cells, dtype=np.int32).reshape(h, w)

    offsets = (
        (-1, 0, 1.0), (1, 0, 1.0), (0, -1, 1.0), (0, 1, 1.0),
        (-1, -1, inv_diag), (-1, 1, inv_diag), (1, -1, inv_diag), (1, 1, inv_diag),
    )
    for dr, dc, weight in offsets:
        r_src0 = max(0, -dr)
        r_src1 = h - max(0, dr)
        c_src0 = max(0, -dc)
        c_src1 = w - max(0, dc)
        r_dst0 = r_src0 + dr
        r_dst1 = r_src1 + dr
        c_dst0 = c_src0 + dc
        c_dst1 = c_src1 + dc
        drop = (z_cond[r_src0:r_src1, c_src0:c_src1] - z_cond[r_dst0:r_dst1, c_dst0:c_dst1]) * weight
        better = drop > best_drop[r_src0:r_src1, c_src0:c_src1]
        best_drop[r_src0:r_src1, c_src0:c_src1] = np.where(better, drop, best_drop[r_src0:r_src1, c_src0:c_src1])
        recv[r_src0:r_src1, c_src0:c_src1] = np.where(better, idx_grid[r_dst0:r_dst1, c_dst0:c_dst1], recv[r_src0:r_src1, c_src0:c_src1])

    # Flow accumulation in strict descending z_cond order.
    z_flat = z_cond.ravel()
    recv_flat = recv.ravel().tolist()
    order_desc = np.argsort(z_flat)[::-1].tolist()
    acc_list = [1.0] * n_cells
    for i in order_desc:
        nxt = recv_flat[i]
        if nxt >= 0:
            acc_list[nxt] += acc_list[i]
    acc = np.asarray(acc_list, dtype=np.float32).reshape(h, w)

    # Drainage network: DEM-derived streams (~0.8 km^2 upstream catchment => >= 35 cells at 150m) + sea/rivers.
    drain_mask = (acc >= 35.0) | (z <= 0.35)
    if seed_rivers is not None and seed_rivers.any():
        drain_mask = drain_mask | seed_rivers

    # Exact flow-path HAND (Nobre et al., 2011): single ascending z_cond pass inherits drainage-cell elevation!
    drain_flat = drain_mask.ravel().tolist()
    elev_flat = z.ravel().tolist()
    drain_elev = [0.0] * n_cells
    order_asc = order_desc[::-1]
    for i in order_asc:
        if drain_flat[i]:
            drain_elev[i] = elev_flat[i]
        else:
            nxt = recv_flat[i]
            if nxt >= 0:
                drain_elev[i] = drain_elev[nxt]
            else:
                # Enclosed depression / retention pond / quarry pit -> HAND = 0 m (collects water locally).
                drain_elev[i] = elev_flat[i]
    hand = np.maximum(0.0, z - np.asarray(drain_elev, dtype=np.float32).reshape(h, w)).astype(np.float32)

    # Topographic Wetness Index: TWI = ln(a / tan(beta)) with coastal-flat slope floor 0.0045.
    tan_beta = np.maximum(0.0045, slope_mag)
    sca = np.maximum(cell_m, acc * cell_m)
    twi = np.log(sca / tan_beta).astype(np.float32)

    # Smooth micro-specks in HAND and TWI with one gentle 3x3 filter for clean contour gradients.
    def _smooth3(arr):
        q = np.pad(arr, 1, mode='edge')
        return (
            q[0:h, 0:w] + 2.0 * q[0:h, 1:w + 1] + q[0:h, 2:w + 2]
            + 2.0 * q[1:h + 1, 0:w] + 4.0 * q[1:h + 1, 1:w + 1] + 2.0 * q[1:h + 1, 2:w + 2]
            + q[2:h + 2, 0:w] + 2.0 * q[2:h + 2, 1:w + 1] + q[2:h + 2, 2:w + 2]
        ) / 16.0

    hand = _smooth3(hand)
    twi = _smooth3(twi)

    # Normalized susceptibility sub-scores in [0..1].
    hand_score = np.exp(-hand / 3.8).astype(np.float32)
    twi_score = np.clip((twi - 6.5) / 8.2, 0.0, 1.0).astype(np.float32)
    # Gently damp flat open-coast plains away from active river channels so inland valleys shine clearly.
    flat_coast = (z < 1.8) & (acc < 12.0) & (~(seed_rivers if seed_rivers is not None else np.zeros((h, w), dtype=bool)))
    twi_score = np.where(flat_coast, twi_score * 0.78, twi_score)

    terrain_score = np.clip(0.56 * hand_score + 0.44 * twi_score, 0.0, 1.0).astype(np.float32)

    # Subtle NW directional hillshade for crisp 3D valley texture in the rendered PNG.
    dz_dy_s, dz_dx_s = np.gradient(z * 2.2, cell_m)
    slp = np.arctan(np.hypot(dz_dx_s, dz_dy_s))
    asp = np.arctan2(-dz_dx_s, dz_dy_s)
    az = math.radians(315.0)
    alt = math.radians(42.0)
    shade = np.sin(alt) * np.cos(slp) + np.cos(alt) * np.sin(slp) * np.cos(az - asp)
    shade = np.clip(0.84 + 0.24 * np.clip(shade, 0.0, 1.0), 0.80, 1.08).astype(np.float32)

    return z.astype(np.float32), hand, twi, terrain_score, shade


def build_or_load_terrain_cache(dem_path=DEM_CACHE_PATH, cache_path=TERRAIN_CACHE_PATH):
    """Load precomputed Selangor HAND/TWI terrain susceptibility grid, or compute & cache it from selangor_dem.npz."""
    cpath = Path(cache_path)
    if cpath.is_file():
        try:
            d = np.load(cpath, allow_pickle=False)
            if int(d['version']) == TERRAIN_CACHE_VERSION:
                return {
                    'elev': d['elev_dm'].astype(np.float32) * 0.1,
                    'hand': d['hand_dm'].astype(np.float32) * 0.1,
                    'twi': d['twi_c'].astype(np.float32) * 0.01,
                    'terrain_score': d['terrain_u8'].astype(np.float32) / 255.0,
                    'shade': d['shade_u8'].astype(np.float32) / 200.0,
                    'selangor_mask': d['selangor_mask'].astype(bool),
                    'district_id': d['district_id'].astype(np.uint8),
                    'district_names': [str(x) for x in d['district_names'].tolist()],
                    'lon_min': float(d['lon_min']),
                    'lon_max': float(d['lon_max']),
                    'lat_min': float(d['lat_min']),
                    'lat_max': float(d['lat_max']),
                }
        except Exception:
            pass

    dem = SelangorDEM(dem_path)
    if not dem.ready:
        raise FileNotFoundError(f'Missing 30m DEM archive: {dem_path}')

    stride = HOTSPOT_STRIDE
    elev_raw = dem.elev_dm[::stride, ::stride].astype(np.float32) * 0.1
    h, w = elev_raw.shape
    cell_m = dem.px_deg * stride * 111000.0

    seed_rivers = _rasterize_jps_waterways(w, h, dem.lon_min, dem.lon_max, dem.lat_min, dem.lat_max)
    elev, hand, twi, terrain_score, shade = _compute_d8_and_hand(elev_raw, cell_m, seed_rivers=seed_rivers)

    sel_mask = _rasterize_selangor_mask(w, h, dem.lon_min, dem.lon_max, dem.lat_min, dem.lat_max)
    if sel_mask is None:
        sel_mask = elev > 0.2
    else:
        sel_mask = sel_mask & (elev > -1.0)

    districts = _load_district_polygons()
    dist_names = [d['name'] for d in districts]
    dist_id = _rasterize_district_ids(w, h, dem.lon_min, dem.lon_max, dem.lat_min, dem.lat_max, districts)

    np.savez_compressed(
        cpath,
        version=np.int32(TERRAIN_CACHE_VERSION),
        elev_dm=np.clip(np.round(elev * 10.0), -32000, 32000).astype(np.int16),
        hand_dm=np.clip(np.round(hand * 10.0), 0, 32000).astype(np.int16),
        twi_c=np.clip(np.round(twi * 100.0), 0, 32000).astype(np.int16),
        terrain_u8=np.clip(np.round(terrain_score * 255.0), 0, 255).astype(np.uint8),
        shade_u8=np.clip(np.round(shade * 200.0), 0, 255).astype(np.uint8),
        selangor_mask=sel_mask.astype(np.uint8),
        district_id=dist_id,
        district_names=np.array(dist_names),
        lon_min=np.float64(dem.lon_min),
        lon_max=np.float64(dem.lon_max),
        lat_min=np.float64(dem.lat_min),
        lat_max=np.float64(dem.lat_max),
    )

    return {
        'elev': elev,
        'hand': hand,
        'twi': twi,
        'terrain_score': terrain_score,
        'shade': shade,
        'selangor_mask': sel_mask,
        'district_id': dist_id,
        'district_names': dist_names,
        'lon_min': float(dem.lon_min),
        'lon_max': float(dem.lon_max),
        'lat_min': float(dem.lat_min),
        'lat_max': float(dem.lat_max),
    }


def _tier_from_score(score_01):
    s = float(score_01) * 100.0
    if s >= 74.0:
        return 'Very High'
    if s >= 56.0:
        return 'High'
    if s >= 38.0:
        return 'Moderate'
    return 'Low'


def _render_susceptibility_png(score_grid, shade_grid, selangor_mask, mode='combined'):
    """Render a crisp Selangor-clipped RGBA PNG where Low risk stays translucent and High/Very High pop."""
    h, w = score_grid.shape
    s = np.clip(score_grid, 0.0, 1.0)

    if mode == 'history':
        # Violet-to-crimson heat ramp for pure PostGIS observed flood history.
        stops = np.array([0.00, 0.14, 0.30, 0.52, 0.74, 1.00], dtype=np.float32)
        r_v = np.array([56,   139,  192,  244,  239,  255], dtype=np.float32)
        g_v = np.array([189,  92,   38,   63,   68,   115], dtype=np.float32)
        b_v = np.array([248,  246,  211,  94,   68,   175], dtype=np.float32)
        a_v = np.array([0,    40,   125,  180,  218,  242], dtype=np.float32)
    else:
        # Clean scientific flood susceptibility ramp:
        # Low (<0.36): transparent/whisper-faint slate-teal so roads & dark basemap stay readable
        # Moderate (0.38-0.56): golden yellow -> amber
        # High (0.56-0.74): vivid orange
        # Very High (>=0.74): crimson-rose core
        stops = np.array([0.00, 0.24, 0.36, 0.48, 0.60, 0.74, 0.88, 1.00], dtype=np.float32)
        r_v = np.array([30,   56,   163,  250,  249,  239,  225,  190], dtype=np.float32)
        g_v = np.array([58,   189,  230,  204,  115,  68,   29,   18], dtype=np.float32)
        b_v = np.array([95,   248,  53,   21,   22,   68,   72,   60], dtype=np.float32)
        a_v = np.array([0,    12,   52,   130,  178,  212,  234,  246], dtype=np.float32)

    r = np.clip(np.interp(s, stops, r_v) * shade_grid, 0, 255).astype(np.uint8)
    g = np.clip(np.interp(s, stops, g_v) * shade_grid, 0, 255).astype(np.uint8)
    b = np.clip(np.interp(s, stops, b_v) * shade_grid, 0, 255).astype(np.uint8)
    a = np.where(selangor_mask, np.clip(np.interp(s, stops, a_v), 0, 255), 0).astype(np.uint8)
    rgba = np.stack([r, g, b, a], axis=-1)
    return _encode_rgba_png_bytes(rgba)


def _load_station_coords():
    """Load Selangor JPS station coordinates from SelangorMonitoring.geolibre (Selangor water rows have NULL geom in jps_records)."""
    coords = {}
    if not PROJECT_PATH.is_file():
        return coords
    try:
        proj = json.loads(PROJECT_PATH.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return coords
    for layer in proj.get('layers', []):
        if layer.get('id') in ('selangor-jps-water', 'selangor-jps-alerts', 'selangor-jps-rain'):
            for feat in (layer.get('geojson') or {}).get('features', []):
                props = feat.get('properties') or {}
                code = str(props.get('Station code') or '').strip().upper()
                xy = (feat.get('geometry') or {}).get('coordinates')
                if code and isinstance(xy, list) and len(xy) == 2 and code not in coords:
                    try:
                        lo, la = float(xy[0]), float(xy[1])
                        if 100.75 <= lo <= 102.02 and 2.55 <= la <= 3.94:
                            coords[code] = (round(lo, 5), round(la, 5))
                    except (TypeError, ValueError):
                        pass
    return coords


class FloodHotspotsService:
    """Thread-safe Selangor Flood-Prone Hotspots service combining 30m DEM (HAND + TWI) + PostGIS flood history."""

    def __init__(self, store=None, dem_path=DEM_CACHE_PATH, cache_path=TERRAIN_CACHE_PATH):
        self.store = store
        self.lock = threading.RLock()
        self.ready = False
        self.error = None
        self.terrain = None
        self.history_grid = None
        self.combined_grid = None
        self.png_cache = {}
        self.jps_hotspots = []
        self.news_hotspots = []
        self.x_hotspots = []
        self.district_rankings = []
        self.top_spots = []
        self.history_stats = {'jps_stations': 0, 'news_reports': 0, 'x_reports': 0, 'updated_myt': None}
        self._last_hist_mono = 0.0
        self._station_coords = _load_station_coords()

        try:
            self.terrain = build_or_load_terrain_cache(dem_path=dem_path, cache_path=cache_path)
            h, w = self.terrain['terrain_score'].shape
            self.history_grid = np.zeros((h, w), dtype=np.float32)
            self.combined_grid = self.terrain['terrain_score'].copy()
            self.ready = True
            self.refresh_history(force=True)
            threading.Thread(target=self.get_overlay_png, args=('combined',), name='hotspots-prewarm', daemon=True).start()
        except Exception as exc:
            self.error = f'{type(exc).__name__}: {exc}'

    def _query_postgis_history(self):
        """Query PostGIS for real historical JPS Alert/Warning/Danger episodes + archived flood news/X pins."""
        jps_pts = []
        news_pts = []
        x_pts = []
        if self.store is None:
            return jps_pts, news_pts, x_pts

        conn_fn = getattr(self.store, 'connect', None)
        conn_str = getattr(self.store, 'conninfo', None) or getattr(self.store, 'connection', None)
        if not callable(conn_fn) and not conn_str:
            return jps_pts, news_pts, x_pts

        try:
            ctx = conn_fn() if callable(conn_fn) else connect(conn_str, row_factory=dict_row, connect_timeout=4)
            with ctx as conn:
                # 1. Historical JPS river station Alert/Warning/Danger exceedances (both Selangor water & KL/Putrajaya
                # territories-water, excluding stuck flatline sensors, -9999 sentinels, and 0.0 placeholder thresholds).
                jps_rows = conn.execute('''
                    WITH raw AS (
                        SELECT
                            upper(station_code) AS code,
                            max(station_name) AS name,
                            max(district) AS district,
                            avg(ST_X(geom)) FILTER (WHERE geom IS NOT NULL) AS lon,
                            avg(ST_Y(geom)) FILTER (WHERE geom IS NOT NULL) AS lat,
                            count(*) FILTER (
                                WHERE (payload->>'waterLevel') ~ '^-?[0-9]+(\\.[0-9]+)?$'
                                  AND (payload->>'waterLevel')::double precision > -50.0
                                  AND (payload->>'waterLevel')::double precision < 500.0
                            ) AS total_readings,
                            extract(epoch FROM (max(observed_at) - min(observed_at))) AS span_sec,
                            min(CASE WHEN (payload->>'waterLevel') ~ '^-?[0-9]+(\\.[0-9]+)?$'
                                      AND (payload->>'waterLevel')::double precision > -50.0
                                      AND (payload->>'waterLevel')::double precision < 500.0
                                     THEN (payload->>'waterLevel')::double precision END) AS min_wl,
                            max(CASE WHEN (payload->>'waterLevel') ~ '^-?[0-9]+(\\.[0-9]+)?$'
                                      AND (payload->>'waterLevel')::double precision > -50.0
                                      AND (payload->>'waterLevel')::double precision < 500.0
                                     THEN (payload->>'waterLevel')::double precision END) AS max_wl,
                            count(DISTINCT CASE
                                WHEN lower(coalesce(payload->>'nationalStatus', '')) = 'danger'
                                  OR (
                                      (payload->>'waterLevel') ~ '^-?[0-9]+(\\.[0-9]+)?$'
                                      AND (payload->>'waterLevel')::double precision > -50.0
                                      AND (payload->>'wlth_danger') ~ '^-?[0-9]+(\\.[0-9]+)?$'
                                      AND (payload->>'wlth_danger')::double precision > 0.0
                                      AND (payload->>'waterLevel')::double precision >= (payload->>'wlth_danger')::double precision
                                  )
                                THEN date_trunc('day', observed_at AT TIME ZONE 'Asia/Kuala_Lumpur')
                            END) AS danger_days,
                            count(DISTINCT CASE
                                WHEN lower(coalesce(payload->>'nationalStatus', '')) IN ('warning', 'danger')
                                  OR (
                                      (payload->>'waterLevel') ~ '^-?[0-9]+(\\.[0-9]+)?$'
                                      AND (payload->>'waterLevel')::double precision > -50.0
                                      AND (payload->>'wlth_warning') ~ '^-?[0-9]+(\\.[0-9]+)?$'
                                      AND (payload->>'wlth_warning')::double precision > 0.0
                                      AND (payload->>'waterLevel')::double precision >= (payload->>'wlth_warning')::double precision
                                  )
                                THEN date_trunc('day', observed_at AT TIME ZONE 'Asia/Kuala_Lumpur')
                            END) AS warning_days,
                            count(DISTINCT CASE
                                WHEN lower(coalesce(payload->>'nationalStatus', '')) IN ('alert', 'warning', 'danger')
                                  OR (
                                      (payload->>'waterLevel') ~ '^-?[0-9]+(\\.[0-9]+)?$'
                                      AND (payload->>'waterLevel')::double precision > -50.0
                                      AND (payload->>'wlth_alert') ~ '^-?[0-9]+(\\.[0-9]+)?$'
                                      AND (payload->>'wlth_alert')::double precision > 0.0
                                      AND (payload->>'waterLevel')::double precision >= (payload->>'wlth_alert')::double precision
                                  )
                                THEN date_trunc('day', observed_at AT TIME ZONE 'Asia/Kuala_Lumpur')
                            END) AS alert_days
                        FROM selangor_monitoring.jps_records
                        WHERE feed IN ('water', 'territories-water')
                          AND observed_at IS NOT NULL
                          AND coalesce(payload->>'stationStatus', '') NOT IN ('0', '2', '3', 'OFF', 'OFFLINE')
                        GROUP BY upper(station_code)
                    )
                    SELECT * FROM raw
                    WHERE alert_days > 0
                      AND NOT (total_readings >= 8 AND coalesce(span_sec, 0) >= 18 * 3600 AND coalesce(max_wl - min_wl, 0) <= 0.015)
                    ORDER BY danger_days DESC, warning_days DESC, alert_days DESC
                    LIMIT 120
                ''').fetchall()
                for r in jps_rows:
                    lo, la = r['lon'], r['lat']
                    if lo is None or la is None:
                        xy = self._station_coords.get(r['code'])
                        if xy is not None:
                            lo, la = xy
                    if lo is None or la is None:
                        continue
                    ad = int(r['alert_days'] or 0)
                    wd = int(r['warning_days'] or 0)
                    dd = int(r['danger_days'] or 0)
                    # Weight higher severity days more strongly, saturating cleanly at 1.0.
                    weight = min(1.0, (ad * 0.28 + wd * 0.45 + dd * 0.75) / 2.2)
                    jps_pts.append({
                        'code': r['code'],
                        'name': r['name'] or r['code'],
                        'district': r['district'] or '',
                        'lon': float(lo),
                        'lat': float(la),
                        'alert_days': ad,
                        'warning_days': wd,
                        'danger_days': dd,
                        'weight': float(weight),
                    })

                # 2. Archived Selangor flood news report locations.
                news_rows = conn.execute('''
                    SELECT
                        round(ST_X(ST_Centroid(geom))::numeric, 3)::double precision AS lon,
                        round(ST_Y(ST_Centroid(geom))::numeric, 3)::double precision AS lat,
                        count(*) AS cnt,
                        max(headline) AS latest_headline
                    FROM selangor_monitoring.flood_reports
                    WHERE geom IS NOT NULL AND NOT ST_IsEmpty(geom)
                    GROUP BY 1, 2
                    ORDER BY cnt DESC
                    LIMIT 200
                ''').fetchall()
                for r in news_rows:
                    if r['lon'] is None or r['lat'] is None:
                        continue
                    cnt = int(r['cnt'] or 1)
                    news_pts.append({
                        'lon': float(r['lon']),
                        'lat': float(r['lat']),
                        'count': cnt,
                        'headline': str(r['latest_headline'] or '')[:120],
                        'weight': min(0.90, 0.34 + 0.20 * math.log1p(cnt)),
                    })

                # 3. Archived X flood reports (lower weight, unverified).
                x_rows = conn.execute('''
                    SELECT
                        round(ST_X(ST_Centroid(geom))::numeric, 3)::double precision AS lon,
                        round(ST_Y(ST_Centroid(geom))::numeric, 3)::double precision AS lat,
                        count(*) AS cnt
                    FROM selangor_monitoring.x_flood_reports
                    WHERE geom IS NOT NULL AND NOT ST_IsEmpty(geom)
                    GROUP BY 1, 2
                    ORDER BY cnt DESC
                    LIMIT 150
                ''').fetchall()
                for r in x_rows:
                    if r['lon'] is None or r['lat'] is None:
                        continue
                    cnt = int(r['cnt'] or 1)
                    x_pts.append({
                        'lon': float(r['lon']),
                        'lat': float(r['lat']),
                        'count': cnt,
                        'weight': min(0.50, 0.16 + 0.12 * math.log1p(cnt)),
                    })
        except Exception:
            pass
        return jps_pts, news_pts, x_pts

    def _stamp_gaussian_points(self, h, w, lon_min, lon_max, lat_min, lat_max, pts, sigma_km=2.2):
        """Accumulate smooth Gaussian kernels on the susceptibility grid for observed flood points."""
        acc = np.zeros((h, w), dtype=np.float32)
        if not pts:
            return acc
        dx_deg = (lon_max - lon_min) / w
        dy_deg = (lat_max - lat_min) / h
        px_km = dx_deg * 111.0
        sigma_px = max(2.0, sigma_km / max(0.05, px_km))
        rad = int(math.ceil(sigma_px * 3.0))
        inv2s2 = 1.0 / (2.0 * sigma_px * sigma_px)

        for pt in pts:
            c = int(round((pt['lon'] - lon_min) / dx_deg))
            r = int(round((lat_max - pt['lat']) / dy_deg))
            r0 = max(0, r - rad)
            r1 = min(h, r + rad + 1)
            c0 = max(0, c - rad)
            c1 = min(w, c + rad + 1)
            if r1 <= r0 or c1 <= c0:
                continue
            yy = (np.arange(r0, r1, dtype=np.float32) - r)[:, None]
            xx = (np.arange(c0, c1, dtype=np.float32) - c)[None, :]
            k = np.exp(-(yy * yy + xx * xx) * inv2s2) * float(pt['weight'])
            # Soft saturating sum: 1 - (1 - a)(1 - k) keeps overlapping hotspots smoothly bounded in [0..1].
            sub = acc[r0:r1, c0:c1]
            acc[r0:r1, c0:c1] = 1.0 - (1.0 - sub) * (1.0 - np.clip(k, 0.0, 0.95))
        return acc

    def _compute_rankings_locked(self):
        t = self.terrain
        comb = self.combined_grid
        terr = t['terrain_score']
        hist = self.history_grid
        dist_id = t['district_id']
        names = t['district_names']
        sel_mask = t['selangor_mask']
        h, w = comb.shape
        dx = (t['lon_max'] - t['lon_min']) / w
        dy = (t['lat_max'] - t['lat_min']) / h

        rankings = []
        top_spots = []
        for idx, dname in enumerate(names, start=1):
            dm = (dist_id == idx) & sel_mask
            n_px = int(dm.sum())
            if n_px < 10:
                continue
            vals = comb[dm]
            tvals = terr[dm]
            high_pct = float(np.mean(vals >= 0.56) * 100.0)
            vhigh_pct = float(np.mean(vals >= 0.74) * 100.0)
            mean_score = float(np.mean(vals) * 100.0)
            p95_score = float(np.percentile(vals, 95) * 100.0)
            mean_hand = float(np.mean(t['hand'][dm]))

            # Find highest susceptibility hotspot point inside this district.
            rs, cs = np.where(dm)
            best_i = int(np.argmax(vals))
            br, bc = int(rs[best_i]), int(cs[best_i])
            blon = round(t['lon_min'] + (bc + 0.5) * dx, 4)
            blat = round(t['lat_max'] - (br + 0.5) * dy, 4)
            best_score = round(float(vals[best_i]) * 100.0, 1)

            # Count nearby historical JPS alert stations in this district.
            d_low = dname.lower().replace('shah alam / ', '')
            jps_cnt = sum(1 for p in self.jps_hotspots if d_low in p['district'].lower())

            rankings.append({
                'district': dname,
                'high_risk_pct': round(high_pct, 1),
                'very_high_pct': round(vhigh_pct, 1),
                'mean_score': round(mean_score, 1),
                'p95_score': round(p95_score, 1),
                'mean_hand_m': round(mean_hand, 1),
                'jps_alert_stations': jps_cnt,
                'peak_lon': blon,
                'peak_lat': blat,
                'peak_score': best_score,
                'tier': _tier_from_score(p95_score / 100.0),
            })
            top_spots.append({
                'district': dname,
                'lon': blon,
                'lat': blat,
                'score': best_score,
                'tier': _tier_from_score(best_score / 100.0),
                'hand_m': round(float(t['hand'][br, bc]), 1),
                'twi': round(float(t['twi'][br, bc]), 1),
                'elev_m': round(float(t['elev'][br, bc]), 1),
                'has_history': bool(hist[br, bc] >= 0.25),
            })

        rankings.sort(key=lambda x: (x['very_high_pct'], x['high_risk_pct'], x['p95_score']), reverse=True)
        top_spots.sort(key=lambda x: (x['score'], x['has_history']), reverse=True)
        self.district_rankings = rankings
        self.top_spots = top_spots[:8]

    def refresh_history(self, force=False):
        """Refresh the live PostGIS historical flood layer and rebuild Combined PNG/rankings."""
        if not self.ready:
            return
        now_m = time.monotonic()
        with self.lock:
            if not force and (now_m - self._last_hist_mono) < HISTORY_REFRESH_SECONDS:
                return

        jps_pts, news_pts, x_pts = self._query_postgis_history()
        t = self.terrain
        h, w = t['terrain_score'].shape

        g_jps = self._stamp_gaussian_points(h, w, t['lon_min'], t['lon_max'], t['lat_min'], t['lat_max'], jps_pts, sigma_km=2.2)
        g_news = self._stamp_gaussian_points(h, w, t['lon_min'], t['lon_max'], t['lat_min'], t['lat_max'], news_pts, sigma_km=2.6)
        g_x = self._stamp_gaussian_points(h, w, t['lon_min'], t['lon_max'], t['lat_min'], t['lat_max'], x_pts, sigma_km=2.4)
        hist_grid = np.clip(1.0 - (1.0 - g_jps) * (1.0 - 0.85 * g_news) * (1.0 - 0.55 * g_x), 0.0, 1.0).astype(np.float32)

        terr = t['terrain_score']
        if jps_pts or news_pts or x_pts:
            # Multi-factor fusion: terrain (HAND+TWI) is primary structural driver (minimal penalty where
            # recent archive has no events yet), while observed PostGIS history boosts confirmed recurring basins.
            comb = np.clip(0.92 * terr + 0.22 * hist_grid + 0.18 * (terr * hist_grid), 0.0, 1.0).astype(np.float32)
        else:
            comb = terr.copy()

        with self.lock:
            self.jps_hotspots = jps_pts
            self.news_hotspots = news_pts
            self.x_hotspots = x_pts
            self.history_grid = hist_grid
            self.combined_grid = comb
            self.png_cache.clear()
            self.history_stats = {
                'jps_stations': len(jps_pts),
                'news_reports': sum(p['count'] for p in news_pts),
                'x_reports': sum(p['count'] for p in x_pts),
                'updated_myt': utc_now().astimezone(MYT).strftime('%d %b %Y, %H:%M MYT'),
            }
            self._last_hist_mono = time.monotonic()
            self._compute_rankings_locked()

    def get_overlay_png(self, mode='combined'):
        """Return Selangor-clipped RGBA PNG bytes for `combined`, `terrain`, or `history`."""
        if not self.ready:
            return None
        self.refresh_history(force=False)
        m = str(mode or 'combined').strip().lower()
        if m not in ('combined', 'terrain', 'history'):
            m = 'combined'
        with self.lock:
            cached = self.png_cache.get(m)
            if cached is not None:
                return cached
            grid = self.combined_grid if m == 'combined' else (self.terrain['terrain_score'] if m == 'terrain' else self.history_grid)
            png_bytes = _render_susceptibility_png(grid, self.terrain['shade'], self.terrain['selangor_mask'], mode=m)
            self.png_cache[m] = png_bytes
            return png_bytes

    def inspect_point(self, lon, lat, mode='combined'):
        """Return exact HAND, TWI, elevation, PostGIS history & susceptibility score at (lon, lat)."""
        if not self.ready:
            return {'ready': False, 'error': self.error or 'Flood Hotspots not loaded.'}
        self.refresh_history(force=False)
        t = self.terrain
        if lon < t['lon_min'] or lon > t['lon_max'] or lat < t['lat_min'] or lat > t['lat_max']:
            return {'ready': True, 'inside': False, 'message': 'Outside Selangor boundary'}

        h, w = t['elev'].shape
        c = max(0, min(w - 1, int((lon - t['lon_min']) / (t['lon_max'] - t['lon_min']) * w)))
        r = max(0, min(h - 1, int((t['lat_max'] - lat) / (t['lat_max'] - t['lat_min']) * h)))
        if not bool(t['selangor_mask'][r, c]):
            return {'ready': True, 'inside': False, 'message': 'Outside Selangor land boundary'}

        m = str(mode or 'combined').strip().lower()
        if m not in ('combined', 'terrain', 'history'):
            m = 'combined'

        with self.lock:
            comb_s = float(self.combined_grid[r, c])
            terr_s = float(t['terrain_score'][r, c])
            hist_s = float(self.history_grid[r, c])
            active_s = comb_s if m == 'combined' else (terr_s if m == 'terrain' else hist_s)
            elev_m = round(float(t['elev'][r, c]), 1)
            hand_m = round(float(t['hand'][r, c]), 1)
            twi_v = round(float(t['twi'][r, c]), 1)
            did = int(t['district_id'][r, c])
            dist_name = t['district_names'][did - 1] if 1 <= did <= len(t['district_names']) else 'Selangor'

            # Find nearby historical JPS alert stations & news reports within 5 km.
            cos_lat = math.cos(math.radians(lat))
            nearby_jps = []
            for jp in self.jps_hotspots:
                dkm = math.hypot((jp['lon'] - lon) * 111.32 * cos_lat, (jp['lat'] - lat) * 110.57)
                if dkm <= 5.5:
                    nearby_jps.append({
                        'name': jp['name'],
                        'distance_km': round(dkm, 1),
                        'alert_days': jp['alert_days'],
                        'warning_days': jp['warning_days'],
                        'danger_days': jp['danger_days'],
                    })
            nearby_jps.sort(key=lambda x: x['distance_km'])

            nearby_news = 0
            for np_pt in self.news_hotspots:
                dkm = math.hypot((np_pt['lon'] - lon) * 111.32 * cos_lat, (np_pt['lat'] - lat) * 110.57)
                if dkm <= 5.5:
                    nearby_news += np_pt['count']

            nearby_x = 0
            for xp in self.x_hotspots:
                dkm = math.hypot((xp['lon'] - lon) * 111.32 * cos_lat, (xp['lat'] - lat) * 110.57)
                if dkm <= 5.5:
                    nearby_x += xp['count']

        # Build clear human-readable explanation of WHY this spot has its rating.
        reasons = []
        if hand_m <= 1.5:
            reasons.append(f'Valley floor ({hand_m:.1f} m above drainage)')
        elif hand_m <= 4.0:
            reasons.append(f'Low floodplain ({hand_m:.1f} m above drainage)')
        elif hand_m <= 10.0:
            reasons.append(f'Moderate elevation ({hand_m:.1f} m above drainage)')
        else:
            reasons.append(f'Elevated ground ({hand_m:.1f} m above drainage)')

        if twi_v >= 12.5:
            reasons.append(f'strong runoff convergence (TWI {twi_v:.1f})')
        elif twi_v >= 10.0:
            reasons.append(f'moderate water pooling (TWI {twi_v:.1f})')
        else:
            reasons.append(f'fast shedding slope (TWI {twi_v:.1f})')

        if nearby_jps:
            top_j = nearby_jps[0]
            reasons.append(f'{len(nearby_jps)} JPS alert station(s) nearby ({top_j["name"]}, {top_j["alert_days"]}d Alert+)')
        if nearby_news > 0:
            reasons.append(f'{nearby_news} archived flood news report(s) nearby')

        return {
            'ready': True,
            'inside': True,
            'mode': m,
            'district': dist_name,
            'lon': round(float(lon), 4),
            'lat': round(float(lat), 4),
            'score': round(active_s * 100.0, 1),
            'tier': _tier_from_score(active_s),
            'combined_score': round(comb_s * 100.0, 1),
            'terrain_score': round(terr_s * 100.0, 1),
            'history_score': round(hist_s * 100.0, 1),
            'elevation_m': elev_m,
            'hand_m': hand_m,
            'twi': twi_v,
            'nearby_jps': nearby_jps[:3],
            'nearby_news_count': nearby_news,
            'nearby_x_count': nearby_x,
            'reason': '; '.join(reasons),
        }

    def summary(self, district=None):
        """Return district susceptibility rankings, top hotspots, and PostGIS history coverage."""
        if not self.ready:
            return {'ready': False, 'error': self.error or 'Flood Hotspots not loaded.'}
        self.refresh_history(force=False)
        with self.lock:
            ranks = list(self.district_rankings)
            spots = list(self.top_spots)
            hstats = dict(self.history_stats)
            jps_top = list(self.jps_hotspots[:8])
        if district:
            dl = str(district).strip().lower()
            ranks = [r for r in ranks if dl in r['district'].lower()] or ranks
            spots = [s for s in spots if dl in s['district'].lower()] or spots
        return {
            'ready': True,
            'method': 'Multi-factor Flood Susceptibility: HAND (Nobre et al., 2011) + TWI (Beven & Kirkby, 1979) from 30m Copernicus DEM + PostGIS JPS Alert/News History',
            'caveat': 'Shows structural terrain & recently observed flood susceptibility (not an official JPS 100-year ARI hazard map; 30m DEM does not model underground storm drains or pumps).',
            'bounds': [
                [self.terrain['lon_min'], self.terrain['lat_max']],
                [self.terrain['lon_max'], self.terrain['lat_max']],
                [self.terrain['lon_max'], self.terrain['lat_min']],
                [self.terrain['lon_min'], self.terrain['lat_min']],
            ],
            'history_stats': hstats,
            'district_rankings': ranks,
            'top_hotspots': spots,
            'top_jps_exceedance_stations': jps_top,
        }


if __name__ == '__main__':
    t0 = time.perf_counter()
    svc = FloodHotspotsService(store=None)
    print(f'Initialized FloodHotspotsService ready={svc.ready} in {time.perf_counter() - t0:.2f}s')
    for label, lo, la in [
        ('Taman Sri Muda (Shah Alam)', 101.5390, 3.0255),
        ('Puchong (Sg. Klang corridor)', 101.6168, 3.0250),
        ('Hulu Langat (Sg. Langat)', 101.8150, 3.1120),
        ('Kuala Lumpur (Masjid Jamek)', 101.6960, 3.1490),
        ('Batu Caves Hilltop', 101.6840, 3.2379),
        ('Gunung Nuang Foothills', 101.8800, 3.2500),
    ]:
        pt = svc.inspect_point(lo, la)
        print(f"  {label:32s}: score={pt.get('score'):5.1f} ({pt.get('tier'):9s}) | HAND={pt.get('hand_m'):4.1f}m | TWI={pt.get('twi'):4.1f} | elev={pt.get('elevation_m'):5.1f}m")
    png = svc.get_overlay_png('combined')
    print(f'PNG size: {len(png) / 1024:.1f} KB')
