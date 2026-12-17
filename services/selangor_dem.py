"""Selangor 30-metre Digital Elevation Model (ESA Copernicus GLO-30) + Connected Terrain Flood-Spread Engine.

Downloads & crops the 3 free public ESA Copernicus GLO-30 Cloud-Optimized GeoTIFF tiles
covering Selangor, Kuala Lumpur, and Putrajaya (lon 100.76..102.00, lat 2.55..3.92) into a
compact local `selangor_dem.npz` grid (0.1 m vertical precision, ~30 m horizontal spacing),
then runs connected terrain-aware flood-fill + Marching Squares contour tracing in pure NumPy.
"""

from collections import deque
import math
from pathlib import Path
import ssl
import struct
from urllib.request import Request, urlopen
import zlib

import numpy as np


ROOT = Path(__file__).resolve().parent
DEM_CACHE_PATH = ROOT / 'selangor_dem.npz'
DEM_OVERLAY_PNG_PATH = ROOT / 'selangor_dem_overlay.png'
PROJECT_PATH = ROOT.parent / 'SelangorMonitoring.geolibre'

# Selangor + KL + Putrajaya bounding box with ~4.5 km border allowance (so Sungai Bernam isn't clipped).
BBOX_LON_MIN = 100.76
BBOX_LON_MAX = 102.00
BBOX_LAT_MIN = 2.55
BBOX_LAT_MAX = 3.92

COPERNICUS_TILES = (
    ('N02_00_E101_00', 2, 101),
    ('N03_00_E100_00', 3, 100),
    ('N03_00_E101_00', 3, 101),
)
COPERNICUS_URL = (
    'https://copernicus-dem-30m.s3.amazonaws.com/'
    'Copernicus_DSM_COG_10_{name}_DEM/Copernicus_DSM_COG_10_{name}_DEM.tif'
)


def _http_range(url, start, end, ctx):
    req = Request(url, headers={
        'Range': f'bytes={start}-{end}',
        'User-Agent': 'SelangorMonitoringDashboard/2.0 (Copernicus-GLO30-DEM)',
    })
    with urlopen(req, context=ctx, timeout=45) as resp:
        return resp.read()


def _parse_cog_ifd(hdr):
    """Parse primary IFD tags from a Cloud-Optimized GeoTIFF header."""
    bo = '<' if hdr[:2] == b'II' else '>'
    ver, ifd_off = struct.unpack_from(bo + 'HI', hdr, 2)
    if ver != 42:
        raise ValueError(f'Unsupported TIFF version: {ver}')
    n_ent = struct.unpack_from(bo + 'H', hdr, ifd_off)[0]
    type_sizes = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 12: 8}
    type_fmt = {1: 'B', 3: 'H', 4: 'I', 12: 'd'}
    tags = {}
    for i in range(n_ent):
        pos = ifd_off + 2 + i * 12
        tag, typ, cnt, val_off = struct.unpack_from(bo + 'HHII', hdr, pos)
        tsize = type_sizes.get(typ, 1)
        total_bytes = cnt * tsize
        fmt = type_fmt.get(typ)
        if not fmt:
            continue
        if total_bytes <= 4:
            vals = struct.unpack_from(bo + fmt * cnt, hdr, pos + 8)
        else:
            if val_off + total_bytes > len(hdr):
                continue
            vals = struct.unpack_from(bo + fmt * cnt, hdr, val_off)
        tags[tag] = vals[0] if cnt == 1 else vals
    return tags


def _decode_float32_tile(raw_compressed, tw, th, compression, predictor):
    """Decode a DEFLATE float32 GeoTIFF tile (supporting TIFF Floating-Point Predictor 3)."""
    buf = zlib.decompress(raw_compressed) if compression == 8 else raw_compressed
    if predictor == 3:
        # TIFF TechNote 3: horizontal byte differencing across MSB-to-LSB byte planes per scanline.
        arr = np.frombuffer(buf, dtype=np.uint8).reshape(th, tw * 4)
        undiff = np.cumsum(arr, axis=1, dtype=np.uint8)
        planes = undiff.reshape(th, 4, tw).transpose(0, 2, 1)
        return np.ascontiguousarray(planes).view('>f4').reshape(th, tw).astype(np.float32)
    return np.frombuffer(buf, dtype='<f4').reshape(th, tw).copy()


