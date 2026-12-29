"""Zero-cost automatic Chinese-to-English translator for Selangor, KL & Putrajaya reports.

Strategy (strictly $0, zero paid APIs):
1. Prefer translations already returned inside the existing free Gemini Flash Lite Stage-2
   verification JSON response (0 extra API calls, 0 extra RPM).
2. Fall back to the free unauthenticated MyMemory public translation API
   (https://api.mymemory.translated.net/get, 5,000 chars/day free with no API key),
   pre-mapping Malaysian Chinese place & road terms so local names stay accurate.
3. Cache results in memory (and callers persist translated fields inside PostGIS JSONB so
   each article/post is only ever translated once).
"""

import html
import json
import re
import ssl
import threading
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


CJK_RE = re.compile(r'[\u4e00-\u9fff]')
TLS = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
TLS.load_default_certs()

MYMEMORY_URL = 'https://api.mymemory.translated.net/get'
_CACHE_LOCK = threading.Lock()
_CACHE = {}

# Malaysian Chinese terms & local place names that generic MT often mistranslates.
# Ordered longest-first at runtime so compound names match before shorter prefixes.
MY_ZH_GLOSSARY = (
    # Local landmarks, roads & neighbourhoods
    ('布城医院', 'Hospital Putrajaya'),
    ('帝沙班丹路', 'Jalan Desa Pandan'),
    ('帝沙班丹', 'Desa Pandan'),
    ('池龙花园', 'Taman Chi Liung'),
    ('莎阿南太子园', 'Taman Sri Muda, Shah Alam'),
    ('沙亚南太子园', 'Taman Sri Muda, Shah Alam'),
    ('太子园', 'Taman Sri Muda'),
    ('巴生港口', 'Port Klang'),
    ('巴生中路', 'Meru, Klang'),
    ('巴生', 'Klang'),
    ('莎阿南', 'Shah Alam'),
    ('沙亚南', 'Shah Alam'),
    ('实达阿南', 'Setia Alam'),
    ('八打灵再也', 'Petaling Jaya'),
    ('八打灵', 'Petaling'),
    ('灵市', 'Petaling Jaya'),
    ('梳邦再也', 'Subang Jaya'),
    ('梳邦', 'Subang'),
    ('双溪毛糯', 'Sungai Buloh'),
    ('蒲种', 'Puchong'),
    ('双威', 'Bandar Sunway'),
    ('哥打白沙罗', 'Kota Damansara'),
    ('白沙罗', 'Damansara'),
    ('加埔', 'Kapar'),
    ('班达马兰', 'Pandamaran'),
    ('英达岛', 'Pulau Indah'),
    ('武吉拉惹', 'Bandar Bukit Raja'),
    ('绿林镇', 'Bandar Botanic'),
    ('鹅唛', 'Gombak'),
    ('士拉央', 'Selayang'),
    ('黑风洞', 'Batu Caves'),
    ('万挠', 'Rawang'),
    ('新古毛', 'Kuala Kubu Bharu'),
    ('乌鲁雪兰莪', 'Hulu Selangor'),
    ('乌雪', 'Hulu Selangor'),
    ('峇冬加里', 'Batang Kali'),
    ('安邦', 'Ampang'),
    ('加影', 'Kajang'),
    ('士毛月', 'Semenyih'),
    ('万宜', 'Bangi'),
    ('无拉港', 'Balakong'),
    ('史里肯邦安', 'Seri Kembangan'),
    ('沙登', 'Serdang'),
    ('乌鲁冷岳', 'Hulu Langat'),
    ('乌冷', 'Hulu Langat'),
    ('万津', 'Banting'),
    ('仁嘉隆', 'Jenjarom'),
    ('瓜拉冷岳', 'Kuala Langat'),
    ('雪邦', 'Sepang'),
    ('赛城', 'Cyberjaya'),
    ('龙溪', 'Dengkil'),
    ('瓜拉雪兰莪', 'Kuala Selangor'),
    ('瓜雪', 'Kuala Selangor'),
    ('适耕庄', 'Sekinchan'),
    ('沙白安南', 'Sabak Bernam'),
    ('大港', 'Sungai Besar'),
    ('雪兰莪', 'Selangor'),
    ('雪州', 'Selangor'),
    ('吉隆坡', 'Kuala Lumpur'),
    ('隆市', 'Kuala Lumpur'),
    ('布城', 'Putrajaya'),
    ('蕉赖', 'Cheras'),
    ('甲洞', 'Kepong'),
    ('文良港', 'Setapak'),
    ('旺沙玛珠', 'Wangsa Maju'),
    ('斯迪亚旺沙', 'Setiawangsa'),
    ('孟沙', 'Bangsar'),
    ('班底谷', 'Lembah Pantai'),
    ('冼都', 'Sentul'),
    ('十五碑', 'Brickfields'),
    ('大城堡', 'Sri Petaling'),
    ('古仔鸿图园', 'Kuchai Lama'),
    ('武吉加里尔', 'Bukit Jalil'),
    ('泗岩沫', 'Segambut'),
    ('敦拉萨镇', 'Bandar Tun Razak'),
    ('新街场', 'Sungai Besi'),
    ('旧巴生路', 'Old Klang Road'),
    ('蒂蒂旺沙', 'Titiwangsa'),
    ('武吉免登', 'Bukit Bintang'),
    ('增江', 'Jinjang'),
    ('古晋路', 'Jalan Kuching'),
    # Malaysian disaster / traffic terminology
    ('临时疏散中心', 'temporary relief centre (PPS)'),
    ('消拯局', 'Fire and Rescue Department (Bomba)'),
    ('消拯员', 'firefighters'),
    ('水利灌溉局', 'JPS'),
    ('隆市局', 'DBKL'),
    ('吉隆坡市政局', 'DBKL'),
    ('摩哆骑士', 'motorcyclists'),
    ('摩哆车', 'motorcycle'),
    ('摩哆', 'motorcycle'),
    ('罗里', 'lorry'),
    ('闪电水灾', 'flash flood'),
    ('突发水灾', 'flash flood'),
    ('巨大坑洞', 'giant pothole'),
    ('大路洞', 'large pothole'),
    ('路洞', 'pothole'),
    ('坑洞', 'pothole'),
)

