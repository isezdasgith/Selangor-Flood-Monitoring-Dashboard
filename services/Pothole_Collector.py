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
    r'\b(?:'
    r'(?:jalan|jln\.?|laluan|lebuhraya|lorong)(?:\s+[a-z0-9/\-\'’]+){0,4}\s+(?:berlubang|rosak|pecah|berlopak)|'
    r'berlubang\s+(?:teruk|besar|dalam)|'
    r'lubang\s+(?:besar|jalan|dalam)|'
    r'pothol(?:e|es|ed)|sinkholes?|road\s+damage|damaged\s+road'
    r')\b',
    re.I,
)
ZH_POTHOLE_IMPACT = re.compile(r'(?:路洞|马路破洞|道路坑洞|路坑|路面破损|大坑|马路破)')
FIXED_NOTE = re.compile(
    r'\b(?:telah\s+diturap|sudah\s+diturap|diturap\s+semula|telah\s+dibaiki|sudah\s+dibaiki|'
    r'sudah\s+ditampal|telah\s+ditampal|resurfaced|patched|repaired|fixed|already\s+fixed|'
    r'thank(?:s| you).{0,30}(?:fix|patch|repair|resurface)|'
    r'terima\s+kasih.{0,35}(?:baiki|turap|tampal|tindakan))\b',
    re.I,
)
ZH_FIXED_NOTE = re.compile(r'(?:已修补|已修复|已经铺好|已重铺|感谢.*修补)')
PROMO_OR_SPAM = re.compile(
    r'\b(?:promo|promosi|diskaun|discount|whatsapp\s+kami|dm\s+for\s+price|kedai\s+tayar|'
    r'alignment\s+balancing|buy\s+now|shopee|lazada|tiktok\s+shop|for\s+sale)\b',
    re.I,
)
GENERIC_NUMBERED_ROAD = re.compile(
    r'^(?:jalan|jln\.?|lorong|lrg\.?|persiaran)\s+\d+[a-z]?(?:/\d+[a-z]?)?$',
    re.I,
)
NON_SELANGOR_NOISE = re.compile(
    r'(?:\$[0-9]|£[0-9]|€[0-9]|\b(?:'
    r'f1|formula\s*1|motogp|grand\s*prix|sepang\s+circuit|paddock|qualifying|sprint\s+race|'
    r'indonesia|jakarta|bandung|surabaya|bekasi|tangerang|depok|bogor|semarang|medan|jogja|yogyakarta|'
    r'pemkot|pemprov|pemkab|gubernur|bupati|walikota|dprd|dpr\s+ri|idr|rp\.?\s*[0-9]|singapore|sg\b|'
    r'newsom|sacramento|california|texas|florida|michigan|ohio|ontario|pennsylvania|illinois|new\s+york|'
    r'congress|senate|governor|fhwa|usdot|usd|us\$|tories|labour|council\s+tax|parliament|'
    r'federal\s+highway\s+(?:money|funding|funds?|bill|act|budget|grants?|administration|trust|program|tax)|'
    r'kenya|nairobi|meru\s+county|lagos|nigeria|india|mumbai|bengaluru|bangalore|delhi|hyderabad|'
    r'london|manchester|birmingham|glasgow|england|scotland|wales|australia|sydney|melbourne|canada|toronto'
    r')\b)',
    re.I,
)
SELANGOR_ANCHOR_HANDLES = re.compile(
    r'@(?:jkrselangor|mbsa_official|mbpj|mbsj_official|mpkj_official|mpselayang|mpklang|mbdk|mbdk_official|dbkl2u|perbadananputra|plustrafik|llmtrafik)\b',
    re.I,
)
SELANGOR_HIGHWAY_ANCHOR = re.compile(
    r'\b(?:Lebuhraya\s+Persekutuan|Lebuhraya\s+Kajang\s+SILK|KESAS|NKVE|SKVE|SUKE|LATAR|MRR2|AKLEH|'
    r'(?:DASH|ELITE|SILK|LDP|DUKE|MEX|NPE|SPRINT|Guthrie)\s+(?:Highway|Expressway|Lebuhraya)|'
    r'Lebuhraya\s+(?:DASH|ELITE|SILK|LDP|DUKE|MEX|NPE|SPRINT|Guthrie))\b',
    re.I,
)
MALAYSIA_CONTEXT = re.compile(
    r'\b(?:selangor|malaysia|kl|kuala\s+lumpur|putrajaya|shah\s+alam|petaling|pj|subang|puchong|kajang|'
    r'gombak|selayang|rawang|ampang|bangi|semenyih|banting|dengkil|cyberjaya|kapar|setia\s+alam|damansara|'
    r'sungai\s+buloh|sg\.?\s+buloh|kepong|cheras|seri\s+kembangan|kuala\s+selangor|hulu\s+selangor|'
    r'sabak\s+bernam|kuala\s+langat|hulu\s+langat|kesas|nkve|skve|suke|latar|'
    r'lebuhraya|jalan|jln|persiaran|lorong|taman|kampung|kg\.?|simpang|bulatan|'
    r'jkr|jkrselangor|mbsa|mbpj|mbsj|mpkj|mpselayang|mpklang|mbdk|dbkl|llm|plus|'
    r'berlubang|rosak|lubang|tayar|kereta|moto|motosikal|penunggang|pengguna|mohon|tindakan|baiki|turap|hujan|banjir)\b',
    re.I,
)
AMBIGUOUS_PLACES = {'sepang', 'klang', 'meru', 'subang', 'federal highway', 'ldp'}
GENERIC_ROAD_SECOND_WORDS = {
    'berlubang', 'rosak', 'pecah', 'raya', 'utama', 'besar', 'kecil', 'teruk', 'bahaya', 'membahayakan',
    'gelap', 'licin', 'sibuk', 'sempit', 'penuh', 'macam', 'mcm', 'ini', 'ni', 'tu', 'itu', 'di', 'kat',
    'dekat', 'ke', 'yang', 'yg', 'pun', 'ada', 'sudah', 'dah', 'telah', 'belum', 'baru', 'lama', 'kampung',
    'taman', 'dalam', 'luar', 'sini', 'situ', 'sana', 'bandar', 'persekutuan', 'negeri', 'bandaran',
}

