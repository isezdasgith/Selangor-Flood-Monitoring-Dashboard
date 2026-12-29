import argparse
import hashlib
import html
import json
import os
import re
import ssl
import tempfile
import threading
import time
import unicodedata
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET


PORT = 8772
INTERVAL_SECONDS = 15 * 60
GEOLIBRE_ORIGINS = {'https://web.geolibre.app', 'https://geolibre.app', 'https://share.geolibre.app'}
REPORT_DAYS = 7
OUTLINE_HOURS = 72
AGE_BANDS = (
    (1, 'Past 24 hours', '#ff515b'),
    (3, '1 to under 3 days', '#ff913d'),
    (5, '3 to under 5 days', '#f4d350'),
    (8, '5 to 7 days', '#62a8ff'),
)
MYT = timezone(timedelta(hours=8))
ROOT = Path(__file__).resolve().parent
TLS = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
TLS.load_default_certs()
SOURCES = {
    'Media Selangor': ('https://mediaselangor.com/', 'https://mediaselangor.com/ms/category/selangor'),
    'Bernama': ('https://www.bernama.com/en/general/index.php', 'https://www.bernama.com/en/region/index.php'),
    'Sinar Harian': ('https://www.sinarharian.com.my/Selangor-KL',
                    'https://www.sinarharian.com.my/tags?query=banjir-kilat'),
    'The Star': ('https://www.thestar.com.my/metro/metro-news', 'https://www.thestar.com.my/news/nation'),
    'Utusan Malaysia': ('https://www.utusan.com.my/category/nasional/tragedi/', 'https://www.utusan.com.my/tag/banjir/'),
}
GOOGLE_NEWS_RSS_FEEDS = (
    ('BM', 'Google News Malaysia', 'https://news.google.com/rss/search?' + urlencode({
        'q': '(banjir OR "banjir kilat" OR "dinaiki air") (Selangor OR "Kuala Lumpur" OR Putrajaya) when:7d',
        'hl': 'ms', 'gl': 'MY', 'ceid': 'MY:ms',
    })),
    ('EN', 'Google News Malaysia', 'https://news.google.com/rss/search?' + urlencode({
        'q': '("flash flood" OR flooding OR flooded) (Selangor OR "Kuala Lumpur" OR Putrajaya) when:7d',
        'hl': 'en-MY', 'gl': 'MY', 'ceid': 'MY:en',
    })),
    ('ZH', 'Oriental Daily', 'https://www.orientaldaily.com.my/rss/central'),
    ('ZH', 'Oriental Daily', 'https://www.orientaldaily.com.my/rss/society'),
)
ZH_NEWS_IMPACT = re.compile(r'(?:突发水灾|闪电水灾|发生水灾|严重水灾|水灾|淹水|水淹|道路积水|严重积水|积水|河水泛滥)')
ZH_NEWS_ADVISORY = re.compile(
    r'(?:预计|预测|警报|警告|预警|防范|演习|模拟|治水计划|防洪工程|拨款|已退水|退水了|没有水灾|无水灾|'
    r'援助|捐款|赈灾|筹款|慰问|印尼|泰国|菲律宾|越南|日本|尼泊尔|中国)'
)
ZH_NEWS_OUT_OF_STATE = re.compile(r'(?:吉兰丹|登嘉楼|彭亨|柔佛|槟城|霹雳|吉打|玻璃市|森美兰|马六甲|沙巴|砂拉越|纳闽)')
ZH_NEWS_PLACE_MAP = {
    '巴生港口': 'Pelabuhan Klang', '巴生': 'Klang', '莎阿南': 'Shah Alam', '沙亚南': 'Shah Alam',
    '实达阿南': 'Setia Alam', '八打灵再也': 'Petaling Jaya', '八打灵': 'Petaling', '梳邦再也': 'Subang Jaya',
    '双溪毛糯': 'Sungai Buloh', '蒲种': 'Puchong', '双威': 'Bandar Sunway', '哥打白沙罗': 'Kota Damansara',
    '加埔': 'Kapar', '中路': 'Kampong Meru', '班达马兰': 'Kampong Pendamaran', '太子园': 'Taman Sri Muda',
    '鹅唛': 'Gombak', '士拉央': 'Kampong Selayang', '黑风洞': 'Batu Caves', '万挠': 'Rawang',
    '新古毛': 'Kuala Kubu Baharu', '乌鲁雪兰莪': 'Hulu Selangor', '乌雪': 'Hulu Selangor', '峇冬加里': 'Batang Kali',
    '安邦': 'Kuala Ampang', '加影': 'Kajang', '士毛月': 'Semenyih', '万宜': 'Bangi', '无拉港': 'Kampung Baru Balakong',
    '沙登': 'Serdang', '史里肯邦安': 'Seri Kembangan', '乌鲁冷岳': 'Hulu Langat', '乌冷': 'Hulu Langat',
    '万津': 'Banting', '仁嘉隆': 'Jenjarum', '瓜拉冷岳': 'Kuala Langat', '雪邦': 'Sepang',
    '赛城': 'Cyberjaya', '龙溪': 'Dengkil', '瓜拉雪兰莪': 'Kuala Selangor', '瓜雪': 'Kuala Selangor',
    '适耕庄': 'Sekinchan', '沙白安南': 'Sabak Bernam', '大港': 'Sungai Besar',
    # Kuala Lumpur & Putrajaya
    '布城医院': 'Hospital Putrajaya', '布城': 'Putrajaya',
    '吉隆坡': 'Kuala Lumpur', '隆市': 'Kuala Lumpur',
    '帝沙班丹': 'Desa Pandan, Kuala Lumpur', '蕉赖': 'Cheras, Kuala Lumpur',
    '甲洞': 'Kepong, Kuala Lumpur', '文良港': 'Setapak, Kuala Lumpur',
    '旺沙玛珠': 'Wangsa Maju, Kuala Lumpur', '斯迪亚旺沙': 'Setiawangsa, Kuala Lumpur',
    '孟沙': 'Bangsar, Kuala Lumpur', '班底谷': 'Bangsar, Kuala Lumpur',
    '冼都': 'Sentul, Kuala Lumpur', '十五碑': 'Brickfields, Kuala Lumpur',
    '大城堡': 'Sri Petaling, Kuala Lumpur', '古仔鸿图园': 'Sri Petaling, Kuala Lumpur',
    '武吉加里尔': 'Bukit Jalil, Kuala Lumpur', '泗岩沫': 'Segambut, Kuala Lumpur',
    '敦拉萨镇': 'Bandar Tun Razak, Kuala Lumpur', '新街场': 'Sungai Besi, Kuala Lumpur',
    '旧巴生路': 'Old Klang Road, Kuala Lumpur', '蒂蒂旺沙': 'Titiwangsa, Kuala Lumpur',
    '武吉免登': 'Masjid Jamek, Kuala Lumpur', '增江': 'Kepong, Kuala Lumpur',
    '古晋路': 'Jalan Kuching, Kuala Lumpur',
}
ARTICLE_BODY = {
    'Sinar Harian': ('div', 'id', 'articleText'),
    'The Star': ('div', 'id', 'story-body'),
    'Utusan Malaysia': ('div', 'class', 'elementor-widget-theme-post-content'),
}
TOPIC = re.compile(r'\b(?:banjir|flood(?:s|ing|water|waters|ed)?|inundat(?:ion|ed))\b', re.I)
IMPACT = re.compile(
    r'\b(?:dilanda banjir|dinaiki air|ditenggelami air|digenangi air|kawasan terjejas termasuk|'
    r'kawasan(?: yang dilaporkan)? terjejas ialah|banjir(?: kilat)? (?:melanda|berlaku|di|yang melanda)|'
    r'flood(?:s|ing)? (?:hit|struck|affected|in|at|swept)|flooded|inundated|'
    r'flood(?:s|ing)? (?:was |were )?(?:also )?reported (?:at|in)|'
    r'(?:flood[- ]affected|affected) areas (?:include|included|were)|'
    r'banjir kilat|flash flood(?:s)?|susulan (?:kejadian )?banjir|resulting in flooding)\b', re.I,
)
SHELTER = re.compile(
    r'\b(?:dipindahkan (?:ke|dan ditempatkan)|pusat pemindahan sementara|PPS|'
    r'evacuated to|relocated to|temporary relief cent(?:re|er)s?|shelters?)\b', re.I,
)
ADVISORY = re.compile(
    r'\b(?:ramalan|forecast|simulasi|simulation|berpotensi|potential|'
    r'kesiapsiagaan|preparedness|siap\s+siaga|insurans\s+banjir|flood\s+insurance|'
    r'dry\s+flood\s+detention\s+pond|will\s+build\s+a?\s*(?:dry\s+)?(?:detention|retention)\s+pond|'
    r'projek\s+(?:tebatan|mitigasi|pencegahan)\s+banjir|tebatan\s+banjir|'
    r'flood\s+mitigation\s+(?:project|plan|effort|efforts|budget|works?)|langkah\s+mitigasi|'
    r'rancang.{0,30}strategi|strategi\s+tangani\s+banjir|pelan\s+jangka\s+panjang|'
    r'kerja\s+pembersihan\s+saliran|pembersihan\s+longkang|'
    r'pasca\s+banjir|post[- ]flood|berjaya\s+noktahkan|sudah\s+surut|telah\s+surut|beransur\s+pulih|'
    r'keadaan\s+masih\s+terkawal)\b',
    re.I,
)
KLANG_VALLEY = re.compile(r'\b(?:lembah\s+klang|klang\s+valley)\b', re.I)
SPECIFIC_LOCALITY_HINT = re.compile(
    r'\b((?:Taman|Kampung|Kg\.?|Bandar|Pekan|Jalan|Jln\.?|Persiaran|Seksyen|Section|Desa|Pangsapuri|Flat|Kondominium)\s+'
    r'[A-Za-z0-9][A-Za-z0-9/\-\'’]*(?:\s+[A-Za-z0-9][A-Za-z0-9/\-\'’]*){0,3})\b',
    re.I,
)
LOCALITY_STOP_WORDS = {
    'yang', 'di', 'dan', 'atau', 'untuk', 'bagi', 'ke', 'dari', 'pada', 'dengan', 'sekitar', 'berhampiran',
    'in', 'at', 'to', 'for', 'of', 'and', 'or', 'near', 'with', 'from', 'after', 'before', 'reduce', 'prevent',
    'banjir', 'kilat', 'flood', 'floods', 'flooding', 'selangor', 'malaysia', 'perumahan', 'rekreasi',
}
FLOOD_VERIFY_PROMPT = (
    'You filter news articles for a live Selangor, Malaysia flood-incident map. '
    'Err on the side of KEEPING genuine flood reports. '
    'Return is_active_flood=true if the article reports an ACTUAL current or recent flood/flash-flood incident '
    'in Selangor, Kuala Lumpur, or Putrajaya (water flooding roads/homes/vehicles/hospitals, burst bund/overflowing pond causing flooding, stranded motorists, '
    'active evacuations, emergency response to an ongoing flood, or urgent recurring flood damage affecting residents). '
    'Return is_active_flood=false ONLY when there is NO active/recent flood incident being reported — specifically: '
    '(1) purely future flood-mitigation projects (building new detention ponds, budgets, contractors, 2035 strategy plans); '
    '(2) routine weather forecasts, standby readiness, drain cleaning, or flood insurance/opinion pieces with no current flood; '
    '(3) articles announcing that flooding has completely ended/subsided/been resolved; '
    '(4) floods occurring only outside Selangor, Kuala Lumpur, and Putrajaya (other Malaysian states or other countries). '
    'Also extract up to 5 specific flooded neighbourhoods/tamans/kampungs/seksyens/roads/hospitals in Selangor, Kuala Lumpur, or Putrajaya (NOT whole districts if specific places are named) '
    'into "specific_locations" (array of strings, empty if none). '
    'Return ONLY a single JSON object with keys: '
    '"is_active_flood" (boolean), "confidence" (integer 0 to 100), '
    '"specific_locations" (array of strings), '
    '"headline_en" (concise English translation of the headline if it is in Chinese, else ""), '
    '"summary_en" (1-2 sentence English summary if the text is in Chinese, else ""), and '
    '"reason" (one concise sentence under 120 characters).'
)
_GEOCODE_LOCK = threading.Lock()
_GEOCODE_CACHE = {}
_LAST_GEOCODE = 0.0
HEADLINE_IMPACT = re.compile(
    r'^(?:banjir(?: kilat)?|flood(?:s|ing)?|flash floods?)\b.*?(?:[:,]|\b(?:melanda|hit|struck|di|in)\b)', re.I,
)
REGION_LIST = re.compile(r'\b(?:beberapa kawasan|kawasan(?: yang dilaporkan)? terjejas (?:termasuk|ialah)|'
                         r'(?:several|multiple) (?:areas|parts)|affected areas (?:include|included|were))\b', re.I)
