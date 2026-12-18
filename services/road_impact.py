"""Selangor Road & Critical Infrastructure Flood Exposure Engine.

Intersects active 30m DEM terrain flood / runoff footprints (Live Rain Runoff, Simulate Rain,
or 1-6h Flood Forecast) with cached OpenStreetMap Selangor highways, primary/secondary roads,
hospitals, Bomba fire stations, and PPS relief schools/halls.

Reports honest spatial exposure (Low / Moderate / High flood-zone exposure in km) plus full
affected highway corridors transitioning smoothly from green (clear) -> yellow -> orange -> red
near the flood zone, without overclaiming exact road water depth or forced road closures.
"""

from collections import defaultdict
import json
import math
from pathlib import Path
import threading

INFRA_PATH = Path(__file__).resolve().with_name('selangor_infra.json')

RISK_WEIGHT = {'Low': 1, 'Elevated': 2, 'High': 3, 'Critical': 4}

EXPOSURE_STYLES = {
    'High':     {'color': '#ef4444', 'rank': 3, 'label': 'High Exposure Core'},
    'Moderate': {'color': '#f97316', 'rank': 2, 'label': 'Moderate Exposure'},
    'Low':      {'color': '#facc15', 'rank': 1, 'label': 'Low Exposure Fringe'},
}

HW_PRIORITY = {'motorway': 4, 'trunk': 3, 'primary': 2, 'secondary': 1}


def _classify_exposure(risk_level, band):
    """Map (flood risk tier, DEM contour band 0..4) into an honest Low / Moderate / High exposure tier."""
    rw = RISK_WEIGHT.get(str(risk_level or 'Elevated'), 2)
    b = max(0, min(4, int(band)))
    # Low/Moderate rain (e.g. 20 mm/hr) stays Low/Moderate exposure; High Core requires High/Critical inner bands.
    if rw >= 4 and b >= 2:
        return 'High'
    if rw >= 3 and b >= 3:
        return 'High'
    if (rw >= 3 and b >= 1) or (rw == 2 and b >= 2):
        return 'Moderate'
    return 'Low'


def _point_in_ring(lon, lat, ring):
    inside = False
    n = len(ring) - 1
    for i in range(n):
        x1, y1 = ring[i]
        x2, y2 = ring[i + 1]
        if (y1 > lat) != (y2 > lat):
            x_int = x1 + (lat - y1) * (x2 - x1) / (y2 - y1)
            if lon < x_int:
                inside = not inside
    return inside


def _point_in_poly_with_holes(lon, lat, rings):
    if not rings or not _point_in_ring(lon, lat, rings[0]):
        return False
    for hole in rings[1:]:
        if _point_in_ring(lon, lat, hole):
            return False
    return True


def _extract_exposure_polygons(flood_fc, default_risk='Elevated'):
    """Convert GeoJSON flood polygons into bbox-indexed (exp_rank, tier, bbox, rings) sorted highest-first."""
    entries = []
    if not isinstance(flood_fc, dict):
        return entries

    for feat in flood_fc.get('features') or []:
        props = feat.get('properties') or {}
        kind = str(props.get('kind') or '').lower()
        if kind and kind != 'flood':
            continue
        geom = feat.get('geometry') or {}
        gtype = geom.get('type')
        if gtype == 'Polygon':
            polys = [geom.get('coordinates') or []]
        elif gtype == 'MultiPolygon':
            polys = geom.get('coordinates') or []
        else:
            continue

        feat_risk = str(props.get('risk_level') or '').strip()
        if not feat_risk:
            rl_str = str(props.get('Risk level') or '')
            for rk in ('Critical', 'High', 'Elevated', 'Low'):
                if rl_str.startswith(rk):
                    feat_risk = rk
                    break
        if not feat_risk:
            feat_risk = default_risk

        try:
            band = int(props.get('band')) if props.get('band') is not None else 1
        except (TypeError, ValueError):
            band = 1

        tier = _classify_exposure(feat_risk, band)
        rank = EXPOSURE_STYLES[tier]['rank']

        for rings in polys:
            if not rings or len(rings[0]) < 4:
                continue
            outer = rings[0]
            lons = [p[0] for p in outer]
            lats = [p[1] for p in outer]
            bbox = (min(lons), min(lats), max(lons), max(lats))
            entries.append((rank, tier, bbox, rings))

    entries.sort(key=lambda item: item[0], reverse=True)
    return entries


