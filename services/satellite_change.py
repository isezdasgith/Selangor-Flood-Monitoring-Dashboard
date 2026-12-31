"""Selangor, Kuala Lumpur & Putrajaya Satellite Change Detection (Sentinel-2 Optical + Sentinel-1 Radar).

100% free, zero-API-key multi-sensor remote sensing engine powered by Microsoft Planetary Computer:
- Sentinel-2 L2A (10m optical): Cloud- and water-masked NDVI (vegetation loss) + BSI (Bare Soil / Debris Index
  emergence) using ESA Scene Classification Layer (SCL), plus real 10m True-Colour RGB Before/After image chips.
- Sentinel-1 RTC (10m C-band SAR radar, radiometrically terrain corrected): Same-orbit VV & VH backscatter change
  (in dB, 3x3 boxcar speckle-filtered) that penetrates Malaysia's tropical cloud cover to detect physical ground
  disturbance, land clearing, and rubble/waste piling.
- Connected-component patch clustering extracts discrete candidate sites (>= 0.25 ha) with exact GPS, area (ha),
  multi-sensor confidence tier (Optical + Radar Confirmed / Optical Only / Radar Under Clouds), nearest JPS river
  distance, and 30m DEM Flood Hotspot linkage.

Scientific honesty: 10m orbital sensors reliably detect newly cleared land, exposed soil/debris piles, and
earthworks >= ~0.25 ha, but cannot distinguish unlicensed illegal dumping from permitted construction/quarrying
without ground inspection or PBT permit cross-checks.
"""

import base64
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import math
import os
from pathlib import Path
import ssl
import threading
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import numpy as np

from flood_hotspots import _encode_rgba_png_bytes, _load_district_polygons, _rasterize_district_ids
from monitoring_store import MYT, point, utc_now


ROOT = Path(__file__).resolve().parent
PROJECT_PATH = ROOT.parent / 'SelangorMonitoring.geolibre'
INFRA_PATH = ROOT / 'selangor_infra.json'
CACHE_PATH = ROOT / 'satellite_change_cache.json'
UTC = timezone.utc

STAC_URL = 'https://planetarycomputer.microsoft.com/api/stac/v1/search'
TITILER_BBOX_URL = 'https://planetarycomputer.microsoft.com/api/data/v1/item/bbox'
USER_AGENT = 'SelangorMonitoringDashboard/2.0'

TLS = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
TLS.load_default_certs()

# Selangor, Kuala Lumpur & Putrajaya outer bounds
SELANGOR_BOUNDS = (100.76, 2.55, 102.00, 3.92)

# Curated ~12 km x 12 km scan zones across known industrial, riverbank, and urban-fringe corridors
SCAN_ZONES = (
    {'id': 'klang_port', 'name': 'Klang / Port Klang / Kapar', 'district': 'Klang', 'bbox': [101.34, 2.96, 101.48, 3.10]},
    {'id': 'rawang_kundang', 'name': 'Rawang / Kundang / Sg. Gong', 'district': 'Gombak', 'bbox': [101.49, 3.24, 101.63, 3.38]},
    {'id': 'sepang_dengkil', 'name': 'Sepang / Dengkil / Salak Tinggi', 'district': 'Sepang', 'bbox': [101.63, 2.77, 101.77, 2.91]},
    {'id': 'kuala_langat', 'name': 'Kuala Langat / Jenjarom / Telok Panglima Garang', 'district': 'Kuala Langat', 'bbox': [101.43, 2.83, 101.57, 2.97]},
    {'id': 'shah_alam_subang', 'name': 'Shah Alam / Kota Kemuning / Subang', 'district': 'Petaling', 'bbox': [101.47, 2.97, 101.61, 3.11]},
    {'id': 'kajang_semenyih', 'name': 'Kajang / Semenyih / Beranang', 'district': 'Hulu Langat', 'bbox': [101.77, 2.88, 101.91, 3.02]},
    {'id': 'sg_buloh_selayang', 'name': 'Sungai Buloh / Selayang / Batu Caves', 'district': 'Gombak', 'bbox': [101.54, 3.16, 101.68, 3.30]},
    {'id': 'cheras_ampang', 'name': 'Cheras / Ampang / Hulu Langat Fringe', 'district': 'Kuala Lumpur', 'bbox': [101.70, 3.04, 101.84, 3.18]},
    {'id': 'puchong_cyberjaya', 'name': 'Puchong / Cyberjaya / Seri Kembangan', 'district': 'Petaling', 'bbox': [101.58, 2.90, 101.72, 3.04]},
    {'id': 'kuala_selangor', 'name': 'Kuala Selangor / Ijok / Bestari Jaya', 'district': 'Kuala Selangor', 'bbox': [101.32, 3.27, 101.46, 3.41]},
    {'id': 'hulu_selangor', 'name': 'Batang Kali / Serendah / Bukit Beruntung', 'district': 'Hulu Selangor', 'bbox': [101.54, 3.38, 101.68, 3.52]},
)
ZONES_BY_ID = {z['id']: z for z in SCAN_ZONES}

# ESA Sentinel-2 SCL classes considered strictly clear land (4=Vegetation, 5=Not-Vegetated/Bare)
# Excludes 0=NoData, 1=Saturated, 2=Dark/CastShadow, 3=CloudShadow, 6=Water, 7=Unclassified/LowProbCloud, 8/9/10=Clouds/Cirrus
SCL_CLEAR_LAND = (4, 5)
SCL_CLOUD_CLASSES = (7, 8, 9, 10)
SCL_SHADOW_CLASSES = (2, 3)

# Scan grid resolution (320x320 over a ~14 km box = ~45 m/pixel analysis; Before/After chips render at 10 m)
SCAN_SIZE = 320
CACHE_TTL_HOURS = 72

SAT_AI_TRIAGE_PROMPT = (
    'You are a strict Malaysian environmental remote-sensing analyst reviewing 10-metre BEFORE and AFTER '
    'satellite image pairs centered on detected land-change patches in Selangor, Kuala Lumpur, or Putrajaya. '
    'Your job is to filter out false positives and surface ONLY sites that realistically warrant field inspection '
    'for ILLEGAL WASTE DUMPING or UNAUTHORIZED LAND CLEARING/TIPPING.\n'
    'CRITICAL ANTI-HALLUCINATION RULE (OBEY FIRST):\n'
    '- If the images are Sentinel-2 Optical RGB and bright white clouds, thick haze, or dark cloud shadows cover the '
    'CENTER red-target area of EITHER the BEFORE or AFTER image, you MUST output verdict="Unlikely", score<=15, '
    'category="Cloud / Shadow Obscured", and state that clouds/shadows block visual inspection. NEVER invent or '
    'claim ground changes you cannot clearly see through a cloud!\n'
    '- If a site is marked "RADAR_UNDER_CLOUDS", you are given (1) clear BEFORE Sentinel-2 optical (ONLY to see '
    'what land use existed there: e.g. urban buildings, housing, lake/pond, forest, vacant land) plus (2) BEFORE and '
    '(3) AFTER Sentinel-1 SAR radar images (which penetrate clouds). If the BEFORE optical image shows established '
    'housing, apartments, roads, shopping/industrial roofs, lakes/ponds, or active highway/township construction, '
    'output verdict="Unlikely" (radar shift is likely urban vehicles/structures/water). ONLY output "Needs Check" '
    'if the BEFORE optical shows vacant/fringe/riverbank land AND the SAR radar shows a strong coherent new bright/dark patch.\n'
    'Classify EACH site into ONE verdict:\n'
    '- "Top Suspect" (score 70-100): Requires CLEAR cloud-free BEFORE and AFTER optical imagery visibly showing a NEW '
    'irregular, unstructured bare-earth/rubble/debris clearing tucked beside a road, riverbank, industrial edge, or '
    'vacant lot — with NO neat township road grid, NO organized construction pad, NO plantation rows, and NO cloud/shadow.\n'
    '- "Needs Check" (score 40-69): Genuine visible clearing/earthworks (or strong radar shift over vacant/riverbank '
    'fringe land) that is ambiguous at 10m and warrants a quick Google Maps / ground check.\n'
    '- "Unlikely" (score 0-39): Cloud/haze/shadow blocking center; established urban/housing/commercial buildings; '
    'organized housing/highway/warehouse construction; plantation clearing; port/quarry yard; or lake/river water change.\n'
    'Return ONLY a JSON object: {"results": [{"site_id": "...", "verdict": "Top Suspect"|"Needs Check"|"Unlikely", '
    '"score": integer 0..100, "category": short 2-4 word label, '
    '"reason": concise 1-sentence factual visual explanation under 135 chars describing ONLY what is actually visible}]}.'
)


def _discover_gemini_flash_models(api_key):
    url = f'https://generativelanguage.googleapis.com/v1beta/models?key={api_key}'
    try:
        with urlopen(Request(url, headers={'Accept': 'application/json'}), context=TLS, timeout=12) as resp:
            body = json.loads(resp.read(512 * 1024))
        cands = []
        for item in body.get('models', []):
            name = str(item.get('name') or '').removeprefix('models/')
            methods = item.get('supportedGenerationMethods') or []
            if 'generateContent' in methods and 'flash' in name.lower() and 'embedding' not in name.lower():
                cands.append(name)
        cands.sort(reverse=True)
        return cands[:4]
    except Exception:
        return []


