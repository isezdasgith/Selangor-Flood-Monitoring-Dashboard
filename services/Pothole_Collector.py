"""Selangor pothole monitoring: budgeted X scraper, road geocoding, and AI photo verification."""

import base64
from collections import deque
from datetime import datetime, timedelta, timezone
import hashlib
import html
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import re
import secrets
import ssl
import threading
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import X_Flood_Collector as x_flood
from hermes_chat import GATEWAY_PORT, gateway_key_path
from monitoring_store import MYT, point, utc_now


ROOT = Path(__file__).resolve().parent
QUERIES_PATH = ROOT / 'Pothole_Queries.json'
POTHOLE_DAYS = 14
PAGE_SIZE = 10
QUERY_LIMIT = 512
MAX_PHOTO_BYTES = 4 * 1024 * 1024
MAX_UPLOAD_PER_MINUTE = 6
UTC = timezone.utc

SEVERITY_COLORS = {
    'Severe': '#ef4444',
    'Moderate': '#f97316',
    'Minor': '#eab308',
    'Unverified': '#f59e0b',
}

TLS = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
TLS.load_default_certs()

POTHOLE_IMPACT = re.compile(
    r'\b(?:jalan berlubang|lubang besar|lubang jalan|jalan rosak|jalan pecah|potholes?|road damage|damaged road)\b',
    re.I,
)
ZH_POTHOLE_IMPACT = re.compile(r'(?:路洞|马路破洞|道路坑洞|路坑|路面破损|大坑|马路破)')
FIXED_NOTE = re.compile(r'\b(?:telah diturap|sudah diturap|telah dibaiki|sudah dibaiki|patched|repaired|fixed|already fixed)\b', re.I)
ZH_FIXED_NOTE = re.compile(r'(?:已修补|已修复|已经铺好|已重铺)')

ROAD_PATTERN = re.compile(
    r'\b((?:Jalan|Jln\.?|Persiaran|Lebuhraya|Lebuh|Lorong|Lrg\.?)\s+[A-Za-z0-9/\-\'’]+(?:\s+[A-Za-z0-9/\-\'’]+){0,3}'
    r'|Federal Highway|Lebuhraya Persekutuan|KESAS|NKVE|LDP|ELITE|SKVE|DASH|SUKE|SILK|LATAR|Guthrie)\b',
    re.I,
)
ROAD_STOP_WORDS = {'di', 'dekat', 'berdekatan', 'menghala', 'ke', 'arah', 'yang', 'dan', 'atau', 'ada', 'ni', 'ini',
                   'near', 'at', 'towards', 'heading', 'has', 'is', 'with', 'very', 'big', 'dangerous', 'please'}

DISTRICT_CENTERS = {
    'KLANG': (101.4433, 3.0367),
    'PETALING': (101.5851, 3.0950),
    'GOMBAK': (101.6720, 3.2748),
    'HULU LANGAT': (101.8142, 3.0450),
    'HULU SELANGOR': (101.6200, 3.5300),
    'KUALA LANGAT': (101.5019, 2.8136),
    'KUALA SELANGOR': (101.2500, 3.3400),
    'SABAK BERNAM': (100.9879, 3.7200),
    'SEPANG': (101.7131, 2.8100),
    'KUALA LUMPUR': (101.6869, 3.1390),
    'PUTRAJAYA': (101.6964, 2.9264),
}

VISION_PROMPT = (
    'You inspect road photos submitted to the Selangor Pothole Monitoring dashboard. '
    'Return is_pothole=true ONLY if this is a genuine outdoor real-world photograph showing a real pothole, '
    'road crater, broken asphalt, or sunken road surface hazard. '
    'Return is_pothole=false for ANY of the following: '
    '(1) a photo taken of a computer monitor, laptop, TV, or phone screen (look for pixel grid/moire patterns, '
    'screen bezels, browser bars, search text like "Visual matches" or "Feedback", or UI overlays); '
    '(2) screenshots, cartoons, illustrations, clip art, memes, AI-generated art, or stock watermarks '
    '(Shutterstock, Getty, iStock, Alamy, etc.); '
    '(3) selfies, indoor objects, blank/dark frames, or intact smooth roads. '
    'Return ONLY a single JSON object with keys: '
    '"is_pothole" (boolean), "severity" ("Minor", "Moderate", or "Severe"), '
    '"confidence" (integer 0 to 100), and "reason" (one concise sentence under 140 characters).'
)