def _exposure_at_point(lon, lat, exp_polys):
    for _rank, tier, (x0, y0, x1, y1), rings in exp_polys:
        if x0 <= lon <= x1 and y0 <= lat <= y1:
            if _point_in_poly_with_holes(lon, lat, rings):
                return tier
    return None


def _sample_polyline(coords, max_step_km=0.18):
    pts = []
    for i in range(len(coords) - 1):
        lo1, la1 = coords[i]
        lo2, la2 = coords[i + 1]
        cos_l = max(0.2, math.cos(math.radians(0.5 * (la1 + la2))))
        seg_km = math.hypot((lo2 - lo1) * 111.32 * cos_l, (la2 - la1) * 110.57)
        steps = max(1, int(math.ceil(seg_km / max_step_km)))
        sub_km = seg_km / steps
        for s in range(steps):
            t0 = s / steps
            t1 = (s + 1) / steps
            tm = 0.5 * (t0 + t1)
            pts.append((
                lo1 + (lo2 - lo1) * tm,
                la1 + (la2 - la1) * tm,
                [lo1 + (lo2 - lo1) * t0, la1 + (la2 - la1) * t0],
                [lo1 + (lo2 - lo1) * t1, la1 + (la2 - la1) * t1],
                sub_km,
            ))
    return pts