OUT_OF_STATE = re.compile(r'\b(?:perak|kedah|kelantan|terengganu|pahang|johor|melaka|'
                          r'negeri sembilan|sabah|sarawak|perlis|pulau pinang|penang|'
                          r'labuan)\b', re.I)
DATELINE = re.compile(
    r"^([A-Z][A-Z '’-]{1,40}?)(?:,\s*(?:\d{1,2}\s+[A-Z]+:\s*|[A-Z][a-z]+\s+\d{1,2}"
    r"\s*\(Bernama\)\s*[-–—]+\s*)|:\s+|\s+[–—-]\s+)",
)
SECTION_NUMBER = r'[a-z]?\s*\d{1,3}[a-z]?'
SECTION_LIST = re.compile(rf'\b(?:seksyen|sections?)\s+({SECTION_NUMBER}(?:\s+(?:dan|and|serta)\s+{SECTION_NUMBER})*)\b')
SECTION_NAME = re.compile(rf'^(?:seksyen|section)\s+({SECTION_NUMBER})\s+(.+)$')
LEGAL_SECTION = re.compile(r'^\s+(?:(?:of|under)\s+(?:the\s+)?)?(?:act|akta|enakmen|ordinance|regulations?)\b')


def geocode_selangor_locality(name, town_hint=''):
    """Geocode a specific Selangor road/landmark/taman using local OSM index first, then Nominatim fallback."""
    clean_name = ' '.join(str(name or '').split()).strip('.,;:!?()[]')
    clean_town = ' '.join(str(town_hint or '').split()).strip('.,;:!?()[]')
    if not clean_name or len(clean_name) < 4:
        return None
    cache_key = f'{clean_name}|{clean_town}'.lower()
    with _GEOCODE_LOCK:
        if cache_key in _GEOCODE_CACHE:
            return _GEOCODE_CACHE[cache_key]

    # 1. Instant zero-network lookup against Selangor's 13,583 OSM roads & 1,381 landmarks.
    try:
        from local_geocoder import lookup_local_road
        local_xy = lookup_local_road(clean_name, clean_town)
        if local_xy:
            with _GEOCODE_LOCK:
                _GEOCODE_CACHE[cache_key] = local_xy
            return local_xy
    except Exception:
        pass

    queries = []
    if clean_town and clean_town.lower() not in clean_name.lower():
        if clean_town.lower() in ('kuala lumpur', 'putrajaya'):
            queries.append(f'{clean_name}, {clean_town}, Malaysia')
        else:
            queries.append(f'{clean_name}, {clean_town}, Selangor, Malaysia')
            queries.append(f'{clean_name}, {clean_town}, Malaysia')
    queries.append(f'{clean_name}, Selangor, Malaysia')
    queries.append(f'{clean_name}, Kuala Lumpur, Malaysia')
    coords = None
    global _LAST_GEOCODE
    for q in queries:
        with _GEOCODE_LOCK:
            wait = 1.1 - (time.monotonic() - _LAST_GEOCODE)
            if wait > 0:
                time.sleep(wait)
            _LAST_GEOCODE = time.monotonic()
        url = 'https://nominatim.openstreetmap.org/search?' + urlencode({
            'q': q, 'format': 'json', 'limit': 3, 'countrycodes': 'my',
            'viewbox': '100.75,3.94,102.02,2.55', 'bounded': 1,
        })
        try:
            req = Request(url, headers={'User-Agent': 'SelangorFloodNews/2.0 (locality-geocoder)'})
            with urlopen(req, context=TLS, timeout=8) as response:
                rows = json.loads(response.read(64 * 1024))
            if isinstance(rows, list) and rows:
                for row in rows:
                    lon = float(row.get('lon'))
                    lat = float(row.get('lat'))
                    if 100.75 <= lon <= 102.02 and 2.55 <= lat <= 3.94:
                        coords = [round(lon, 5), round(lat, 5)]
                        break
                if coords:
                    break
        except (OSError, HTTPError, ValueError, TypeError, KeyError):
            continue
    with _GEOCODE_LOCK:
        _GEOCODE_CACHE[cache_key] = coords
    return coords