_GLOSSARY_SORTED = tuple(sorted(MY_ZH_GLOSSARY, key=lambda kv: len(kv[0]), reverse=True))


def has_cjk(text):
    return bool(CJK_RE.search(str(text or '')))


def _clean_text(value, limit=320):
    cleaned = html.unescape(str(value or ''))
    cleaned = ' '.join(cleaned.split()).strip()
    if len(cleaned) <= limit:
        return cleaned
    clipped = cleaned[:limit].rsplit(' ', 1)[0]
    if len(clipped) < limit // 2:
        clipped = cleaned[:limit]
    return clipped.rstrip(' ,;:-') + '…'


def _apply_malaysian_glossary(text):
    """Replace Malaysian Chinese place/road names with canonical English names before MT."""
    out = str(text or '')
    for zh, en in _GLOSSARY_SORTED:
        if zh in out:
            out = out.replace(zh, f' {en} ')
    return ' '.join(out.split())


def _is_valid_english_translation(original, candidate):
    cand = _clean_text(candidate, limit=400)
    if not cand or len(cand) < 4:
        return False
    low = cand.lower()
    if 'mymemory warning' in low or 'please select two distinct languages' in low or 'query length limit' in low:
        return False
    # Reject if mostly untranslated CJK characters remain.
    cjk_count = len(CJK_RE.findall(cand))
    if cjk_count > max(2, len(cand) // 6):
        return False
    if cand == _clean_text(original, limit=400):
        return False
    return True


def _post_clean_english(text):
    out = html.unescape(str(text or ''))
    out = re.sub(r'\s+([,.;:!?])', r'\1', out)
    out = re.sub(r'([(\["])\s+', r'\1', out)
    out = re.sub(r'\s+([)\]])', r'\1', out)
    out = ' '.join(out.split()).strip()
    if out and out[0].islower():
        out = out[0].upper() + out[1:]
    return out


def translate_zh_to_en_free(text, *, max_chars=360, timeout=10):
    """Translate Chinese text to English via the free unauthenticated MyMemory API (0 cost, no key)."""
    raw = _clean_text(text, limit=max_chars)
    if not raw or not has_cjk(raw):
        return None
    with _CACHE_LOCK:
        if raw in _CACHE:
            return _CACHE[raw]

    prepped = _apply_malaysian_glossary(raw)
    if not has_cjk(prepped):
        translated = _post_clean_english(prepped)
        with _CACHE_LOCK:
            _CACHE[raw] = translated
        return translated

    url = MYMEMORY_URL + '?' + urlencode({'q': prepped[:450], 'langpair': 'zh-CN|en'})
    req = Request(url, headers={
        'User-Agent': 'SelangorMonitoringDashboard/2.0 (free-translator)',
        'Accept': 'application/json',
    })
    translated = None
    try:
        with urlopen(req, context=TLS, timeout=timeout) as resp:
            body = json.loads(resp.read(64 * 1024))
        status = int(body.get('responseStatus') or 0)
        cand = ((body.get('responseData') or {}).get('translatedText') or '').strip()
        if status == 200 and _is_valid_english_translation(raw, cand):
            translated = _post_clean_english(cand)
    except (OSError, HTTPError, ValueError, TypeError, KeyError):
        translated = None

    with _CACHE_LOCK:
        if len(_CACHE) > 500:
            _CACHE.clear()
        _CACHE[raw] = translated
    return translated


def ensure_english_fields(headline, description='', *, ai_headline_en=None, ai_description_en=None):
    """Return (headline_en, description_en, translation_note) for Chinese reports; (None, None, None) otherwise."""
    hl_raw = _clean_text(headline, limit=180)
    desc_raw = _clean_text(description, limit=320)
    if not (has_cjk(hl_raw) or has_cjk(desc_raw)):
        return None, None, None

    hl_en = None
    desc_en = None
    used_gemini = False
    used_mymemory = False

    if ai_headline_en and _is_valid_english_translation(hl_raw, ai_headline_en):
        hl_en = _post_clean_english(ai_headline_en)[:180]
        used_gemini = True
    if ai_description_en and _is_valid_english_translation(desc_raw or hl_raw, ai_description_en):
        desc_en = _post_clean_english(ai_description_en)[:320]
        used_gemini = True

    if has_cjk(hl_raw) and not hl_en:
        hl_en = translate_zh_to_en_free(hl_raw, max_chars=200)
        if hl_en:
            used_mymemory = True

    if has_cjk(desc_raw) and not desc_en:
        if desc_raw == hl_raw and hl_en:
            desc_en = hl_en
        else:
            desc_en = translate_zh_to_en_free(desc_raw, max_chars=320)
            if desc_en:
                used_mymemory = True
    elif not desc_en and hl_en:
        desc_en = hl_en

    if not hl_en and not desc_en:
        return None, None, None

    if used_gemini and not used_mymemory:
        note = 'Auto-translated from Chinese (Gemini)'
    elif used_mymemory and not used_gemini:
        note = 'Auto-translated from Chinese (MyMemory free)'
    else:
        note = 'Auto-translated from Chinese (Gemini + MyMemory)'
    return hl_en, desc_en, note
