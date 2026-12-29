"""Budgeted multilingual (EN/BM/ZH) X flood collector for the Selangor PostGIS dashboard."""

from datetime import date, datetime, timedelta, timezone
import hashlib
import html
import json
import os
from pathlib import Path
import re
import ssl
import threading
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import Flood_News_Collector as news
from monitoring_store import station_snapshot, utc_now

try:
    import local_geocoder
except ImportError:
    local_geocoder = None

try:
    import monitoring_queries
except ImportError:
    monitoring_queries = None


ROOT = Path(__file__).resolve().parent
QUERIES_PATH = ROOT / 'X_Flood_Queries.json'
SEARCH_URL = 'https://api.x.com/2/tweets/search/recent'
PAGE_SIZE = 10
QUERY_LIMIT = 512
RATE_LIMIT_RETRY_MINUTES = 15
REPORT_DAYS = news.REPORT_DAYS
OUTLINE_HOURS = news.OUTLINE_HOURS
MYT = news.MYT
UTC = timezone.utc

SOCIAL_AGE_BANDS = (
    (1, 'Past 24 hours', '#ff1cf7'),
    (3, '1 to under 3 days', '#8b5cf6'),
    (5, '3 to under 5 days', '#a3e635'),
    (8, '5 to 7 days', '#64748b'),
)

TLS = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
TLS.load_default_certs()

URL = re.compile(r'https?://\S+|(?<!\w)@\w+', re.I)
CJK_CHAR = re.compile(r'[\u4e00-\u9fff]')
MALAY_HINT = re.compile(r'\b(?:banjir|kilat|dinaiki|ditenggelami|digenangi|air|jalan|kawasan|taman|kampung|di)\b', re.I)
ENGLISH_HINT = re.compile(r'\b(?:flood|floods|flooding|flooded|flash|inundation|inundated|water|road|area|in|at)\b', re.I)

NEGATED_FLOOD = re.compile(r'\b(?:tiada banjir|tidak banjir|tidak dinaiki air|no (?:sign of )?flood(?:ing|s)?|tidak lagi dilanda)\b', re.I)
FORECAST = re.compile(r'\b(?:banjir diramal|banjir dijangka|flooding expected|flood risk|risiko banjir)\b', re.I)
NON_INCIDENT_SOCIAL = re.compile(
    r'\b(?:tahan\s+banting|rawang\s+jondul|tni\s+al|kodaeral|indonesia|jakarta|bandung|surabaya|'
    r'bekasi|tangerang|depok|bogor|pemprov|pemkot|pemkab|warga\s+terdampak|'
    r'drown\s+himself|mysiren|keadaan\s+masih\s+terkawal|berjaya\s+menyelesaikan\s+masalah\s+banjir)\b',
    re.I,
)
X_FLOOD_VERIFY_PROMPT = (
    'You filter X (Twitter) posts for a live Selangor, Kuala Lumpur, and Putrajaya, Malaysia flood-monitoring map. '
    'Err on the side of KEEPING genuine flood reports: if someone is reporting an actual current/recent flood or flash flood '
    'in Selangor, Kuala Lumpur, or Putrajaya (even if they also complain about politicians, warn motorists to avoid a road, or mention a burst bund/pond), '
    'return is_active_flood=true. '
    'Return is_active_flood=false ONLY when there is NO active/recent Selangor/KL/Putrajaya flood incident being reported — specifically: '
    '(1) pure politics, mayor/MB sacking debates, or political insults/sarcasm with no ongoing flood report; '
    '(2) jokes, memes, metaphors, casual chat, or unrelated questions; '
    '(3) posts from Indonesia (e.g. "tahan banting", Padang, Jakarta) or other Malaysian states/countries outside Selangor, Kuala Lumpur, and Putrajaya; '
    '(4) purely future mitigation/detention pond projects, routine drain cleaning, standby readiness ("keadaan terkawal"), '
    'already-resolved floods, or throwbacks to old floods weeks ago; '
    '(5) generic "Klang Valley" posts that do not name any specific Selangor, KL, or Putrajaya area/road/town. '
    'Also extract up to 5 specific affected Selangor, KL, or Putrajaya locations/roads/towns mentioned (empty array if none) into "specific_locations". '
    'Return ONLY a single JSON object with keys: '
    '"is_active_flood" (boolean), "confidence" (integer 0 to 100), '
    '"specific_locations" (array of strings), '
    '"headline_en" (concise English translation if the post is in Chinese, else ""), '
    '"summary_en" (concise English summary if the post is in Chinese, else ""), and '
    '"reason" (one concise sentence under 120 characters).'
)

ZH_IMPACT = re.compile(r'(?:突发水灾|闪电水灾|发生水灾|严重水灾|水灾|淹水|水淹|道路积水|严重积水|积水|河水泛滥|水位上涨|大水)')
ZH_NEGATED = re.compile(r'(?:没有水灾|没水灾|无水灾|没有淹水|没淹水|无积水|没有积水|已退水|退水了|并非水灾)')
ZH_FORECAST = re.compile(r'(?:预计|预测|警报|警告|预警|可能发生水灾|水灾风险|防范水灾|演习|模拟)')
ZH_SHELTER = re.compile(r'(?:临时疏散中心|疏散中心|安顿中心|救灾中心)')
ZH_OUT_OF_STATE = re.compile(r'(?:吉兰丹|登嘉楼|彭亨|柔佛|槟城|霹雳|吉打|玻璃市|森美兰|马六甲|沙巴|砂拉越|纳闽)')