def download_and_build_selangor_dem(output_path=DEM_CACHE_PATH):
    """Fetch only the overlapping Copernicus GLO-30 COG tiles and save Selangor's 30m DEM (.npz)."""
    ctx = ssl.create_default_context()
    px_deg = 1.0 / 3600.0  # exact 1 arcsecond (~30.8 m)
    width = int(round((BBOX_LON_MAX - BBOX_LON_MIN) / px_deg))
    height = int(round((BBOX_LAT_MAX - BBOX_LAT_MIN) / px_deg))
    mosaic = np.full((height, width), np.nan, dtype=np.float32)

    for name, tile_lat, tile_lon in COPERNICUS_TILES:
        url = COPERNICUS_URL.format(name=name)
        hdr = _http_range(url, 0, 65535, ctx)
        tags = _parse_cog_ifd(hdr)
        w, h = int(tags[256]), int(tags[257])
        tw, th = int(tags[322]), int(tags[323])
        comp = int(tags.get(259, 1))
        pred = int(tags.get(317, 1))
        offsets = tags[324]
        counts = tags[325]
        scale_x, scale_y = float(tags[33550][0]), float(tags[33550][1])
        tie = tags[33922]  # (i, j, k, x, y, z)
        # Pixel center convention: tiepoint (0,0) -> (origin_lon, origin_lat)
        origin_lon = float(tie[3]) - float(tie[0]) * scale_x
        origin_lat = float(tie[4]) + float(tie[1]) * scale_y

        tiles_x = math.ceil(w / tw)
        tiles_y = math.ceil(h / th)

        for ty in range(tiles_y):
            r0 = ty * th
            r1 = min(h, r0 + th)
            t_lat_max = origin_lat - r0 * scale_y
            t_lat_min = origin_lat - r1 * scale_y
            if t_lat_max < BBOX_LAT_MIN or t_lat_min > BBOX_LAT_MAX:
                continue
            for tx in range(tiles_x):
                c0 = tx * tw
                c1 = min(w, c0 + tw)
                t_lon_min = origin_lon + c0 * scale_x
                t_lon_max = origin_lon + c1 * scale_x
                if t_lon_max < BBOX_LON_MIN or t_lon_min > BBOX_LON_MAX:
                    continue
                tidx = ty * tiles_x + tx
                off, cnt = int(offsets[tidx]), int(counts[tidx])
                if cnt <= 0:
                    continue
                raw = _http_range(url, off, off + cnt - 1, ctx)
                tile_arr = _decode_float32_tile(raw, tw, th, comp, pred)[:(r1 - r0), :(c1 - c0)]

                # Compute overlapping source & destination slices on exact 1-arcsecond grid.
                src_r0 = max(0, int(round((origin_lat - BBOX_LAT_MAX) / scale_y)) - r0)
                src_r1 = min(r1 - r0, int(round((origin_lat - BBOX_LAT_MIN) / scale_y)) - r0)
                src_c0 = max(0, int(round((BBOX_LON_MIN - origin_lon) / scale_x)) - c0)
                src_c1 = min(c1 - c0, int(round((BBOX_LON_MAX - origin_lon) / scale_x)) - c0)
                if src_r1 <= src_r0 or src_c1 <= src_c0:
                    continue

                dst_r0 = int(round((BBOX_LAT_MAX - (origin_lat - (r0 + src_r0) * scale_y)) / px_deg))
                dst_c0 = int(round(((origin_lon + (c0 + src_c0) * scale_x) - BBOX_LON_MIN) / px_deg))
                nh = min(src_r1 - src_r0, height - dst_r0)
                nw = min(src_c1 - src_c0, width - dst_c0)
                if nh <= 0 or nw <= 0 or dst_r0 < 0 or dst_c0 < 0:
                    continue
                mosaic[dst_r0:dst_r0 + nh, dst_c0:dst_c0 + nw] = tile_arr[src_r0:src_r0 + nh, src_c0:src_c0 + nw]

    # Replace any ocean/nodata NaNs (western Strait of Malacca outside tiles) with 0.0 m sea level.
    mosaic = np.where(np.isfinite(mosaic), mosaic, 0.0)
    # Store compactly as int16 decimetres (0.1 m vertical precision, range -3276.7..+3276.7 m).
    elev_dm = np.clip(np.round(mosaic * 10.0), -32000, 32000).astype(np.int16)
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out,
        elev_dm=elev_dm,
        lon_min=np.float64(BBOX_LON_MIN),
        lon_max=np.float64(BBOX_LON_MAX),
        lat_min=np.float64(BBOX_LAT_MIN),
        lat_max=np.float64(BBOX_LAT_MAX),
        px_deg=np.float64(px_deg),
        source=np.array('ESA Copernicus GLO-30 (30m DEM, EGM2008)'),
    )
    return out


# ---------------- Marching Squares Contour Tracing (Pure Python / NumPy) ----------------

def _chaikin_smooth(ring, iterations=1):
    """Smooth jagged grid stair-steps into natural terrain-following contour curves."""
    pts = list(ring[:-1]) if (len(ring) > 2 and ring[0] == ring[-1]) else list(ring)
    if len(pts) < 4:
        return ring
    for _ in range(iterations):
        nxt = []
        n = len(pts)
        for i in range(n):
            p0 = pts[i]
            p1 = pts[(i + 1) % n]
            nxt.append((0.75 * p0[0] + 0.25 * p1[0], 0.75 * p0[1] + 0.25 * p1[1]))
            nxt.append((0.25 * p0[0] + 0.75 * p1[0], 0.25 * p0[1] + 0.75 * p1[1]))
        pts = nxt
    pts.append(pts[0])
    return pts


def _rdp_simplify(pts, eps=0.00028):
    """Light Ramer-Douglas-Peucker simplification to keep GeoJSON payloads tiny & crisp."""
    if len(pts) <= 6:
        return pts
    closed = pts[0] == pts[-1]
    body = pts[:-1] if closed else pts
    # Simple iterative distance decimation preserving curvature
    out = [body[0]]
    e2 = eps * eps
    for p in body[1:]:
        dx = p[0] - out[-1][0]
        dy = p[1] - out[-1][1]
        if dx * dx + dy * dy >= e2:
            out.append(p)
    if len(out) < 3:
        return []
    out.append(out[0])
    return out