class RoadImpactService:
    """Fast in-memory Selangor OSM road & critical facility flood-exposure analyzer."""

    def __init__(self, infra_path=INFRA_PATH):
        self.infra_path = Path(infra_path)
        self.lock = threading.Lock()
        self.ready = False
        self.source = 'OpenStreetMap contributors (ODbL)'
        self.built_at = None
        self.roads = []
        self.facilities = []
        self.counts = {'hospitals': 0, 'bomba': 0, 'shelters': 0, 'roads': 0}
        self._load()

    def _load(self):
        if not self.infra_path.is_file():
            return
        try:
            doc = json.loads(self.infra_path.read_text(encoding='utf-8'))
            self.roads = doc.get('roads') or []
            self.facilities = doc.get('facilities') or []
            self.counts = doc.get('counts') or self.counts
            self.source = doc.get('source') or self.source
            self.built_at = doc.get('built_at')
            self.ready = bool(self.roads or self.facilities)
        except Exception:
            self.ready = False

    def baseline_facilities_geojson(self, include_shelters=False):
        allowed = {'hospital', 'bomba'} | ({'shelter'} if include_shelters else set())
        feats = []
        for idx, f in enumerate(self.facilities):
            if f['type'] not in allowed:
                continue
            feats.append({
                'type': 'Feature',
                'id': f'infra-base-{idx}',
                'geometry': {'type': 'Point', 'coordinates': [f['lon'], f['lat']]},
                'properties': {
                    'kind': 'facility_base',
                    'ftype': f['type'],
                    'name': f['name'],
                    'district': f['district'],
                },
            })
        return {
            'ready': self.ready,
            'source': self.source,
            'counts': self.counts,
            'geojson': {'type': 'FeatureCollection', 'features': feats},
        }

    def evaluate_flood_geojson(self, flood_fc, *, source_mode='live', source_label='', default_risk='Elevated', max_depth_m=None):
        """Intersect flood/runoff polygons with Selangor's OSM roads & critical facilities."""
        if not self.ready:
            return {
                'ready': False,
                'error': 'Selangor OSM infrastructure cache (selangor_infra.json) is not loaded.',
                'geojson': {'type': 'FeatureCollection', 'features': []},
            }

        exp_polys = _extract_exposure_polygons(flood_fc, default_risk=default_risk)
        if not exp_polys:
            return {
                'ready': True,
                'source_mode': source_mode,
                'source_label': source_label,
                'note': 'Spatial flood-zone exposure estimate (30m Copernicus DEM + OSM). Does not model exact road depth or storm drains.',
                'summary': {
                    'exposed_km': 0.0,
                    'high_km': 0.0,
                    'moderate_km': 0.0,
                    'low_km': 0.0,
                    'affected_road_count': 0,
                    'elevated_bridges_clear': 0,
                    'hospitals_exposed': 0,
                    'bomba_exposed': 0,
                    'shelters_exposed': 0,
                },
                'affected_roads': [],
                'affected_facilities': [],
                'geojson': {'type': 'FeatureCollection', 'features': []},
            }

        g_x0 = min(b[0] for _, _, b, _ in exp_polys)
        g_y0 = min(b[1] for _, _, b, _ in exp_polys)
        g_x1 = max(b[2] for _, _, b, _ in exp_polys)
        g_y1 = max(b[3] for _, _, b, _ in exp_polys)

        exposed_km = 0.0
        high_km = 0.0
        mod_km = 0.0
        low_km = 0.0
        elevated_clear_count = 0

        road_agg = {}
        exposed_pts = []  # (lon, lat, road_name)
        exposed_by_highway = defaultdict(list)  # road_name -> [(lon, lat, rank)]
        features = []
        seg_id = 0

        for rd in self.roads:
            rx0, ry0, rx1, ry1 = rd['bbox']
            if rx1 < g_x0 or rx0 > g_x1 or ry1 < g_y0 or ry0 > g_y1:
                continue

            local_polys = [
                ep for ep in exp_polys
                if not (rx1 < ep[2][0] or rx0 > ep[2][2] or ry1 < ep[2][1] or ry0 > ep[2][3])
            ]
            if not local_polys:
                continue

            if rd.get('elev'):
                mid = rd['c'][len(rd['c']) // 2]
                if _exposure_at_point(mid[0], mid[1], local_polys) is not None:
                    elevated_clear_count += 1
                continue

            samples = _sample_polyline(rd['c'], max_step_km=0.18)
            cur_tier = None
            cur_coords = []
            cur_km = 0.0

            def _flush():
                nonlocal seg_id, exposed_km, high_km, mod_km, low_km
                if not cur_tier or len(cur_coords) < 2 or cur_km < 0.03:
                    return
                seg_id += 1
                st = EXPOSURE_STYLES[cur_tier]
                exposed_km += cur_km
                if cur_tier == 'High':
                    high_km += cur_km
                elif cur_tier == 'Moderate':
                    mod_km += cur_km
                else:
                    low_km += cur_km

                mid_c = cur_coords[len(cur_coords) // 2]
                exposed_pts.append((mid_c[0], mid_c[1], rd['name']))
                if HW_PRIORITY.get(rd['hw'], 0) >= 2:
                    exposed_by_highway[rd['name']].append((mid_c[0], mid_c[1], st['rank']))

                features.append({
                    'type': 'Feature',
                    'id': f'ri-road-{seg_id}',
                    'geometry': {'type': 'LineString', 'coordinates': cur_coords},
                    'properties': {
                        'kind': 'road',
                        'name': rd['name'],
                        'highway': rd['hw'],
                        'district': rd['district'],
                        'tier': cur_tier,
                        'tier_rank': st['rank'],
                        'color': st['color'],
                        'length_km': round(cur_km, 2),
                        'status_text': st['label'],
                    },
                })

                agg_key = (rd['name'], rd['district'])
                agg = road_agg.get(agg_key)
                if agg is None:
                    road_agg[agg_key] = {
                        'name': rd['name'],
                        'highway': rd['hw'],
                        'hw_prio': HW_PRIORITY.get(rd['hw'], 1),
                        'district': rd['district'],
                        'tier': cur_tier,
                        'tier_rank': st['rank'],
                        'color': st['color'],
                        'exposed_km': cur_km,
                        'high_km': cur_km if cur_tier == 'High' else 0.0,
                        'lon': round(mid_c[0], 5),
                        'lat': round(mid_c[1], 5),
                    }
                else:
                    agg['exposed_km'] += cur_km
                    if cur_tier == 'High':
                        agg['high_km'] += cur_km
                    if st['rank'] > agg['tier_rank']:
                        agg['tier'] = cur_tier
                        agg['tier_rank'] = st['rank']
                        agg['color'] = st['color']
                        agg['lon'] = round(mid_c[0], 5)
                        agg['lat'] = round(mid_c[1], 5)

            for mlon, mlat, p0, p1, sub_km in samples:
                tier = _exposure_at_point(mlon, mlat, local_polys)
                if tier == cur_tier:
                    if tier is not None:
                        if not cur_coords:
                            cur_coords = [p0, p1]
                        else:
                            cur_coords.append(p1)
                        cur_km += sub_km
                else:
                    _flush()
                    cur_tier = tier
                    if tier is not None:
                        cur_coords = [p0, p1]
                        cur_km = sub_km
                    else:
                        cur_coords = []
                        cur_km = 0.0
            _flush()

        # Pass 2: Full affected major highway corridor highlight (emerald green -> lime -> yellow -> orange approaching flood zone).
        corridor_feats = []
        if exposed_by_highway:
            top_hw_names = {
                r['name'] for r in sorted(
                    (v for v in road_agg.values() if v['hw_prio'] >= 2),
                    key=lambda r: (r['tier_rank'], r['hw_prio'], r['exposed_km']),
                    reverse=True,
                )[:10]
            }
            corr_id = 0
            for rd in self.roads:
                rname = rd['name']
                if rname not in top_hw_names or HW_PRIORITY.get(rd['hw'], 0) < 2:
                    continue
                flood_pts = exposed_by_highway.get(rname)
                if not flood_pts:
                    continue
                rx0, ry0, rx1, ry1 = rd['bbox']
                near_flood = any(
                    abs(fp[0] - 0.5 * (rx0 + rx1)) < 0.055 and abs(fp[1] - 0.5 * (ry0 + ry1)) < 0.055
                    for fp in flood_pts
                )
                if not near_flood:
                    corr_id += 1
                    mid = rd['c'][len(rd['c']) // 2]
                    cos_l = max(0.2, math.cos(math.radians(mid[1])))
                    min_dkm = min(
                        math.hypot((fp[0] - mid[0]) * 111.32 * cos_l, (fp[1] - mid[1]) * 110.57)
                        for fp in flood_pts
                    )
                    corridor_feats.append({
                        'type': 'Feature',
                        'id': f'ri-corr-{corr_id}',
                        'geometry': {'type': 'LineString', 'coordinates': rd['c']},
                        'properties': {
                            'kind': 'corridor',
                            'name': rname,
                            'highway': rd['hw'],
                            'district': rd['district'],
                            'zone': 'Clear',
                            'zone_rank': 0,
                            'color': '#22c55e',
                            'dist_km': round(min_dkm, 1),
                        },
                    })
                    continue

                samples = _sample_polyline(rd['c'], max_step_km=0.28)
                c_zone = None
                c_coords = []
                c_min_d = 99.0

                def _flush_corr():
                    nonlocal corr_id
                    if not c_zone or len(c_coords) < 2:
                        return
                    corr_id += 1
                    z_meta = {
                        'Near': ('#fb923c', 3),
                        'Approach': ('#facc15', 2),
                        'Transition': ('#84cc16', 1),
                        'Clear': ('#22c55e', 0),
                    }[c_zone]
                    corridor_feats.append({
                        'type': 'Feature',
                        'id': f'ri-corr-{corr_id}',
                        'geometry': {'type': 'LineString', 'coordinates': c_coords},
                        'properties': {
                            'kind': 'corridor',
                            'name': rname,
                            'highway': rd['hw'],
                            'district': rd['district'],
                            'zone': c_zone,
                            'zone_rank': z_meta[1],
                            'color': z_meta[0],
                            'dist_km': round(c_min_d, 1),
                        },
                    })

                for mlon, mlat, p0, p1, _sub_km in samples:
                    cos_l = max(0.2, math.cos(math.radians(mlat)))
                    dkm = min(
                        math.hypot((fp[0] - mlon) * 111.32 * cos_l, (fp[1] - mlat) * 110.57)
                        for fp in flood_pts
                    )
                    if dkm <= 0.65:
                        z = 'Near'
                    elif dkm <= 1.65:
                        z = 'Approach'
                    elif dkm <= 2.85:
                        z = 'Transition'
                    else:
                        z = 'Clear'
                    if z == c_zone:
                        if not c_coords:
                            c_coords = [p0, p1]
                        else:
                            c_coords.append(p1)
                        if dkm < c_min_d:
                            c_min_d = dkm
                    else:
                        _flush_corr()
                        c_zone = z
                        c_coords = [p0, p1]
                        c_min_d = dkm
                _flush_corr()

            corridor_feats.sort(key=lambda f: f['properties']['zone_rank'])
            if len(corridor_feats) > 950:
                corridor_feats = corridor_feats[-950:]

        # Evaluate critical facilities (Hospitals, Bomba, PPS schools/halls).
        pad_deg = 0.014
        affected_facilities = []
        hosp_n = 0
        bomba_n = 0
        shelter_n = 0

        for fidx, fac in enumerate(self.facilities):
            flon, flat = fac['lon'], fac['lat']
            if flon < g_x0 - pad_deg or flon > g_x1 + pad_deg or flat < g_y0 - pad_deg or flat > g_y1 + pad_deg:
                continue
            tier = _exposure_at_point(flon, flat, exp_polys)
            status = None
            status_rank = 0
            detail = ''
            if tier is not None:
                status = f'{tier} zone'
                status_rank = 2
                detail = f'Inside {tier.lower()} runoff exposure footprint'
            elif fac['type'] in ('hospital', 'bomba') and exposed_pts:
                cos_l = max(0.2, math.cos(math.radians(flat)))
                best_dkm = 99.0
                best_road = None
                for rlon, rlat, rname in exposed_pts:
                    dkm = math.hypot((rlon - flon) * 111.32 * cos_l, (rlat - flat) * 110.57)
                    if dkm < best_dkm:
                        best_dkm = dkm
                        best_road = rname
                if best_dkm <= 1.2:
                    status = 'Nearby (<1.2 km)'
                    status_rank = 1
                    detail = f'Near affected {best_road} ({best_dkm:.1f} km away)'

            if not status:
                continue

            if fac['type'] == 'hospital':
                hosp_n += 1
            elif fac['type'] == 'bomba':
                bomba_n += 1
            else:
                shelter_n += 1

            fcolor = '#ef4444' if status_rank == 2 else '#f59e0b'
            row = {
                'name': fac['name'],
                'type': fac['type'],
                'district': fac['district'],
                'status': status,
                'status_rank': status_rank,
                'detail': detail,
                'color': fcolor,
                'lon': flon,
                'lat': flat,
            }
            affected_facilities.append(row)
            features.append({
                'type': 'Feature',
                'id': f'ri-fac-{fidx}',
                'geometry': {'type': 'Point', 'coordinates': [flon, flat]},
                'properties': {
                    'kind': 'facility',
                    'ftype': fac['type'],
                    'name': fac['name'],
                    'district': fac['district'],
                    'status': status,
                    'detail': detail,
                    'color': fcolor,
                    'badge': '+' if fac['type'] == 'hospital' else ('B' if fac['type'] == 'bomba' else 'S'),
                },
            })

        top_roads = sorted(
            road_agg.values(),
            key=lambda r: (r['tier_rank'], r['hw_prio'], r['exposed_km']),
            reverse=True,
        )
        for r in top_roads:
            r['exposed_km'] = round(r['exposed_km'], 2)
            r['high_km'] = round(r['high_km'], 2)

        type_prio = {'hospital': 3, 'bomba': 2, 'shelter': 1}
        affected_facilities.sort(
            key=lambda f: (type_prio.get(f['type'], 0), f['status_rank']),
            reverse=True,
        )

        road_feats = [f for f in features if f['properties']['kind'] == 'road']
        fac_feats = [f for f in features if f['properties']['kind'] == 'facility']
        if len(road_feats) > 400:
            road_feats.sort(
                key=lambda f: (f['properties']['tier_rank'], HW_PRIORITY.get(f['properties']['highway'], 1), f['properties']['length_km']),
                reverse=True,
            )
            road_feats = road_feats[:400]
        road_feats.sort(key=lambda f: f['properties']['tier_rank'])

        return {
            'ready': True,
            'source_mode': source_mode,
            'source_label': source_label,
            'note': 'Spatial flood-zone exposure estimate (30m Copernicus DEM + OSM). Highlights affected highway stretches; does not claim exact road water depth or official road closure.',
            'summary': {
                'exposed_km': round(exposed_km, 2),
                'high_km': round(high_km, 2),
                'moderate_km': round(mod_km, 2),
                'low_km': round(low_km, 2),
                'affected_road_count': len(top_roads),
                'elevated_bridges_clear': elevated_clear_count,
                'hospitals_exposed': hosp_n,
                'bomba_exposed': bomba_n,
                'shelters_exposed': shelter_n,
            },
            'affected_roads': top_roads[:25],
            'affected_facilities': affected_facilities[:25],
            'geojson': {'type': 'FeatureCollection', 'features': corridor_feats + road_feats + fac_feats},
        }