# Chinese aliases mapped to canonical place/area names in Flood_News_Places.json or Flood_News_Areas.geojson.
ZH_PLACE_ALIASES = {
    '巴生港口': 'Pelabuhan Klang',
    '巴生': 'Klang',
    '莎阿南': 'Shah Alam',
    '沙亚南': 'Shah Alam',
    '实达阿南': 'Setia Alam',
    '八打灵再也': 'Petaling Jaya',
    '八打灵': 'Petaling',
    '灵市': 'Petaling Jaya',
    '梳邦再也': 'Subang Jaya',
    '双溪毛糯': 'Sungai Buloh',
    '蒲种': 'Puchong',
    '双威': 'Bandar Sunway',
    '哥打白沙罗': 'Kota Damansara',
    '加埔': 'Kapar',
    '中路': 'Kampong Meru',
    '班达马兰': 'Kampong Pendamaran',
    '武吉拉惹': 'Bandar Bukit Raja',
    '绿林镇': 'Bandar Botanic',
    '鹅唛': 'Gombak',
    '士拉央': 'Kampong Selayang',
    '黑风洞': 'Batu Caves',
    '万挠': 'Rawang',
    '新古毛': 'Kuala Kubu Baharu',
    '乌鲁雪兰莪': 'Hulu Selangor',
    '乌雪': 'Hulu Selangor',
    '峇冬加里': 'Batang Kali',
    '安邦': 'Kuala Ampang',
    '加影': 'Kajang',
    '士毛月': 'Semenyih',
    '万宜': 'Bangi',
    '无拉港': 'Kampung Baru Balakong',
    '沙登': 'Serdang',
    '史里肯邦安': 'Seri Kembangan',
    '乌鲁冷岳': 'Hulu Langat',
    '乌冷': 'Hulu Langat',
    '万津': 'Banting',
    '仁嘉隆': 'Jenjarum',
    '瓜拉冷岳': 'Kuala Langat',
    '雪邦': 'Sepang',
    '赛城': 'Cyberjaya',
    '龙溪': 'Dengkil',
    '瓜拉雪兰莪': 'Kuala Selangor',
    '瓜雪': 'Kuala Selangor',
    '适耕庄': 'Sekinchan',
    '大港': 'Sungai Besar',
    '沙白安南': 'Sabak Bernam',
    # Kuala Lumpur & Putrajaya
    '布城医院': 'Hospital Putrajaya',
    '布城': 'Putrajaya',
    '吉隆坡': 'Kuala Lumpur',
    '隆市': 'Kuala Lumpur',
    '帝沙班丹': 'Desa Pandan, Kuala Lumpur',
    '蕉赖': 'Cheras, Kuala Lumpur',
    '甲洞': 'Kepong, Kuala Lumpur',
    '文良港': 'Setapak, Kuala Lumpur',
    '旺沙玛珠': 'Wangsa Maju, Kuala Lumpur',
    '斯迪亚旺沙': 'Setiawangsa, Kuala Lumpur',
    '孟沙': 'Bangsar, Kuala Lumpur',
    '班底谷': 'Bangsar, Kuala Lumpur',
    '冼都': 'Sentul, Kuala Lumpur',
    '十五碑': 'Brickfields, Kuala Lumpur',
    '大城堡': 'Sri Petaling, Kuala Lumpur',
    '古仔鸿图园': 'Sri Petaling, Kuala Lumpur',
    '武吉加里尔': 'Bukit Jalil, Kuala Lumpur',
    '泗岩沫': 'Segambut, Kuala Lumpur',
    '敦拉萨镇': 'Bandar Tun Razak, Kuala Lumpur',
    '新街场': 'Sungai Besi, Kuala Lumpur',
    '旧巴生路': 'Old Klang Road, Kuala Lumpur',
    '蒂蒂旺沙': 'Titiwangsa, Kuala Lumpur',
    '武吉免登': 'Masjid Jamek, Kuala Lumpur',
    '增江': 'Kepong, Kuala Lumpur',
    '古晋路': 'Jalan Kuching, Kuala Lumpur',
}

# Supplementary named localities that are common flood hotspots in X posts (EN/BM/ZH).
EXTRA_PLACES = (
    {
        'name': 'Taman Sri Muda, Shah Alam',
        'coordinates': [101.5356, 3.0297],
        'aliases': ['taman sri muda', 'sri muda', 'seksyen 25 shah alam'],
        'zh_aliases': ['太子园', '莎阿南太子园', '沙亚南太子园'],
        'precision': 'Named locality (approximate)',
    },
    {
        'name': 'Pulau Indah, Klang',
        'coordinates': [101.3267, 2.9486],
        'aliases': ['pulau indah'],
        'zh_aliases': ['英达岛'],
        'precision': 'Named locality (approximate)',
    },
)

LANGUAGE_LABELS = {
    'en': 'English',
    'ms': 'Malay',
    'zh': 'Chinese',
    'mixed': 'Multilingual',
    'unknown': 'Unspecified',
}


def now():
    return datetime.now(MYT)


def utc_time(stamp):
    return stamp.astimezone(UTC).isoformat(timespec='seconds').replace('+00:00', 'Z')


def parse_time(stamp):
    parsed = datetime.fromisoformat(stamp.replace('Z', '+00:00'))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=MYT)


def recent(value, as_of=None):
    as_of = as_of or now()
    published = parse_time(value).astimezone(MYT)
    return as_of - timedelta(days=REPORT_DAYS) <= published <= as_of + timedelta(minutes=5)