def extract_named_localities(text):
    """Extract specific Taman/Kampung/Jalan/Seksyen phrases that may not exist in Flood_News_Places.json."""
    found = []
    seen = set()
    for match in SPECIFIC_LOCALITY_HINT.finditer(text or ''):
        tokens = match.group(1).strip().split()
        kept = []
        for idx, token in enumerate(tokens):
            clean = token.strip('.,;:!?()[]"\'')
            if not clean:
                continue
            if idx >= 1 and clean.lower() in LOCALITY_STOP_WORDS:
                break
            kept.append(clean)
        if len(kept) < 2:
            continue
        label = ' '.join(kept)
        key = normalize(label)
        if key not in seen:
            seen.add(key)
            found.append(label)
    return found[:5]


def verify_flood_news_article(headline, paragraphs):
    """Stage-2 semantic check via free Gemini Flash Lite to reject non-flood projects/plans & extract exact spots."""
    api_key = (os.environ.get('GEMINI_API_KEY') or '').strip()
    if not api_key:
        return None
    configured = (os.environ.get('SELANGOR_VISION_MODEL') or '').strip()
    models = [configured] if configured else ['gemini-3.5-flash-lite', 'gemini-3.8-flash']
    excerpt = '\n'.join([headline, *paragraphs[:3]])[:1200]
    payload = {
        'contents': [{'parts': [{'text': f'{FLOOD_VERIFY_PROMPT}\n\nArticle:\n{excerpt}'}]}],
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
        req = Request(url, data=encoded, headers={'Content-Type': 'application/json', 'Accept': 'application/json'})
        try:
            with urlopen(req, context=TLS, timeout=15) as response:
                body = json.loads(response.read(128 * 1024))
            parts = body.get('candidates', [{}])[0].get('content', {}).get('parts', [])
            raw = '\n'.join(str(p.get('text') or '') for p in parts if isinstance(p, dict) and not p.get('thought')).strip()
            if raw.startswith('```'):
                raw = re.sub(r'^```(?:json)?\s*|\s*```$', '', raw, flags=re.I).strip()
            s, e = raw.find('{'), raw.rfind('}')
            if s == -1 or e <= s:
                continue
            parsed = json.loads(raw[s:e + 1])
            if not isinstance(parsed, dict) or not isinstance(parsed.get('is_active_flood'), bool):
                continue
            try:
                conf = max(0, min(100, int(round(float(parsed.get('confidence', 75))))))
            except (TypeError, ValueError):
                conf = 75
            locs = [str(x).strip()[:80] for x in (parsed.get('specific_locations') or []) if str(x).strip()][:5]
            return {
                'is_active_flood': parsed['is_active_flood'],
                'confidence': conf,
                'specific_locations': locs,
                'headline_en': ' '.join(str(parsed.get('headline_en') or '').split())[:180],
                'summary_en': ' '.join(str(parsed.get('summary_en') or '').split())[:300],
                'reason': ' '.join(str(parsed.get('reason') or '').split())[:140],
            }
        except HTTPError as err:
            if err.code == 429:
                note_rate_limited(model)
            continue
        except (OSError, ValueError, LookupError, TypeError):
            continue
    return None


def now():
    return datetime.now(MYT)


def compact(value):
    return ' '.join(value.split())


def normalize(value):
    value = unicodedata.normalize('NFKD', value.lower())
    value = ''.join(c for c in value if not unicodedata.combining(c))
    value = re.sub(r'[^a-z0-9]+', ' ', value).strip()
    words = {'kg': 'kampung', 'kampong': 'kampung', 'tmn': 'taman', 'sg': 'sungai', 'bkt': 'bukit'}
    return ' '.join(words.get(word, word) for word in value.split())


def fetch(url, timeout=14):
    request = Request(url, headers={'User-Agent': 'SelangorFloodNews/1.0 (GeoLibre local prototype)',
                                    'Accept': 'text/html,application/xhtml+xml'})
    with urlopen(request, timeout=timeout, context=TLS) as response:
        body = response.read(3_000_001)
        if len(body) > 3_000_000:
            raise ValueError('News page exceeds the response size limit')
        return body.decode(response.headers.get_content_charset() or 'utf-8', errors='replace')


class NewsHTML(HTMLParser):
    def __init__(self, value, body=None):
        super().__init__(convert_charrefs=True)
        self.links = []
        self.paragraphs = []
        self.meta = {}
        self.canonical = ''
        self.href = None
        self.label = []
        self.paragraph = None
        self.skip = False
        self.body = body
        self.body_depth = 0
        self.feed(value)

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if self.body and tag == self.body[0]:
            _, key, marker = self.body
            if self.body_depth or marker in (attrs.get(key) or '').split():
                self.body_depth += 1
        if tag == 'meta':
            self.meta[attrs.get('property') or attrs.get('name')] = attrs.get('content', '')
        elif tag == 'link' and attrs.get('rel') == 'canonical':
            self.canonical = attrs.get('href', '')
        elif tag == 'a':
            self.href, self.label = attrs.get('href'), []
        elif tag == 'img' and self.href and attrs.get('alt'):
            self.label.append(attrs['alt'])
        elif tag == 'p' and (self.body is None or self.body_depth):
            self.paragraph = []
        elif tag in {'script', 'style'}:
            self.skip = True

    def handle_data(self, value):
        if not self.skip:
            if self.href:
                self.label.append(value)
            if self.paragraph is not None:
                self.paragraph.append(value)

    def handle_endtag(self, tag):
        if self.body_depth and tag == self.body[0]:
            self.body_depth -= 1
        if tag == 'a' and self.href:
            self.links.append((self.href, compact(' '.join(self.label))))
            self.href = None
        elif tag == 'p' and self.paragraph is not None:
            self.paragraphs.append(compact(' '.join(self.paragraph)))
            self.paragraph = None
        elif tag in {'script', 'style'}:
            self.skip = False


def article_url(source, base, href):
    parsed = urlsplit(urljoin(base, href))
    if parsed.scheme != 'https':
        return None
    if source == 'Media Selangor' and parsed.hostname in {'mediaselangor.com', 'www.mediaselangor.com'}:
        if re.fullmatch(r'/(?:ms|en)/20\d{2}/\d{2}/\d+/?', parsed.path):
            return 'https://mediaselangor.com' + parsed.path.rstrip('/')
    if source == 'Bernama' and parsed.hostname in {'bernama.com', 'www.bernama.com'}:
        identifier = parse_qs(parsed.query).get('id', [''])[0]
        if re.fullmatch(r'/en/(?:[a-z_]+/)?news\.php', parsed.path) and identifier.isdecimal():
            return f'https://www.bernama.com/en/news.php?id={identifier}'
    if source == 'Sinar Harian' and parsed.hostname in {'sinarharian.com.my', 'www.sinarharian.com.my'}:
        if re.fullmatch(r'/article/\d+/edisi/selangor-kl/[^/]+/?', parsed.path, re.I):
            return 'https://www.sinarharian.com.my' + parsed.path.rstrip('/')
    if source == 'The Star' and parsed.hostname in {'thestar.com.my', 'www.thestar.com.my'}:
        if re.fullmatch(r'/(?:metro/(?:metro-news|community)|news/nation)/20\d{2}/\d{2}/\d{2}/[^/]+/?', parsed.path):
            return 'https://www.thestar.com.my' + parsed.path.rstrip('/')
    if source == 'Utusan Malaysia' and parsed.hostname in {'utusan.com.my', 'www.utusan.com.my'}:
        if re.fullmatch(r'/(?:nasional|berita)(?:/[a-z-]+)?/20\d{2}/\d{2}/[^/]+/?', parsed.path):
            return 'https://www.utusan.com.my' + parsed.path.rstrip('/') + '/'
    return None


def discover(source, listings):
    candidates, errors = {}, []
    for listing in listings:
        try:
            raw = fetch(listing)
            page_links = NewsHTML(raw).links
            if source == 'The Star':
                # Section pages render article cards from a JSON object embedded in the HTML.
                embedded = re.search(r'<script\b[^>]*>\s*var listing\s*=\s*(?=\{)', raw)
                if embedded:
                    listing_data, _ = json.JSONDecoder().raw_decode(raw[embedded.end():])
                    page_links = [(urljoin('https://www.thestar.com.my/', row['permalink']), row['article_title'])
                                  for row in listing_data.get('data', [])
                                  if isinstance(row, dict) and row.get('permalink') and row.get('article_title')] + page_links
            links = [(article_url(source, listing, url), html.unescape(label)) for url, label in page_links]
            if not any(url for url, _ in links):
                raise ValueError('No recognizable news links')
            for url, label in links:
                if url and TOPIC.search(label):
                    candidates[url] = label
        except (OSError, ValueError) as error:
            errors.append(f'{urlsplit(listing).path or "/"}: {error}')
    return list(candidates)[:20], errors


def published_time(value):
    try:
        timestamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        for fmt in ('%d/%m/%Y %I:%M %p', '%d/%m/%Y %H:%M:%S', '%d/%m/%Y %H:%M'):
            try:
                timestamp = datetime.strptime(value, fmt)
                break
            except ValueError:
                continue
        else:
            raise ValueError('Article publication time was missing or unrecognized') from None
    return (timestamp if timestamp.tzinfo else timestamp.replace(tzinfo=MYT)).astimezone(MYT)


def article_content(source, url, raw):
    page = NewsHTML(raw, ARTICLE_BODY.get(source))
    headline = compact(page.meta.get('og:title', ''))
    if not headline:
        raise ValueError('Article headline is missing')
    # The Star's article:published_time can label local wall time as UTC.
    date_field = 'cXenseParse:recs:publishtime' if source == 'The Star' else 'article:published_time'
    published = published_time(page.meta.get(date_field) or page.meta.get('datePublished', ''))
    if source == 'Media Selangor':
        content = re.search(r'<article\b[^>]*\bid=["\']full_content["\'][^>]*>(.*?)</article>', raw, re.I | re.S)
        paragraphs = NewsHTML(content[1]).paragraphs if content else []
    elif source == 'Bernama':
        first = next((i for i, p in enumerate(page.paragraphs) if re.search(r'\(Bernama\)\s*[-–]', p, re.I)), None)
        paragraphs = page.paragraphs[first:] if first is not None else []
    else:
        paragraphs = page.paragraphs
    paragraphs = [p for p in paragraphs if p and not p.startswith('--')
                  and not re.match(r'^(?:Artikel Berkaitan|Related stor(?:y|ies)|Baca juga)\s*:', p, re.I)][:9]
    if not paragraphs:
        raise ValueError('Article body could not be read')
    return headline, published, paragraphs, article_url(source, url, page.canonical) or url


def place_pattern(aliases):
    alternatives = '|'.join(map(re.escape, sorted(aliases, key=len, reverse=True)))
    return re.compile(r'\b(?:' + alternatives + r')\b') if alternatives else re.compile(r'(?!)')


def section_code(value):
    return re.sub(r'(?<!\d)0+(?=\d)', '', value.replace(' ', '')).upper()


class Places:
    def __init__(self, path, areas_path):
        records = json.loads(path.read_text(encoding='utf-8'))
        self.aliases = {}
        self.sections = {}
        self.towns = {}
        for record in records:
            self.add_aliases(record, record['aliases'])
            if record.get('section_context'):
                town = normalize(record['name'])
                for alias in [record['name'], *record.get('context_aliases', [])]:
                    self.towns[normalize(alias)] = town
            section = SECTION_NAME.fullmatch(normalize(record['name']))
            if section:
                number, town = section.groups()
                self.sections.setdefault((town, section_code(number)), {})[record['name']] = record
                self.towns[town] = town
        self.areas = {}
        for feature in json.loads(areas_path.read_text(encoding='utf-8'))['features']:
            self.areas[feature['id']] = feature['geometry']
            meta = feature['properties']
            place = {'name': meta['name'], 'precision': 'General area · exact flood extent unknown',
                     'area': feature['id'], 'boundary': meta['boundary'], 'boundary_source': meta.get('source', '')}
            self.add_aliases(place, meta['aliases'])
        self.pattern = place_pattern(self.aliases)
        self.locality_pattern = place_pattern(self.towns)

    def add_aliases(self, place, aliases):
        for alias in aliases:
            # Keep different places with the same alias. A boundary for the same place supersedes its point.
            self.aliases.setdefault(normalize(alias), {})[normalize(place['name'])] = place

    def localities(self, text):
        return {self.towns[hit[0]] for hit in self.locality_pattern.finditer(normalize(text))}

    def resolve(self, clause, report_town=None):
        cleaned_clause = KLANG_VALLEY.sub(' ', clause)
        text = normalize(re.sub(r'(?<=\d),\s*(?=[A-Za-z]?\s*\d)', ' and ', cleaned_clause))
        named = list(self.pattern.finditer(text))
        locations = {}
        review = set()
        for hit in named:
            candidates = self.aliases[hit[0]]
            place = candidates.get(hit[0])
            if place is None and len(candidates) == 1:
                place = next(iter(candidates.values()))
            if place:
                locations[place['name']] = place
            else:
                review.add(hit[0])

        towns = list(self.locality_pattern.finditer(text))
        clause_towns = {self.towns[hit[0]] for hit in towns}
        for mention in SECTION_LIST.finditer(text):
            if LEGAL_SECTION.match(text[mention.end():]):
                continue
            if any(hit.start() <= mention.start() and hit.end() >= mention.end() for hit in named):
                continue
            # An adjacent town qualifies this mention even when several towns appear in the article.
            qualifiers = {self.towns[hit[0]] for hit in towns
                          if (hit.end() <= mention.start() or mention.end() <= hit.start())
                          and text[min(hit.end(), mention.end()):max(hit.start(), mention.start())].strip()
                          in {'', 'di', 'in', 'at', 'of'}}
            scope = qualifiers or clause_towns or ({report_town} if report_town else set())
            town = next(iter(scope)) if len(scope) == 1 else None
            for value in re.split(r'\s+(?:dan|and|serta)\s+', mention[1]):
                number = section_code(value)
                candidates = self.sections.get((town, number), {})
                if len(candidates) == 1:
                    place = next(iter(candidates.values()))
                    locations[place['name']] = place
                else:
                    review.add(f'Seksyen {number}' + (f', {town.title()}' if town else ''))
        return list(locations.values()), review

    def find(self, clause):
        return self.resolve(clause)[0]


def flood_clauses(headline, paragraphs):
    # Skip articles whose headline is clearly a mitigation project, plan, standby advisory, or resolved notice.
    if ADVISORY.search(headline):
        return
    # Take only explicit incident wording, and cut each clause before an evacuation destination.
    head = SHELTER.split(headline, maxsplit=1)[0]
    if IMPACT.search(head) or HEADLINE_IMPACT.search(head):
        yield head, False
    for paragraph in paragraphs[:6]:
        for sentence in re.split(r'[.!?](?:\s+|$)', paragraph):
            clause = SHELTER.split(sentence, maxsplit=1)[0]
            if IMPACT.search(clause) and not ADVISORY.search(clause):
                yield clause, True


def classify(source, url, raw, places):
    headline, published, paragraphs, url = article_content(source, url, raw)
    dateline = DATELINE.match(paragraphs[0])
    if dateline:
        paragraphs[0] = paragraphs[0][dateline.end():]
    text = ' '.join([headline, *paragraphs[:4]])
    if not TOPIC.search(text):
        return None
    clauses = [(clause, from_body) for clause, from_body in flood_clauses(headline, paragraphs)
               if not OUT_OF_STATE.search(clause)]
    towns = set().union(*(places.localities(clause) for clause, _ in clauses))
    dateline_town = places.towns.get(normalize(dateline[1])) if dateline else None
    # A dateline supplies context only when the same town is also mentioned in the incident wording.
    report_town = next(iter(towns)) if len(towns) == 1 else None
    if dateline_town in towns:
        report_town = dateline_town
    matches = {}
    review = set()
    explicitly_listed = set()
    description_clauses = []
    for clause, from_body in clauses:
        incident = re.split(r'\s+(?:dipercayai |disyaki )?akibat\s+', clause, maxsplit=1, flags=re.I)[0]
        found, unresolved = places.resolve(incident if IMPACT.search(incident) else clause, report_town)
        if not found and not unresolved and incident != clause:
            found, unresolved = places.resolve(clause, report_town)
        review.update(unresolved)
        precise = [p for p in found if not p.get('area') and p['precision'] == 'Named locality (approximate)']
        is_region_list = bool(REGION_LIST.search(clause) and len(found) > 1)
        candidates = found if is_region_list else precise or (found if len(found) == 1 else [])
        for candidate in candidates:
            matches[candidate['name']] = candidate
            if is_region_list:
                explicitly_listed.add(candidate['name'])
        if candidates and from_body:
            description_clauses.append((len(candidates), clause))
    # Keep additional areas if the article explicitly lists them. A district after a place name
    # usually qualifies that place rather than describing a separate incident.
    if any(not p.get('area') and p['precision'] == 'Named locality (approximate)' for p in matches.values()):
        matches = {name: p for name, p in matches.items()
                   if p['precision'] == 'Named locality (approximate)' or name in explicitly_listed}

    # Stage-2 semantic check & specific locality geocoding for candidate map pins/outlines.
    if matches:
        ai_verdict = verify_flood_news_article(headline, paragraphs)
        if ai_verdict is not None and not ai_verdict['is_active_flood'] and ai_verdict['confidence'] >= 75:
            matches = {}
        else:
            town_hint = report_town or next((p['name'] for p in matches.values() if p.get('area')), '')
            ai_locations = (ai_verdict.get('specific_locations') if ai_verdict else None) or []
            has_precise_pin = any(not p.get('area') and p.get('coordinates') for p in matches.values())
            extra_names = list(ai_locations)
            if not extra_names and not has_precise_pin:
                extra_names = extract_named_localities(' '.join(c for c, _ in clauses))

            existing_norms = {normalize(name) for name in matches}
            for loc_name in extra_names:
                loc_norm = normalize(loc_name)
                if not loc_norm:
                    continue
                # Skip if already represented by an existing matched pin (e.g. "Seksyen 13, Shah Alam").
                if any(loc_norm in ex or ex in loc_norm for ex in existing_norms):
                    continue
                resolved_extra, _ = places.resolve(loc_name, report_town)
                precise_extra = [p for p in resolved_extra if not p.get('area') and p.get('coordinates')]
                if precise_extra:
                    for p in precise_extra:
                        matches[p['name']] = p
                        existing_norms.add(normalize(p['name']))
                    continue
                coords = geocode_selangor_locality(loc_name, town_hint)
                if coords:
                    matches[loc_name] = {
                        'name': loc_name,
                        'coordinates': coords,
                        'precision': 'Named locality (approximate)',
                        'reference': 'Geocoded from article location (OpenStreetMap Nominatim)',
                    }
                    existing_norms.add(loc_norm)

            if any(not p.get('area') and p.get('coordinates') for p in matches.values()):
                matches = {name: p for name, p in matches.items()
                           if (not p.get('area') and p.get('coordinates')) or name in explicitly_listed}

    if not matches and not re.search(r'\bselangor\b', text, re.I) and not list(places.find(text)):
        return None

    event_day = None
    yesterday_flood = re.compile(r'\b(?:banjir|flood(?:ing|s)?|ditenggelami air|dinaiki air)\b'
                                 r'[^.!?]{0,120}\b(?:semalam|yesterday)\b', re.I)
    if any(yesterday_flood.search(p) for p in [headline, *paragraphs[:2]]):
        event_day = (published.date() - timedelta(days=1)).isoformat()
    # Roll-ups, advisories and ambiguous reports remain readable in the collector without a map pin.
    description = max(description_clauses, key=lambda item: item[0])[1] if description_clauses else paragraphs[0]
    words = description.split()
    description = ' '.join(words[:23]) + ('…' if len(words) > 23 else '')
    lead = normalize(paragraphs[0])
    return {'url': url, 'source': source, 'headline': headline, 'description': description,
            'published': published.isoformat(), 'event_day': event_day, 'places': list(matches.values()),
            'location_review': sorted(review),
            'lead_digest': hashlib.sha256(lead.encode()).hexdigest() if len(lead.split()) >= 16 else ''}


def reprint(first, second):
    if first['source'] == second['source']:
        return False
    gap = abs(datetime.fromisoformat(first['published']) - datetime.fromisoformat(second['published']))
    if gap > timedelta(days=1):
        return False
    if first.get('lead_digest') and first['lead_digest'] == second.get('lead_digest'):
        return True
    headline = normalize(first['headline'])
    return (len(headline.split()) >= 6 and headline == normalize(second['headline'])
            and normalize(first.get('description', '')) == normalize(second.get('description', '')))


def recent(value, as_of=None):
    as_of = as_of or now()
    return as_of - timedelta(days=REPORT_DAYS) <= datetime.fromisoformat(value) <= as_of


def check_source(source, listings, seen, places):
    urls, errors = discover(source, listings)
    processed = {}
    for url in urls:
        if url in seen:
            continue
        try:
            processed[url] = classify(source, url, fetch(url), places)
        except (OSError, ValueError) as error:
            errors.append(f'Article {url}: {error}')
    return len(urls), processed, errors


def fetch_google_news_rss(url, timeout=14, default_publisher='Google News Malaysia'):
    """Fetch and parse a Google News or Malaysian publisher RSS XML feed into normalized item dicts."""
    req = Request(url, headers={
        'User-Agent': 'SelangorFloodNews/2.0 (GeoLibre RSS reader)',
        'Accept': 'application/rss+xml, application/xml, text/xml',
    })
    with urlopen(req, timeout=timeout, context=TLS) as resp:
        raw = resp.read(2_000_000)
    root = ET.fromstring(raw)
    items = []
    for node in root.findall('.//item'):
        raw_title = compact(html.unescape(node.findtext('title') or ''))
        link = (node.findtext('link') or '').strip()
        pub_raw = (node.findtext('pubDate') or '').strip()
        src_el = node.find('source')
        publisher = compact(html.unescape(src_el.text or '')) if (src_el is not None and src_el.text) else ''
        desc_raw = html.unescape(node.findtext('description') or '')
        desc_clean = compact(re.sub(r'<[^>]+>', ' ', desc_raw))
        if not raw_title or not link:
            continue
        headline = raw_title
        if publisher and headline.endswith(' - ' + publisher):
            headline = headline[:-len(' - ' + publisher)].strip()
        elif ' - ' in headline and not publisher and default_publisher == 'Google News Malaysia':
            head_part, pub_part = headline.rsplit(' - ', 1)
            if 2 <= len(pub_part) <= 45:
                headline, publisher = head_part.strip(), pub_part.strip()
        try:
            published = parsedate_to_datetime(pub_raw).astimezone(MYT) if pub_raw else now()
        except (TypeError, ValueError):
            published = now()
        items.append({
            'url': link,
            'headline': headline,
            'description': desc_clean or headline,
            'publisher': publisher or default_publisher,
            'published': published,
        })
    return items


def classify_rss_item(item, places, *, lang='BM'):
    """Classify one Google News RSS entry (EN/BM/ZH) with the same strict Selangor incident + AI check."""
    headline = item['headline']
    desc = item['description']
    publisher = item['publisher']
    published = item['published']
    url = item['url']
    if not recent(published.isoformat()):
        return None
    if ADVISORY.search(headline) or ZH_NEWS_ADVISORY.search(headline):
        return None
    text = f'{headline}. {desc}'
    is_zh = lang == 'ZH' or bool(re.search(r'[\u4e00-\u9fff]', headline))
    if is_zh:
        if not ZH_NEWS_IMPACT.search(text) or ZH_NEWS_OUT_OF_STATE.search(headline):
            return None
    else:
        if not (TOPIC.search(text) and (IMPACT.search(text) or HEADLINE_IMPACT.search(headline))):
            return None
        if OUT_OF_STATE.search(headline):
            return None

    # Resolve Selangor locations via gazetteer + Chinese place aliases.
    matches = {}
    review = set()
    clause = SHELTER.split(headline, maxsplit=1)[0]
    found, unresolved = places.resolve(clause)
    if not found:
        found, unresolved = places.resolve(text)
    review.update(unresolved)
    if is_zh:
        for zh_name, canonical in ZH_NEWS_PLACE_MAP.items():
            if zh_name in text:
                zh_found, _ = places.resolve(canonical)
                found.extend(zh_found)
    precise = [p for p in found if not p.get('area') and p['precision'] == 'Named locality (approximate)']
    selected = precise or (found if len(found) == 1 else [])
    for p in selected:
        matches[p['name']] = p
    has_point_pin = any(not p.get('area') and p.get('coordinates') for p in matches.values())
    has_region_context = bool(
        matches or re.search(r'\b(?:selangor|kuala\s+lumpur|putrajaya)\b|(?:雪兰莪|雪州|吉隆坡|隆市|布城)', text, re.I)
    )
    if not has_point_pin and has_region_context:
        town_hint = next((p['name'] for p in matches.values() if p.get('area')), '')
        for loc_name in extract_named_localities(text):
            coords = geocode_selangor_locality(loc_name, town_hint)
            if coords:
                matches = {
                    loc_name: {
                        'name': loc_name,
                        'coordinates': coords,
                        'precision': 'Named locality (approximate)',
                        'reference': 'Geocoded from RSS headline (OpenStreetMap)',
                    }
                }
                break
    if not matches:
        return None

    # Stage-2 semantic check (Gemini Flash Lite) to filter non-incidents and extract specific roads/tamans.
    ai_verdict = verify_flood_news_article(headline, [desc])
    if ai_verdict is not None and not ai_verdict['is_active_flood'] and ai_verdict['confidence'] >= 75:
        return None
    if ai_verdict and ai_verdict.get('specific_locations'):
        town_hint = next((p['name'] for p in matches.values() if p.get('area')), '')
        existing_norms = {normalize(name) for name in matches}
        for loc_name in ai_verdict['specific_locations']:
            loc_norm = normalize(loc_name)
            if not loc_norm or any(loc_norm in ex or ex in loc_norm for ex in existing_norms):
                continue
            resolved_extra, _ = places.resolve(loc_name)
            precise_extra = [p for p in resolved_extra if not p.get('area') and p.get('coordinates')]
            if precise_extra:
                for p in precise_extra:
                    matches[p['name']] = p
                    existing_norms.add(normalize(p['name']))
                continue
            coords = geocode_selangor_locality(loc_name, town_hint)
            if coords:
                matches[loc_name] = {
                    'name': loc_name,
                    'coordinates': coords,
                    'precision': 'Named locality (approximate)',
                    'reference': 'Geocoded from RSS location (OpenStreetMap)',
                }
                existing_norms.add(loc_norm)
        if any(not p.get('area') and p.get('coordinates') for p in matches.values()):
            matches = {name: p for name, p in matches.items() if not p.get('area') and p.get('coordinates')}

    words = desc.split()
    short_desc = ' '.join(words[:25]) + ('…' if len(words) > 25 else '')
    hl_en, desc_en, tr_note = None, None, None
    try:
        import zh_translator
        hl_en, desc_en, tr_note = zh_translator.ensure_english_fields(
            headline,
            short_desc or headline,
            ai_headline_en=(ai_verdict or {}).get('headline_en'),
            ai_description_en=(ai_verdict or {}).get('summary_en'),
        )
    except Exception:
        pass
    report = {
        'url': url,
        'source': f'{publisher} (RSS)',
        'headline': headline,
        'description': short_desc or headline,
        'published': published.isoformat(),
        'event_day': None,
        'places': list(matches.values()),
        'location_review': sorted(review),
        'lead_digest': '',
    }
    if hl_en:
        report['headline_en'] = hl_en
    if desc_en:
        report['description_en'] = desc_en
    if tr_note:
        report['translation_note'] = tr_note
    return report


def check_google_news_rss(seen, places):
    """Fetch EN/BM Google News RSS (50+ MY outlets) + Oriental Daily Central/Society ZH RSS."""
    found = 0
    processed = {}
    errors = []
    seen_titles = set()
    gnews_calls = 0
    for lang, default_pub, rss_url in GOOGLE_NEWS_RSS_FEEDS:
        if 'news.google.com' in rss_url:
            if gnews_calls > 0:
                time.sleep(2.0)
            gnews_calls += 1
        try:
            items = fetch_google_news_rss(rss_url, default_publisher=default_pub)
        except (OSError, ET.ParseError, ValueError) as error:
            errors.append(f'RSS ({lang} · {default_pub}): {error}')
            continue
        found += len(items)
        cap = 100 if default_pub == 'Oriental Daily' else 30
        for item in items[:cap]:
            url = item['url']
            t_norm = normalize(item['headline'])
            if url in seen or (t_norm and t_norm in seen_titles):
                continue
            if t_norm:
                seen_titles.add(t_norm)
            try:
                processed[url] = classify_rss_item(item, places, lang=lang)
            except (OSError, ValueError) as error:
                errors.append(f'RSS {lang}: {error}')
    return found, processed, errors


def map_features(reports, areas, as_of=None, *, include_historical=False, district=None):
    as_of = as_of or now()
    outline_cutoff = as_of - timedelta(hours=OUTLINE_HOURS)
    dist_filter = str(district or '').strip().lower()
    if dist_filter in ('', 'all'):
        dist_filter = ''
    groups = {}
    for report in sorted(reports, key=lambda r: datetime.fromisoformat(r['published'])):
        is_recent = recent(report['published'], as_of)
        if not is_recent and not include_historical:
            continue
        headline = report.get('headline') or ''
        places = report.get('places') or []
        if ADVISORY.search(headline):
            continue
        if KLANG_VALLEY.search(headline) and [p.get('name') for p in places] == ['Klang']:
            continue
        published = datetime.fromisoformat(report['published'])
        for place in places:
            area = place.get('area')
            if area and published < outline_cutoff and not include_historical:
                continue
            if dist_filter:
                p_blob = f"{place.get('name') or ''} {place.get('area') or ''} {place.get('boundary') or ''}".lower()
                if dist_filter not in p_blob:
                    continue
            # Reports on the same map feature share its newest eligible publication and colour.
            key = (place['name'], area or tuple(place['coordinates']))
            groups.setdefault(key, []).append((place, report))
    pins, outlines = [], []
    for key, entries in groups.items():
        entries.reverse()
        place, newest = entries[0]
        name = place['name']
        geometry = areas.get(place.get('area')) if place.get('area') else {'type': 'Point', 'coordinates': place['coordinates']}
        if not geometry:
            continue
        sources = list(dict.fromkeys(report['source'] for _, report in entries))
        linked = list({r['url']: r for _, r in entries}.values())
        published = datetime.fromisoformat(newest['published'])
        day = newest['event_day']
        age_days = max(0.0, (as_of - published).total_seconds() / 86400)
        is_historical = age_days >= REPORT_DAYS
        if is_historical:
            band = f'Historical ({int(age_days)}d ago)'
            colour = '#a855f7'
        else:
            _, band, colour = next((b for b in AGE_BANDS if age_days < b[0]), AGE_BANDS[-1])
        hl_en = newest.get('headline_en')
        desc_en = newest.get('description_en')
        orig_hl = newest['headline']
        orig_desc = newest.get('description') or orig_hl
        properties = {
            'Location': name, 'Alert': 'Reported flooding',
            'Headline': hl_en or orig_hl, 'Sources': ', '.join(sources),
            'Description': desc_en or orig_desc,
            'Published (MYT)': published.strftime('%d %b %Y, %H:%M MYT'), 'News age': band,
            'Archive status': 'Historical (>7d archived)' if is_historical else 'Recent (≤7d)',
            'is_historical': is_historical,
            'Location precision': place['precision'], 'Reports': len(linked), 'Read latest report': newest['url'],
            'Incident date': date.fromisoformat(day).strftime('%d %b %Y') if day else 'Not stated',
            'marker-color': colour, 'fill': colour, 'stroke': colour if place.get('area') else ('#f3e8ff' if is_historical else '#17202e'),
        }
        if hl_en:
            properties['Original headline (ZH)'] = orig_hl
            if desc_en and orig_desc != orig_hl:
                properties['Original text (ZH)'] = orig_desc
            properties['Translation'] = newest.get('translation_note') or 'Auto-translated from Chinese'
        if newest.get('location_review'):
            properties['Locations to review'] = ' · '.join(newest['location_review'])
        if place.get('reference'):
            properties['Location reference'] = place['reference']
        if place.get('area'):
            properties.update({'fill-opacity': 0.05 if is_historical else 0.035, 'stroke-opacity': 0.90 if is_historical else 0.96, 'stroke-width': 2.2 if is_historical else 2.6})
            properties['Reference boundary'] = place['boundary']
            if place.get('boundary_source'):
                properties['Boundary source'] = place['boundary_source']
        for i, related in enumerate(linked[1:4], start=1):
            properties[f'Related date {i}'] = datetime.fromisoformat(related['published']).strftime('%d %b %Y, %H:%M MYT')
            properties[f'Related report {i}'] = related['url']
        destination = outlines if place.get('area') else pins
        destination.append({'type': 'Feature', 'id': hashlib.sha256(json.dumps(key).encode()).hexdigest()[:16],
                            'geometry': geometry, 'properties': properties})
    return ({'type': 'FeatureCollection', 'features': pins}, {'type': 'FeatureCollection', 'features': outlines})


class Collector:
    def __init__(self, directory=ROOT, store=None):
        self.path = directory / 'Flood_News_Cache.json'
        self.places = Places(directory / 'Flood_News_Places.json', directory / 'Flood_News_Areas.geojson')
        self.store = store
        self.lock = threading.Lock()
        self.refresh_lock = threading.Lock()
        self.refresh_requested = threading.Event()
        self.refresh_task = None
        self.data = {'reports': {}, 'seen': {}, 'checked': None, 'sources': {}}
        saved = self.store.news_state() if self.store else None
        if saved is not None:
            self.data.update(saved)
        elif self.path.exists():
            try:
                self.data.update(json.loads(self.path.read_text(encoding='utf-8')))
            except (OSError, ValueError) as error:
                print(f'Could not read the saved feed: {error}', flush=True)
            if self.store and self.data['reports']:
                self.store.save_news(self.data, {}, self.places.areas, now())

    def snapshot(self):
        with self.lock:
            return self.data

    def check(self):
        last = (self.store.news_state() if self.store else None) or self.snapshot()
        started = now()
        reports = {url: report for url, report in last['reports'].items() if recent(report['published'], started)}
        seen = {url: stamp for url, stamp in last['seen'].items() if recent(stamp, started)}
        checked = started.isoformat()
        status = {}
        archived = {}
        with ThreadPoolExecutor(max_workers=len(SOURCES) + 1) as pool:
            pending = {source: pool.submit(check_source, source, listings, set(seen), self.places)
                       for source, listings in SOURCES.items()}
            pending['Google News RSS (MY EN/BM/ZH)'] = pool.submit(check_google_news_rss, set(seen), self.places)
            for source, future in pending.items():
                found, processed, errors = future.result()
                added = 0
                for url, report in processed.items():
                    seen[url] = checked
                    if not report or not recent(report['published']):
                        continue
                    archived[url] = report
                    duplicate = next((prev for prev in reports.values() if reprint(report, prev)), None)
                    if not duplicate:
                        r_title = normalize(report.get('headline') or '')
                        duplicate = next(
                            (prev for prev in reports.values()
                             if r_title and r_title == normalize(prev.get('headline') or '')),
                            None,
                        )
                    if duplicate and source != 'Bernama':
                        continue
                    if duplicate:
                        del reports[duplicate['url']]
                    reports[report['url']] = report
                    added += 1
                status[source] = {'found': found, 'added': added, 'errors': errors}
        data = {'reports': reports, 'seen': seen, 'sources': status, 'checked': checked}
        if self.store:
            self.store.save_news(data, archived, self.places.areas, started)
        with self.lock:
            self.data = data
        if self.store is None:
            self.write_cache(data)
        pins, outlines = map_features(reports.values(), self.places.areas)
        print(f'{now():%d %b %Y %H:%M} MYT | {len(reports)} reports, {len(pins["features"])} pins, '
              f'{len(outlines["features"])} area outlines', flush=True)

    def write_cache(self, data):
        try:
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=self.path.parent,
                                             prefix='flood_news_', suffix='.tmp', delete=False) as output:
                temp_path = Path(output.name)
                json.dump(data, output, ensure_ascii=False)
            try:
                temp_path.replace(self.path)
            finally:
                temp_path.unlink(missing_ok=True)
        except OSError as error:
            print(f'Could not save the feed cache: {error}', flush=True)
    def request_refresh(self):
        with self.refresh_lock:
            if self.refresh_task is None or self.refresh_task.done():
                self.refresh_task = Future()
                self.refresh_requested.set()
            return self.refresh_task

    def run(self, stopped):
        while not stopped.is_set():
            with self.refresh_lock:
                if self.refresh_task is None or self.refresh_task.done():
                    self.refresh_task = Future()
                task = self.refresh_task
                self.refresh_requested.clear()
            try:
                self.check()
            except Exception as error:
                task.set_exception(error)
                print(f'News refresh failed: {error}', flush=True)
            else:
                task.set_result(self.snapshot())
            self.refresh_requested.wait(INTERVAL_SECONDS)