class PotholeError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def read_config(path=QUERIES_PATH):
    config = json.loads(Path(path).read_text(encoding='utf-8'))
    hours = config['budget_release_hours_myt']
    if not hours or hours != sorted(set(hours)) or hours[0] != 0 or hours[-1] > 23:
        raise ValueError('Pothole budget release hours must be distinct, sorted and start at 0.')
    if config['daily_post_limit'] < PAGE_SIZE:
        raise ValueError('Set a pothole daily limit of at least 10 posts.')
    interval = int(config.get('interval_minutes', 120))
    if not 15 <= interval <= 1440:
        raise ValueError('Set a pothole polling interval between 15 and 1440 minutes.')

    en_ms_terms = ' OR '.join(config['pothole_terms'])
    zh_terms = ' OR '.join(config.get('chinese_pothole_terms', []))
    queries = []
    for group in config['location_groups']:
        terms = group['terms']
        language = group.get('language', 'en_ms')
        hazard = zh_terms if language == 'zh' else en_ms_terms
        query = f'({hazard}) ({" OR ".join(terms)}) -is:retweet'
        if len(query) > QUERY_LIMIT:
            raise ValueError(f'Pothole X query "{group["name"]}" is {len(query)} chars (limit {QUERY_LIMIT}).')
        queries.append(query)
    config['interval_minutes'] = interval
    config['queries'] = queries
    return config


def detect_photo_mime(raw):
    if not raw or len(raw) > MAX_PHOTO_BYTES:
        raise PotholeError(413, 'Upload a JPEG, PNG, or WebP photo up to 4 MB.')
    if raw.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if raw.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if raw[:4] == b'RIFF' and raw[8:12] == b'WEBP':
        return 'image/webp'
    raise PotholeError(415, 'Only JPEG, PNG, or WebP images are supported.')


def extract_road_name(text):
    match = ROAD_PATTERN.search(text or '')
    if not match:
        return ''
    tokens = match.group(1).strip().split()
    kept = []
    for index, token in enumerate(tokens):
        clean = token.strip('.,;:!?()[]')
        if index >= 2 and clean.lower() in ROAD_STOP_WORDS:
            break
        kept.append(clean)
    return ' '.join(kept)[:80]


def infer_district(lon, lat):
    best_name, best_dist = 'SELANGOR', 999.0
    for name, (dlon, dlat) in DISTRICT_CENTERS.items():
        dist = (lon - dlon) ** 2 + (lat - dlat) ** 2
        if dist < best_dist:
            best_dist = dist
            best_name = name
    return best_name.title()


def _parse_vision_json(text):
    raw = str(text or '').strip()
    if raw.startswith('```'):
        raw = re.sub(r'^```(?:json)?\s*|\s*```$', '', raw, flags=re.I).strip()
    start, end = raw.find('{'), raw.rfind('}')
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        parsed = json.loads(raw[start:end + 1])
    except ValueError:
        return None
    if not isinstance(parsed, dict) or not isinstance(parsed.get('is_pothole'), bool):
        return None
    severity = str(parsed.get('severity') or 'Moderate').strip().title()
    if severity not in ('Minor', 'Moderate', 'Severe'):
        severity = 'Moderate'
    try:
        confidence = max(0, min(100, int(round(float(parsed.get('confidence', 75))))))
    except (TypeError, ValueError):
        confidence = 75
    reason = ' '.join(str(parsed.get('reason') or '').split())[:180]
    return {'is_pothole': parsed['is_pothole'], 'severity': severity, 'confidence': confidence, 'reason': reason}


def _verify_via_hermes(data_url):
    key_file = gateway_key_path()
    if not key_file.is_file():
        return None
    key = key_file.read_text(encoding='utf-8').strip()
    if not re.fullmatch(r'[a-f0-9]{64}', key):
        return None
    payload = {
        'model': 'hermes-agent',
        'stream': False,
        'messages': [
            {'role': 'system', 'content': VISION_PROMPT},
            {'role': 'user', 'content': [
                {'type': 'text', 'text': 'Inspect this road image and respond with JSON only.'},
                {'type': 'image_url', 'image_url': {'url': data_url}},
            ]},
        ],
    }
    conn = HTTPConnection('127.0.0.1', GATEWAY_PORT, timeout=35)
    try:
        conn.request('POST', '/v1/chat/completions', json.dumps(payload).encode('utf-8'), {
            'Authorization': f'Bearer {key}',
            'Content-Type': 'application/json',
            'Accept': 'application/json',
        })
        response = conn.getresponse()
        if response.status != 200:
            return None
        body = json.loads(response.read(256 * 1024))
        content = body['choices'][0]['message']['content']
        parsed = _parse_vision_json(content)
        if parsed:
            parsed['verifier'] = 'Hermes AI'
        return parsed
    except (OSError, HTTPException, ValueError, LookupError, TypeError):
        return None
    finally:
        conn.close()