def detect_language(text):
    has_zh = bool(CJK_CHAR.search(text))
    has_ms = bool(MALAY_HINT.search(text))
    has_en = bool(ENGLISH_HINT.search(text))
    hits = [code for code, present in (('zh', has_zh), ('ms', has_ms), ('en', has_en)) if present]
    if len(hits) > 1:
        return 'mixed'
    return hits[0] if hits else 'unknown'


def place_pattern(aliases):
    alternatives = '|'.join(map(re.escape, sorted(aliases, key=len, reverse=True)))
    return re.compile(r'\b(?:' + alternatives + r')\b') if alternatives else re.compile(r'(?!)')


# Full Malaysian highway names (case-insensitive) vs acronym-only codes (case-sensitive UPPERCASE
# so ordinary English words like "elite", "sprint", "duke", "dash", or "silk" never falsely match).
SELANGOR_HIGHWAY_FULL_RE = re.compile(
    r'\b(?:'
    r'Lebuhraya\s+Persekutuan|Federal\s+Highway|'
    r'Lebuhraya\s+Shah\s+Alam|'
    r'Lebuhraya\s+Kajang\s*SILK|Kajang\s*SILK|SILK\s+Highway|'
    r'Lebuhraya\s+Damansara[\s-]+Puchong|'
    r'Lebuhraya\s+Lembah\s+Klang\s+Baru|'
    r'Lebuhraya\s+Lembah\s+Klang\s+Selatan|'
    r'Lebuhraya\s+Koridor\s+Guthrie|Guthrie\s+Corridor|'
    r'Lebuhraya\s+Kuala\s+Lumpur[\s-]+Kuala\s+Selangor|'
    r'Lebuhraya\s+Bertingkat\s+Sungai\s+Besi[\s-]+Ulu\s+Kelang|'
    r'Lebuhraya\s+Bertingkat\s+Damansara[\s-]+Shah\s+Alam|'
    r'Lebuhraya\s+Utara[\s-]+Selatan\s+Hubungan\s+Tengah|'
    r'Lebuhraya\s+Pantai\s+Barat|'
    r'Lebuhraya\s+Baru\s+Pantai|'
    r'Lebuhraya\s+(?:SPRINT|MEX|ELITE|DASH|DUKE|SUKE|KESAS|NKVE|SKVE|LATAR|LDP|NPE|WCE)|'
    r'(?:SPRINT|MEX|ELITE|DASH|DUKE|SUKE|KESAS|NKVE|SKVE|LATAR|LDP|NPE|WCE)\s+(?:Highway|Expressway|Expy)'
    r')\b',
    re.I,
)
SELANGOR_HIGHWAY_ACRONYM_RE = re.compile(
    r'\b(?:KESAS|NKVE|SKVE|SUKE|LATAR|LDP|DASH|ELITE|SILK|GCE|MRR2|DUKE|MEX|WCE|NPE|SPRINT)\b'
)
STUCK_RIVER_CODES = frozenset({'BSBM0004'})
STORM_RAIN_PEAK_MM_H = 11.0
STORM_RAIN_WIDESPREAD_MM_H = 5.0
STORM_RAIN_WIDESPREAD_COUNT = 2
WEATHER_CACHE_SECONDS = 300


def _extract_local_roads(clause):
    """Extract Selangor highway acronyms or named road/locality phrases for local OSM lookup."""
    candidates = []
    seen = set()
    for pat in (SELANGOR_HIGHWAY_FULL_RE, SELANGOR_HIGHWAY_ACRONYM_RE):
        for m in pat.finditer(clause or ''):
            phrase = ' '.join(m.group(0).split()).strip(' ,.;:-')
            key = phrase.lower()
            if phrase and key not in seen:
                seen.add(key)
                candidates.append(phrase)
    for phrase in news.extract_named_localities(clause or ''):
        key = phrase.lower()
        if phrase and key not in seen:
            seen.add(key)
            candidates.append(phrase)
    return candidates


def read_config(path=QUERIES_PATH):
    config = json.loads(Path(path).read_text(encoding='utf-8'))
    hours = config['budget_release_hours_myt']
    if not hours or hours != sorted(set(hours)) or hours[0] != 0 or hours[-1] > 23:
        raise ValueError('Budget release hours must be distinct, sorted and start at 0.')
    if config['daily_post_limit'] < PAGE_SIZE:
        raise ValueError('Set a daily limit of at least 10 posts.')
    calm_limit = int(config.get('calm_daily_limit', min(40, config['daily_post_limit'])))
    if not PAGE_SIZE <= calm_limit <= config['daily_post_limit']:
        raise ValueError('Set calm_daily_limit between 10 and daily_post_limit.')
    interval = int(config.get('interval_minutes', 60))
    if not 5 <= interval <= 1440:
        raise ValueError('Set an X polling interval between 5 and 1440 minutes.')
    if not 1 <= config['initial_lookback_minutes'] <= 1440:
        raise ValueError('Set an initial lookback between one minute and one day.')

    en_ms_flood = ' OR '.join(config['flood_terms'])
    zh_flood = ' OR '.join(config.get('chinese_flood_terms', []))
    queries = []
    keyword_names = set()
    for group in config['location_groups']:
        terms = group['terms']
        language = group.get('language', 'en_ms')
        flood = zh_flood if language == 'zh' else en_ms_flood
        if not flood or not terms:
            raise ValueError('Every X search group needs flood and location terms.')
        query = f'({flood}) ({" OR ".join(terms)}) -is:retweet'
        if len(query) > QUERY_LIMIT:
            raise ValueError(f'X query "{group["name"]}" is {len(query)} chars (limit {QUERY_LIMIT}).')
        queries.append(query)
        if language != 'zh':
            for term in terms:
                raw_term = term.strip()
                if raw_term.lower().startswith('from:') or raw_term.startswith('@') or raw_term.startswith('#'):
                    continue
                norm = news.normalize(raw_term.strip('"'))
                if norm:
                    keyword_names.add(norm)
    config['calm_daily_limit'] = calm_limit
    config['interval_minutes'] = interval
    config['queries'] = queries
    config['keyword_names'] = keyword_names
    return config