def status_page(data, reports, pin_count, outline_count):
    rows = ''.join(f'<li><strong>{html.escape(r["source"])}</strong> · '
                   f'<a href="{html.escape(r["url"], quote=True)}">{html.escape(r["headline"])}</a>'
                   f'<small>{datetime.fromisoformat(r["published"]):%d %b %Y, %H:%M} MYT · '
                   f'{html.escape(", ".join(p["name"] for p in r["places"]) or "Location needs review")}</small>'
                   + (f'<small>Locations to review — {html.escape(" · ".join(r["location_review"]))}</small>'
                      if r.get('location_review') else '') +
                   f'<small>{html.escape(r.get("description", ""))}</small></li>'
                   for r in sorted(reports, key=lambda row: row['published'], reverse=True))
    sources = ''.join(f'<li>{html.escape(source)} · {source_status["found"]} flood-related links checked'
                      + (f' · {len(source_status["errors"])} source or article errors' if source_status['errors'] else '') + '</li>'
                      for source, source_status in data['sources'].items())
    checked = datetime.fromisoformat(data['checked']).strftime('%d %b %Y %H:%M MYT') if data['checked'] else 'Checking sources…'
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            '<title>Selangor Flood News</title>'
            '<style>body{margin:32px auto;padding:0 18px;max-width:780px;font:16px/1.5 system-ui;background:#132131;color:#edf4ff}'
            'a{color:#acdfff}small{display:block;color:#bfd4ea}li{margin-bottom:8px}h2{font-size:20px}'
            'button{font:inherit;color:inherit;background:#223850;border:1px solid #6783a0;border-radius:5px;padding:6px 12px;cursor:pointer}'
            'button:disabled{opacity:.6;cursor:wait} #refresh-status{margin-left:.65em}</style>'
            f'<h1>Selangor Flood News</h1><p>{len(reports)} reports in the last {REPORT_DAYS} days · '
            f'{pin_count} pins · {outline_count} area outlines</p>'
            f'<p>{checked} · checks every 15 minutes · <a href="/flood-news.geojson">Pins</a> · '
            '<a href="/flood-news-areas.geojson">Area outlines</a></p>'
            '<button id="refresh-news" type="button">Refresh news</button><span id="refresh-status" role="status"></span>'
            f'<h2>Sources</h2><ul>{sources}</ul><h2>Recent reports</h2><ul>{rows}</ul>'
            '<p>Place data: <a href="https://www.geonames.org/">GeoNames</a>. Local reference boundaries: '
            '<a href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</a>.</p>'
            '<script>const button=document.querySelector("#refresh-news");'
            'const status=document.querySelector("#refresh-status");'
            'const reload=setTimeout(()=>location.reload(),60000);'
            'button.addEventListener("click",async()=>{'
            'clearTimeout(reload);button.disabled=true;status.textContent="Checking news sources…";'
            'try{const response=await fetch("/refresh",{method:"POST",headers:{"Content-Type":"application/json"}});'
            'if(!response.ok)throw new Error();location.reload();}'
            'catch{status.textContent="Refresh failed. Try again.";button.disabled=false;}'
            '});</script></html>')


