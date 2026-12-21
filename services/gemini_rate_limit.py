"""Process-wide free-tier Gemini API rate pacer shared across all Selangor dashboard collectors.

Prevents background Flood News, X Flood, and Pothole collectors from bursting 15+ requests inside
one minute and hitting Google AI Studio's free-tier RPM caps (15 RPM for Flash Lite, 5 RPM for Flash).
"""

import threading
import time

_LOCK = threading.Lock()
_NEXT_ALLOWED = {}     # model -> monotonic timestamp when next call is allowed
_COOLDOWN_UNTIL = {}   # model -> monotonic timestamp after an HTTP 429

# Safe free-tier spacing (with ~25% headroom below Google AI Studio RPM caps).
_MODEL_MIN_GAP_SEC = {
    'flash-lite': 5.5,  # ~10.9 RPM max (cap: 15 RPM)
    'default': 13.0,    # ~4.6 RPM max (cap: 5 RPM for standard Flash)
}


def _gap_for(model_name):
    m = str(model_name or '').lower()
    if 'lite' in m:
        return _MODEL_MIN_GAP_SEC['flash-lite']
    return _MODEL_MIN_GAP_SEC['default']


def is_in_cooldown(model_name):
    with _LOCK:
        return time.monotonic() < _COOLDOWN_UNTIL.get(str(model_name or ''), 0.0)


def note_rate_limited(model_name, cooldown_seconds=65.0):
    """Put a model into a temporary cooldown after receiving HTTP 429."""
    key = str(model_name or '')
    until = time.monotonic() + float(cooldown_seconds)
    with _LOCK:
        _COOLDOWN_UNTIL[key] = max(_COOLDOWN_UNTIL.get(key, 0.0), until)
        _NEXT_ALLOWED[key] = max(_NEXT_ALLOWED.get(key, 0.0), until)


def wait_gemini_slot(model_name, *, priority=False):
    """Reserve the next polite request slot for model_name; returns False if model is in 429 cooldown."""
    key = str(model_name or '')
    gap = 1.5 if priority else _gap_for(key)
    with _LOCK:
        now = time.monotonic()
        if now < _COOLDOWN_UNTIL.get(key, 0.0):
            return False
        scheduled = max(now, _NEXT_ALLOWED.get(key, 0.0))
        _NEXT_ALLOWED[key] = scheduled + gap
        wait_s = scheduled - now
    if wait_s > 0.01:
        time.sleep(wait_s)
    return True