def _compute_geo_suspect_score(area_ha, tier_code, road_m, river_m, d_bsi):
    """Stage-1 transparent geospatial dumping-likelihood score (0..100) before Vision AI review."""
    # 1. Size score (0..30): illegal dumpsites are usually 0.35-5 ha pockets, not 20 ha mega-developments
    if 0.35 <= area_ha <= 4.5:
        s_size = 30
    elif area_ha <= 8.0:
        s_size = 20
    elif area_ha <= 14.0:
        s_size = 10
    else:
        s_size = 2
    # 2. Road accessibility (0..25): illegal tipping requires vehicle access
    if road_m is None:
        s_road = 12
    elif road_m <= 350:
        s_road = 25
    elif road_m <= 800:
        s_road = 17
    elif road_m <= 1500:
        s_road = 8
    else:
        s_road = 0
    # 3. Multi-sensor evidence (0..25)
    if tier_code == 3:
        s_sens = 25
    elif tier_code == 2:
        s_sens = 20 if (d_bsi is not None and d_bsi >= 0.16) else 15
    else:
        s_sens = 10
    # 4. Riverbank / flood urgency (0..20)
    if river_m is not None and river_m <= 300:
        s_riv = 20
    elif river_m is not None and river_m <= 700:
        s_riv = 12
    else:
        s_riv = 5
    return max(0, min(100, int(s_size + s_road + s_sens + s_riv)))


def _http_get_bytes(url, timeout=28):
    req = Request(url, headers={'User-Agent': USER_AGENT})
    with urlopen(req, context=TLS, timeout=timeout) as resp:
        return resp.read(24 * 1024 * 1024)


def _stac_search(collection, bbox, start_dt, end_dt, *, max_cloud=None, limit=25):
    payload = {
        'collections': [collection],
        'bbox': [round(float(x), 5) for x in bbox],
        'datetime': f"{start_dt.strftime('%Y-%m-%dT00:00:00Z')}/{end_dt.strftime('%Y-%m-%dT23:59:59Z')}",
        'limit': limit,
    }
    if max_cloud is not None:
        payload['query'] = {'eo:cloud_cover': {'lt': max_cloud}}
    req = Request(
        STAC_URL,
        data=json.dumps(payload).encode('utf-8'),
        headers={'Content-Type': 'application/json', 'User-Agent': USER_AGENT},
    )
    with urlopen(req, context=TLS, timeout=20) as resp:
        return json.loads(resp.read(2 * 1024 * 1024)).get('features') or []


def _fetch_titiler_npy(collection, item_id, bbox, size, extra_params):
    bstr = ','.join(f'{float(x):.5f}' for x in bbox)
    params = {'collection': collection, 'item': item_id, **extra_params}
    url = f'{TITILER_BBOX_URL}/{bstr}/{size}x{size}.npy?{urlencode(params)}'
    raw = _http_get_bytes(url, timeout=30)
    arr = np.load(io.BytesIO(raw))
    # TiTiler returns shape (2, H, W): band[0]=values, band[1]=valid mask (>0)
    if arr.ndim == 3 and arr.shape[0] >= 2:
        return arr[0].astype(np.float32), (arr[-1] > 0)
    if arr.ndim == 2:
        return arr.astype(np.float32), np.isfinite(arr)
    return arr[0].astype(np.float32), np.isfinite(arr[0])


def _boxcar_3x3(arr):
    """Fast pure-NumPy 3x3 mean filter to suppress SAR radar speckle without scipy."""
    p = np.pad(arr, 1, mode='edge')
    return (
        p[0:-2, 0:-2] + p[0:-2, 1:-1] + p[0:-2, 2:]
        + p[1:-1, 0:-2] + p[1:-1, 1:-1] + p[1:-1, 2:]
        + p[2:, 0:-2] + p[2:, 1:-1] + p[2:, 2:]
    ) / 9.0


def _dilate_mask(mask, radius):
    """Pure-NumPy morphological dilation (square structuring element) to buffer cloud & shadow fringes."""
    if radius <= 0 or not np.any(mask):
        return mask
    out = mask.copy()
    for _ in range(radius):
        p = np.pad(out, 1, mode='constant', constant_values=False)
        out = (
            p[0:-2, 0:-2] | p[0:-2, 1:-1] | p[0:-2, 2:]
            | p[1:-1, 0:-2] | p[1:-1, 1:-1] | p[1:-1, 2:]
            | p[2:, 0:-2] | p[2:, 1:-1] | p[2:, 2:]
        )
    return out


def _bbox_intersection_area(a, b):
    w = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    h = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    return w * h


def _bbox_coverage(item, bbox):
    ib = item.get('bbox')
    if not ib or len(ib) < 4:
        return 0.0
    target_area = max(1e-9, (bbox[2] - bbox[0]) * (bbox[3] - bbox[1]))
    return _bbox_intersection_area(ib, bbox) / target_area


def _fmt_date(iso_str):
    try:
        dt = datetime.fromisoformat(str(iso_str).replace('Z', '+00:00')).astimezone(MYT)
        return dt.strftime('%d %b %Y')
    except Exception:
        return str(iso_str)[:10]


def _pick_s2_pair(bbox, months_back):
    """Choose the best cloud-free recent vs baseline Sentinel-2 L2A pair covering the bbox on a shared MGRS tile."""
    now = utc_now()
    # Recent window: last 110 days; Baseline window strictly centered around months_back ago
    rec_start = now - timedelta(days=110)
    target_before = now - timedelta(days=int(months_back * 30.5))
    half_win = 40 if months_back <= 3 else 55
    bef_start = target_before - timedelta(days=half_win)
    bef_end = min(now - timedelta(days=max(70, int(months_back * 22))), target_before + timedelta(days=half_win))
    if bef_end <= bef_start:
        bef_start = bef_end - timedelta(days=75)

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_rec = pool.submit(_stac_search, 'sentinel-2-l2a', bbox, rec_start, now, max_cloud=45, limit=30)
        f_bef = pool.submit(_stac_search, 'sentinel-2-l2a', bbox, bef_start, bef_end, max_cloud=35, limit=30)
        rec_items = [it for it in f_rec.result() if _bbox_coverage(it, bbox) >= 0.65]
        bef_items = [it for it in f_bef.result() if _bbox_coverage(it, bbox) >= 0.65]

    if not rec_items:
        rec_items = [it for it in _stac_search('sentinel-2-l2a', bbox, now - timedelta(days=180), now, max_cloud=60, limit=30)
                     if _bbox_coverage(it, bbox) >= 0.55]
    if not bef_items:
        bef_items = [it for it in _stac_search('sentinel-2-l2a', bbox, bef_start - timedelta(days=90), bef_end + timedelta(days=30), max_cloud=50, limit=30)
                     if _bbox_coverage(it, bbox) >= 0.55]
    if not rec_items or not bef_items:
        return None, None

    # Group by MGRS tile so both scenes share identical projection & footprint
    rec_by_tile = {}
    for it in rec_items:
        t = (it.get('properties') or {}).get('s2:mgrs_tile') or ''
        rec_by_tile.setdefault(t, []).append(it)
    bef_by_tile = {}
    for it in bef_items:
        t = (it.get('properties') or {}).get('s2:mgrs_tile') or ''
        bef_by_tile.setdefault(t, []).append(it)

    shared = [t for t in rec_by_tile if t in bef_by_tile]
    if not shared:
        rec_best = min(rec_items, key=lambda x: (x['properties'].get('eo:cloud_cover', 99), -_bbox_coverage(x, bbox)))
        bef_best = min(bef_items, key=lambda x: (x['properties'].get('eo:cloud_cover', 99), -_bbox_coverage(x, bbox)))
        return bef_best, rec_best

    # Score candidate tiles by coverage & low cloud cover; prefer recent dates with low cloud
    def _rec_rank(it):
        cloud = float((it.get('properties') or {}).get('eo:cloud_cover', 99.0))
        dt = datetime.fromisoformat(it['properties']['datetime'].replace('Z', '+00:00'))
        age_days = max(0.0, (now - dt).total_seconds() / 86400.0)
        return cloud + 0.12 * age_days - 25.0 * _bbox_coverage(it, bbox)

    def _bef_rank(it):
        cloud = float((it.get('properties') or {}).get('eo:cloud_cover', 99.0))
        dt = datetime.fromisoformat(it['properties']['datetime'].replace('Z', '+00:00'))
        dist_days = abs((dt - target_before).total_seconds()) / 86400.0
        return cloud + 0.08 * dist_days - 25.0 * _bbox_coverage(it, bbox)

    best_pair = None
    best_cost = 1e9
    for tile in shared:
        r_best = min(rec_by_tile[tile], key=_rec_rank)
        b_best = min(bef_by_tile[tile], key=_bef_rank)
        cost = _rec_rank(r_best) + _bef_rank(b_best)
        if cost < best_cost:
            best_cost = cost
            best_pair = (b_best, r_best)
    return best_pair


def _pick_s1_pair(bbox, months_back):
    """Choose a matching-orbit Sentinel-1 RTC SAR pair (descending->descending or ascending->ascending)."""
    now = utc_now()
    rec_start = now - timedelta(days=45)
    target_before = now - timedelta(days=int(months_back * 30.5))
    bef_start = target_before - timedelta(days=40)
    bef_end = min(rec_start - timedelta(days=15), target_before + timedelta(days=40))

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_rec = pool.submit(_stac_search, 'sentinel-1-rtc', bbox, rec_start, now, limit=25)
        f_bef = pool.submit(_stac_search, 'sentinel-1-rtc', bbox, bef_start, bef_end, limit=25)
        rec_items = [it for it in f_rec.result() if _bbox_coverage(it, bbox) >= 0.65]
        bef_items = [it for it in f_bef.result() if _bbox_coverage(it, bbox) >= 0.65]

    if not rec_items or not bef_items:
        return None, None

    # Match identical orbit direction AND relative orbit if possible so radar geometry matches exactly
    for orb in ('descending', 'ascending'):
        r_list = [it for it in rec_items if (it.get('properties') or {}).get('sat:orbit_state') == orb]
        b_list = [it for it in bef_items if (it.get('properties') or {}).get('sat:orbit_state') == orb]
        if not r_list or not b_list:
            continue
        r_list.sort(key=lambda it: it['properties'].get('datetime', ''), reverse=True)
        for r_it in r_list:
            rel_orb = (r_it.get('properties') or {}).get('sat:relative_orbit')
            exact_b = [b for b in b_list if (b.get('properties') or {}).get('sat:relative_orbit') == rel_orb]
            pool_b = exact_b or b_list
            b_it = min(
                pool_b,
                key=lambda it: abs(
                    (datetime.fromisoformat(it['properties']['datetime'].replace('Z', '+00:00')) - target_before).total_seconds()
                ),
            )
            return b_it, r_it
    return None, None