def _discover_gemini_flash_models(api_key):
    url = f'https://generativelanguage.googleapis.com/v1beta/models?key={api_key}'
    try:
        with urlopen(Request(url, headers={'Accept': 'application/json'}), context=TLS, timeout=12) as response:
            body = json.loads(response.read(512 * 1024))
        candidates = []
        for item in body.get('models', []):
            name = str(item.get('name') or '').removeprefix('models/')
            methods = item.get('supportedGenerationMethods') or []
            if 'generateContent' in methods and 'flash' in name.lower() and 'embedding' not in name.lower():
                candidates.append(name)
        candidates.sort(reverse=True)
        return candidates[:4]
    except Exception:
        return []


def _verify_via_gemini(raw_bytes, mime):
    api_key = (os.environ.get('GEMINI_API_KEY') or '').strip()
    if not api_key:
        return None
    configured = (os.environ.get('SELANGOR_VISION_MODEL') or '').strip()
    models = [configured] if configured else ['gemini-3.5-flash-lite', 'gemini-3.8-flash']
    payload = {
        'contents': [{'parts': [
            {'text': VISION_PROMPT},
            {'inline_data': {'mime_type': mime, 'data': base64.b64encode(raw_bytes).decode('ascii')}},
        ]}],
        'generationConfig': {'responseMimeType': 'application/json', 'temperature': 0.1},
    }
    encoded = json.dumps(payload).encode('utf-8')
    tried = set()
    queue = list(models)
    discovered = False
    while queue:
        model = queue.pop(0)
        if not model or model in tried:
            continue
        tried.add(model)
        url = f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}'
        request = Request(url, data=encoded, headers={'Content-Type': 'application/json', 'Accept': 'application/json'})
        try:
            with urlopen(request, context=TLS, timeout=35) as response:
                body = json.loads(response.read(512 * 1024))
            parts = body.get('candidates', [{}])[0].get('content', {}).get('parts', [])
            text = '\n'.join(str(p.get('text') or '') for p in parts if isinstance(p, dict) and not p.get('thought'))
            parsed = _parse_vision_json(text)
            if parsed:
                parsed['verifier'] = f'Gemini Vision ({model})'
                return parsed
            print(f'Potholes AI ({model}): unparseable JSON reply.', flush=True)
        except HTTPError as error:
            detail = ''
            try:
                err_body = json.loads(error.read(4096))
                detail = err_body.get('error', {}).get('message', '')[:160]
            except Exception:
                pass
            print(f'Potholes AI ({model}): HTTP {error.code} {detail}', flush=True)
            if error.code in (400, 401, 403):
                return None
            if error.code == 404 and not queue and not discovered and not configured:
                discovered = True
                queue.extend(_discover_gemini_flash_models(api_key))
        except (OSError, ValueError, LookupError, TypeError) as error:
            print(f'Potholes AI ({model}): {type(error).__name__}: {error}', flush=True)
    return None


def _verify_via_openai(data_url):
    api_key = (os.environ.get('OPENAI_API_KEY') or '').strip()
    if not api_key:
        return None
    model = os.environ.get('SELANGOR_OPENAI_VISION_MODEL') or 'gpt-4.1-mini'
    payload = {
        'model': model,
        'store': False,
        'instructions': VISION_PROMPT,
        'input': [{'role': 'user', 'content': [
            {'type': 'input_text', 'text': 'Inspect this road image and respond with JSON only.'},
            {'type': 'input_image', 'image_url': data_url},
        ]}],
    }
    request = Request('https://api.openai.com/v1/responses', data=json.dumps(payload).encode('utf-8'), headers={
        'Authorization': f'Bearer {api_key}',
        'Content-Type': 'application/json',
        'Accept': 'application/json',
    })
    try:
        with urlopen(request, context=TLS, timeout=35) as response:
            body = json.loads(response.read(256 * 1024))
        for item in body.get('output', []):
            for content in item.get('content', []):
                if content.get('type') == 'output_text':
                    parsed = _parse_vision_json(content.get('text'))
                    if parsed:
                        parsed['verifier'] = 'OpenAI Vision'
                    return parsed
        return None
    except (OSError, HTTPError, ValueError, LookupError, TypeError):
        return None