ROAD_PATTERN = re.compile(
    r'\b((?:Jalan|Jln\.?|Persiaran|Lebuhraya|Lebuh|Lorong|Lrg\.?)\s+[A-Za-z0-9/\-\'’]+(?:\s+[A-Za-z0-9/\-\'’]+){0,3}'
    r'|Federal Highway|Lebuhraya Persekutuan|KESAS|NKVE|SKVE|SUKE|LATAR|MRR2|AKLEH'
    r'|(?:DASH|ELITE|SILK|LDP|DUKE|MEX|NPE|SPRINT|Guthrie)\s+(?:Highway|Expressway))\b',
    re.I,
)
ZH_ROAD_PATTERN = re.compile(r'([\u4e00-\u9fff]{2,8}(?:大道|公路|路|花园|新村|工业区))')
TEXT_VERIFY_PROMPT = (
    'You filter social media posts for a Selangor, Malaysia road-pothole monitoring map. '
    'Return is_valid=true ONLY if ALL of these hold: '
    '(1) the post reports an actual current physical pothole, crater, or broken road surface (NOT politics, funding/budget debates, '
    'jokes, metaphors, idioms, ads/tyre-shop promos, or motorsports like F1/MotoGP); '
    '(2) the road hazard is located in Selangor, Kuala Lumpur, or Putrajaya, Malaysia (NOT another country like US/UK/India/Kenya/Indonesia/Singapore and NOT another Malaysian state); '
    '(3) the post names a specific actionable road, highway, neighbourhood, taman, seksyen, kampung, or junction (NOT a vague complaint about an entire city or state); '
    '(4) it is NOT saying the pothole has already been repaired or thanking councils for fixing it. '
    'Return ONLY a single JSON object with keys: '
    '"is_valid" (boolean), "confidence" (integer 0 to 100), '
    '"road_name" (clean specific road/highway/spot name or ""), '
    '"locality" (specific Selangor/KL/Putrajaya taman/town/area or ""), '
    '"headline_en" (concise English translation if the text is in Chinese, else ""), '
    '"summary_en" (concise English summary if the text is in Chinese, else ""), and '
    '"reason" (one concise English summary under 120 characters).'
)
SPECIFIC_SPOT_PATTERN = re.compile(
    r'\b(?:Seksyen\s+[0-9U][0-9A-Za-z/]*|Section\s+[0-9]+|SS\s?[0-9]{1,2}(?:/[0-9A-Za-z]+)?|'
    r'USJ\s?[0-9]{1,2}(?:/[0-9A-Za-z]+)?|PJU\s?[0-9]{1,2}|PJS\s?[0-9]{1,2}|'
    r'Taman\s+[A-Za-z][A-Za-z0-9\-\'’]+|Bandar\s+[A-Za-z][A-Za-z0-9\-\'’]+|'
    r'(?:Kampung|Kg\.?)\s+[A-Za-z][A-Za-z0-9\-\'’]+|'
    r'(?:Simpang|Bulatan|Tol|Plaza\s+Tol|Lampu\s+Isyarat|Exit|KM\s*[0-9]+))\b',
    re.I,
)
BROAD_TOWNS = {
    'selangor', 'shah alam', 'klang', 'petaling', 'petaling jaya', 'subang', 'subang jaya',
    'puchong', 'kajang', 'gombak', 'selayang', 'rawang', 'ampang', 'bangi', 'semenyih',
    'banting', 'sepang', 'dengkil', 'cyberjaya', 'kuala selangor', 'hulu selangor',
    'sabak bernam', 'kuala langat', 'hulu langat', 'sungai buloh', 'kapar', 'meru',
    'kuala lumpur', 'putrajaya',
}
ROAD_STOP_WORDS = {'di', 'dekat', 'berdekatan', 'menghala', 'ke', 'arah', 'yang', 'dan', 'atau', 'ada', 'ni', 'ini',
                   'near', 'at', 'towards', 'heading', 'has', 'is', 'with', 'very', 'big', 'dangerous', 'please',
                   'fasa', 'phase', 'sebelum', 'selepas', 'berlubang', 'rosak', 'pecah'}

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
        noise_excludes = '' if language == 'zh' else ' -F1 -MotoGP -Newsom -Kenya'
        query = f'({hazard}) ({" OR ".join(terms)}){noise_excludes} -is:retweet'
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
    raw_text = text or ''
    pos = 0
    while True:
        match = ROAD_PATTERN.search(raw_text, pos)
        if not match:
            return ''
        candidate = match.group(1).strip()
        lower = candidate.lower()
        tokens = candidate.split()
        next_pos = match.start() + len(tokens[0])
        if lower == 'federal highway':
            after = raw_text[match.end():match.end() + 40]
            if re.match(r'\s+(?:money|funding|funds?|bill|act|budget|grants?|administration|trust|program|tax)\b', after, re.I):
                pos = match.end()
                continue
        if len(tokens) >= 2 and tokens[0].lower().rstrip('.') in {'jalan', 'jln', 'lebuhraya', 'lebuh', 'lorong', 'lrg'}:
            second = tokens[1].strip('.,;:!?()[]').lower()
            if lower != 'lebuhraya persekutuan' and second in GENERIC_ROAD_SECOND_WORDS:
                pos = next_pos
                continue
        kept = []
        for index, token in enumerate(tokens):
            clean = token.strip('.,;:!?()[]')
            if not clean:
                continue
            if index >= 2 and clean.lower() in ROAD_STOP_WORDS:
                break
            kept.append(clean)
        if kept:
            return ' '.join(kept)[:80]
        pos = next_pos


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
    from gemini_rate_limit import note_rate_limited, wait_gemini_slot
    while queue:
        model = queue.pop(0)
        if not model or model in tried:
            continue
        tried.add(model)
        if not wait_gemini_slot(model, priority=True):
            continue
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
            if error.code == 429:
                note_rate_limited(model)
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