def _extract_patches(class_grid, strength_grid, d_ndvi, d_bsi, d_vv, d_vh, bbox, *, min_pixels=3, max_sites=20):
    """Connected-component (8-neighbour) patch extraction returning (patches, filtered_class_grid) synced 1-to-1."""
    h, w = class_grid.shape
    lon_min, lat_min, lon_max, lat_max = bbox
    lat_mid = 0.5 * (lat_min + lat_max)
    px_m_x = (lon_max - lon_min) * 111320.0 * math.cos(math.radians(lat_mid)) / w
    px_m_y = (lat_max - lat_min) * 110570.0 / h
    px_area_m2 = px_m_x * px_m_y

    visited = np.zeros((h, w), dtype=bool)
    patches = []

    ys, xs = np.nonzero(class_grid > 0)
    for r0, c0 in zip(ys.tolist(), xs.tolist()):
        if visited[r0, c0]:
            continue
        q = deque([(r0, c0)])
        visited[r0, c0] = True
        pixels = []
        while q:
            r, c = q.popleft()
            pixels.append((r, c))
            for dr in (-1, 0, 1):
                nr = r + dr
                if nr < 0 or nr >= h:
                    continue
                for dc in (-1, 0, 1):
                    if dr == 0 and dc == 0:
                        continue
                    nc = c + dc
                    if 0 <= nc < w and not visited[nr, nc] and class_grid[nr, nc] > 0:
                        visited[nr, nc] = True
                        q.append((nr, nc))

        if len(pixels) < min_pixels:
            continue

        rs = np.array([p[0] for p in pixels], dtype=np.int32)
        cs = np.array([p[1] for p in pixels], dtype=np.int32)
        cls_vals = class_grid[rs, cs]
        st_vals = strength_grid[rs, cs]

        # Dominant detection tier inside this contiguous patch
        has_both = int((cls_vals == 3).sum())
        has_opt = int((cls_vals == 2).sum())
        has_sar = int((cls_vals == 1).sum())
        if has_both >= max(2, int(0.2 * len(pixels))):
            tier_code = 3
            confidence = 'Optical + Radar Confirmed'
        elif has_opt >= has_sar:
            tier_code = 2
            confidence = 'Optical Change (Sentinel-2)'
        else:
            tier_code = 1
            confidence = 'Radar Change Under Clouds (Sentinel-1)'

        area_m2 = len(pixels) * px_area_m2
        area_ha = round(area_m2 / 10000.0, 2)
        if area_ha < 0.35:
            continue

        mean_r = float(rs.mean())
        mean_c = float(cs.mean())
        lon = lon_min + (mean_c + 0.5) / w * (lon_max - lon_min)
        lat = lat_max - (mean_r + 0.5) / h * (lat_max - lat_min)

        # Patch bounding box for map highlight & zoomed Before/After chip
        p_lon_min = lon_min + float(cs.min()) / w * (lon_max - lon_min)
        p_lon_max = lon_min + float(cs.max() + 1) / w * (lon_max - lon_min)
        p_lat_max = lat_max - float(rs.min()) / h * (lat_max - lat_min)
        p_lat_min = lat_max - float(rs.max() + 1) / h * (lat_max - lat_min)

        # Optical & SAR quantitative averages inside patch (ignoring NaNs)
        nd_vals = d_ndvi[rs, cs]
        bs_vals = d_bsi[rs, cs]
        vv_vals = d_vv[rs, cs]
        vh_vals = d_vh[rs, cs]

        # For Radar-Under-Clouds sites (tier_code == 1), never attach partial edge-pixel optical metrics
        # because the center of the patch was cloud-blocked in Sentinel-2!
        if tier_code == 1:
            mean_dndvi = None
            mean_dbsi = None
        else:
            mean_dndvi = round(float(np.nanmean(nd_vals)), 3) if np.any(np.isfinite(nd_vals)) else None
            mean_dbsi = round(float(np.nanmean(bs_vals)), 3) if np.any(np.isfinite(bs_vals)) else None
        mean_dvv = round(float(np.nanmean(vv_vals)), 2) if np.any(np.isfinite(vv_vals)) else None
        mean_dvh = round(float(np.nanmean(vh_vals)), 2) if np.any(np.isfinite(vh_vals)) else None
        # Reject incoherent opposing radar speckle in radar-only patches
        if tier_code == 1 and (mean_dvv is None or abs(mean_dvv) < 2.4):
            continue
        peak_score = int(round(float(np.clip(np.nanpercentile(st_vals, 85), 0.0, 1.0) * 100.0)))

        # Rank priority: Optical+Radar confirmed & strong disturbance & realistic dumpsite/clearing size
        rank_weight = (1.65 if tier_code == 3 else (1.15 if tier_code == 2 else 0.80))
        size_factor = min(2.2, math.log1p(area_ha))
        priority = rank_weight * peak_score * size_factor

        patches.append({
            'tier_code': tier_code,
            'confidence': confidence,
            'score': peak_score,
            'priority': priority,
            'area_ha': area_ha,
            'area_m2': int(round(area_m2)),
            'pixel_count': len(pixels),
            'coordinates': [round(lon, 5), round(lat, 5)],
            'patch_bbox': [round(p_lon_min, 5), round(p_lat_min, 5), round(p_lon_max, 5), round(p_lat_max, 5)],
            'delta_ndvi': mean_dndvi,
            'delta_bsi': mean_dbsi,
            'delta_vv_db': mean_dvv,
            'delta_vh_db': mean_dvh,
            '_rs': rs,
            '_cs': cs,
        })

    patches.sort(key=lambda x: x['priority'], reverse=True)
    kept = patches[:max_sites]
    filtered_grid = np.zeros((h, w), dtype=np.uint8)
    site_idx_grid = np.zeros((h, w), dtype=np.uint8)
    for idx_one, p in enumerate(kept, start=1):
        filtered_grid[p['_rs'], p['_cs']] = p['tier_code']
        site_idx_grid[p['_rs'], p['_cs']] = idx_one
        del p['_rs']
        del p['_cs']
    return kept, filtered_grid, site_idx_grid


def _render_change_png(class_grid, strength_grid, mode='all'):
    """Encode crisp RGBA overlay PNG showing ONLY detected satellite change patches (zero background noise)."""
    h, w = class_grid.shape
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    m = str(mode or 'all').strip().lower()

    if m == 'confirmed':
        sel = class_grid == 3
    elif m == 'radar':
        sel = (class_grid == 1) | (class_grid == 3)
    elif m == 'optical':
        sel = (class_grid == 2) | (class_grid == 3)
    else:
        sel = class_grid > 0

    if not np.any(sel):
        return _encode_rgba_png_bytes(rgba)

    # Vivid high-contrast colours:
    # 3 = Optical + Radar Confirmed -> Electric Magenta-Red (#f43f5e / #ec4899)
    # 2 = Optical Only -> Bright Amber-Orange (#f59e0b)
    # 1 = Radar Under Clouds -> Bright Cyan (#06b6d4)
    c3 = sel & (class_grid == 3)
    c2 = sel & (class_grid == 2)
    c1 = sel & (class_grid == 1)

    alpha = np.clip(145.0 + 100.0 * np.clip(strength_grid, 0.0, 1.0), 150, 245).astype(np.uint8)
    if np.any(c3):
        rgba[c3, 0] = 244
        rgba[c3, 1] = 63
        rgba[c3, 2] = 94
        rgba[c3, 3] = alpha[c3]
    if np.any(c2):
        rgba[c2, 0] = 245
        rgba[c2, 1] = 158
        rgba[c2, 2] = 11
        rgba[c2, 3] = alpha[c2]
    if np.any(c1):
        rgba[c1, 0] = 6
        rgba[c1, 1] = 182
        rgba[c1, 2] = 212
        rgba[c1, 3] = alpha[c1]

    return _encode_rgba_png_bytes(rgba)