def verify_pothole_image(raw_bytes, mime):
    """Prefer dedicated Gemini/OpenAI vision keys when set, then fall back to local Hermes gateway."""
    data_url = f'data:{mime};base64,{base64.b64encode(raw_bytes).decode("ascii")}'
    for runner in (
        lambda: _verify_via_gemini(raw_bytes, mime),
        lambda: _verify_via_openai(data_url),
        lambda: _verify_via_hermes(data_url),
    ):
        result = runner()
        if result is not None:
            return result
    return None


def build_demo_potholes(clock=x_flood.now):
    stamp = clock()
    return [
        {
            'report_id': 'demo-pothole-1',
            'source_kind': 'community',
            'url': '',
            'road_name': 'Jalan Meru, Klang',
            'district': 'Klang',
            'severity': 'Severe',
            'verification_status': 'AI verified (demo)',
            'ai_confidence': 93,
            'ai_reason': 'Deep asphalt crater visible along left traffic lane.',
            'language': 'en',
            'headline': 'Deep pothole near Jalan Meru junction',
            'description': 'Simulated AI-verified community pothole report with GPS pin.',
            'published': (stamp - timedelta(minutes=25)).isoformat(),
            'coordinates': [101.4438, 3.0635],
            'precision': 'Exact GPS / map pin (demo)',
            'demo': True,
        },
        {
            'report_id': 'demo-pothole-2',
            'source_kind': 'x_social',
            'url': 'https://x.com/search?q=jalan+berlubang+selangor',
            'road_name': 'Persiaran Mokhtar Dahari, Shah Alam',
            'district': 'Petaling',
            'severity': 'Moderate',
            'verification_status': 'Unverified social report (demo)',
            'ai_confidence': None,
            'ai_reason': None,
            'language': 'ms',
            'headline': 'Jalan berlubang besar di Persiaran Mokhtar Dahari selepas hujan lebat',
            'description': 'Simulated Malay X pothole report geocoded to road.',
            'published': (stamp - timedelta(hours=2)).isoformat(),
            'coordinates': [101.5112, 3.1342],
            'precision': 'Geocoded road / locality (approximate)',
            'demo': True,
        },
        {
            'report_id': 'demo-pothole-3',
            'source_kind': 'x_social',
            'url': 'https://x.com/search?q=%E8%B7%AF%E6%B4%9E+%E9%9B%AA%E5%85%B0%E8%8E%AA',
            'road_name': 'Puchong (LDP)',
            'district': 'Petaling',
            'severity': 'Unverified',
            'verification_status': 'Unverified social report (demo)',
            'ai_confidence': None,
            'ai_reason': None,
            'language': 'zh',
            'headline': '蒲种LDP大道出现大路洞，摩托车骑士请小心',
            'description': 'Simulated Chinese X pothole report.',
            'published': (stamp - timedelta(hours=5)).isoformat(),
            'coordinates': [101.6167, 3.0250],
            'precision': 'Geocoded road / locality (approximate)',
            'demo': True,
        },
    ]


def map_features(reports, *, public_origin='', as_of=None):
    as_of = as_of or x_flood.now()
    cutoff = as_of - timedelta(days=POTHOLE_DAYS)
    features = []
    for item in reports:
        coords = item.get('coordinates')
        if not isinstance(coords, (list, tuple)) or len(coords) != 2:
            continue
        lon, lat = point(coords[0], coords[1])
        if lon is None or lat is None:
            continue
        published = x_flood.parse_time(item['published']).astimezone(MYT)
        if published < cutoff:
            continue
        severity = item.get('severity') or 'Unverified'
        color = SEVERITY_COLORS.get(severity, SEVERITY_COLORS['Unverified'])
        raw_url = str(item.get('url') or '').strip()
        if raw_url.startswith('/full/pothole-photo/'):
            raw_url = '/map/pothole-photo/' + raw_url.removeprefix('/full/pothole-photo/')
        if raw_url.startswith('/') and public_origin:
            full_url = public_origin.rstrip('/') + raw_url
        else:
            full_url = raw_url
        age_hours = max(0.0, (as_of - published).total_seconds() / 3600)
        age_label = 'Past 24 hours' if age_hours < 24 else f'{int(age_hours // 24)}d ago'
        source_label = 'Community photo report' if item.get('source_kind') == 'community' else 'X (Social Media) · unverified'
        props = {
            'Location': item.get('road_name') or item.get('district') or 'Selangor road',
            'District': item.get('district') or 'Selangor',
            'Verification': item.get('verification_status') or 'Unverified',
            'Severity': severity,
            'Headline': item.get('headline') or 'Reported pothole',
            'Description': item.get('description') or item.get('headline') or '',
            'Language': x_flood.LANGUAGE_LABELS.get(item.get('language') or 'unknown', 'Unspecified'),
            'Reported (MYT)': published.strftime('%d %b %Y, %H:%M MYT'),
            'Report age': age_label,
            'Location precision': item.get('precision') or 'Approximate',
            'Source': source_label,
            'marker-color': color,
            'fill': color,
            'stroke': '#1f1305',
        }
        if item.get('ai_confidence') is not None:
            props['AI confidence'] = f"{item['ai_confidence']}%"
        if item.get('ai_reason'):
            props['AI assessment'] = item['ai_reason']
        if full_url:
            props['View photo or post'] = full_url
        features.append({
            'type': 'Feature',
            'id': 'pothole-' + hashlib.sha256(str(item['report_id']).encode()).hexdigest()[:16],
            'geometry': {'type': 'Point', 'coordinates': [lon, lat]},
            'properties': props,
        })
    return {'type': 'FeatureCollection', 'features': features}


