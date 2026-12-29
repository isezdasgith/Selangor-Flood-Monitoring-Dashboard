"""Instant zero-network local Selangor road & landmark geocoder backed by services/selangor_infra.json.

Indexes 13,583 OpenStreetMap Selangor/KL/Putrajaya road segments and 1,381 Hospitals, Bomba stations,
and PPS schools/halls so Flood News, X Flood, and Pothole collectors can pin extracted roads and
landmarks immediately without burning Nominatim rate limits or failing on transient network drops.
"""

from collections import defaultdict
import json
import math
from pathlib import Path
import re
import threading
import unicodedata

from monitoring_store import point


INFRA_PATH = Path(__file__).with_name('selangor_infra.json')

# Common Malaysian highway & expressway abbreviations -> canonical OSM search tokens.
HIGHWAY_ALIASES = {
    'federal highway': ('lebuhraya persekutuan', 'federal highway'),
    'lebuhraya persekutuan': ('lebuhraya persekutuan', 'federal highway'),
    'kesas': ('lebuhraya shah alam', 'kesas'),
    'lebuhraya kesas': ('lebuhraya shah alam', 'kesas'),
    'nkve': ('lebuhraya baru lembah klang', 'nkve'),
    'skve': ('lebuhraya lembah klang selatan', 'skve'),
    'suke': ('lebuhraya bertingkat sungai besi ulu kelang', 'suke'),
    'latar': ('lebuhraya kuala lumpur kuala selangor', 'latar'),
    'ldp': ('lebuhraya damansara puchong', 'ldp'),
    'dash': ('lebuhraya bertingkat damansara shah alam', 'dash'),
    'elite': ('lebuhraya utara selatan hubungan tengah', 'elite'),
    'silk': ('lebuhraya kajang silk', 'lebuhraya lingkaran penyuraian trafik kajang', 'silk'),
    'lebuhraya kajang silk': ('lebuhraya kajang silk', 'silk'),
    'guthrie': ('lebuhraya koridor guthrie', 'guthrie'),
    'gce': ('lebuhraya koridor guthrie', 'guthrie'),
    'mrr2': ('jalan lingkaran tengah 2', 'mrr2'),
    'duke': ('lebuhraya duta ulu kelang', 'duke'),
    'mex': ('lebuhraya maju', 'mex'),
    'akleh': ('lebuhraya bertingkat ampang kuala lumpur', 'akleh'),
    'wce': ('lebuhraya pesisiran pantai barat', 'wce'),
    'plus': ('lebuhraya utara selatan',),
    'north south expressway': ('lebuhraya utara selatan',),
    'grand saga': ('lebuhraya cheras kajang',),
    'lecas': ('lebuhraya kajang seremban', 'lekas'),
    'lekas': ('lebuhraya kajang seremban', 'lekas'),
    'npe': ('lebuhraya pantai baru', 'npe'),
    'sprint': ('lebuhraya sprint', 'sprint'),
}

WORD_EXPANSIONS = {
    'jln': 'jalan',
    'lrg': 'lorong',
    'pers': 'persiaran',
    'lbr': 'lebuhraya',
    'lebuh': 'lebuhraya',
    'kg': 'kampung',
    'kampong': 'kampung',
    'tmn': 'taman',
    'sg': 'sungai',
    'bkt': 'bukit',
    'bdr': 'bandar',
    'sek': 'seksyen',
    'hosp': 'hospital',
}

GENERIC_NUMBERED = re.compile(r'^(?:jalan|lorong|persiaran)\s+\d+[a-z]?(?:\s+\d+[a-z]?)?$')
GENERIC_COMMON_NAMES = frozenset({
    'jalan besar', 'jalan utama', 'jalan baru', 'jalan lama', 'jalan tengah',
    'jalan stesen', 'jalan masjid', 'jalan sekolah', 'jalan pasar', 'jalan hospital',
    'jalan klinik', 'jalan balai', 'jalan kampung', 'jalan taman', 'jalan pantai',
    'jalan bukit', 'jalan sungai', 'jalan batu',
    'kampung baru', 'taman sentosa', 'taman bahagia', 'taman jaya', 'taman indah',
    'taman mewah', 'taman permai', 'taman aman', 'taman makmur', 'taman sejahtera',
})
ROUTE_CODE_PARENS = re.compile(r'\s*\([a-z]{0,2}\d+[a-z]?\)\s*', re.I)