def load_places(config):
    places = news.Places(ROOT / 'Flood_News_Places.json', ROOT / 'Flood_News_Areas.geojson')
    # Add extra Selangor flood hotspots (EN/BM aliases) before filtering single-word aliases.
    for extra in EXTRA_PLACES:
        record = {
            'name': extra['name'],
            'coordinates': extra['coordinates'],
            'precision': extra['precision'],
        }
        places.add_aliases(record, extra['aliases'])

    # Build canonical lookup (by normalized name) for Chinese aliases.
    by_name = {}
    for candidates in places.aliases.values():
        for norm_name, record in candidates.items():
            # Prefer boundary area records if both point and area exist, matching Places.add_aliases.
            existing = by_name.get(norm_name)
            if existing is None or (record.get('area') and not existing.get('area')):
                by_name[norm_name] = record

    zh_lookup = {}
    for zh_term, canonical in ZH_PLACE_ALIASES.items():
        match = by_name.get(news.normalize(canonical))
        if match:
            zh_lookup[zh_term] = match
    for extra in EXTRA_PLACES:
        record = {
            'name': extra['name'],
            'coordinates': extra['coordinates'],
            'precision': extra['precision'],
        }
        for zh_term in extra.get('zh_aliases', ()):
            zh_lookup[zh_term] = record

    # Avoid false positives on unrelated single-word Latin aliases.
    places.aliases = {
        alias: records for alias, records in places.aliases.items()
        if ' ' in alias or alias in config['keyword_names']
    }
    places.pattern = place_pattern(places.aliases)
    places.zh_aliases = zh_lookup
    zh_terms = sorted(zh_lookup, key=len, reverse=True)
    places.zh_pattern = re.compile('|'.join(map(re.escape, zh_terms))) if zh_terms else re.compile(r'(?!)')
    return places


def resolve_places(clause, places):
    found, review = places.resolve(clause)
    by_name = {place['name']: place for place in found}
    if CJK_CHAR.search(clause):
        for hit in places.zh_pattern.finditer(clause):
            place = places.zh_aliases[hit[0]]
            by_name[place['name']] = place
    return list(by_name.values()), review


def clean_excerpt(raw_text, limit=120):
    cleaned = html.unescape(str(raw_text or ''))
    cleaned = re.sub(r'https?://\S+', ' ', cleaned)
    cleaned = ' '.join(cleaned.split())
    if len(cleaned) <= limit:
        return cleaned
    clipped = cleaned[:limit].rsplit(' ', 1)[0]
    if len(clipped) < limit // 2:
        clipped = cleaned[:limit]
    return clipped.rstrip(' ,;:-') + '…'


def extract_linked_source(post):
    entities = post.get('entities')
    if not isinstance(entities, dict):
        return None
    for item in entities.get('urls') or ():
        if not isinstance(item, dict):
            continue
        candidate = str(item.get('unwound_url') or item.get('expanded_url') or '').strip()
        if not candidate.lower().startswith('https://'):
            continue
        host = candidate.split('/', 3)[2].lower().removeprefix('www.')
        if host in {'x.com', 'twitter.com', 't.co', 'pic.x.com', 'pic.twitter.com'}:
            continue
        return candidate
    return None