def _parse_text_verify_json(text):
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
    if not isinstance(parsed, dict) or not isinstance(parsed.get('is_valid'), bool):
        return None
    try:
        confidence = max(0, min(100, int(round(float(parsed.get('confidence', 75))))))
    except (TypeError, ValueError):
        confidence = 75
    return {
        'is_valid': parsed['is_valid'],
        'confidence': confidence,
        'road_name': ' '.join(str(parsed.get('road_name') or '').split())[:80],
        'locality': ' '.join(str(parsed.get('locality') or '').split())[:80],
        'headline_en': ' '.join(str(parsed.get('headline_en') or '').split())[:180],
        'summary_en': ' '.join(str(parsed.get('summary_en') or '').split())[:300],
        'reason': ' '.join(str(parsed.get('reason') or '').split())[:140],
    }


def verify_x_pothole_post(raw_text):
    """Stage-2 semantic filter for X pothole candidates using free Gemini Flash Lite when configured."""
    api_key = (os.environ.get('GEMINI_API_KEY') or '').strip()
    if not api_key:
        return None
    configured = (os.environ.get('SELANGOR_VISION_MODEL') or '').strip()
    models = [configured] if configured else ['gemini-3.5-flash-lite', 'gemini-3.8-flash']
    payload = {
        'contents': [{'parts': [
            {'text': f'{TEXT_VERIFY_PROMPT}\n\nPost:\n{raw_text[:600]}'},
        ]}],
        'generationConfig': {'responseMimeType': 'application/json', 'temperature': 0.0},
    }
    encoded = json.dumps(payload).encode('utf-8')
    from gemini_rate_limit import note_rate_limited, wait_gemini_slot
    for model in models:
        if not model:
            continue
        if not wait_gemini_slot(model):
            continue
        url = f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}'
        request = Request(url, data=encoded, headers={'Content-Type': 'application/json', 'Accept': 'application/json'})
        try:
            with urlopen(request, context=TLS, timeout=15) as response:
                body = json.loads(response.read(128 * 1024))
            parts = body.get('candidates', [{}])[0].get('content', {}).get('parts', [])
            text = '\n'.join(str(p.get('text') or '') for p in parts if isinstance(p, dict) and not p.get('thought'))
            parsed = _parse_text_verify_json(text)
            if parsed is not None:
                return parsed
        except HTTPError as err:
            if err.code == 429:
                note_rate_limited(model)
            continue
        except (OSError, ValueError, LookupError, TypeError):
            continue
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