# Map town/city hints to district labels used in selangor_infra.json.
TOWN_TO_DISTRICT = {
    'shah alam': 'shah alam / petaling',
    'petaling': 'shah alam / petaling',
    'petaling jaya': 'shah alam / petaling',
    'subang jaya': 'shah alam / petaling',
    'subang': 'shah alam / petaling',
    'puchong': 'shah alam / petaling',
    'usj': 'shah alam / petaling',
    'sunway': 'shah alam / petaling',
    'damansara': 'shah alam / petaling',
    'kelana jaya': 'shah alam / petaling',
    'kota kemuning': 'shah alam / petaling',
    'taman sri muda': 'shah alam / petaling',
    'sri muda': 'shah alam / petaling',
    'sungai buloh': 'shah alam / petaling',
    'klang': 'klang',
    'port klang': 'klang',
    'pelabuhan klang': 'klang',
    'kapar': 'klang',
    'meru': 'klang',
    'setia alam': 'klang',
    'bukit raja': 'klang',
    'pandamaran': 'klang',
    'kajang': 'hulu langat',
    'bangi': 'hulu langat',
    'semenyih': 'hulu langat',
    'ampang': 'hulu langat',
    'cheras': 'hulu langat',
    'balakong': 'hulu langat',
    'seri kembangan': 'hulu langat',
    'hulu langat': 'hulu langat',
    'gombak': 'gombak',
    'selayang': 'gombak',
    'rawang': 'gombak',
    'batu caves': 'gombak',
    'kepong': 'gombak',
    'banting': 'kuala langat',
    'jenjarom': 'kuala langat',
    'sijangkang': 'kuala langat',
    'telok panglima garang': 'kuala langat',
    'kuala langat': 'kuala langat',
    'sepang': 'sepang',
    'dengkil': 'sepang',
    'cyberjaya': 'sepang',
    'salak tinggi': 'sepang',
    'sungai pelek': 'sepang',
    'kuala selangor': 'kuala selangor',
    'puncak alam': 'kuala selangor',
    'ijok': 'kuala selangor',
    'tanjong karang': 'kuala selangor',
    'tanjung karang': 'kuala selangor',
    'rawang utara': 'hulu selangor',
    'batang kali': 'hulu selangor',
    'serendah': 'hulu selangor',
    'kuala kubu bharu': 'hulu selangor',
    'kuala kubu baru': 'hulu selangor',
    'bukit beruntung': 'hulu selangor',
    'hulu selangor': 'hulu selangor',
    'sabak bernam': 'sabak bernam',
    'sungai besar': 'sabak bernam',
    'sekinchan': 'sabak bernam',
    'kuala lumpur': 'kuala lumpur',
    'kl': 'kuala lumpur',
    'putrajaya': 'putrajaya',
}


def _norm(value):
    text = unicodedata.normalize('NFKD', str(value or '').lower())
    text = ''.join(c for c in text if not unicodedata.combining(c))
    text = ROUTE_CODE_PARENS.sub(' ', text)
    text = re.sub(r'[^a-z0-9]+', ' ', text).strip()
    return ' '.join(WORD_EXPANSIONS.get(w, w) for w in text.split())


def _infer_district_hint(locality):
    low = _norm(locality)
    if not low:
        return ''
    if low in TOWN_TO_DISTRICT:
        return TOWN_TO_DISTRICT[low]
    for town, dist in TOWN_TO_DISTRICT.items():
        if town in low:
            return dist
    return ''


def _dist_km(lo1, la1, lo2, la2):
    cos_l = math.cos(math.radians(0.5 * (la1 + la2)))
    return math.hypot((lo1 - lo2) * 111.32 * cos_l, (la1 - la2) * 110.57)