class PotholeCollector:
    """Budgeted X pothole scraper + live community photo report handler."""

    def __init__(self, store, places, *, token=None, demo=False, config_path=QUERIES_PATH, search=None, verifier=None, clock=x_flood.now):
        self.store = store
        self.places = places
        self.config = read_config(config_path)
        self.token = (token or '').strip() or None
        self.demo = bool(demo)
        self.search = search or (lambda params: x_flood.search_x(self.token, params))
        self.verifier = verifier or verify_pothole_image
        self.clock = clock
        self.lock = threading.Lock()
        self.upload_times = deque()
        self.retry_at = None
        self.disabled = False
        self.last_check = None
        self.last_geocode = 0.0
        self.demo_items = build_demo_potholes(self.clock) if self.demo else []
        self.demo_photos = {}
        self.state = self._load_state()
        self.geocode_cache = self._load_geocode_cache()
        vision_note = (
            'Gemini Vision active' if (os.environ.get('GEMINI_API_KEY') or '').strip()
            else 'OpenAI Vision active' if (os.environ.get('OPENAI_API_KEY') or '').strip()
            else 'Hermes vision / unverified fallback'
        )
        if self.demo:
            self.status = f'Demo mode · simulated potholes + live upload ({vision_note}).'
        elif self.token:
            self.status = f'Live auto mode · X every {self.config["interval_minutes"]} min (cap {self.config["daily_post_limit"]}/day) · {vision_note}.'
        else:
            self.status = f'Community upload ready ({vision_note}) · set X_BEARER_TOKEN to also scrape X potholes.'

    @property
    def mode(self):
        if self.demo:
            return 'demo'
        return 'live' if self.token else 'upload_only'

    def _default_state(self):
        return {
            'day': self.clock().date().isoformat(),
            'used': 0,
            'next_group': 0,
            'windows': {},
            'last_check': None,
        }

    def _load_state(self):
        if self.demo or self.store is None:
            return self._default_state()
        saved = self.store.feed_json('x_pothole_state')
        default = self._default_state()
        if not isinstance(saved, dict) or (default.keys() - saved.keys()):
            return default
        self.last_check = saved.get('last_check')
        return saved

    def _save_state(self):
        if self.demo or self.store is None:
            return
        self.store.save_feed_json('x_pothole_state', self.state, utc_now())

    def _load_geocode_cache(self):
        if self.demo or self.store is None:
            return {}
        saved = self.store.feed_json('road_geocode_cache')
        return saved if isinstance(saved, dict) else {}

    def _save_geocode_cache(self):
        if self.demo or self.store is None:
            return
        # Keep cache bounded to 500 most recent roads.
        if len(self.geocode_cache) > 500:
            keys = list(self.geocode_cache.keys())[-500:]
            self.geocode_cache = {k: self.geocode_cache[k] for k in keys}
        self.store.save_feed_json('road_geocode_cache', self.geocode_cache, utc_now())

    def geocode_road(self, road_name, locality=''):
        query_key = f'{road_name}|{locality}'.strip().lower()
        if not road_name:
            return None
        with self.lock:
            if query_key in self.geocode_cache:
                return self.geocode_cache[query_key]
        if self.demo:
            return None
        # Respect Nominatim's 1 req/sec policy.
        wait = 1.1 - (time.monotonic() - self.last_geocode)
        if wait > 0:
            time.sleep(wait)
        self.last_geocode = time.monotonic()
        q = ', '.join(part for part in (road_name, locality, 'Selangor', 'Malaysia') if part)
        url = 'https://nominatim.openstreetmap.org/search?' + urlencode({
            'q': q, 'format': 'json', 'limit': 1, 'countrycodes': 'my',
            'viewbox': '100.75,3.94,102.02,2.55', 'bounded': 1,
        })
        coords = None
        try:
            req = Request(url, headers={'User-Agent': 'SelangorMonitoringDashboard/2.0 (pothole-geocoder)'})
            with urlopen(req, context=TLS, timeout=8) as response:
                rows = json.loads(response.read(64 * 1024))
            if isinstance(rows, list) and rows:
                lon, lat = point(rows[0].get('lon'), rows[0].get('lat'))
                if lon is not None and lat is not None:
                    coords = [round(lon, 5), round(lat, 5)]
        except (OSError, HTTPError, ValueError, KeyError):
            coords = None
        with self.lock:
            self.geocode_cache[query_key] = coords
            self._save_geocode_cache()
        return coords

    def allowance(self, stamp):
        hours = self.config['budget_release_hours_myt']
        periods = sum(stamp.hour >= hour for hour in hours)
        return self.config['daily_post_limit'] * periods // len(hours)

    def note(self, text):
        with self.lock:
            self.status = text
        print(f'Potholes: {text}', flush=True)

    def current_reports(self):
        if self.demo:
            return list(self.demo_items)
        if self.store is None:
            return []
        return self.store.recent_potholes(utc_now() - timedelta(days=POTHOLE_DAYS))

    def geojson(self, public_origin=''):
        return map_features(self.current_reports(), public_origin=public_origin, as_of=self.clock())

    def get_photo(self, report_id):
        if self.demo:
            return self.demo_photos.get(report_id)
        if self.store is None:
            return None
        return self.store.pothole_photo(report_id)

    def snapshot(self):
        stamp = self.clock()
        items = self.current_reports()
        with self.lock:
            used = self.state['used'] if self.state['day'] == stamp.date().isoformat() else 0
            return {
                'mode': self.mode,
                'status': self.status,
                'interval_minutes': self.config['interval_minutes'],
                'daily_limit': self.config['daily_post_limit'],
                'posts_counted_today': used,
                'released_today': self.allowance(stamp),
                'day_myt': stamp.date().isoformat(),
                'last_check': self.last_check,
                'active_pins': len(items),
            }

    def _reserve_upload_slot(self):
        with self.lock:
            now_mono = time.monotonic()
            while self.upload_times and now_mono - self.upload_times[0] >= 60:
                self.upload_times.popleft()
            if len(self.upload_times) >= MAX_UPLOAD_PER_MINUTE:
                raise PotholeError(429, 'Too many pothole submissions right now. Try again in a minute.')
            self.upload_times.append(now_mono)

    def submit_community_report(self, body, *, photo_url_prefix='/map/pothole-photo'):
        if not isinstance(body, dict):
            raise PotholeError(400, 'Expected a JSON pothole report.')
        lon, lat = point(body.get('lon'), body.get('lat'))
        if lon is None or lat is None:
            raise PotholeError(400, 'Choose a valid location inside Selangor, Kuala Lumpur, or Putrajaya.')
        road_name = ' '.join(str(body.get('road_name') or '').split())[:100]
        note_text = ' '.join(str(body.get('note') or '').split())[:240]
        photo_b64 = str(body.get('photo_base64') or '').strip()
        if not photo_b64:
            raise PotholeError(400, 'Please attach a photo of the pothole so it can be verified.')
        if ',' in photo_b64 and photo_b64.startswith('data:'):
            photo_b64 = photo_b64.split(',', 1)[1]
        try:
            raw_bytes = base64.b64decode(photo_b64, validate=True)
        except ValueError:
            raise PotholeError(400, 'The uploaded photo encoding is invalid.') from None
        mime = detect_photo_mime(raw_bytes)
        self._reserve_upload_slot()

        verdict = self.verifier(raw_bytes, mime)
        if verdict is not None:
            if not verdict['is_pothole'] and verdict['confidence'] >= 55:
                raise PotholeError(422, f"Photo rejected by {verdict['verifier']}: {verdict['reason'] or 'No pothole visibly detected.'}")
            verification_status = f"AI verified ({verdict['verifier']})"
            severity = verdict['severity']
            ai_confidence = verdict['confidence']
            ai_reason = verdict['reason']
        else:
            verification_status = 'Pending AI verification · Community report'
            severity = 'Unverified'
            ai_confidence = None
            ai_reason = 'Saved without automatic AI check (configure a vision-capable Hermes model or GEMINI_API_KEY to enable auto-verification).'

        report_id = 'comm-' + secrets.token_hex(8)
        district = str(body.get('district') or '').strip() or infer_district(lon, lat)
        published = self.clock().isoformat()
        item = {
            'report_id': report_id,
            'source_kind': 'community',
            'url': f'{photo_url_prefix}/{report_id}',
            'road_name': road_name or f'Reported road ({district})',
            'district': district,
            'severity': severity,
            'verification_status': verification_status,
            'ai_confidence': ai_confidence,
            'ai_reason': ai_reason,
            'language': x_flood.detect_language(f'{road_name} {note_text}') if (road_name or note_text) else 'en',
            'headline': road_name or f'Pothole reported in {district}',
            'description': note_text or ai_reason or 'Community-submitted pothole photo report.',
            'published': published,
            'coordinates': [round(lon, 5), round(lat, 5)],
            'precision': 'Exact GPS / map click',
            'photo_mime': mime,
            'photo_bytes': raw_bytes,
            'demo': self.demo,
        }
        if self.demo:
            self.demo_photos[report_id] = {'photo_mime': mime, 'photo_bytes': raw_bytes}
            self.demo_items.insert(0, {k: v for k, v in item.items() if k != 'photo_bytes'})
        elif self.store is not None:
            self.store.save_pothole_reports([item], utc_now())
        return {k: v for k, v in item.items() if k != 'photo_bytes'}

    def classify_x_post(self, post):
        identifier = str(post['id'])
        published = x_flood.parse_time(post['created_at']).astimezone(MYT)
        raw_text = html.unescape(str(post.get('text') or ''))
        text = x_flood.URL.sub(' ', raw_text)
        if not (POTHOLE_IMPACT.search(text) or ZH_POTHOLE_IMPACT.search(text)):
            return None
        if FIXED_NOTE.search(text) or ZH_FIXED_NOTE.search(text):
            return None
        if x_flood.news.OUT_OF_STATE.search(text) or x_flood.ZH_OUT_OF_STATE.search(text):
            return None

        road_name = extract_road_name(text)
        found_places, _ = x_flood.resolve_places(text, self.places)
        point_places = [p for p in found_places if not p.get('area') and p.get('coordinates')]
        locality = point_places[0]['name'] if point_places else (found_places[0]['name'] if found_places else '')

        coords = self.geocode_road(road_name, locality) if road_name else None
        precision = 'Geocoded road (approximate)' if coords else 'Named locality (approximate)'
        if not coords and point_places:
            coords = point_places[0]['coordinates']
        if not coords and found_places:
            area_id = found_places[0].get('area')
            geom = self.places.areas.get(area_id) if area_id else None
            if geom:
                ring = geom['coordinates'][0] if geom.get('type') == 'Polygon' else (
                    geom['coordinates'][0][0] if geom.get('type') == 'MultiPolygon' else []
                )
                if ring:
                    coords = [sum(pt[0] for pt in ring) / len(ring), sum(pt[1] for pt in ring) / len(ring)]
                    precision = 'General district/city area (approximate)'
        if not coords:
            return None

        lon, lat = coords[0], coords[1]
        district = infer_district(lon, lat)
        language = x_flood.detect_language(text)
        first_line = next((line.strip() for line in raw_text.splitlines() if line.strip()), raw_text)
        headline = x_flood.clean_excerpt(first_line, 120) or 'Pothole report on X'
        description = x_flood.clean_excerpt(raw_text, 280) or headline
        return {
            'report_id': f'x-{identifier}',
            'source_kind': 'x_social',
            'url': f'https://x.com/i/web/status/{identifier}',
            'road_name': road_name or locality or f'Road in {district}',
            'district': district,
            'severity': 'Unverified',
            'verification_status': 'Unverified social report',
            'ai_confidence': None,
            'ai_reason': None,
            'language': language,
            'headline': headline,
            'description': description,
            'published': published.isoformat(),
            'coordinates': [round(float(lon), 5), round(float(lat), 5)],
            'precision': precision,
            'demo': False,
        }

    def check_once(self):
        if self.demo or not self.token or self.disabled:
            return
        stamp = self.clock()
        if self.retry_at and stamp < self.retry_at:
            return
        with self.lock:
            if self.state['day'] != stamp.date().isoformat():
                self.state['day'], self.state['used'] = stamp.date().isoformat(), 0
                self._save_state()
            first = self.state['next_group'] % len(self.config['queries'])

        saved_count = 0
        for offset in range(len(self.config['queries'])):
            index = (first + offset) % len(self.config['queries'])
            outcome, count = self._check_query(index)
            saved_count += count
            if outcome in ('budget', 'error'):
                return

        with self.lock:
            self.last_check = utc_now().isoformat()
            self.state['last_check'] = self.last_check
            self._save_state()
            used = self.state['used']
        self.note(f'X check complete · {saved_count} mapped potholes saved · {used}/{self.config["daily_post_limit"]} counted today.')

    def _check_query(self, index):
        query = self.config['queries'][index]
        key = hashlib.sha256(query.encode()).hexdigest()
        stamp = self.clock()
        cutoff = stamp - timedelta(days=7) + timedelta(minutes=2)
        end = x_flood.utc_time(stamp - timedelta(seconds=30))

        with self.lock:
            window = self.state['windows'].get(key, {})
            start = x_flood.utc_time(max(cutoff, x_flood.parse_time(window['start']))) if window else x_flood.utc_time(
                stamp - timedelta(minutes=self.config['initial_lookback_minutes'])
            )
            page_token = window.get('next_token') if start == window.get('start') else None
            bound = window['end'] if page_token else end
            if x_flood.parse_time(bound) <= x_flood.parse_time(start):
                return 'skip', 0
            if self.state['day'] != stamp.date().isoformat():
                self.state['day'], self.state['used'] = stamp.date().isoformat(), 0
            if self.state['used'] + PAGE_SIZE > self.allowance(stamp):
                return 'budget', 0
            self.state['used'] += PAGE_SIZE
            self.state['next_group'] = (index + 1) % len(self.config['queries'])
            if not page_token:
                self.state['windows'][key] = {'start': start}
            self._save_state()

        params = {
            'query': query,
            'start_time': start,
            'end_time': bound,
            'max_results': PAGE_SIZE,
            'sort_order': 'recency',
            'tweet.fields': 'created_at',
        }
        if page_token:
            params['next_token'] = page_token
        try:
            page = self.search(params)
            rows, meta = page.get('data', []), page['meta']
            if not isinstance(rows, list) or meta.get('result_count') != len(rows) or len(rows) > PAGE_SIZE:
                raise ValueError('X returned an unexpected pothole search response.')
        except x_flood.SearchRejected as error:
            if error.status in {400, 401, 402, 403, 429}:
                with self.lock:
                    self.state['used'] = max(0, self.state['used'] - PAGE_SIZE)
                    if error.status == 400 and page_token:
                        self.state['windows'][key] = {'start': start}
                    self._save_state()
            if error.status in {401, 402, 403}:
                self.disabled = True
                self.note(f'{error}. Pothole X checks paused.')
            elif error.status == 429:
                self.retry_at = error.retry_at or stamp + timedelta(minutes=15)
                self.note(f'X rate limit reached; pausing pothole checks until {self.retry_at.astimezone(MYT):%H:%M} MYT.')
            return 'error', 0
        except (OSError, ValueError, KeyError, AttributeError, TypeError):
            return 'error', 0

        items = []
        for row in rows:
            try:
                if str(row.get('id', '')).isdecimal():
                    classified = self.classify_x_post(row)
                    if classified:
                        items.append(classified)
            except Exception:
                continue

        if items and self.store is not None:
            self.store.save_pothole_reports(items, utc_now())

        with self.lock:
            self.state['used'] = max(0, self.state['used'] - (PAGE_SIZE - len(rows)))
            next_token = meta.get('next_token')
            self.state['windows'][key] = (
                {'start': start, 'end': bound, 'next_token': next_token} if next_token else {'start': bound}
            )
            self._save_state()
        return 'ok', len(items)

    def run(self, stopped):
        if self.demo or not self.token:
            return
        interval = self.config['interval_minutes'] * 60
        if self.last_check:
            try:
                elapsed = (utc_now() - x_flood.parse_time(self.last_check).astimezone(UTC)).total_seconds()
                remaining = interval - elapsed
                if remaining > 0:
                    mins = max(1, int((remaining + 59) // 60))
                    self.note(f'Recent X pothole check completed; next check in ~{mins} min.')
                    if stopped.wait(remaining):
                        return
            except ValueError:
                pass
        while not stopped.is_set():
            try:
                self.check_once()
            except Exception as error:
                self.note(f'Scheduled pothole check failed ({type(error).__name__}).')
            stopped.wait(interval)