class SatelliteChangeService:
    """Live Sentinel-2 Optical + Sentinel-1 SAR Radar change detection engine for Selangor/KL/Putrajaya."""

    def __init__(self, flood_hotspots=None):
        self.flood_hotspots = flood_hotspots
        self.lock = threading.Lock()
        self.river_pts = []
        self.road_pts = []
        self.districts = []
        self._scans = {}        # cache_key -> dict(metadata + sites)
        self._pngs = {}         # (cache_key, mode) -> png bytes
        self._grid_mem = {}     # cache_key -> (filtered_class_grid, site_idx_grid, strength_grid)
        self._chip_cache = {}   # (col, item_id, bbox_str, kind) -> png bytes
        self.ready = False
        self._init_context()
        self._load_disk_cache()

    def _init_context(self):
        try:
            self.districts = _load_district_polygons(PROJECT_PATH)
            if INFRA_PATH.is_file():
                infra = json.loads(INFRA_PATH.read_text(encoding='utf-8'))
                seen_rd = set()
                for rd in infra.get('roads') or []:
                    coords = rd.get('c') or []
                    if not coords:
                        continue
                    rname = str(rd.get('name') or 'Road').strip()
                    step = max(1, len(coords) // 2)
                    for idx in range(0, len(coords), step):
                        pt = coords[idx]
                        if len(pt) < 2:
                            continue
                        lo, la = float(pt[0]), float(pt[1])
                        k = (round(lo, 3), round(la, 3))
                        if k not in seen_rd:
                            seen_rd.add(k)
                            self.road_pts.append((lo, la, rname))
            if PROJECT_PATH.is_file():
                proj = json.loads(PROJECT_PATH.read_text(encoding='utf-8-sig'))
                seen = set()
                for layer in proj.get('layers') or []:
                    if layer.get('id') != 'selangor-jps-rivers':
                        continue
                    for feat in (layer.get('geojson') or {}).get('features') or []:
                        props = feat.get('properties') or {}
                        rname = str(props.get('name') or props.get('Name') or props.get('RIVER') or 'Selangor waterway').strip()
                        geom = feat.get('geometry') or {}
                        lines = (
                            [geom['coordinates']] if geom.get('type') == 'LineString'
                            else (geom.get('coordinates') or [] if geom.get('type') == 'MultiLineString' else [])
                        )
                        for line in lines:
                            step = max(1, len(line) // 6)
                            for idx in range(0, len(line), step):
                                pt = line[idx]
                                if len(pt) < 2:
                                    continue
                                lo, la = float(pt[0]), float(pt[1])
                                k = (round(lo, 3), round(la, 3))
                                if k not in seen:
                                    seen.add(k)
                                    self.river_pts.append((lo, la, rname))
                    break
            self.ready = True
        except Exception as err:
            print(f'SatelliteChangeService context init warning: {err}', flush=True)
            self.ready = True

    def _load_disk_cache(self):
        if not CACHE_PATH.is_file():
            return
        try:
            raw = json.loads(CACHE_PATH.read_text(encoding='utf-8'))
            now_ts = time.time()
            for key, entry in (raw.get('scans') or {}).items():
                saved_at = float(entry.get('saved_epoch') or 0)
                if (now_ts - saved_at) > CACHE_TTL_HOURS * 3600:
                    continue
                self._scans[key] = entry
        except Exception:
            pass

    def _save_disk_cache(self):
        try:
            # Persist metadata + sites (lightweight JSON; PNGs regenerate from compact arrays or on rescan)
            serializable = {}
            for key, entry in list(self._scans.items())[-18:]:
                serializable[key] = {k: v for k, v in entry.items() if k != '_grids'}
            CACHE_PATH.write_text(json.dumps({'scans': serializable}, ensure_ascii=False), encoding='utf-8')
        except OSError:
            pass

    def _nearest_river(self, lon, lat):
        if not self.river_pts:
            return None, 'Selangor waterway'
        cos_l = math.cos(math.radians(lat))
        best_d = 1e9
        best_name = 'Selangor waterway'
        for lo, la, name in self.river_pts:
            d_km = math.hypot((lon - lo) * 111.32 * cos_l, (lat - la) * 110.57)
            if d_km < best_d:
                best_d = d_km
                best_name = name
        return int(round(best_d * 1000.0)), best_name

    def _nearest_road(self, lon, lat):
        if not self.road_pts:
            return None, 'Road'
        cos_l = math.cos(math.radians(lat))
        best_d = 1e9
        best_name = 'Road'
        for lo, la, name in self.road_pts:
            d_km = math.hypot((lon - lo) * 111.32 * cos_l, (lat - la) * 110.57)
            if d_km < best_d:
                best_d = d_km
                best_name = name
        return int(round(best_d * 1000.0)), best_name

    def _flood_context(self, lon, lat):
        rv_m, rv_name = self._nearest_river(lon, lat)
        fh_score = None
        if self.flood_hotspots is not None:
            try:
                insp = self.flood_hotspots.inspect_point(lon, lat)
                if insp and insp.get('inside') and insp.get('score') is not None:
                    fh_score = int(round(float(insp['score'])))
            except Exception:
                pass
        if (rv_m is not None and rv_m <= 250) or (fh_score is not None and fh_score >= 60):
            risk = 'High (Near River / Flood Basin)'
        elif (rv_m is not None and rv_m <= 600) or (fh_score is not None and fh_score >= 40):
            risk = 'Moderate (Drainage Catchment)'
        else:
            risk = 'Low (Inland / Upland)'
        return rv_m, rv_name, fh_score, risk

    def _infer_district(self, lon, lat):
        if self.flood_hotspots is not None:
            try:
                insp = self.flood_hotspots.inspect_point(lon, lat)
                if insp and insp.get('inside') and insp.get('district'):
                    return insp['district']
            except Exception:
                pass
        return 'Selangor'

    def list_zones(self):
        with self.lock:
            cached_ids = set()
            for entry in self._scans.values():
                if entry.get('zone_id'):
                    cached_ids.add(entry['zone_id'])
        return [
            {**z, 'cached': z['id'] in cached_ids}
            for z in SCAN_ZONES
        ]

    def _normalize_bbox(self, bbox):
        if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
            raise ValueError('Provide a valid 4-element [west, south, east, north] bbox.')
        w, s, e, n = (float(x) for x in bbox)
        if not (w < e and s < n):
            raise ValueError('Invalid bounding box ordering.')
        # Clamp inside Selangor/KL/Putrajaya and cap span to ~0.22 deg (~24 km) for crisp resolution & fast scans
        w = max(SELANGOR_BOUNDS[0], min(SELANGOR_BOUNDS[2] - 0.02, w))
        e = max(w + 0.02, min(SELANGOR_BOUNDS[2], e))
        s = max(SELANGOR_BOUNDS[1], min(SELANGOR_BOUNDS[3] - 0.02, s))
        n = max(s + 0.02, min(SELANGOR_BOUNDS[3], n))
        if (e - w) > 0.24:
            cx = 0.5 * (w + e)
            w, e = cx - 0.11, cx + 0.11
        if (n - s) > 0.24:
            cy = 0.5 * (s + n)
            s, n = cy - 0.11, cy + 0.11
        return [round(w, 4), round(s, 4), round(e, 4), round(n, 4)]

    def scan(self, *, zone_id=None, bbox=None, months=6, force=False):
        """Run or return cached Sentinel-2 Optical + Sentinel-1 Radar change detection for a zone or bbox."""
        months = int(months) if int(months) in (3, 6, 12) else 6
        zone = ZONES_BY_ID.get(str(zone_id or '').strip()) if zone_id else None
        if zone:
            norm_bbox = list(zone['bbox'])
            zone_label = zone['name']
            resolved_zone_id = zone['id']
        elif bbox is not None:
            norm_bbox = self._normalize_bbox(bbox)
            zone_label = f'Custom Area ({norm_bbox[1]:.3f}°N, {norm_bbox[0]:.3f}°E)'
            resolved_zone_id = 'custom'
        else:
            zone = SCAN_ZONES[0]
            norm_bbox = list(zone['bbox'])
            zone_label = zone['name']
            resolved_zone_id = zone['id']

        scan_key = hashlib.sha1(f'{resolved_zone_id}:{norm_bbox}:{months}'.encode()).hexdigest()[:14]

        with self.lock:
            existing = self._scans.get(scan_key)
            if existing and not force and (time.time() - float(existing.get('saved_epoch') or 0)) < CACHE_TTL_HOURS * 3600:
                if (scan_key, 'all') in self._pngs:
                    return self._public_scan_payload(existing)

        t0 = time.perf_counter()

        # 1. Search matching Sentinel-2 Optical & Sentinel-1 SAR Radar pairs in parallel
        with ThreadPoolExecutor(max_workers=2) as pool:
            f_s2 = pool.submit(_pick_s2_pair, norm_bbox, months)
            f_s1 = pool.submit(_pick_s1_pair, norm_bbox, months)
            s2_bef, s2_aft = f_s2.result()
            s1_bef, s1_aft = f_s1.result()

        if not s2_bef and not s1_bef:
            return {
                'ready': False,
                'error': 'No suitable Sentinel-2 or Sentinel-1 satellite passes were found for this area and window.',
            }

        # 2. Fetch all required optical (NDVI, BSI, Red+SWIR Brightness, SCL) & radar (VV, VH) arrays in parallel
        tasks = {}
        with ThreadPoolExecutor(max_workers=12) as pool:
            if s2_bef and s2_aft:
                ndvi_expr = {'expression': '(B08-B04)/(B08+B04+1e-6)', 'asset_as_band': 'true'}
                bsi_expr = {'expression': '((B11+B04)-(B08+B02))/((B11+B04)+(B08+B02)+1e-6)', 'asset_as_band': 'true'}
                # Red (B04) + SWIR-1 (B11) average brightness: cloud shadows ALWAYS darken both, while
                # real land clearing / bare soil / concrete rubble / debris ALWAYS brightens or maintains them!
                bright_expr = {'expression': '(B04+B11)*0.5', 'asset_as_band': 'true'}
                tasks['s2_ndvi_bef'] = pool.submit(_fetch_titiler_npy, 'sentinel-2-l2a', s2_bef['id'], norm_bbox, SCAN_SIZE, ndvi_expr)
                tasks['s2_ndvi_aft'] = pool.submit(_fetch_titiler_npy, 'sentinel-2-l2a', s2_aft['id'], norm_bbox, SCAN_SIZE, ndvi_expr)
                tasks['s2_bsi_bef'] = pool.submit(_fetch_titiler_npy, 'sentinel-2-l2a', s2_bef['id'], norm_bbox, SCAN_SIZE, bsi_expr)
                tasks['s2_bsi_aft'] = pool.submit(_fetch_titiler_npy, 'sentinel-2-l2a', s2_aft['id'], norm_bbox, SCAN_SIZE, bsi_expr)
                tasks['s2_br_bef'] = pool.submit(_fetch_titiler_npy, 'sentinel-2-l2a', s2_bef['id'], norm_bbox, SCAN_SIZE, bright_expr)
                tasks['s2_br_aft'] = pool.submit(_fetch_titiler_npy, 'sentinel-2-l2a', s2_aft['id'], norm_bbox, SCAN_SIZE, bright_expr)
                tasks['s2_scl_bef'] = pool.submit(_fetch_titiler_npy, 'sentinel-2-l2a', s2_bef['id'], norm_bbox, SCAN_SIZE, {'assets': 'SCL'})
                tasks['s2_scl_aft'] = pool.submit(_fetch_titiler_npy, 'sentinel-2-l2a', s2_aft['id'], norm_bbox, SCAN_SIZE, {'assets': 'SCL'})
            if s1_bef and s1_aft:
                tasks['s1_vv_bef'] = pool.submit(_fetch_titiler_npy, 'sentinel-1-rtc', s1_bef['id'], norm_bbox, SCAN_SIZE, {'assets': 'vv'})
                tasks['s1_vv_aft'] = pool.submit(_fetch_titiler_npy, 'sentinel-1-rtc', s1_aft['id'], norm_bbox, SCAN_SIZE, {'assets': 'vv'})
                tasks['s1_vh_bef'] = pool.submit(_fetch_titiler_npy, 'sentinel-1-rtc', s1_bef['id'], norm_bbox, SCAN_SIZE, {'assets': 'vh'})
                tasks['s1_vh_aft'] = pool.submit(_fetch_titiler_npy, 'sentinel-1-rtc', s1_aft['id'], norm_bbox, SCAN_SIZE, {'assets': 'vh'})

            arrays = {}
            for k, fut in tasks.items():
                try:
                    arrays[k] = fut.result()
                except Exception:
                    arrays[k] = None

        shape = (SCAN_SIZE, SCAN_SIZE)
        opt_valid = np.zeros(shape, dtype=bool)
        d_ndvi = np.full(shape, np.nan, dtype=np.float32)
        d_bsi = np.full(shape, np.nan, dtype=np.float32)
        opt_flag = np.zeros(shape, dtype=bool)
        opt_strength = np.zeros(shape, dtype=np.float32)
        clear_land_pct = 0.0

        # 3. Process Sentinel-2 Optical (strict ESA SCL + dilated cloud/shadow buffer + Red/SWIR anti-shadow physics!)
        if all(arrays.get(k) is not None for k in ('s2_ndvi_bef', 's2_ndvi_aft', 's2_bsi_bef', 's2_bsi_aft', 's2_br_bef', 's2_br_aft', 's2_scl_bef', 's2_scl_aft')):
            nd_b, m_nb = arrays['s2_ndvi_bef']
            nd_a, m_na = arrays['s2_ndvi_aft']
            bs_b, m_bb = arrays['s2_bsi_bef']
            bs_a, m_ba = arrays['s2_bsi_aft']
            br_b, m_brb = arrays['s2_br_bef']
            br_a, m_bra = arrays['s2_br_aft']
            scl_b, m_sb = arrays['s2_scl_bef']
            scl_a, m_sa = arrays['s2_scl_aft']

            scl_b_int = np.round(scl_b).astype(np.int16)
            scl_a_int = np.round(scl_a).astype(np.int16)

            # Buffer clouds by 6 px (~270 m) & cloud shadows by 4 px (~180 m) in BOTH scenes to eliminate shadow fringes
            bad_cloud_b = _dilate_mask(np.isin(scl_b_int, SCL_CLOUD_CLASSES), 6) | _dilate_mask(np.isin(scl_b_int, SCL_SHADOW_CLASSES), 4)
            bad_cloud_a = _dilate_mask(np.isin(scl_a_int, SCL_CLOUD_CLASSES), 6) | _dilate_mask(np.isin(scl_a_int, SCL_SHADOW_CLASSES), 4)

            clear_b = np.isin(scl_b_int, SCL_CLEAR_LAND) & (~bad_cloud_b)
            clear_a = np.isin(scl_a_int, SCL_CLEAR_LAND) & (~bad_cloud_a)
            opt_valid = m_nb & m_na & m_bb & m_ba & m_brb & m_bra & m_sb & m_sa & clear_b & clear_a
            clear_land_pct = round(100.0 * float(opt_valid.sum()) / (SCAN_SIZE * SCAN_SIZE), 1)

            raw_dndvi = nd_a - nd_b
            raw_dbsi = bs_a - bs_b
            d_ndvi = np.where(opt_valid, raw_dndvi, np.nan)
            d_bsi = np.where(opt_valid, raw_dbsi, np.nan)

            # Anti-shadow physics gate: real cleared earth / rubble / waste is BRIGHT in Red+SWIR, never darkened!
            # Sentinel-2 L2A PB04+ reflectance has +1000 offset (clear soil/rubble is typically >= 2200; shadows drop sharply).
            not_shadow_darkened = (br_a >= br_b * 0.96) & (br_a >= 1450.0) & (br_b >= 1200.0)

            veg_to_bare = (scl_b_int == 4) & (scl_a_int == 5)
            opt_flag = opt_valid & not_shadow_darkened & (
                ((raw_dndvi <= -0.22) & (raw_dbsi >= 0.12))
                | (veg_to_bare & (raw_dndvi <= -0.18) & (raw_dbsi >= 0.10))
                | ((raw_dndvi <= -0.32) & (raw_dbsi >= 0.08))
            )
            opt_s = np.clip((-raw_dndvi - 0.12) / 0.40, 0.0, 1.0) * 0.55 + np.clip((raw_dbsi - 0.06) / 0.26, 0.0, 1.0) * 0.45
            opt_strength = np.where(opt_flag, np.clip(opt_s, 0.25, 1.0), 0.0).astype(np.float32)

        # 4. Process Sentinel-1 SAR Radar (VV & VH in dB, 3x3 speckle-filtered — penetrates clouds!)
        # Clip strictly to Selangor/KL/Putrajaya land polygons so sea/ships at Port Klang never trigger false alerts!
        land_mask = (
            _rasterize_district_ids(SCAN_SIZE, SCAN_SIZE, norm_bbox[0], norm_bbox[2], norm_bbox[1], norm_bbox[3], self.districts) > 0
            if self.districts else np.ones(shape, dtype=bool)
        )
        opt_flag = opt_flag & land_mask

        sar_valid = np.zeros(shape, dtype=bool)
        d_vv = np.full(shape, np.nan, dtype=np.float32)
        d_vh = np.full(shape, np.nan, dtype=np.float32)
        sar_confirm = np.zeros(shape, dtype=bool)
        sar_strong = np.zeros(shape, dtype=bool)
        sar_strength = np.zeros(shape, dtype=np.float32)
        s1_orbit = None

        if all(arrays.get(k) is not None for k in ('s1_vv_bef', 's1_vv_aft', 's1_vh_bef', 's1_vh_aft')):
            vv_b, m_vb = arrays['s1_vv_bef']
            vv_a, m_va = arrays['s1_vv_aft']
            vh_b, m_hb = arrays['s1_vh_bef']
            vh_a, m_ha = arrays['s1_vh_aft']

            # Mask sea/water/tidal flats (low linear VV/VH backscatter) and clip strictly to Selangor/KL/Putrajaya land
            sar_valid = (
                land_mask & m_vb & m_va & m_hb & m_ha
                & (vv_b > 0.015) & (vv_a > 0.015) & (vh_b > 0.003) & (vh_a > 0.003)
            )
            # Exclude water pixels identified in either Sentinel-2 scene
            for scl_key in ('s2_scl_bef', 's2_scl_aft'):
                if arrays.get(scl_key) is not None:
                    s2_water = np.round(arrays[scl_key][0]).astype(np.int16) == 6
                    sar_valid = sar_valid & (~s2_water)

            vv_b_db = _boxcar_3x3(10.0 * np.log10(np.maximum(vv_b, 1e-5)))
            vv_a_db = _boxcar_3x3(10.0 * np.log10(np.maximum(vv_a, 1e-5)))
            vh_b_db = _boxcar_3x3(10.0 * np.log10(np.maximum(vh_b, 1e-5)))
            vh_a_db = _boxcar_3x3(10.0 * np.log10(np.maximum(vh_a, 1e-5)))

            raw_dvv = vv_a_db - vv_b_db
            raw_dvh = vh_a_db - vh_b_db
            d_vv = np.where(sar_valid, raw_dvv, np.nan)
            d_vh = np.where(sar_valid, raw_dvh, np.nan)

            # Radar confirmation threshold (>= 1.6 dB shift in VV or VH) + standalone cloud-piercing threshold (>= 3.8 dB)
            mag_db = np.maximum(np.abs(raw_dvv), np.abs(raw_dvh))
            sar_confirm = sar_valid & (mag_db >= 1.6)
            sar_strong = sar_valid & (mag_db >= 3.8) & (np.abs(raw_dvv) >= 2.8)
            sar_strength = np.where(sar_valid, np.clip((mag_db - 1.2) / 4.5, 0.0, 1.0), 0.0).astype(np.float32)
            s1_orbit = (s1_aft.get('properties') or {}).get('sat:orbit_state')

        # 5. Multi-Sensor Fusion Classification Grid:
        # 3 = Optical + Radar Confirmed (highest confidence!)
        # 2 = Optical Only (Sentinel-2 clear-sky change)
        # 1 = Radar-Only Under Clouds (Sentinel-1 strong disturbance where Sentinel-2 was cloud-blocked)
        class_grid = np.zeros(shape, dtype=np.uint8)
        both_mask = opt_flag & sar_confirm
        opt_only_mask = opt_flag & (~sar_confirm)
        radar_cloud_mask = (~opt_valid) & sar_strong

        class_grid[radar_cloud_mask] = 1
        class_grid[opt_only_mask] = 2
        class_grid[both_mask] = 3

        strength_grid = np.zeros(shape, dtype=np.float32)
        strength_grid[radar_cloud_mask] = sar_strength[radar_cloud_mask]
        strength_grid[opt_only_mask] = opt_strength[opt_only_mask]
        strength_grid[both_mask] = np.clip(0.60 * opt_strength[both_mask] + 0.40 * sar_strength[both_mask] + 0.12, 0.0, 1.0)

        # 6. Extract discrete candidate sites & sync raster overlay 1-to-1 (zero orphan unpinned dots!)
        raw_sites, filtered_class_grid, site_idx_grid = _extract_patches(
            class_grid, strength_grid, d_ndvi, d_bsi, d_vv, d_vh, norm_bbox
        )
        sites = []
        for idx, s in enumerate(raw_sites, start=1):
            lon, lat = s['coordinates']
            rv_m, rv_name, fh_sc, flood_risk = self._flood_context(lon, lat)
            rd_m, rd_name = self._nearest_road(lon, lat)
            dist_name = self._infer_district(lon, lat)
            geo_score = _compute_geo_suspect_score(s['area_ha'], s['tier_code'], rd_m, rv_m, s['delta_bsi'])

            # Build zoomed 10m Before/After visual chip bbox (~1.2 km box around patch centroid)
            pb = s['patch_bbox']
            pad = max(0.0045, max(pb[2] - pb[0], pb[3] - pb[1]) * 0.85)
            cx = 0.5 * (pb[0] + pb[2])
            cy = 0.5 * (pb[1] + pb[3])
            chip_bbox = [round(cx - pad, 5), round(cy - pad, 5), round(cx + pad, 5), round(cy + pad, 5)]

            # Plain-English physical interpretation (preserve exact ΔNDVI / ΔBSI / ΔVH casing!)
            notes = []
            if s['delta_ndvi'] is not None and s['delta_ndvi'] <= -0.20:
                notes.append(f"vegetation dropped sharply (ΔNDVI {s['delta_ndvi']:+.2f})")
            if s['delta_bsi'] is not None and s['delta_bsi'] >= 0.12:
                notes.append(f"bare earth/rubble emerged (ΔBSI {s['delta_bsi']:+.2f})")
            if s['delta_vh_db'] is not None and abs(s['delta_vh_db']) >= 1.6:
                notes.append(f"radar VH shifted {s['delta_vh_db']:+.1f} dB")
            elif s['delta_vv_db'] is not None and abs(s['delta_vv_db']) >= 1.6:
                notes.append(f"radar VV shifted {s['delta_vv_db']:+.1f} dB")
            if notes:
                joined = '; '.join(notes)
                summary_txt = joined[0].upper() + joined[1:] + '.'
            else:
                summary_txt = 'Multi-sensor surface disturbance detected.'

            sites.append({
                'site_id': f'{scan_key}-{idx}',
                'grid_idx': idx,
                'rank': idx,
                'district': dist_name,
                'tier_code': s['tier_code'],
                'confidence': s['confidence'],
                'score': s['score'],
                'geo_suspect_score': geo_score,
                'area_ha': s['area_ha'],
                'area_m2': s['area_m2'],
                'coordinates': [lon, lat],
                'patch_bbox': pb,
                'chip_bbox': chip_bbox,
                'delta_ndvi': s['delta_ndvi'],
                'delta_bsi': s['delta_bsi'],
                'delta_vv_db': s['delta_vv_db'],
                'delta_vh_db': s['delta_vh_db'],
                'nearest_road_m': rd_m,
                'nearest_road': rd_name,
                'nearest_river_m': rv_m,
                'nearest_river': rv_name,
                'flood_hotspot_score': fh_sc,
                'river_risk': flood_risk,
                'summary': summary_txt,
            })

        # Sort sites initially by Stage-1 geospatial suspect likelihood + multi-sensor confirmation
        sites.sort(key=lambda x: (x['geo_suspect_score'], x['tier_code'], x['score']), reverse=True)
        for new_rank, s in enumerate(sites, start=1):
            s['rank'] = new_rank

        # 7. Pre-render overlay PNGs using filtered_class_grid so map patches match clickable pins 1-to-1
        png_all = _render_change_png(filtered_class_grid, strength_grid, 'all')
        png_conf = _render_change_png(filtered_class_grid, strength_grid, 'confirmed')
        png_rad = _render_change_png(filtered_class_grid, strength_grid, 'radar')
        png_opt = _render_change_png(filtered_class_grid, strength_grid, 'optical')

        elapsed = round(time.perf_counter() - t0, 2)
        record = {
            'ready': True,
            'scan_key': scan_key,
            'zone_id': resolved_zone_id,
            'zone_name': zone_label,
            'bbox': norm_bbox,
            'months': months,
            'elapsed_s': elapsed,
            'scanned_myt': utc_now().astimezone(MYT).strftime('%d %b %Y, %H:%M MYT'),
            'saved_epoch': time.time(),
            'clear_land_pct': clear_land_pct,
            'sentinel2': {
                'available': bool(s2_bef and s2_aft),
                'before_id': s2_bef['id'] if s2_bef else None,
                'after_id': s2_aft['id'] if s2_aft else None,
                'before_date': _fmt_date(s2_bef['properties']['datetime']) if s2_bef else None,
                'after_date': _fmt_date(s2_aft['properties']['datetime']) if s2_aft else None,
                'before_cloud_pct': round(float(s2_bef['properties'].get('eo:cloud_cover', 0)), 1) if s2_bef else None,
                'after_cloud_pct': round(float(s2_aft['properties'].get('eo:cloud_cover', 0)), 1) if s2_aft else None,
                'mgrs_tile': (s2_aft['properties'].get('s2:mgrs_tile') if s2_aft else None),
            },
            'sentinel1': {
                'available': bool(s1_bef and s1_aft),
                'before_id': s1_bef['id'] if s1_bef else None,
                'after_id': s1_aft['id'] if s1_aft else None,
                'before_date': _fmt_date(s1_bef['properties']['datetime']) if s1_bef else None,
                'after_date': _fmt_date(s1_aft['properties']['datetime']) if s1_aft else None,
                'orbit': s1_orbit,
            },
            'counts': {
                'total': len(sites),
                'confirmed': sum(1 for s in sites if s['tier_code'] == 3),
                'optical_only': sum(1 for s in sites if s['tier_code'] == 2),
                'radar_under_clouds': sum(1 for s in sites if s['tier_code'] == 1),
            },
            'sites': sites,
            'caveat': (
                'Sentinel-2 (10m optical) + Sentinel-1 (10m SAR radar) detect newly cleared land, exposed soil/rubble, '
                'and surface piling (>= 0.20 ha). Field inspection or PBT permit checks are required to confirm whether '
                'a flagged site is unlicensed illegal dumping vs. approved construction or earthworks.'
            ),
        }

        with self.lock:
            self._scans[scan_key] = record
            self._grid_mem[scan_key] = (filtered_class_grid, site_idx_grid, strength_grid)
            self._pngs[(scan_key, 'all')] = png_all
            self._pngs[(scan_key, 'confirmed')] = png_conf
            self._pngs[(scan_key, 'radar')] = png_rad
            self._pngs[(scan_key, 'optical')] = png_opt
        self._save_disk_cache()
        return self._public_scan_payload(record)

    def _call_gemini_triage_batch(self, batch_items):
        """Run one batched multimodal Gemini Vision call over up to 6 Before/After 10m satellite site pairs."""
        api_key = (os.environ.get('GEMINI_API_KEY') or '').strip()
        if not api_key or not batch_items:
            return None, None
        configured = (os.environ.get('SELANGOR_VISION_MODEL') or '').strip()
        models = [configured] if configured else ['gemini-3.5-flash-lite', 'gemini-3.8-flash', 'gemini-2.5-flash']

        parts = [{'text': SAT_AI_TRIAGE_PROMPT}]
        for item in batch_items:
            s = item['site']
            if item['mode'] == 'radar_under_clouds':
                meta_txt = (
                    f"\n--- SITE {s['site_id']} [RADAR_UNDER_CLOUDS] ---\n"
                    f"District: {s['district']} | Area: {s['area_ha']} ha | Detection: {s['confidence']}\n"
                    f"Nearest road: {s.get('nearest_road_m')} m ({s.get('nearest_road')}) | "
                    f"Nearest river: {s.get('nearest_river_m')} m ({s.get('nearest_river')})\n"
                    f"Radar shift: dVV={s.get('delta_vv_db')} dB, dVH={s.get('delta_vh_db')} dB "
                    f"(Sentinel-2 AFTER optical was cloud-blocked — do NOT claim optical change!).\n"
                    f"Images below: (1) Sentinel-2 BEFORE optical context ({item['opt_bef_date']}), "
                    f"(2) Sentinel-1 SAR BEFORE ({item['sar_bef_date']}), (3) Sentinel-1 SAR AFTER ({item['sar_aft_date']}):"
                )
                parts.append({'text': meta_txt})
                if item.get('opt_bef_png'):
                    parts.append({'inline_data': {'mime_type': 'image/png', 'data': base64.b64encode(item['opt_bef_png']).decode('ascii')}})
                parts.append({'inline_data': {'mime_type': 'image/png', 'data': base64.b64encode(item['sar_bef_png']).decode('ascii')}})
                parts.append({'inline_data': {'mime_type': 'image/png', 'data': base64.b64encode(item['sar_aft_png']).decode('ascii')}})
            else:
                meta_txt = (
                    f"\n--- SITE {s['site_id']} [OPTICAL_CLEAR] ---\n"
                    f"District: {s['district']} | Area: {s['area_ha']} ha | Detection: {s['confidence']}\n"
                    f"Nearest road: {s.get('nearest_road_m')} m ({s.get('nearest_road')}) | "
                    f"Nearest river: {s.get('nearest_river_m')} m ({s.get('nearest_river')})\n"
                    f"Metrics: dNDVI={s.get('delta_ndvi')}, dBSI={s.get('delta_bsi')}, "
                    f"Radar dVV={s.get('delta_vv_db')} dB, dVH={s.get('delta_vh_db')} dB\n"
                    f"Images below: (1) Sentinel-2 BEFORE ({item['bef_date']}), (2) Sentinel-2 AFTER ({item['aft_date']}):"
                )
                parts.append({'text': meta_txt})
                parts.append({'inline_data': {'mime_type': 'image/png', 'data': base64.b64encode(item['bef_png']).decode('ascii')}})
                parts.append({'inline_data': {'mime_type': 'image/png', 'data': base64.b64encode(item['aft_png']).decode('ascii')}})

        payload = {
            'contents': [{'parts': parts}],
            'generationConfig': {'responseMimeType': 'application/json', 'temperature': 0.1},
        }
        encoded = json.dumps(payload).encode('utf-8')
        from gemini_rate_limit import note_rate_limited, wait_gemini_slot

        tried = set()
        idx = 0
        discovered = False
        while idx < len(models):
            model = models[idx]
            idx += 1
            if not model or model in tried:
                continue
            tried.add(model)
            if not wait_gemini_slot(model, priority=True):
                continue
            url = f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}'
            req = Request(url, data=encoded, headers={'Content-Type': 'application/json', 'Accept': 'application/json'})
            try:
                with urlopen(req, context=TLS, timeout=45) as resp:
                    body = json.loads(resp.read(512 * 1024))
                cparts = body.get('candidates', [{}])[0].get('content', {}).get('parts', [])
                raw = '\n'.join(str(p.get('text') or '') for p in cparts if isinstance(p, dict) and not p.get('thought')).strip()
                if raw.startswith('```'):
                    raw = raw.strip('`').lstrip('json').strip()
                parsed = json.loads(raw)
                res_list = parsed.get('results') if isinstance(parsed, dict) else (parsed if isinstance(parsed, list) else None)
                if isinstance(res_list, list):
                    return res_list, model
            except HTTPError as err:
                if err.code == 429:
                    note_rate_limited(model)
                elif err.code in (400, 404) and not discovered:
                    discovered = True
                    for cand in _discover_gemini_flash_models(api_key):
                        if cand not in tried and cand not in models:
                            models.append(cand)
            except Exception:
                continue
        return None, None

    def ai_triage(self, scan_key, *, force=False):
        """Run Stage-2 Gemini Vision AI review on real Before/After 10m satellite chips for a completed scan."""
        with self.lock:
            record = self._scans.get(scan_key)
        if record is None:
            return {'ready': False, 'error': 'Scan not found. Run a satellite scan first.'}

        if record.get('ai_triage') and not force:
            return self._public_scan_payload(record)

        sites = list(record.get('sites') or [])
        if not sites:
            return self._public_scan_payload(record)

        s2 = record.get('sentinel2') or {}
        s1 = record.get('sentinel1') or {}
        t0 = time.perf_counter()

        # Review ALL detected sites (up to 20) with Gemini Vision so zero unreviewed sites sneak above AI verdicts
        ordered_cands = sorted(
            sites,
            key=lambda s: (1 if s['tier_code'] >= 2 else 0, s.get('geo_suspect_score', 50), s.get('score', 50)),
            reverse=True,
        )[:20]

        # Fetch compact 192x192 images in parallel:
        # - Optical/Confirmed sites (tier_code >= 2): Sentinel-2 BEFORE + AFTER optical RGB
        # - Radar-Under-Clouds sites (tier_code == 1): NEVER send cloud-blocked S2 AFTER!
        #   Instead send S2 BEFORE (for land-use context) + Sentinel-1 SAR BEFORE & AFTER (which pierce clouds)!
        def _fetch_pair(site):
            cb = ','.join(str(x) for x in site['chip_bbox'])
            if site.get('tier_code') == 1 and s1.get('before_id') and s1.get('after_id'):
                opt_bef = None
                if s2.get('before_id'):
                    try:
                        b_url = f"{TITILER_BBOX_URL}/{cb}/192x192.png?{urlencode({'collection': 'sentinel-2-l2a', 'item': s2['before_id'], 'assets': 'visual'})}"
                        opt_bef = _http_get_bytes(b_url, timeout=22)
                    except Exception:
                        opt_bef = None
                return {
                    'site': site,
                    'mode': 'radar_under_clouds',
                    'opt_bef_png': opt_bef,
                    'opt_bef_date': s2.get('before_date') or 'Before',
                    'sar_bef_png': self.get_chip_png('sentinel-1-rtc', s1['before_id'], cb, kind='vv'),
                    'sar_aft_png': self.get_chip_png('sentinel-1-rtc', s1['after_id'], cb, kind='vv'),
                    'sar_bef_date': s1.get('before_date') or 'Before',
                    'sar_aft_date': s1.get('after_date') or 'After',
                }
            if s2.get('before_id') and s2.get('after_id'):
                b_url = f"{TITILER_BBOX_URL}/{cb}/192x192.png?{urlencode({'collection': 'sentinel-2-l2a', 'item': s2['before_id'], 'assets': 'visual'})}"
                a_url = f"{TITILER_BBOX_URL}/{cb}/192x192.png?{urlencode({'collection': 'sentinel-2-l2a', 'item': s2['after_id'], 'assets': 'visual'})}"
                return {
                    'site': site,
                    'mode': 'optical',
                    'bef_png': _http_get_bytes(b_url, timeout=22),
                    'aft_png': _http_get_bytes(a_url, timeout=22),
                    'bef_date': s2.get('before_date') or 'Before',
                    'aft_date': s2.get('after_date') or 'After',
                }
            if s1.get('before_id') and s1.get('after_id'):
                return {
                    'site': site,
                    'mode': 'radar_under_clouds',
                    'opt_bef_png': None,
                    'opt_bef_date': '',
                    'sar_bef_png': self.get_chip_png('sentinel-1-rtc', s1['before_id'], cb, kind='vv'),
                    'sar_aft_png': self.get_chip_png('sentinel-1-rtc', s1['after_id'], cb, kind='vv'),
                    'sar_bef_date': s1.get('before_date') or 'Before',
                    'sar_aft_date': s1.get('after_date') or 'After',
                }
            return None

        chip_items = []
        with ThreadPoolExecutor(max_workers=8) as pool:
            futs = [pool.submit(_fetch_pair, s) for s in ordered_cands]
            for fut in futs:
                try:
                    item = fut.result()
                    if item and (item.get('bef_png') or item.get('sar_bef_png')):
                        chip_items.append(item)
                except Exception:
                    continue

        ai_by_id = {}
        model_used = None
        # Batch 7 sites per Gemini Vision request (at most 3 requests for 20 sites -> 100% visual coverage!)
        for start in range(0, len(chip_items), 7):
            batch = chip_items[start:start + 7]
            res_list, used = self._call_gemini_triage_batch(batch)
            if used:
                model_used = used
            if res_list:
                for row in res_list:
                    if not isinstance(row, dict):
                        continue
                    sid = str(row.get('site_id') or '').strip()
                    verdict = str(row.get('verdict') or '').strip()
                    if verdict not in ('Top Suspect', 'Needs Check', 'Unlikely'):
                        vlow = verdict.lower()
                        verdict = 'Top Suspect' if 'suspect' in vlow or 'top' in vlow else ('Needs Check' if 'check' in vlow else 'Unlikely')
                    try:
                        sc_val = max(0, min(100, int(round(float(row.get('score', 50))))))
                    except (TypeError, ValueError):
                        sc_val = 50
                    ai_by_id[sid] = {
                        'ai_verdict': verdict,
                        'ai_score': sc_val,
                        'ai_category': ' '.join(str(row.get('category') or '').split())[:42] or verdict,
                        'ai_reason': ' '.join(str(row.get('reason') or '').split())[:160],
                        'ai_source': f'Gemini Vision ({used})' if used else 'Gemini Vision',
                    }

        # Apply verdicts to all sites (falling back cleanly to Stage-1 geospatial score for any unreviewed sites)
        for s in sites:
            info = ai_by_id.get(s['site_id'])
            if info:
                s.update(info)
            else:
                gs = int(s.get('geo_suspect_score', 45))
                if gs >= 74:
                    v, cat = 'Needs Check', 'Geospatial Priority'
                elif gs >= 55:
                    v, cat = 'Needs Check', 'Road/River Clearing'
                else:
                    v, cat = 'Unlikely', 'Low Dump Likelihood'
                s['ai_verdict'] = v
                s['ai_score'] = gs
                s['ai_category'] = cat
                s['ai_reason'] = (
                    f"Stage-1 geospatial score ({gs}/100): {s['area_ha']} ha, "
                    f"{s.get('nearest_road_m')} m to road, {s.get('nearest_river_m')} m to river."
                )
                s['ai_source'] = 'Stage-1 Geospatial Filter'

        # Re-rank sites: Gemini Vision reviewed first, then Top Suspect -> Needs Check -> Unlikely, then ai_score
        verdict_order = {'Top Suspect': 2, 'Needs Check': 1, 'Unlikely': 0}
        sites.sort(
            key=lambda s: (
                verdict_order.get(s.get('ai_verdict'), 0),
                1 if str(s.get('ai_source') or '').startswith('Gemini') else 0,
                s.get('ai_score', 0),
                s['tier_code'],
            ),
            reverse=True,
        )
        for new_rank, s in enumerate(sites, start=1):
            s['rank'] = new_rank

        # Build suspect-only overlay PNG synced 1-to-1 with non-Unlikely pins!
        suspect_gidxs = {s.get('grid_idx') for s in sites if s.get('ai_verdict') != 'Unlikely' and s.get('grid_idx')}
        with self.lock:
            gmem = self._grid_mem.get(scan_key)
            if gmem is not None:
                f_cls, s_idx, st_grid = gmem
                keep_mask = np.isin(s_idx, list(suspect_gidxs)) if suspect_gidxs else np.zeros_like(f_cls, dtype=bool)
                suspect_cls = np.where(keep_mask, f_cls, 0).astype(np.uint8)
                self._pngs[(scan_key, 'suspects')] = _render_change_png(suspect_cls, st_grid, 'all')

            record['sites'] = sites
            record['ai_triage'] = {
                'completed': True,
                'engine': f'Gemini Vision ({model_used})' if model_used else 'Stage-1 Geospatial Filter (GEMINI_API_KEY unavailable)',
                'vision_reviewed': len(ai_by_id),
                'elapsed_s': round(time.perf_counter() - t0, 2),
                'top_suspects': sum(1 for s in sites if s.get('ai_verdict') == 'Top Suspect'),
                'needs_check': sum(1 for s in sites if s.get('ai_verdict') == 'Needs Check'),
                'unlikely': sum(1 for s in sites if s.get('ai_verdict') == 'Unlikely'),
            }
        self._save_disk_cache()
        return self._public_scan_payload(record)

    def _public_scan_payload(self, record):
        scan_key = record['scan_key']
        s2 = record['sentinel2']
        s1 = record['sentinel1']
        features = []
        for s in record['sites']:
            color = '#f43f5e' if s['tier_code'] == 3 else ('#f59e0b' if s['tier_code'] == 2 else '#06b6d4')
            cb = ','.join(str(x) for x in s['chip_bbox'])
            s2_bef_url = (
                f"/full/api/sat-change/chip.png?col=sentinel-2-l2a&item={s2['before_id']}&bbox={cb}&kind=visual"
                if s2.get('before_id') else None
            )
            s2_aft_url = (
                f"/full/api/sat-change/chip.png?col=sentinel-2-l2a&item={s2['after_id']}&bbox={cb}&kind=visual"
                if s2.get('after_id') else None
            )
            s1_bef_url = (
                f"/full/api/sat-change/chip.png?col=sentinel-1-rtc&item={s1['before_id']}&bbox={cb}&kind=vv"
                if s1.get('before_id') else None
            )
            s1_aft_url = (
                f"/full/api/sat-change/chip.png?col=sentinel-1-rtc&item={s1['after_id']}&bbox={cb}&kind=vv"
                if s1.get('after_id') else None
            )
            features.append({
                'type': 'Feature',
                'id': s['site_id'],
                'geometry': {'type': 'Point', 'coordinates': s['coordinates']},
                'properties': {
                    **s,
                    'marker-color': color,
                    's2_before_img': s2_bef_url,
                    's2_after_img': s2_aft_url,
                    's1_before_img': s1_bef_url,
                    's1_after_img': s1_aft_url,
                    's2_before_date': s2.get('before_date'),
                    's2_after_date': s2.get('after_date'),
                    's1_before_date': s1.get('before_date'),
                    's1_after_date': s1.get('after_date'),
                },
            })

        return {
            **{k: v for k, v in record.items() if k != 'saved_epoch'},
            'overlay_url': f'/full/api/sat-change/overlay.png?key={scan_key}&mode=all',
            'geojson': {'type': 'FeatureCollection', 'features': features},
        }

    def get_overlay_png(self, scan_key, mode='all'):
        m = str(mode or 'all').strip().lower()
        if m not in ('all', 'confirmed', 'optical', 'radar', 'suspects'):
            m = 'all'
        with self.lock:
            png = self._pngs.get((scan_key, m))
            rec = self._scans.get(scan_key)
        if png is not None:
            return png
        if m == 'suspects':
            with self.lock:
                fallback = self._pngs.get((scan_key, 'all'))
            if fallback is not None:
                return fallback
        # If loaded from disk cache without in-memory PNGs, re-run scan cleanly once
        if rec is not None:
            self.scan(zone_id=rec.get('zone_id') if rec.get('zone_id') != 'custom' else None,
                      bbox=rec.get('bbox'), months=rec.get('months', 6), force=True)
            with self.lock:
                return self._pngs.get((scan_key, m)) or self._pngs.get((scan_key, 'all'))
        return None

    def get_chip_png(self, col, item_id, bbox_str, kind='visual'):
        """Proxy real 10m Sentinel-2 True-Colour RGB or Sentinel-1 SAR VV backscatter PNG chip for Before/After viewer."""
        if col not in ('sentinel-2-l2a', 'sentinel-1-rtc'):
            raise ValueError('Unsupported satellite collection.')
        if not item_id or len(item_id) > 120 or not all(ch.isalnum() or ch in '_-.' for ch in item_id):
            raise ValueError('Invalid satellite scene ID.')
        parts = [p.strip() for p in str(bbox_str or '').split(',')]
        if len(parts) != 4:
            raise ValueError('Provide 4 bbox coordinates.')
        norm = self._normalize_bbox([float(x) for x in parts])
        bstr = ','.join(f'{x:.5f}' for x in norm)

        ckey = (col, item_id, bstr, kind)
        with self.lock:
            cached = self._chip_cache.get(ckey)
            if cached:
                return cached

        if col == 'sentinel-2-l2a':
            params = {'collection': col, 'item': item_id, 'assets': 'visual'}
            url = f'{TITILER_BBOX_URL}/{bstr}/256x256.png?{urlencode(params)}'
            raw = _http_get_bytes(url, timeout=25)
        else:
            # Fetch Sentinel-1 RTC VV linear backscatter and render clean contrast-stretched dB grayscale PNG!
            arr, valid = _fetch_titiler_npy(col, item_id, norm, 224, {'assets': 'vv'})
            db = 10.0 * np.log10(np.maximum(arr, 1e-5))
            # Typical Sentinel-1 VV over Malaysia land: -18 dB (dark/water/smooth) to -2 dB (bright urban/rubble)
            norm_val = np.clip((db + 18.0) / 16.0, 0.0, 1.0)
            gray = (norm_val * 255.0).astype(np.uint8)
            h, w = gray.shape
            rgba = np.zeros((h, w, 4), dtype=np.uint8)
            rgba[:, :, 0] = gray
            rgba[:, :, 1] = np.clip(gray.astype(np.int16) + 10, 0, 255).astype(np.uint8)
            rgba[:, :, 2] = np.clip(gray.astype(np.int16) + 22, 0, 255).astype(np.uint8)
            rgba[:, :, 3] = np.where(valid, 255, 0).astype(np.uint8)
            raw = _encode_rgba_png_bytes(rgba)

        with self.lock:
            if len(self._chip_cache) > 120:
                self._chip_cache.clear()
            self._chip_cache[ckey] = raw
        return raw

    def api_summary(self, *, zone_id=None, months=6, run_ai=False):
        """Compact summary for Ask Hermes MCP tool."""
        res = self.scan(zone_id=zone_id or 'klang_port', months=months)
        if not res.get('ready'):
            return res
        if run_ai and not res.get('ai_triage'):
            res = self.ai_triage(res['scan_key'])
        return {
            'ready': True,
            'zone_name': res['zone_name'],
            'months': res['months'],
            'scanned_myt': res['scanned_myt'],
            'clear_land_pct': res['clear_land_pct'],
            'sentinel2': res['sentinel2'],
            'sentinel1': res['sentinel1'],
            'counts': res['counts'],
            'ai_triage': res.get('ai_triage'),
            'top_sites': [
                {
                    'rank': s['rank'],
                    'district': s['district'],
                    'confidence': s['confidence'],
                    'geo_suspect_score': s.get('geo_suspect_score'),
                    'ai_verdict': s.get('ai_verdict'),
                    'ai_score': s.get('ai_score'),
                    'ai_category': s.get('ai_category'),
                    'ai_reason': s.get('ai_reason'),
                    'area_ha': s['area_ha'],
                    'coordinates': s['coordinates'],
                    'delta_ndvi': s['delta_ndvi'],
                    'delta_bsi': s['delta_bsi'],
                    'delta_vv_db': s['delta_vv_db'],
                    'delta_vh_db': s['delta_vh_db'],
                    'nearest_road': f"{s['nearest_road_m']} m to {s['nearest_road']}" if s.get('nearest_road_m') is not None else 'N/A',
                    'nearest_river': f"{s['nearest_river_m']} m to {s['nearest_river']}" if s['nearest_river_m'] is not None else 'N/A',
                    'river_risk': s['river_risk'],
                    'summary': s['summary'],
                }
                for s in res['sites'][:10]
            ],
            'available_zones': [{'id': z['id'], 'name': z['name']} for z in SCAN_ZONES],
            'caveat': res['caveat'],
        }

    def snapshot(self):
        with self.lock:
            n_cached = len(self._scans)
        return {
            'ready': self.ready,
            'zones': len(SCAN_ZONES),
            'cached_scans': n_cached,
            'sensors': 'Sentinel-2 L2A (10m Optical) + Sentinel-1 RTC (10m SAR Radar)',
        }