def _trace_mask_polygons(mask_bool, lon0, lat0, step_lon, step_lat, min_cells=3, max_rings=6):
    """Trace closed contour polygons from a 2D boolean mask using Marching Squares + smoothing."""
    # Pad with False border so every flooded region forms clean closed loops.
    padded = np.pad(mask_bool.astype(np.uint8), 1, mode='constant', constant_values=0)
    if int(padded.sum()) < min_cells:
        return []

    # 2x2 cell corners: tl(8), tr(4), br(2), bl(1)
    tl = padded[:-1, :-1]
    tr = padded[:-1, 1:]
    br = padded[1:, 1:]
    bl = padded[1:, :-1]
    case = (tl << 3) | (tr << 2) | (br << 1) | bl

    # Edge midpoints in doubled integer grid coordinates (2*c, 2*r) for exact hashing.
    # Top=(2c+1, 2r), Right=(2c+2, 2r+1), Bottom=(2c+1, 2r+2), Left=(2c, 2r+1)
    # Segments oriented so inside(1) is to the left of each directed edge.
    seg_table = {
        1: ((3, 2),),
        2: ((2, 1),),
        3: ((3, 1),),
        4: ((1, 0),),
        5: ((3, 0), (1, 2)),
        6: ((2, 0),),
        7: ((3, 0),),
        8: ((0, 3),),
        9: ((0, 2),),
        10: ((0, 1), (2, 3)),
        11: ((0, 1),),
        12: ((1, 3),),
        13: ((1, 2),),
        14: ((2, 3),),
    }

    adj = {}
    rs, cs = np.nonzero((case > 0) & (case < 15))
    for r, c in zip(rs.tolist(), cs.tolist()):
        code = int(case[r, c])
        pts = (
            (2 * c + 1, 2 * r),      # 0: top
            (2 * c + 2, 2 * r + 1),  # 1: right
            (2 * c + 1, 2 * r + 2),  # 2: bottom
            (2 * c, 2 * r + 1),      # 3: left
        )
        for e0, e1 in seg_table[code]:
            p0, p1 = pts[e0], pts[e1]
            adj.setdefault(p0, []).append(p1)

    visited = set()
    rings = []
    for start in list(adj.keys()):
        for nxt in adj[start]:
            if (start, nxt) in visited:
                continue
            loop = [start]
            cur_a, cur_b = start, nxt
            while True:
                visited.add((cur_a, cur_b))
                loop.append(cur_b)
                if cur_b == start or len(loop) > 8000:
                    break
                candidates = adj.get(cur_b)
                if not candidates:
                    break
                chosen = None
                for cand in candidates:
                    if (cur_b, cand) not in visited:
                        chosen = cand
                        break
                if chosen is None:
                    break
                cur_a, cur_b = cur_b, chosen
            if len(loop) >= 6 and loop[0] == loop[-1]:
                # Convert doubled padded grid coords back to (lon, lat).
                geo = [
                    (lon0 + (px / 2.0 - 1.0) * step_lon, lat0 - (py / 2.0 - 1.0) * step_lat)
                    for px, py in loop
                ]
                # Keep only outer rings (positive signed area in grid coords = CCW in lon/lat? Check area magnitude).
                area2 = 0.0
                for i in range(len(geo) - 1):
                    area2 += geo[i][0] * geo[i + 1][1] - geo[i + 1][0] * geo[i][1]
                # Filter out tiny 1-2 pixel specks (< ~0.008 km^2)
                # Filter out tiny 1-pixel specks (< ~0.01 km^2)
                if abs(area2) * 0.5 * 111.32 * 110.57 < 0.01:
                    continue
                smoothed = _chaikin_smooth(geo, iterations=1)
                simp = _rdp_simplify(smoothed, eps=0.00055)
                if len(simp) >= 4:
                    rings.append((abs(area2), [[round(x, 5), round(y, 5)] for x, y in simp]))

    rings.sort(key=lambda it: it[0], reverse=True)
    return [r[1] for r in rings[:max_rings]]


def _ring_signed_area(ring):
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


def rings_to_geojson_geometry(rings):
    """Convert _trace_mask_polygons rings into RFC 7946 Polygon/MultiPolygon with dry holes properly cut out."""
    outers = []
    holes = []
    for r in rings:
        if len(r) < 4:
            continue
        area = _ring_signed_area(r)
        if area < 0:
            outers.append([list(reversed(r))])
        elif area > 0:
            holes.append(list(reversed(r)))
    if not outers:
        return None
    outers.sort(key=lambda poly: abs(_ring_signed_area(poly[0])))
    for h in holes:
        pt = h[0]
        for poly in outers:
            if _point_in_ring(pt, poly[0]):
                poly.append(h)
                break
    if len(outers) == 1:
        return {'type': 'Polygon', 'coordinates': outers[0]}
    return {'type': 'MultiPolygon', 'coordinates': outers}