def verify_x_flood_post(raw_text):
    """Stage-2 semantic check via free Gemini Flash Lite to drop politics, jokes, Indonesian posts, and non-incidents."""
    api_key = (os.environ.get('GEMINI_API_KEY') or '').strip()
    if not api_key:
        return None
    configured = (os.environ.get('SELANGOR_VISION_MODEL') or '').strip()
    models = [configured] if configured else ['gemini-3.5-flash-lite', 'gemini-3.8-flash']
    payload = {
        'contents': [{'parts': [{'text': f'{X_FLOOD_VERIFY_PROMPT}\n\nPost:\n{str(raw_text or "")[:650]}'}]}],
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


def classify_post(post, places, *, demo=False, ai_verifier=None):
    identifier = str(post['id'])
    published = parse_time(post['created_at']).astimezone(MYT)
    raw_text = html.unescape(str(post['text'] or ''))
    text = URL.sub(' ', raw_text)
    language = detect_language(text)
    matches, review = {}, set()

    post_is_non_incident = bool(NON_INCIDENT_SOCIAL.search(text) or news.ADVISORY.search(text))
    if not post_is_non_incident:
        for line in re.split(r'[.!?。！？](?:\s+|$)|[\r\n]+', text):
            if not line.strip():
                continue
            clause = news.SHELTER.split(line, maxsplit=1)[0]
            clause = ZH_SHELTER.split(clause, maxsplit=1)[0]
            has_latin_impact = bool(news.IMPACT.search(clause) or re.search(r'\b(?:banjir|inundation|flood(?:ed|ing|s)?)\b', clause, re.I))
            has_zh_impact = bool(ZH_IMPACT.search(clause))
            if not (has_latin_impact or has_zh_impact):
                continue
            if (news.OUT_OF_STATE.search(clause) or NEGATED_FLOOD.search(clause)
                    or FORECAST.search(clause) or news.ADVISORY.search(clause)
                    or ZH_OUT_OF_STATE.search(clause) or ZH_NEGATED.search(clause) or ZH_FORECAST.search(clause)):
                continue
            found, uncertain = resolve_places(clause, places)
            review.update(uncertain)
            precise = [place for place in found if not place.get('area') and place['precision'] == 'Named locality (approximate)']
            # Also try instant local OSM lookup for named roads/highways (e.g. @plustrafik Federal Highway / KESAS reports).
            if not precise and local_geocoder is not None:
                locality_hint = found[0]['name'] if len(found) == 1 else ''
                anchor_coords = found[0].get('coordinates') if len(found) == 1 else None
                for road_phrase in _extract_local_roads(clause):
                    coords = local_geocoder.lookup_local_road(
                        road_phrase,
                        locality=locality_hint,
                        anchor_coords=anchor_coords,
                    )
                    if coords:
                        label_name = road_phrase
                        if locality_hint and locality_hint.lower() not in label_name.lower():
                            label_name = f'{label_name}, {locality_hint}'
                        precise.append({
                            'name': label_name,
                            'coordinates': coords,
                            'precision': 'Named road / highway (OSM)',
                        })
                        break
            selected = precise or (found if len(found) == 1 else [])
            for place in selected:
                matches[place['name']] = place
            if len(found) > 1 and not selected:
                review.update(place['name'] for place in found)

    # Stage-2 semantic check for non-demo posts with candidate map pins/outlines.
    ai_verdict = None
    if matches and not demo:
        verifier = ai_verifier if ai_verifier is not None else verify_x_flood_post
        ai_verdict = verifier(raw_text) if verifier else None
        if ai_verdict is not None and not ai_verdict['is_active_flood'] and ai_verdict['confidence'] >= 75:
            matches = {}
        elif ai_verdict and ai_verdict.get('specific_locations'):
            town_hint = next((p['name'] for p in matches.values() if p.get('area')), '')
            existing_norms = {news.normalize(name) for name in matches}
            for loc_name in ai_verdict['specific_locations']:
                loc_norm = news.normalize(loc_name)
                if not loc_norm or any(loc_norm in ex or ex in loc_norm for ex in existing_norms):
                    continue
                resolved_extra, _ = resolve_places(loc_name, places)
                precise_extra = [p for p in resolved_extra if not p.get('area') and p.get('coordinates')]
                if precise_extra:
                    for p in precise_extra:
                        matches[p['name']] = p
                        existing_norms.add(news.normalize(p['name']))
                    continue
                coords = news.geocode_selangor_locality(loc_name, town_hint)
                if coords:
                    matches[loc_name] = {
                        'name': loc_name,
                        'coordinates': coords,
                        'precision': 'Named locality (approximate)',
                    }
                    existing_norms.add(loc_norm)
            if any(not p.get('area') and p.get('coordinates') for p in matches.values()):
                matches = {name: p for name, p in matches.items() if not p.get('area') and p.get('coordinates')}

    if not matches:
        review.add('Check the reported location and whether the post describes an incident')

    lang_label = LANGUAGE_LABELS.get(language, 'Unspecified')
    label = 'Demo sample (X)' if demo else 'X (Social Media) · unverified'
    first_line = next((line.strip() for line in raw_text.splitlines() if line.strip()), raw_text)
    headline = clean_excerpt(first_line, 120) or (
        f'Simulated social report ({lang_label})' if demo else f'Flood report on X ({lang_label})'
    )
    description = clean_excerpt(raw_text, 280) or headline
    linked_source = extract_linked_source(post)
    hl_en, desc_en, tr_note = None, None, None
    if matches and not demo and CJK_CHAR.search(raw_text):
        try:
            import zh_translator
            hl_en, desc_en, tr_note = zh_translator.ensure_english_fields(
                headline,
                description,
                ai_headline_en=(ai_verdict or {}).get('headline_en'),
                ai_description_en=(ai_verdict or {}).get('summary_en'),
            )
        except Exception:
            pass
    report = {
        'post_id': identifier,
        'url': f'https://x.com/i/web/status/{identifier}' if not demo else 'https://x.com/search?q=banjir+selangor',
        'linked_source': linked_source,
        'source': label,
        'language': language,
        'language_label': lang_label,
        'headline': headline,
        'description': description,
        'published': published.isoformat(),
        'event_day': None,
        'places': list(matches.values()),
        'location_review': sorted(review),
        'demo': demo,
    }
    if hl_en:
        report['headline_en'] = hl_en
    if desc_en:
        report['description_en'] = desc_en
    if tr_note:
        report['translation_note'] = tr_note
    return report


def map_features(reports, areas, as_of=None, *, include_historical=False, district=None):
    as_of = as_of or now()
    outline_cutoff = as_of - timedelta(hours=OUTLINE_HOURS)
    dist_filter = str(district or '').strip().lower()
    if dist_filter in ('', 'all'):
        dist_filter = ''
    groups = {}
    for report in sorted(reports, key=lambda r: parse_time(r['published'])):
        is_recent = recent(report['published'], as_of)
        if not is_recent and not include_historical:
            continue
        published = parse_time(report['published']).astimezone(MYT)
        for place in report.get('places', ()):
            area = place.get('area')
            if area and published < outline_cutoff and not include_historical:
                continue
            if dist_filter:
                p_blob = f"{place.get('name') or ''} {place.get('area') or ''} {place.get('boundary') or ''}".lower()
                if dist_filter not in p_blob:
                    continue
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
        languages = list(dict.fromkeys(
            report.get('language_label') or LANGUAGE_LABELS.get(report.get('language', 'unknown'), 'Unspecified')
            for _, report in entries
        ))
        linked = list({r['url']: r for _, r in entries}.values())
        published = parse_time(newest['published']).astimezone(MYT)
        day = newest.get('event_day')
        age_days = max(0.0, (as_of - published).total_seconds() / 86400)
        is_historical = age_days >= REPORT_DAYS
        if is_historical:
            band = f'Historical ({int(age_days)}d ago)'
            colour = '#a855f7'
        else:
            _, band, colour = next((b for b in SOCIAL_AGE_BANDS if age_days < b[0]), SOCIAL_AGE_BANDS[-1])
        is_demo = bool(newest.get('demo'))
        hl_en = newest.get('headline_en')
        desc_en = newest.get('description_en')
        orig_hl = newest['headline']
        orig_desc = newest.get('description') or orig_hl
        properties = {
            'Location': name,
            'Alert': 'Simulated social report (demo)' if is_demo else 'Social media report (X) · unverified',
            'Headline': hl_en or orig_hl,
            'Language': ', '.join(languages),
            'Sources': ', '.join(sources),
            'Description': desc_en or orig_desc,
            'Published (MYT)': published.strftime('%d %b %Y, %H:%M MYT'),
            'News age': band,
            'Archive status': 'Historical (>7d archived)' if is_historical else 'Recent (≤7d)',
            'is_historical': is_historical,
            'Location precision': place['precision'],
            'Reports': len(linked),
            'Read latest report': newest['url'],
            'Incident date': date.fromisoformat(day).strftime('%d %b %Y') if day else 'Not stated',
            'marker-color': colour,
            'fill': colour,
            'stroke': colour if place.get('area') else '#f5f3ff',
        }
        if hl_en:
            properties['Original headline (ZH)'] = orig_hl
            if desc_en and orig_desc != orig_hl:
                properties['Original text (ZH)'] = orig_desc
            properties['Translation'] = newest.get('translation_note') or 'Auto-translated from Chinese'
        if newest.get('linked_source'):
            properties['Linked source'] = newest['linked_source']
        if newest.get('location_review'):
            properties['Locations to review'] = ' · '.join(newest['location_review'])
        if place.get('reference'):
            properties['Location reference'] = place['reference']
        if place.get('area'):
            properties.update({'fill-opacity': 0.05, 'stroke-opacity': 0.96, 'stroke-width': 2.6})
            properties['Reference boundary'] = place['boundary']
            if place.get('boundary_source'):
                properties['Boundary source'] = place['boundary_source']
        for i, related in enumerate(linked[1:4], start=1):
            properties[f'Related date {i}'] = parse_time(related['published']).astimezone(MYT).strftime('%d %b %Y, %H:%M MYT')
            properties[f'Related report {i}'] = related['url']
        destination = outlines if place.get('area') else pins
        destination.append({
            'type': 'Feature',
            'id': 'x-' + hashlib.sha256(json.dumps(key).encode()).hexdigest()[:16],
            'geometry': geometry,
            'properties': properties,
        })
    return (
        {'type': 'FeatureCollection', 'features': pins},
        {'type': 'FeatureCollection', 'features': outlines},
    )


class SearchRejected(Exception):
    def __init__(self, status, retry_at=None):
        super().__init__(f'X API returned HTTP {status}')
        self.status = status
        self.retry_at = retry_at


def search_x(token, params):
    request = Request(SEARCH_URL + '?' + urlencode(params), headers={
        'Authorization': 'Bearer ' + token,
        'Accept': 'application/json',
        'User-Agent': 'SelangorMonitoringDashboard/2.0',
    })
    try:
        with urlopen(request, context=TLS, timeout=20) as response:
            raw = response.read(1_000_001)
    except HTTPError as exc:
        reset = exc.headers.get('x-rate-limit-reset', '')
        retry_at = datetime.fromtimestamp(int(reset), UTC) if reset.isdecimal() else None
        raise SearchRejected(exc.code, retry_at) from None
    if len(raw) > 1_000_000:
        raise ValueError('X returned an unexpectedly large response.')
    return json.loads(raw)


def build_demo_reports(places, clock=now):
    stamp = clock()
    samples = (
        ('demo-ms-1', 12, 'Banjir kilat dilaporkan di Seksyen 7, Shah Alam selepas hujan lebat.'),
        ('demo-en-2', 28, 'Flash flood reported in Kuala Selangor near the main road.'),
        ('demo-zh-3', 45, '巴生太子园突发水灾，多条路段严重积水！'),
        ('demo-zh-4', 75, '蒲种发生闪电水灾，道路淹水请小心驾驶。'),
    )
    reports = []
    for post_id, minutes_ago, text in samples:
        post = {'id': post_id, 'created_at': utc_time(stamp - timedelta(minutes=minutes_ago)), 'text': text}
        reports.append(classify_post(post, places, demo=True))
    return reports


class XCollector:
    """Automatic scheduled X collector backed by PostGIS (or in-memory demo mode)."""

    def __init__(self, store, *, token=None, demo=False, config_path=QUERIES_PATH, search=None, clock=now):
        self.store = store
        self.config = read_config(config_path)
        self.places = load_places(self.config)
        self.token = (token or '').strip() or None
        self.demo = bool(demo)
        self.search = search or (lambda params: search_x(self.token, params))
        self.clock = clock
        self.lock = threading.Lock()
        self.retry_at = None
        self.disabled = False
        self.last_check = None
        self._weather_cache = None  # (checked_at_myt, is_storm, reason)
        self.demo_reports = build_demo_reports(self.places, self.clock) if self.demo else []
        self.state = self._load_state()
        if self.demo:
            self.status = 'Demo mode · simulated EN/BM/ZH social reports (0 X API calls).'
        elif self.token:
            self.status = (
                f'Live adaptive mode · checking every {self.config["interval_minutes"]} min '
                f'(calm {self.config["calm_daily_limit"]}/day, storm surge {self.config["daily_post_limit"]}/day).'
            )
        else:
            self.status = 'Standby · set X_BEARER_TOKEN for live hourly collection or start with --x-demo.'

    @property
    def mode(self):
        if self.demo:
            return 'demo'
        return 'live' if self.token else 'standby'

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
        saved = self.store.x_state()
        if not isinstance(saved, dict):
            return self._default_state()
        default = self._default_state()
        if (default.keys() - saved.keys() or not isinstance(saved.get('used'), int) or saved['used'] < 0
                or not isinstance(saved.get('windows'), dict)):
            return default
        self.last_check = saved.get('last_check')
        return saved

    def _save_state(self):
        if self.demo or self.store is None:
            return
        self.store.save_x_state(self.state, utc_now())

    def _is_active_weather(self, stamp=None, *, force=False):
        """Check live PostGIS JPS rain/river telemetry to decide Calm vs Storm Surge X budget."""
        stamp = stamp or self.clock()
        if self.demo or self.store is None or monitoring_queries is None:
            return False, 'No live JPS store'
        if not force and self._weather_cache is not None:
            cached_at, cached_storm, cached_reason = self._weather_cache
            if abs((stamp - cached_at).total_seconds()) < WEATHER_CACHE_SECONDS:
                return cached_storm, cached_reason
        try:
            feeds = self.store.feeds()
            now_utc = stamp.astimezone(UTC)
            peak_rain = 0.0
            peak_rain_name = ''
            widespread_rain = 0
            for row in station_snapshot(feeds, 'rain'):
                rec = monitoring_queries.snapshot_record(row, 'rain', now_utc)
                if rec['freshness'] != 'current':
                    continue
                hourly = rec.get('rain_last_hour_mm')
                if hourly is None:
                    continue
                if hourly > peak_rain:
                    peak_rain = hourly
                    peak_rain_name = str(rec.get('station_name') or rec.get('station_code') or '')
                if hourly >= STORM_RAIN_WIDESPREAD_MM_H:
                    widespread_rain += 1

            alert_rivers = []
            for row in station_snapshot(feeds, 'water'):
                rec = monitoring_queries.snapshot_record(row, 'water', now_utc)
                if rec['freshness'] != 'current':
                    continue
                code = str(rec.get('station_code') or '').upper()
                if code in STUCK_RIVER_CODES:
                    continue
                cat = rec.get('category')
                if cat in ('alert', 'warning', 'danger'):
                    alert_rivers.append((cat, str(rec.get('station_name') or code)))

            if peak_rain >= STORM_RAIN_PEAK_MM_H:
                result = (True, f'Storm surge: {peak_rain:.1f} mm/h at {peak_rain_name or "JPS rain gauge"}')
            elif widespread_rain >= STORM_RAIN_WIDESPREAD_COUNT:
                result = (True, f'Storm surge: {widespread_rain} rain gauges >= {STORM_RAIN_WIDESPREAD_MM_H:.0f} mm/h (peak {peak_rain:.1f} mm/h)')
            elif alert_rivers:
                sev_order = {'danger': 3, 'warning': 2, 'alert': 1}
                alert_rivers.sort(key=lambda item: sev_order.get(item[0], 0), reverse=True)
                top_cat, top_name = alert_rivers[0]
                result = (True, f'Storm surge: {len(alert_rivers)} river(s) at {top_cat.upper()}+ ({top_name})')
            else:
                result = (False, f'Calm weather (peak rain {peak_rain:.1f} mm/h, 0 active river alerts)')
        except Exception:
            result = (False, 'JPS weather check unavailable; defaulting to calm budget')
        self._weather_cache = (stamp, result[0], result[1])
        return result

    def allowance(self, stamp, *, active_weather=None):
        is_storm = self._is_active_weather(stamp)[0] if active_weather is None else bool(active_weather)
        if is_storm:
            # Unlock the full daily cap immediately during active rain/flood events so storms are never throttled.
            return self.config['daily_post_limit']
        hours = self.config['budget_release_hours_myt']
        periods = sum(stamp.hour >= hour for hour in hours)
        return self.config['calm_daily_limit'] * periods // len(hours)

    def note(self, text):
        with self.lock:
            self.status = text
        print(f'X social: {text}', flush=True)

    def current_reports(self, include_historical=False):
        if self.demo:
            return list(self.demo_reports)
        if self.store is None:
            return []
        since = None if include_historical else (utc_now() - timedelta(days=REPORT_DAYS))
        return self.store.recent_x_reports(since)

    def map_layers(self, *, include_historical=False, district=None):
        return map_features(
            self.current_reports(include_historical=include_historical),
            self.places.areas,
            self.clock(),
            include_historical=include_historical,
            district=district,
        )

    def snapshot(self):
        stamp = self.clock()
        pins, outlines = self.map_layers()
        is_storm, weather_reason = self._is_active_weather(stamp)
        with self.lock:
            used = self.state['used'] if self.state['day'] == stamp.date().isoformat() else 0
            return {
                'mode': self.mode,
                'status': self.status,
                'weather_mode': 'storm_surge' if is_storm else 'calm',
                'weather_reason': weather_reason,
                'interval_minutes': self.config['interval_minutes'],
                'daily_limit': self.config['daily_post_limit'],
                'calm_daily_limit': self.config['calm_daily_limit'],
                'posts_counted_today': used,
                'released_today': self.allowance(stamp, active_weather=is_storm),
                'day_myt': stamp.date().isoformat(),
                'last_check': self.last_check,
                'query_groups': len(self.config['queries']),
                'active_pins': len(pins['features']),
                'active_outlines': len(outlines['features']),
            }

    def check_once(self):
        if self.demo or not self.token or self.disabled:
            return
        stamp = self.clock()
        if self.retry_at and stamp < self.retry_at:
            return
        is_storm, weather_reason = self._is_active_weather(stamp, force=True)
        mode_tag = 'STORM SURGE' if is_storm else 'calm'
        active_cap = self.config['daily_post_limit'] if is_storm else self.config['calm_daily_limit']
        with self.lock:
            if self.state['day'] != stamp.date().isoformat():
                self.state['day'], self.state['used'] = stamp.date().isoformat(), 0
                self._save_state()
            first = self.state['next_group'] % len(self.config['queries'])

        saved_count = 0
        for offset in range(len(self.config['queries'])):
            index = (first + offset) % len(self.config['queries'])
            outcome, count = self._check_query(index, active_weather=is_storm)
            saved_count += count
            if outcome == 'budget':
                self.note(
                    f'Daily X allowance slot reached ({mode_tag} cap {active_cap}/day · {weather_reason}); '
                    'waiting for next release window or storm trigger.'
                )
                return
            if outcome == 'error':
                return

        with self.lock:
            self.last_check = utc_now().isoformat()
            self.state['last_check'] = self.last_check
            self._save_state()
            used = self.state['used']
        self.note(
            f'Check complete ({mode_tag}) · {saved_count} posts archived · '
            f'{used}/{active_cap} counted today ({weather_reason}).'
        )

    def _check_query(self, index, *, active_weather=None):
        query = self.config['queries'][index]
        key = hashlib.sha256(query.encode()).hexdigest()
        stamp = self.clock()
        cutoff = stamp - timedelta(days=7) + timedelta(minutes=2)
        end = utc_time(stamp - timedelta(seconds=30))

        with self.lock:
            window = self.state['windows'].get(key, {})
            start = utc_time(max(cutoff, parse_time(window['start']))) if window else utc_time(
                stamp - timedelta(minutes=self.config['initial_lookback_minutes'])
            )
            page_token = window.get('next_token') if start == window.get('start') else None
            bound = window['end'] if page_token else end
            if parse_time(bound) <= parse_time(start):
                return 'skip', 0
            if self.state['day'] != stamp.date().isoformat():
                self.state['day'], self.state['used'] = stamp.date().isoformat(), 0
            if self.state['used'] + PAGE_SIZE > self.allowance(stamp, active_weather=active_weather):
                return 'budget', 0
            # Reserve the full page budget in PostGIS before calling X.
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
            'tweet.fields': 'created_at,entities',
        }
        if page_token:
            params['next_token'] = page_token
        try:
            page = self.search(params)
            rows, meta = page.get('data', []), page['meta']
            if not isinstance(rows, list) or meta.get('result_count') != len(rows) or len(rows) > PAGE_SIZE:
                raise ValueError('X returned an unexpected search response.')
        except SearchRejected as error:
            if error.status in {400, 401, 402, 403, 429}:
                with self.lock:
                    self.state['used'] = max(0, self.state['used'] - PAGE_SIZE)
                    if error.status == 400 and page_token:
                        self.state['windows'][key] = {'start': start}
                    self._save_state()
            if error.status in {401, 402, 403}:
                self.disabled = True
                self.note(f'{error}. Check X_BEARER_TOKEN or billing, then restart the dashboard.')
            elif error.status == 429:
                self.retry_at = error.retry_at or stamp + timedelta(minutes=RATE_LIMIT_RETRY_MINUTES)
                self.note(f'X rate limit reached; pausing until {self.retry_at.astimezone(MYT):%H:%M} MYT.')
            else:
                self.note(f'{error}. Will retry on the next scheduled check.')
            return 'error', 0
        except (OSError, ValueError, KeyError, AttributeError, TypeError):
            self.note('Search response could not be verified; reserved budget kept conservatively.')
            return 'error', 0

        classified = {}
        for row in rows:
            try:
                identifier = str(row['id'])
                if identifier.isdecimal():
                    classified[identifier] = classify_post(row, self.places)
            except (AttributeError, KeyError, TypeError, ValueError):
                continue

        if classified and self.store is not None:
            self.store.save_x_reports(classified, self.places.areas, utc_now())

        with self.lock:
            self.state['used'] = max(0, self.state['used'] - (PAGE_SIZE - len(rows)))
            next_token = meta.get('next_token')
            self.state['windows'][key] = (
                {'start': start, 'end': bound, 'next_token': next_token} if next_token else {'start': bound}
            )
            self._save_state()
        return 'ok', len(classified)

    def run(self, stopped):
        if self.demo or not self.token:
            return
        interval = self.config['interval_minutes'] * 60
        if self.last_check:
            try:
                elapsed = (utc_now() - parse_time(self.last_check).astimezone(UTC)).total_seconds()
                remaining = interval - elapsed
                if remaining > 0:
                    mins = max(1, int((remaining + 59) // 60))
                    self.note(f'Recent check already completed; next automatic X check in ~{mins} min.')
                    if stopped.wait(remaining):
                        return
            except ValueError:
                pass
        while not stopped.is_set():
            try:
                self.check_once()
            except Exception as error:
                self.note(f'Scheduled check failed ({type(error).__name__}). Saved reports remain available.')
            stopped.wait(interval)