class LocalOsmGeocoder:
    """In-memory index of Selangor OSM roads & critical landmarks from selangor_infra.json."""

    def __init__(self, infra_path=INFRA_PATH):
        self.infra_path = Path(infra_path)
        self.lock = threading.Lock()
        self.loaded = False
        self.by_exact = defaultdict(list)  # norm_name -> list of {name, district, dist_norm, lon, lat, kind}
        self.all_keys = []

    def _ensure_loaded(self):
        if self.loaded:
            return
        with self.lock:
            if self.loaded:
                return
            self.loaded = True
            if not self.infra_path.is_file():
                return
            try:
                doc = json.loads(self.infra_path.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                return

            # Group road segments by (normalized name, district) so we keep one clean midpoint per road-in-district.
            road_groups = defaultdict(list)
            for rd in doc.get('roads') or []:
                name = str(rd.get('name') or '').strip()
                coords = rd.get('c') or []
                if not name or not coords:
                    continue
                mid = coords[len(coords) // 2]
                lo, la = point(mid[0], mid[1]) if len(mid) >= 2 else (None, None)
                if lo is None or la is None:
                    continue
                dist = str(rd.get('district') or '').strip()
                key = _norm(name)
                if len(key) < 4:
                    continue
                road_groups[(key, dist)].append((lo, la, name))

            for (key, dist), pts in road_groups.items():
                # Pick the segment closest to the median coordinate so highways don't land in empty space.
                med_lo = sorted(p[0] for p in pts)[len(pts) // 2]
                med_la = sorted(p[1] for p in pts)[len(pts) // 2]
                best = min(pts, key=lambda p: (p[0] - med_lo) ** 2 + (p[1] - med_la) ** 2)
                entry = {
                    'name': best[2],
                    'district': dist,
                    'dist_norm': _norm(dist),
                    'lon': round(best[0], 5),
                    'lat': round(best[1], 5),
                    'kind': 'road',
                }
                self.by_exact[key].append(entry)

            for fac in doc.get('facilities') or []:
                name = str(fac.get('name') or '').strip()
                lo, la = point(fac.get('lon'), fac.get('lat'))
                if not name or lo is None or la is None:
                    continue
                key = _norm(name)
                if len(key) < 5:
                    continue
                dist = str(fac.get('district') or '').strip()
                self.by_exact[key].append({
                    'name': name,
                    'district': dist,
                    'dist_norm': _norm(dist),
                    'lon': round(lo, 5),
                    'lat': round(la, 5),
                    'kind': str(fac.get('type') or 'landmark'),
                })

            self.all_keys = list(self.by_exact.keys())

    def lookup(self, query, locality='', *, anchor_coords=None, max_km=18.0):
        """Resolve a Selangor road, highway, or landmark name locally. Returns [lon, lat] or None."""
        self._ensure_loaded()
        if not self.by_exact:
            return None
        raw_q = str(query or '').strip()
        raw_loc = str(locality or '').strip()
        # Handle comma-separated inputs like "Jalan Bagan Lalang, Sungai Pelek" cleanly.
        if ',' in raw_q:
            head, tail = raw_q.split(',', 1)
            raw_q = head.strip()
            if not raw_loc:
                raw_loc = tail.strip()
        q_norm = _norm(raw_q)
        if len(q_norm) < 4:
            return None

        dist_hint = _infer_district_hint(raw_loc)
        # Never resolve bare generic numbered streets ("Jalan 5") or ubiquitous nationwide names
        # ("Jalan Besar", "Kampung Baru") without an explicit Selangor district or coordinate anchor.
        if (GENERIC_NUMBERED.match(q_norm) or q_norm in GENERIC_COMMON_NAMES) and not dist_hint and anchor_coords is None:
            return None

        candidates = []
        # 1. Exact normalized match + known Malaysian highway aliases.
        search_keys = [q_norm]
        for alias, targets in HIGHWAY_ALIASES.items():
            if q_norm == alias or f' {alias} ' in f' {q_norm} ':
                search_keys.extend(targets)

        seen_entries = set()
        for sk in search_keys:
            for item in self.by_exact.get(sk, ()):
                sig = (item['name'], item['district'], item['lon'], item['lat'])
                if sig not in seen_entries:
                    seen_entries.add(sig)
                    candidates.append((0, item))

        # 2. Safe substring match for distinctive multi-word road/landmark names (e.g. "Jalan Kebun" -> "Jalan Kebun Nenas" ONLY if exact phrase matches at word boundary).
        if not candidates and len(q_norm) >= 8 and ' ' in q_norm and not GENERIC_NUMBERED.match(q_norm):
            pat = re.compile(rf'(?:^| ){re.escape(q_norm)}(?: |$)')
            for k in self.all_keys:
                if pat.search(k):
                    for item in self.by_exact[k]:
                        sig = (item['name'], item['district'], item['lon'], item['lat'])
                        if sig not in seen_entries:
                            seen_entries.add(sig)
                            candidates.append((1, item))
                    if len(candidates) >= 12:
                        break

        if not candidates:
            return None

        # Score candidates: prefer exact match, matching district hint, and closest to anchor_coords.
        scored = []
        for match_tier, item in candidates:
            if anchor_coords is not None:
                dkm = _dist_km(item['lon'], item['lat'], float(anchor_coords[0]), float(anchor_coords[1]))
                if dkm > max_km:
                    continue
            else:
                dkm = 0.0
            dist_match = 0 if (dist_hint and item['dist_norm'] == dist_hint) else (1 if dist_hint else 0)
            scored.append((match_tier, dist_match, dkm, item))

        if not scored:
            return None
        scored.sort(key=lambda x: (x[0], x[1], x[2]))
        best = scored[0][3]
        return [best['lon'], best['lat']]


_GLOBAL_GEOCODER = LocalOsmGeocoder()


def lookup_local_road(query, locality='', *, anchor_coords=None, max_km=18.0):
    """Module-level helper for instant local OSM Selangor road/landmark lookup."""
    return _GLOBAL_GEOCODER.lookup(query, locality, anchor_coords=anchor_coords, max_km=max_km)