class SelangorDEM:
    """Fast local 30m Copernicus GLO-30 DEM loader & connected terrain flood-spread engine."""

    def __init__(self, path=DEM_CACHE_PATH):
        self.path = Path(path)
        self.ready = False
        self.elev_dm = None
        self.lon_min = BBOX_LON_MIN
        self.lon_max = BBOX_LON_MAX
        self.lat_min = BBOX_LAT_MIN
        self.lat_max = BBOX_LAT_MAX
        self.px_deg = 1.0 / 3600.0
        self.height = 0
        self.width = 0
        self.source = 'Unavailable'
        self._load()

    def _load(self):
        if not self.path.is_file():
            return
        try:
            z = np.load(self.path, allow_pickle=False)
            self.elev_dm = z['elev_dm']
            self.lon_min = float(z['lon_min'])
            self.lon_max = float(z['lon_max'])
            self.lat_min = float(z['lat_min'])
            self.lat_max = float(z['lat_max'])
            self.px_deg = float(z['px_deg'])
            self.height, self.width = self.elev_dm.shape
            self.source = str(z['source']) if 'source' in z else 'ESA Copernicus GLO-30 (30m DEM)'
            self.ready = True
        except Exception:
            self.ready = False

    def _coords_to_rc(self, lon, lat):
        c = (lon - self.lon_min) / self.px_deg
        r = (self.lat_max - lat) / self.px_deg
        return r, c

    def elevation_at(self, lon, lat):
        """Bilinearly interpolated elevation (metres above EGM2008 sea level) at (lon, lat)."""
        if not self.ready:
            return None
        r, c = self._coords_to_rc(lon, lat)
        if r < 0 or c < 0 or r >= self.height - 1 or c >= self.width - 1:
            return None
        r0, c0 = int(r), int(c)
        dr, dc = r - r0, c - c0
        e00 = float(self.elev_dm[r0, c0]) * 0.1
        e01 = float(self.elev_dm[r0, c0 + 1]) * 0.1
        e10 = float(self.elev_dm[r0 + 1, c0]) * 0.1
        e11 = float(self.elev_dm[r0 + 1, c0 + 1]) * 0.1
        val = (
            e00 * (1 - dr) * (1 - dc)
            + e01 * (1 - dr) * dc
            + e10 * dr * (1 - dc)
            + e11 * dr * dc
        )
        return round(val, 2)

    def _bare_earth_subgrid(self, r_start, r_end, c_start, c_end, stride=2):
        """Extract local DEM window with 3x3 + 5x5 bare-earth rooftop/canopy suppression."""
        sub_raw = self.elev_dm[r_start:r_end:stride, c_start:c_end:stride].astype(np.float32) * 0.1
        sh, sw = sub_raw.shape
        if sh < 5 or sw < 5:
            return None, None
        pad_e = np.pad(sub_raw, 1, mode='edge')
        min3 = np.minimum.reduce([
            pad_e[0:sh, 0:sw], pad_e[0:sh, 1:sw + 1], pad_e[0:sh, 2:sw + 2],
            pad_e[1:sh + 1, 0:sw], pad_e[1:sh + 1, 1:sw + 1], pad_e[1:sh + 1, 2:sw + 2],
            pad_e[2:sh + 2, 0:sw], pad_e[2:sh + 2, 1:sw + 1], pad_e[2:sh + 2, 2:sw + 2],
        ])
        pad_m = np.pad(min3, 1, mode='edge')
        min5 = np.minimum.reduce([
            pad_m[0:sh, 0:sw], pad_m[0:sh, 1:sw + 1], pad_m[0:sh, 2:sw + 2],
            pad_m[1:sh + 1, 0:sw], pad_m[1:sh + 1, 1:sw + 1], pad_m[1:sh + 1, 2:sw + 2],
            pad_m[2:sh + 2, 0:sw], pad_m[2:sh + 2, 1:sw + 1], pad_m[2:sh + 2, 2:sw + 2],
        ])
        sub = 0.40 * sub_raw + 0.35 * min3 + 0.25 * min5
        return sub_raw, sub

    @staticmethod
    def _route_downhill(sub, start_r, start_c, max_steps=32):
        """Trace D8 steepest-descent runoff path from a clicked spot down to the local valley/channel."""
        sh, sw = sub.shape
        cr, cc = start_r, start_c
        path = [(cr, cc)]
        visited = {(cr, cc)}
        for _ in range(max_steps):
            best_val = float(sub[cr, cc])
            best_rc = None
            for dr in (-1, 0, 1):
                nr = cr + dr
                if nr < 1 or nr >= sh - 1:
                    continue
                for dc in (-1, 0, 1):
                    if dr == 0 and dc == 0:
                        continue
                    nc = cc + dc
                    if nc < 1 or nc >= sw - 1 or (nr, nc) in visited:
                        continue
                    v = float(sub[nr, nc])
                    if v < best_val - 0.05:
                        best_val = v
                        best_rc = (nr, nc)
            if best_rc is None:
                # Check 2-cell lookahead to cross tiny flat road embankments into nearby lower valley.
                for dr in range(-2, 3):
                    nr = cr + dr
                    if nr < 1 or nr >= sh - 1:
                        continue
                    for dc in range(-2, 3):
                        nc = cc + dc
                        if nc < 1 or nc >= sw - 1 or (nr, nc) in visited:
                            continue
                        v = float(sub[nr, nc])
                        if v < best_val - 0.35:
                            best_val = v
                            best_rc = (nr, nc)
            if best_rc is None:
                break
            cr, cc = best_rc
            visited.add((cr, cc))
            path.append((cr, cc))
        return cr, cc, path

    def terrain_spread_bands(self, lon, lat, *, risk_level, excess_m, max_radius_km,
                             coastal=False, river_angle=None, route_downhill=False):
        """Compute realistic terrain-following connected flood contours on 30m Copernicus DEM.

        Uses D8 downhill flow routing (when route_downhill=True for rainfall drops on hills) so
        runoff pools in real low-lying valleys/basins instead of creating cookie-cutter ovals,
        combined with physically calibrated hydraulic depth & friction slope attenuation.
        """
        if not self.ready:
            return None
        r_f, c_f = self._coords_to_rc(lon, lat)
        if r_f < 4 or c_f < 4 or r_f >= self.height - 4 or c_f >= self.width - 4:
            return None

        stride = 2
        step_deg = self.px_deg * stride
        step_km_y = step_deg * 110.57
        step_km_x = step_deg * 111.32 * max(0.2, math.cos(math.radians(lat)))

        pad_km = max_radius_km + (1.6 if route_downhill else 0.5)
        half_cells = int(math.ceil(pad_km / min(step_km_x, step_km_y))) + 3
        half_px = half_cells * stride
        rc_c = int(round(r_f))
        cc_c = int(round(c_f))

        r_start = (max(0, rc_c - half_px) // stride) * stride
        r_end = min(self.height, rc_c + half_px + stride)
        c_start = (max(0, cc_c - half_px) // stride) * stride
        c_end = min(self.width, cc_c + half_px + stride)

        sub_raw, sub = self._bare_earth_subgrid(r_start, r_end, c_start, c_end, stride=stride)
        if sub is None:
            return None
        sh, sw = sub.shape
        gr = min(sh - 1, max(0, (rc_c - r_start) // stride))
        gc = min(sw - 1, max(0, (cc_c - c_start) // stride))
        click_elev = float(sub_raw[gr, gc])

        flow_coords = []
        if route_downhill:
            # Route rainfall downhill from clicked hill/slope into the true receiving valley/channel!
            sr, sc, path_rc = self._route_downhill(sub, gr, gc, max_steps=28)
            lon0 = self.lon_min + c_start * self.px_deg
            lat0 = self.lat_max - r_start * self.px_deg
            if len(path_rc) >= 3:
                flow_coords = [[round(lon0 + pc * step_deg, 5), round(lat0 - pr * step_deg, 5)] for pr, pc in path_rc]
        else:
            # River gauge: snap to lowest channel pixel within ~180 m (3 cells).
            r_lo, r_hi = max(0, gr - 3), min(sh, gr + 4)
            c_lo, c_hi = max(0, gc - 3), min(sw, gc + 4)
            patch = sub[r_lo:r_hi, c_lo:c_hi]
            min_idx = int(np.argmin(patch))
            sr = r_lo + min_idx // patch.shape[1]
            sc = c_lo + min_idx % patch.shape[1]
            lon0 = self.lon_min + c_start * self.px_deg
            lat0 = self.lat_max - r_start * self.px_deg

        # Use 25th percentile of 5x5 patch around valley seed so a single deep mining pond/retention lake
        # pixel doesn't trap water underground below the surrounding residential valley floor!
        vpatch = sub[max(0, sr - 2):min(sh, sr + 3), max(0, sc - 2):min(sw, sc + 3)]
        channel_elev = max(0.4, float(np.percentile(vpatch, 25)))

        # Physically realistic flood depth above local valley/channel (0.6m..3.0m).
        base_head = {'Critical': 1.85, 'High': 1.35, 'Elevated': 0.95, 'Low': 0.55}.get(risk_level, 0.80)
        head_m = min(3.10, base_head + max(0.0, float(excess_m)) * 0.70)
        if coastal or channel_elev <= 5.0:
            head_m = min(2.25, head_m * 0.80)

        # Anisotropic distance from valley seed (km).
        yy, xx = np.mgrid[0:sh, 0:sw]
        dy_km = (sr - yy) * step_km_y
        dx_km = (xx - sc) * step_km_x
        if river_angle is not None:
            ca, sa = math.cos(river_angle), math.sin(river_angle)
            along = dx_km * ca + dy_km * sa
            across = -dx_km * sa + dy_km * ca
            eff_dist = np.sqrt((along / 1.38) ** 2 + (across / 0.85) ** 2)
        else:
            eff_dist = np.sqrt(dx_km ** 2 + dy_km ** 2)

        # Continuous hydraulic friction drop: water surface falls with distance so spread stops naturally
        # against subtle terrain rises instead of slamming into a circular cookie-cutter boundary!
        u = eff_dist / max(0.8, max_radius_km)
        decay = np.exp(-2.65 * (u ** 2))
        friction_drop = head_m * (0.45 * u + 0.55 * (u ** 2))
        local_wse = channel_elev + np.maximum(0.0, head_m - friction_drop)
        # Prevent flooding ground way below valley seed if terrain drops off a distant cliff (> 4m lower).
        relief_guard = (sub >= channel_elev - 4.0)
        raw_depth = local_wse - sub

        on_land = (sub_raw > 0.25) | (eff_dist <= 0.35)
        passable = on_land & relief_guard & (raw_depth > 0.05) & (eff_dist <= max_radius_km * 1.15)
        passable[max(0, sr - 1):min(sh, sr + 2), max(0, sc - 1):min(sw, sc + 2)] = True

        connected = np.zeros((sh, sw), dtype=bool)
        q = deque([(sr, sc)])
        connected[sr, sc] = True
        p_list = passable.tolist()
        c_list = connected.tolist()
        while q:
            cr, cc = q.popleft()
            for dr in (-1, 0, 1):
                nr = cr + dr
                if nr < 0 or nr >= sh:
                    continue
                for dc in (-1, 0, 1):
                    if dr == 0 and dc == 0:
                        continue
                    nc = cc + dc
                    if 0 <= nc < sw and not c_list[nr][nc] and p_list[nr][nc]:
                        c_list[nr][nc] = True
                        q.append((nr, nc))
        connected = np.asarray(c_list, dtype=bool)

        depth_norm = np.clip(raw_depth / max(0.5, head_m), 0.0, 1.0)
        intensity = np.where(connected, 0.65 * depth_norm + 0.35 * decay, 0.0).astype(np.float32)
        pad_i = np.pad(intensity, 1, mode='constant', constant_values=0.0)
        intensity = (
            pad_i[0:sh, 0:sw] + 2 * pad_i[0:sh, 1:sw + 1] + pad_i[0:sh, 2:sw + 2]
            + 2 * pad_i[1:sh + 1, 0:sw] + 4 * pad_i[1:sh + 1, 1:sw + 1] + 2 * pad_i[1:sh + 1, 2:sw + 2]
            + pad_i[2:sh + 2, 0:sw] + 2 * pad_i[2:sh + 2, 1:sw + 1] + pad_i[2:sh + 2, 2:sw + 2]
        ) / 16.0

        thresholds = (0.14, 0.30, 0.48, 0.66, 0.80) if risk_level != 'Low' else (0.20, 0.44, 0.68)
        bands = []
        for idx, th in enumerate(thresholds):
            rings = _trace_mask_polygons(intensity >= th, lon0, lat0, step_deg, step_deg)
            if rings:
                bands.append((idx, th, rings))

        area_km2 = round(float(connected.sum()) * step_km_x * step_km_y, 2)
        return {
            'ground_elev_m': round(click_elev, 1),
            'valley_elev_m': round(channel_elev, 1),
            'valley_coords': [round(lon0 + sc * step_deg, 5), round(lat0 - sr * step_deg, 5)],
            'flow_path': flow_coords,
            'max_depth_m': round(head_m, 2),
            'flooded_area_km2': area_km2,
            'bands': bands,
        }

    def multi_point_terrain_spread(self, sources):
        """Simulate multiple interacting rainfall spots on ONE shared 30m DEM terrain grid.

        Each source dict has: lon, lat, risk_level, excess_m, max_radius_km, coastal, river_angle.
        Sources draining into overlapping valleys combine hydraulic head (water piles deeper & merges!).
        """
        if not self.ready or not sources:
            return None

        stride = 2
        step_deg = self.px_deg * stride
        mean_lat = sum(s['lat'] for s in sources) / len(sources)
        step_km_y = step_deg * 110.57
        step_km_x = step_deg * 111.32 * max(0.2, math.cos(math.radians(mean_lat)))

        # Compute bounding box encompassing all placed points + their hydraulic reach.
        max_pad_km = max(s['max_radius_km'] for s in sources) + 1.8
        pad_lat = max_pad_km / 110.57
        pad_lon = max_pad_km / (111.32 * max(0.2, math.cos(math.radians(mean_lat))))
        min_lon = max(self.lon_min, min(s['lon'] for s in sources) - pad_lon)
        max_lon = min(self.lon_max, max(s['lon'] for s in sources) + pad_lon)
        min_lat = max(self.lat_min, min(s['lat'] for s in sources) - pad_lat)
        max_lat = min(self.lat_max, max(s['lat'] for s in sources) + pad_lat)

        r_start = max(0, int(round((self.lat_max - max_lat) / self.px_deg)))
        r_end = min(self.height, int(round((self.lat_max - min_lat) / self.px_deg)))
        c_start = max(0, int(round((min_lon - self.lon_min) / self.px_deg)))
        c_end = min(self.width, int(round((max_lon - self.lon_min) / self.px_deg)))

        # Keep high resolution up to 1.2M cells; use stride 3 only for very wide state-spanning multi-spots.
        if (r_end - r_start) * (c_end - c_start) > 1_200_000:
            stride = 3
            step_deg = self.px_deg * stride
            step_km_y = step_deg * 110.57
            step_km_x = step_deg * 111.32 * max(0.2, math.cos(math.radians(mean_lat)))

        # Snap subgrid origin to a multiple of stride so slider/threshold changes never flip DEM parity.
        r_start = (r_start // stride) * stride
        c_start = (c_start // stride) * stride

        sub_raw, sub = self._bare_earth_subgrid(r_start, r_end, c_start, c_end, stride=stride)
        if sub is None:
            return None
        sh, sw = sub.shape
        lon0 = self.lon_min + c_start * self.px_deg
        lat0 = self.lat_max - r_start * self.px_deg
        yy, xx = np.mgrid[0:sh, 0:sw]

        combined_depth = np.zeros((sh, sw), dtype=np.float32)
        combined_intensity = np.zeros((sh, sw), dtype=np.float32)
        combined_connected = np.zeros((sh, sw), dtype=bool)
        spot_results = []
        flow_paths = []
        merged_count = 0

        for src in sources:
            r_f, c_f = self._coords_to_rc(src['lon'], src['lat'])
            gr = min(sh - 1, max(0, (int(round(r_f)) - r_start) // stride))
            gc = min(sw - 1, max(0, (int(round(c_f)) - c_start) // stride))
            click_elev = float(sub_raw[gr, gc])

            sr, sc, path_rc = self._route_downhill(sub, gr, gc, max_steps=28)
            vpatch = sub[max(0, sr - 2):min(sh, sr + 3), max(0, sc - 2):min(sw, sc + 3)]
            channel_elev = max(0.4, float(np.percentile(vpatch, 25)))
            if len(path_rc) >= 3:
                flow_paths.append([[round(lon0 + pc * step_deg, 5), round(lat0 - pr * step_deg, 5)] for pr, pc in path_rc])

            base_head = {'Critical': 1.85, 'High': 1.35, 'Elevated': 0.78, 'Low': 0.38}.get(src['risk_level'], 0.78)
            head_m = min(3.10, base_head + max(0.0, float(src['excess_m'])) * 0.70)
            if src.get('coastal') or channel_elev <= 5.0:
                head_m = min(2.25, head_m * 0.80)

            dy_km = (sr - yy) * step_km_y
            dx_km = (xx - sc) * step_km_x
            ang = src.get('river_angle')
            if ang is not None:
                ca, sa = math.cos(ang), math.sin(ang)
                along = dx_km * ca + dy_km * sa
                across = -dx_km * sa + dy_km * ca
                eff_dist = np.sqrt((along / 1.38) ** 2 + (across / 0.85) ** 2)
            else:
                eff_dist = np.sqrt(dx_km ** 2 + dy_km ** 2)

            max_r = max(0.9, float(src['max_radius_km']))
            u = eff_dist / max_r
            decay = np.exp(-2.65 * (u ** 2))
            friction_drop = head_m * (0.45 * u + 0.55 * (u ** 2))
            local_wse = channel_elev + np.maximum(0.0, head_m - friction_drop)
            raw_depth = local_wse - sub

            # Ensure the immediate valley sink (3x3 cells) always has positive depth so dense urban spots
            # like Brickfields / KL Sentral always render a visible terrain-hugging pool.
            r0s, r1s = max(0, sr - 1), min(sh, sr + 2)
            c0s, c1s = max(0, sc - 1), min(sw, sc + 2)
            raw_depth[r0s:r1s, c0s:c1s] = np.maximum(raw_depth[r0s:r1s, c0s:c1s], head_m * 0.65)
            on_land = (sub_raw > 0.25) | (eff_dist <= 0.35)
            passable = on_land & (sub >= channel_elev - 4.0) & (raw_depth > 0.05) & (eff_dist <= max_r * 1.15)
            passable[r0s:r1s, c0s:c1s] = True

            connected = np.zeros((sh, sw), dtype=bool)
            q = deque([(sr, sc)])
            connected[sr, sc] = True
            p_list = passable.tolist()
            c_list = connected.tolist()
            while q:
                cr, cc = q.popleft()
                for dr in (-1, 0, 1):
                    nr = cr + dr
                    if nr < 0 or nr >= sh:
                        continue
                    for dc in (-1, 0, 1):
                        if dr == 0 and dc == 0:
                            continue
                        nc = cc + dc
                        if 0 <= nc < sw and not c_list[nr][nc] and p_list[nr][nc]:
                            c_list[nr][nc] = True
                            q.append((nr, nc))
            connected = np.asarray(c_list, dtype=bool)

            # Check physical overlap / merging with previously placed rain spots!
            overlap_cells = int((connected & combined_connected).sum())
            if overlap_cells >= 4:
                merged_count += 1

            pos_depth = np.where(connected, np.maximum(0.0, raw_depth), 0.0).astype(np.float32)
            # Energy-conserving superposition: overlapping storm basins compound depth (+65% boost)!
            combined_depth = np.maximum(combined_depth, pos_depth) + 0.65 * np.minimum(combined_depth, pos_depth)
            depth_norm = np.clip(combined_depth / max(0.8, head_m), 0.0, 1.0)
            src_int = np.where(connected, 0.65 * depth_norm + 0.35 * decay, 0.0).astype(np.float32)
            combined_intensity = np.clip(np.maximum(combined_intensity, src_int) + 0.35 * np.minimum(combined_intensity, src_int), 0.0, 1.0)
            combined_connected |= connected

            spot_results.append({
                'click_elev_m': round(click_elev, 1),
                'valley_elev_m': round(channel_elev, 1),
                'area_km2': round(float(connected.sum()) * step_km_x * step_km_y, 2),
                'drained_downhill': (click_elev - channel_elev) >= 2.0,
            })

        # Smooth combined field once & trace unified merged contours!
        pad_i = np.pad(combined_intensity, 1, mode='constant', constant_values=0.0)
        combined_intensity = (
            pad_i[0:sh, 0:sw] + 2 * pad_i[0:sh, 1:sw + 1] + pad_i[0:sh, 2:sw + 2]
            + 2 * pad_i[1:sh + 1, 0:sw] + 4 * pad_i[1:sh + 1, 1:sw + 1] + 2 * pad_i[1:sh + 1, 2:sw + 2]
            + pad_i[2:sh + 2, 0:sw] + 2 * pad_i[2:sh + 2, 1:sw + 1] + pad_i[2:sh + 2, 2:sw + 2]
        ) / 16.0

        thresholds = (0.14, 0.30, 0.48, 0.66, 0.80)
        max_rings = max(8, len(sources) * 3)
        bands = []
        for idx, th in enumerate(thresholds):
            rings = _trace_mask_polygons(combined_intensity >= th, lon0, lat0, step_deg, step_deg, max_rings=max_rings)
            if rings:
                bands.append((idx, th, rings))

        total_area = round(float(combined_connected.sum()) * step_km_x * step_km_y, 2)
        return {
            'total_area_km2': total_area,
            'max_depth_m': round(float(combined_depth.max()), 2),
            'merged_basins': merged_count,
            'spots': spot_results,
            'flow_paths': flow_paths,
            'bands': bands,
        }


def _write_rgba_png(rgba_uint8, output_path):
    """Write an (H, W, 4) uint8 array as a valid RGBA PNG using only stdlib zlib + struct."""
    h, w, c = rgba_uint8.shape
    assert c == 4
    # Prepend filter byte 0 (None) to every scanline.
    raw = np.concatenate([np.zeros((h, 1), dtype=np.uint8), rgba_uint8.reshape(h, w * 4)], axis=1).tobytes()
    compressed = zlib.compress(raw, level=6)

    def chunk(tag, data):
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', crc)

    ihdr = struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0)  # 8-bit RGBA
    png = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', ihdr) + chunk(b'IDAT', compressed) + chunk(b'IEND', b'')
    Path(output_path).write_bytes(png)


def _rasterize_selangor_mask(width, height, lon_min, lon_max, lat_min, lat_max, project_path=PROJECT_PATH):
    """Scanline-rasterize Selangor + KL + Putrajaya district polygons into a crisp boolean mask."""
    import json
    try:
        doc = json.loads(Path(project_path).read_text(encoding='utf-8-sig'))
    except Exception:
        return None
    polys = []
    for layer in doc.get('layers', []):
        if layer.get('id') != 'selangor-district-boundaries':
            continue
        for feat in (layer.get('geojson') or {}).get('features', []):
            geom = feat.get('geometry') or {}
            gtype = geom.get('type')
            if gtype == 'Polygon':
                polys.append(geom['coordinates'][0])
            elif gtype == 'MultiPolygon':
                for p in geom['coordinates']:
                    polys.append(p[0])
    if not polys:
        return None

    # Convert polygon vertices to pixel coordinates (x = col, y = row).
    dx = (lon_max - lon_min) / width
    dy = (lat_max - lat_min) / height
    px_polys = []
    for ring in polys:
        pts = [((lon - lon_min) / dx, (lat_max - lat) / dy) for lon, lat in ring]
        if len(pts) >= 3:
            ys = [p[1] for p in pts]
            px_polys.append((min(ys), max(ys), pts))

    mask = np.zeros((height, width), dtype=bool)
    for ymin, ymax, pts in px_polys:
        r0 = max(0, int(math.floor(ymin)))
        r1 = min(height, int(math.ceil(ymax)) + 1)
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
                        mask[row, c0:c1] = True
    return mask


def generate_dem_overlay_png(dem_path=DEM_CACHE_PATH, output_path=DEM_OVERLAY_PNG_PATH, stride=4):
    """Render a high-contrast 3D-hillshaded hypsometric elevation PNG clipped cleanly to Selangor."""
    dem = SelangorDEM(dem_path)
    if not dem.ready:
        raise FileNotFoundError(f'Missing DEM archive: {dem_path}')

    # Downsample 3x (~90 m pixel -> ~1644 x 1488 px, crisp & fast ~1.5 MB PNG).
    elev = dem.elev_dm[::stride, ::stride].astype(np.float32) * 0.1
    h, w = elev.shape

    # 3D directional hillshade (NW light: azimuth 315 deg, altitude 42 deg, z-factor 2.6 for crisp relief).
    cell_m = dem.px_deg * stride * 111000.0
    dz_dy, dz_dx = np.gradient(elev * 2.6, cell_m)
    slope = np.arctan(np.hypot(dz_dx, dz_dy))
    aspect = np.arctan2(-dz_dx, dz_dy)
    az = math.radians(315.0)
    alt = math.radians(42.0)
    shade = np.sin(alt) * np.cos(slope) + np.cos(alt) * np.sin(slope) * np.cos(az - aspect)
    shade = np.clip(0.58 + 0.56 * np.clip(shade, 0.0, 1.0), 0.55, 1.16)

    # Piecewise linear hypsometric colour ramp tuned specifically for Selangor's coastal plains to Titiwangsa peaks.
    stops = np.array([0.0, 4.0, 12.0, 30.0, 75.0, 180.0, 450.0, 950.0, 1550.0], dtype=np.float32)
    r_vals = np.array([13,  20,  34,  132, 234, 249, 194, 148, 241], dtype=np.float32)
    g_vals = np.array([148, 184, 197, 204, 179, 115, 65,  100, 245], dtype=np.float32)
    b_vals = np.array([136, 166, 94,  22,  8,   22,  12,  88,  249], dtype=np.float32)

    ec = np.clip(elev, 0.0, 1550.0)
    r = np.clip(np.interp(ec, stops, r_vals) * shade, 0, 255).astype(np.uint8)
    g = np.clip(np.interp(ec, stops, g_vals) * shade, 0, 255).astype(np.uint8)
    b = np.clip(np.interp(ec, stops, b_vals) * shade, 0, 255).astype(np.uint8)

    selangor_mask = _rasterize_selangor_mask(w, h, dem.lon_min, dem.lon_max, dem.lat_min, dem.lat_max)
    if selangor_mask is not None:
        # Also keep a 1-px soft edge and exclude open sea pixels outside land.
        alpha = np.where(selangor_mask & (elev > -1.0), 235, 0).astype(np.uint8)
    else:
        alpha = np.where(elev > 0.2, 235, 0).astype(np.uint8)

    rgba = np.stack([r, g, b, alpha], axis=-1)
    _write_rgba_png(rgba, output_path)
    return Path(output_path), (w, h)


if __name__ == '__main__':
    out = download_and_build_selangor_dem()
    dem = SelangorDEM(out)
    print(f'Built {out} ({out.stat().st_size / (1024*1024):.2f} MB) shape={dem.elev_dm.shape}')
    print(f'Min={dem.elev_dm.min()*0.1:.1f}m Max={dem.elev_dm.max()*0.1:.1f}m')
    checks = [
        ('Sabak Bernam (Jambatan Sempadan)', 100.9953, 3.8006),
        ('Kuala Selangor (Sg. Buloh Sasaran)', 101.3032, 3.2556),
        ('Klang (Kg. Perepat, Kapar)', 101.3556, 3.1078),
        ('Shah Alam (Taman Sri Muda)', 101.5390, 3.0255),
        ('Kuala Lumpur (KLCC)', 101.7117, 3.1579),
        ('Batu Caves Hilltop', 101.6840, 3.2379),
        ('Putrajaya (Perdana Putra)', 101.6919, 2.9386),
        ('KLIA Sepang', 101.7099, 2.7456),
        ('Kuala Langat (Banting)', 101.5015, 2.8130),
        ('Gunung Nuang (Hulu Langat peak)', 101.9000, 3.2667),
    ]
    for label, lo, la in checks:
        print(f'  {label:38s}: {dem.elevation_at(lo, la)} m')