def map_features(reports, *, public_origin='', as_of=None, include_historical=False, district=None):
    as_of = as_of or x_flood.now()
    cutoff = as_of - timedelta(days=POTHOLE_DAYS)
    dist_filter = str(district or '').strip().upper()
    if dist_filter in ('', 'ALL'):
        dist_filter = ''
    features = []
    for item in reports:
        coords = item.get('coordinates')
        if not isinstance(coords, (list, tuple)) or len(coords) != 2:
            continue
        lon, lat = point(coords[0], coords[1])
        if lon is None or lat is None:
            continue
        item_dist = str(item.get('district') or 'Selangor').strip()
        if dist_filter and item_dist.upper() != dist_filter:
            continue
        published = x_flood.parse_time(item['published']).astimezone(MYT)
        is_historical = published < cutoff
        if is_historical and not include_historical:
            continue
        severity = item.get('severity') or 'Unverified'
        color = '#a855f7' if is_historical else SEVERITY_COLORS.get(severity, SEVERITY_COLORS['Unverified'])
        raw_url = str(item.get('url') or '').strip()
        if raw_url.startswith('/full/pothole-photo/'):
            raw_url = '/map/pothole-photo/' + raw_url.removeprefix('/full/pothole-photo/')
        if raw_url.startswith('/') and public_origin:
            full_url = public_origin.rstrip('/') + raw_url
        else:
            full_url = raw_url
        age_hours = max(0.0, (as_of - published).total_seconds() / 3600)
        age_label = 'Past 24 hours' if age_hours < 24 else f'{int(age_hours // 24)}d ago'
        sk = item.get('source_kind')
        if sk == 'community':
            source_label = 'Community photo report'
        elif sk == 'news':
            source_label = item.get('verification_status') or 'Online news (RSS)'
        else:
            source_label = 'X (Social Media) · unverified'
        hl_en = item.get('headline_en')
        desc_en = item.get('description_en')
        orig_hl = item.get('headline') or 'Reported pothole'
        orig_desc = item.get('description') or orig_hl
        props = {
            'Location': item.get('road_name') or item.get('district') or 'Selangor road',
            'District': item_dist,
            'Verification': item.get('verification_status') or 'Unverified',
            'Severity': severity,
            'Headline': hl_en or orig_hl,
            'Description': desc_en or orig_desc,
            'Language': x_flood.LANGUAGE_LABELS.get(item.get('language') or 'unknown', 'Unspecified'),
            'Reported (MYT)': published.strftime('%d %b %Y, %H:%M MYT'),
            'Report age': age_label,
            'Archive status': 'Historical (>14d archived)' if is_historical else 'Recent (≤14d)',
            'is_historical': is_historical,
            'Location precision': item.get('precision') or 'Approximate',
            'Source': source_label,
            'marker-color': color,
            'fill': color,
            'stroke': '#2e1065' if is_historical else '#1f1305',
        }
        if hl_en:
            props['Original headline (ZH)'] = orig_hl
            if desc_en and orig_desc != orig_hl:
                props['Original text (ZH)'] = orig_desc
            props['Translation'] = item.get('translation_note') or 'Auto-translated from Chinese'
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

    def __init__(self, store, places, *, token=None, demo=False, config_path=QUERIES_PATH, search=None, verifier=None, text_verifier=None, clock=x_flood.now):
        self.store = store
        self.places = places
        self.config = read_config(config_path)
        self.token = (token or '').strip() or None
        self.demo = bool(demo)
        self.search = search or (lambda params: x_flood.search_x(self.token, params))
        self.verifier = verifier or verify_pothole_image
        self.text_verifier = text_verifier if text_verifier is not None else (None if self.demo else verify_x_pothole_post)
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

    @staticmethod
    def _pick_best_geocode(rows, anchor_coords=None, max_km=18.0):
        candidates = []
        for row in rows:
            lon, lat = point(row.get('lon'), row.get('lat'))
            if lon is None or lat is None:
                continue
            dist_km = 0.0
            if anchor_coords is not None:
                dlat = (lat - anchor_coords[1]) * 111.0
                dlon = (lon - anchor_coords[0]) * 111.0 * 0.998
                dist_km = (dlat * dlat + dlon * dlon) ** 0.5
                if dist_km > max_km:
                    continue
            is_highway = 0 if row.get('class') == 'highway' else 1
            candidates.append((is_highway, dist_km, [round(lon, 5), round(lat, 5)]))
        if not candidates:
            return None
        candidates.sort(key=lambda item: (item[0], item[1]))
        return candidates[0][2]

    def geocode_road(self, road_name, locality='', *, anchor_coords=None):
        road_clean = ' '.join(str(road_name or '').split())
        loc_clean = ' '.join(str(locality or '').split())
        if not road_clean:
            return None
        # Never geocode a bare numbered road (e.g. "Jalan 5") without a locality.
        if GENERIC_NUMBERED_ROAD.match(road_clean) and not loc_clean:
            return None
        anchor_key = f'{anchor_coords[0]:.2f},{anchor_coords[1]:.2f}' if anchor_coords else ''
        query_key = f'{road_clean}|{loc_clean}|{anchor_key}'.strip().lower()
        with self.lock:
            if query_key in self.geocode_cache:
                return self.geocode_cache[query_key]
        if self.demo:
            return None

        # 1. Instant zero-network lookup against Selangor's 13,583 OSM roads & 1,381 landmarks.
        try:
            from local_geocoder import lookup_local_road
            local_xy = lookup_local_road(road_clean, loc_clean, anchor_coords=anchor_coords)
            if local_xy:
                with self.lock:
                    self.geocode_cache[query_key] = local_xy
                return local_xy
        except Exception:
            pass

        queries = []
        if loc_clean:
            queries.append(f'{road_clean}, {loc_clean}, Selangor, Malaysia')
            if ',' in loc_clean:
                primary_loc = loc_clean.split(',', 1)[0].strip()
                queries.append(f'{road_clean}, {primary_loc}, Malaysia')
            queries.append(f'{road_clean}, {loc_clean}, Malaysia')
        if not GENERIC_NUMBERED_ROAD.match(road_clean):
            queries.append(f'{road_clean}, Selangor, Malaysia')

        coords = None
        seen_q = set()
        for q in queries:
            q_norm = q.lower()
            if q_norm in seen_q:
                continue
            seen_q.add(q_norm)
            # Respect Nominatim's 1 req/sec policy.
            wait = 1.1 - (time.monotonic() - self.last_geocode)
            if wait > 0:
                time.sleep(wait)
            self.last_geocode = time.monotonic()
            url = 'https://nominatim.openstreetmap.org/search?' + urlencode({
                'q': q, 'format': 'json', 'limit': 5, 'countrycodes': 'my',
                'viewbox': '100.75,3.94,102.02,2.55', 'bounded': 1,
            })
            try:
                req = Request(url, headers={'User-Agent': 'SelangorMonitoringDashboard/2.0 (pothole-geocoder)'})
                with urlopen(req, context=TLS, timeout=8) as response:
                    rows = json.loads(response.read(64 * 1024))
                if isinstance(rows, list) and rows:
                    coords = self._pick_best_geocode(rows, anchor_coords=anchor_coords)
                    if coords:
                        break
            except (OSError, HTTPError, ValueError, KeyError):
                continue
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

    def current_reports(self, include_historical=False):
        if self.demo:
            return list(self.demo_items)
        if self.store is None:
            return []
        since = None if include_historical else (utc_now() - timedelta(days=POTHOLE_DAYS))
        return self.store.recent_potholes(since)

    def geojson(self, public_origin='', *, include_historical=False, district=None):
        return map_features(
            self.current_reports(include_historical=include_historical),
            public_origin=public_origin,
            as_of=self.clock(),
            include_historical=include_historical,
            district=district,
        )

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
        if PROMO_OR_SPAM.search(text):
            return None
        if x_flood.news.OUT_OF_STATE.search(text) or x_flood.ZH_OUT_OF_STATE.search(text):
            return None
        if NON_SELANGOR_NOISE.search(text):
            return None

        road_name = extract_road_name(text)
        zh_road_hit = ZH_ROAD_PATTERN.search(text) if not road_name else None
        if zh_road_hit:
            road_name = zh_road_hit.group(1)
        specific_spot = SPECIFIC_SPOT_PATTERN.search(text)
        found_places, _ = x_flood.resolve_places(text, self.places)
        has_zh_context = bool(ZH_POTHOLE_IMPACT.search(text))
        has_selangor_anchor = bool(
            found_places or SELANGOR_ANCHOR_HANDLES.search(text) or SELANGOR_HIGHWAY_ANCHOR.search(text)
        )
        if not has_selangor_anchor:
            return None
        unambiguous_place = any(p['name'].lower() not in AMBIGUOUS_PLACES for p in found_places)
        unambiguous_road = bool(road_name) and road_name.lower() not in AMBIGUOUS_PLACES
        if not (has_zh_context or unambiguous_place or unambiguous_road or MALAYSIA_CONTEXT.search(text)):
            return None
        point_places = [p for p in found_places if not p.get('area') and p.get('coordinates')]
        specific_points = [p for p in point_places if p['name'].lower() not in BROAD_TOWNS]
        # Skip vague city/district-wide rants that do not name a road, highway, taman, or section.
        if not (road_name or specific_spot or specific_points):
            return None

        # Stage-2 semantic filter (free Gemini Flash Lite when configured) catches politics,
        # metaphors, jokes, foreign locations, and non-actionable posts that bypass keywords.
        ai_check = self.text_verifier(raw_text) if self.text_verifier else None
        if ai_check is not None:
            if not ai_check['is_valid'] and ai_check['confidence'] >= 60:
                return None
            if ai_check['road_name'] and not road_name:
                road_name = ai_check['road_name']

        locality = (
            (ai_check['locality'] if ai_check and ai_check.get('locality') else '')
            or (specific_points[0]['name'] if specific_points
                else (point_places[0]['name'] if point_places else (found_places[0]['name'] if found_places else '')))
        )
        geocode_target = road_name or (specific_spot.group(0).strip() if specific_spot else '')
        anchor_coords = (
            specific_points[0]['coordinates'] if specific_points
            else (point_places[0]['coordinates'] if point_places else None)
        )
        coords = self.geocode_road(geocode_target, locality, anchor_coords=anchor_coords) if geocode_target else None
        precision = 'Geocoded road (approximate)' if coords else 'Named locality (approximate)'
        if not coords and specific_points:
            coords = specific_points[0]['coordinates']
        elif not coords and point_places and (road_name or specific_spot):
            coords = point_places[0]['coordinates']
        if not coords:
            return None

        lon, lat = coords[0], coords[1]
        district = infer_district(lon, lat)
        language = x_flood.detect_language(text)
        first_line = next((line.strip() for line in raw_text.splitlines() if line.strip()), raw_text)
        headline = x_flood.clean_excerpt(first_line, 120) or 'Pothole report on X'
        description = x_flood.clean_excerpt(raw_text, 280) or headline
        spot_label = road_name or (specific_spot.group(0).strip() if specific_spot else '')
        display_road = spot_label or locality or f'Road in {district}'
        if spot_label and locality:
            loc_head = locality.split(',', 1)[0].strip().lower()
            if locality.lower() not in spot_label.lower() and spot_label.lower() not in locality.lower():
                if loc_head and loc_head in spot_label.lower():
                    if district and district.lower() not in spot_label.lower():
                        display_road = f'{spot_label}, {district}'
                else:
                    display_road = f'{spot_label}, {locality}'
        ai_summary = f"AI triage: {ai_check['reason']}" if (ai_check and ai_check.get('reason')) else None
        hl_en, desc_en, tr_note = None, None, None
        try:
            import zh_translator
            hl_en, desc_en, tr_note = zh_translator.ensure_english_fields(
                headline,
                description,
                ai_headline_en=(ai_check or {}).get('headline_en'),
                ai_description_en=(ai_check or {}).get('summary_en'),
            )
        except Exception:
            pass
        result = {
            'report_id': f'x-{identifier}',
            'source_kind': 'x_social',
            'url': f'https://x.com/i/web/status/{identifier}',
            'road_name': display_road[:100],
            'district': district,
            'severity': 'Unverified',
            'verification_status': 'Unverified social report',
            'ai_confidence': None,
            'ai_reason': ai_summary,
            'language': language,
            'headline': headline,
            'description': description,
            'published': published.isoformat(),
            'coordinates': [round(float(lon), 5), round(float(lat), 5)],
            'precision': precision,
            'demo': False,
        }
        if hl_en:
            result['headline_en'] = hl_en
        if desc_en:
            result['description_en'] = desc_en
        if tr_note:
            result['translation_note'] = tr_note
        return result

    def check_news_rss(self):
        """Scrape free Google News RSS (BM/EN) + Oriental Daily Central/Society ZH RSS for Selangor potholes."""
        if self.demo or self.store is None:
            return 0
        feeds = (
            ('BM/EN', 'Google News Malaysia', 'https://news.google.com/rss/search?' + urlencode({
                'q': '("jalan berlubang" OR "lubang jalan" OR pothole OR potholes) (Selangor OR "Kuala Lumpur" OR Putrajaya) when:14d',
                'hl': 'ms', 'gl': 'MY', 'ceid': 'MY:ms',
            })),
            ('ZH', 'Oriental Daily', 'https://www.orientaldaily.com.my/rss/central'),
            ('ZH', 'Oriental Daily', 'https://www.orientaldaily.com.my/rss/society'),
        )
        seen_ids = set(self.state.get('seen_news_ids') or [])
        items_to_save = []
        cutoff = self.clock() - timedelta(days=POTHOLE_DAYS)
        gnews_calls = 0
        for lang, default_pub, rss_url in feeds:
            if 'news.google.com' in rss_url:
                if gnews_calls > 0:
                    time.sleep(2.0)
                gnews_calls += 1
            try:
                entries = x_flood.news.fetch_google_news_rss(rss_url, default_publisher=default_pub)
            except Exception:
                continue
            cap = 100 if default_pub == 'Oriental Daily' else 20
            for entry in entries[:cap]:
                rid = 'news-' + hashlib.sha256(entry['url'].encode()).hexdigest()[:16]
                if rid in seen_ids or entry['published'] < cutoff:
                    continue
                # Fast pre-filter before recording/classifying general Oriental Daily feeds.
                blob = f"{entry['headline']}. {entry['description']}"
                if not (POTHOLE_IMPACT.search(blob) or ZH_POTHOLE_IMPACT.search(blob)):
                    continue
                seen_ids.add(rid)
                fake_post = {
                    'id': rid,
                    'created_at': entry['published'].astimezone(UTC).strftime('%Y-%m-%dT%H:%M:%SZ'),
                    'text': blob,
                }
                try:
                    classified = self.classify_x_post(fake_post)
                except Exception:
                    classified = None
                if classified:
                    classified['report_id'] = rid
                    classified['source_kind'] = 'news'
                    classified['url'] = entry['url']
                    classified['headline'] = entry['headline'][:120]
                    classified['description'] = entry['description'][:280]
                    classified['verification_status'] = f"Online news ({entry['publisher']})"
                    try:
                        import zh_translator
                        from_gemini = '(Gemini)' in str(classified.get('translation_note') or '')
                        hl_en, desc_en, tr_note = zh_translator.ensure_english_fields(
                            classified['headline'],
                            classified['description'],
                            ai_headline_en=classified.get('headline_en') if from_gemini else None,
                            ai_description_en=classified.get('description_en') if from_gemini else None,
                        )
                        if hl_en:
                            classified['headline_en'] = hl_en
                        else:
                            classified.pop('headline_en', None)
                        if desc_en:
                            classified['description_en'] = desc_en
                        else:
                            classified.pop('description_en', None)
                        if tr_note:
                            classified['translation_note'] = tr_note
                        else:
                            classified.pop('translation_note', None)
                    except Exception:
                        pass
                    items_to_save.append(classified)
        if items_to_save:
            self.store.save_pothole_reports(items_to_save, utc_now())
        with self.lock:
            self.state['seen_news_ids'] = list(seen_ids)[-300:]
            self._save_state()
        return len(items_to_save)

    def check_once(self):
        if self.demo:
            return
        news_saved = 0
        try:
            news_saved = self.check_news_rss()
        except Exception:
            news_saved = 0
        if not self.token or self.disabled:
            if news_saved:
                self.note(f'News RSS check complete · {news_saved} mapped pothole news saved.')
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
                if news_saved:
                    self.note(f'News RSS saved {news_saved} potholes; X paused on {outcome}.')
                return

        with self.lock:
            self.last_check = utc_now().isoformat()
            self.state['last_check'] = self.last_check
            self._save_state()
            used = self.state['used']
        self.note(f'Check complete · {saved_count} X + {news_saved} news potholes saved · {used}/{self.config["daily_post_limit"]} X counted today.')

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
        if self.demo:
            return
        interval = self.config['interval_minutes'] * 60
        if self.last_check and self.token:
            try:
                elapsed = (utc_now() - x_flood.parse_time(self.last_check).astimezone(UTC)).total_seconds()
                remaining = interval - elapsed
                if remaining > 0:
                    # Run the free RSS news scan once on startup without consuming X API budget.
                    try:
                        news_saved = self.check_news_rss()
                    except Exception:
                        news_saved = 0
                    mins = max(1, int((remaining + 59) // 60))
                    extra = f' ({news_saved} new pothole news pinned)' if news_saved else ''
                    self.note(f'Recent pothole check completed{extra}; next X check in ~{mins} min.')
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