class FeedHandler(BaseHTTPRequestHandler):
    def refresh_allowed(self):
        port = self.server.server_port
        local_hosts = {f'127.0.0.1:{port}', f'localhost:{port}'}
        origin = self.headers.get('Origin')
        return (self.headers.get('Host') in local_hosts
                and (origin is None or origin in GEOLIBRE_ORIGINS | {f'http://{host}' for host in local_hosts}))

    def reply(self, status, body, content_type):
        payload = body.encode('utf-8')
        try:
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(payload)))
            self.send_header('Cache-Control', 'no-store')
            if self.path == '/refresh':
                origin = self.headers.get('Origin')
                if origin and self.refresh_allowed():
                    self.send_header('Access-Control-Allow-Origin', origin)
                    self.send_header('Vary', 'Origin')
            else:
                self.send_header('Access-Control-Allow-Origin', '*')
            self.send_header('Access-Control-Allow-Private-Network', 'true')
            self.send_header('Access-Control-Allow-Methods', 'POST, OPTIONS' if self.path == '/refresh' else 'GET, OPTIONS')
            self.send_header('Access-Control-Allow-Headers', 'Content-Type, If-None-Match, If-Modified-Since')
            self.end_headers()
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_OPTIONS(self):
        status = 403 if self.path == '/refresh' and not self.refresh_allowed() else 204
        self.reply(status, '', 'text/plain')

    def do_POST(self):
        if self.path != '/refresh':
            self.reply(404, 'Unknown path', 'text/plain')
            return
        if not self.refresh_allowed() or self.headers.get_content_type() != 'application/json':
            self.reply(403, 'Refresh must come from the local collector page or GeoLibre.', 'text/plain')
            return
        try:
            data = self.server.collector.request_refresh().result()
        except Exception:
            self.reply(503, 'News refresh failed. Check the collector window.', 'text/plain')
            return
        errors = sum(bool(source['errors']) for source in data['sources'].values())
        self.reply(200, json.dumps({'checked': data['checked'], 'source_errors': errors}), 'application/json')

    def do_GET(self):
        data = self.server.collector.snapshot()
        as_of = now()
        reports = [r for r in data['reports'].values() if recent(r['published'], as_of)]
        pins, outlines = map_features(reports, self.server.collector.places.areas, as_of)
        if self.path == '/flood-news.geojson':
            self.reply(200, json.dumps(pins, ensure_ascii=False), 'application/geo+json')
        elif self.path == '/flood-news-areas.geojson':
            self.reply(200, json.dumps(outlines, ensure_ascii=False), 'application/geo+json')
        elif self.path == '/status.json':
            self.reply(200, json.dumps({'checked': data['checked'], 'sources': data['sources'],
                                        'reports': len(reports), 'pins': len(pins['features']),
                                        'outlines': len(outlines['features'])}), 'application/json')
        elif self.path == '/':
            self.reply(200, status_page(data, reports, len(pins['features']), len(outlines['features'])), 'text/html; charset=utf-8')
        else:
            self.reply(404, 'Unknown path', 'text/plain')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--once', action='store_true', help='Collect and save one batch without starting the server')
    args = parser.parse_args()
    collector = Collector()
    if args.once:
        collector.check()
        return
    stop = threading.Event()
    with ThreadingHTTPServer(('127.0.0.1', PORT), FeedHandler) as server:
        server.collector = collector
        threading.Thread(target=collector.run, args=(stop,), daemon=True).start()
        print(f'Flood News is running at http://127.0.0.1:{PORT}/', flush=True)
        print('Keep this window open. Press Ctrl+C to stop.', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()
            collector.refresh_requested.set()


if __name__ == '__main__':
    main()
