"""Port Klang / Selangor coast astronomical tide & sea-level service.

Fetches free hourly sea-level height (MSL, including astronomical tide + storm surge) from the
Open-Meteo Marine API for Port Klang (3.00 N, 101.39 E), caches locally on disk, and maintains
a 4-constituent least-squares harmonic fallback (M2, S2, K1, O1) for resilient offline queries.
"""

from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path
import threading
import time
import urllib.request

import numpy as np

from monitoring_store import MYT

PORT_KLANG_LAT = 3.00
PORT_KLANG_LON = 101.39
TIDE_CACHE_PATH = Path(__file__).resolve().with_name('port_klang_tide_cache.json')
REFRESH_SECONDS = 3 * 3600
HARMONIC_PERIODS_HR = (12.4206012, 12.0, 23.9344696, 25.8193417)  # M2, S2, K1, O1
KING_TIDE_THRESHOLD_M = 1.85


def _parse_utc_iso(raw):
    text = str(raw or '').strip()
    if len(text) == 16:
        text += ':00+00:00'
    elif text.endswith('Z'):
        text = text[:-1] + '+00:00'
    elif '+' not in text[10:]:
        text += '+00:00'
    return datetime.fromisoformat(text).timestamp()


def _fit_harmonics(ts_arr, val_arr):
    """Fit 4-constituent (M2, S2, K1, O1) harmonic curve to Port Klang observations."""
    if len(ts_arr) < 24:
        return None
    t0 = float(ts_arr[0])
    hrs = (ts_arr - t0) / 3600.0
    cols = [np.ones_like(hrs)]
    for period in HARMONIC_PERIODS_HR:
        ang = (2.0 * math.pi / period) * hrs
        cols.append(np.cos(ang))
        cols.append(np.sin(ang))
    A = np.column_stack(cols)
    try:
        coef, *_ = np.linalg.lstsq(A, val_arr, rcond=None)
    except np.linalg.LinAlgError:
        return None
    return {'t0': t0, 'coef': [float(c) for c in coef]}


def _eval_harmonics(harm, ts_sec):
    if not harm:
        return 0.0
    hr = (float(ts_sec) - harm['t0']) / 3600.0
    coef = harm['coef']
    out = coef[0]
    idx = 1
    for period in HARMONIC_PERIODS_HR:
        ang = (2.0 * math.pi / period) * hr
        out += coef[idx] * math.cos(ang) + coef[idx + 1] * math.sin(ang)
        idx += 2
    return float(out)


class TideService:
    """Thread-safe Port Klang hourly sea-level height provider with disk cache & harmonic fallback."""

    def __init__(self, cache_path=TIDE_CACHE_PATH, auto_fetch=True):
        self.cache_path = Path(cache_path)
        self.lock = threading.Lock()
        self.ts = np.array([], dtype=float)
        self.vals = np.array([], dtype=float)
        self.harmonics = None
        self.fetched_at_utc = None
        self.last_attempt_mono = 0.0
        self.source = 'Open-Meteo Marine (Port Klang 3.00°N, 101.39°E)'
        self._load_cache()
        if auto_fetch and self._needs_refresh():
            self.refresh(past_days=16, forecast_days=3)

    @property
    def ready(self):
        return len(self.ts) >= 24

    def _load_cache(self):
        if not self.cache_path.is_file():
            return
        try:
            doc = json.loads(self.cache_path.read_text(encoding='utf-8'))
            times = doc.get('times') or []
            vals = doc.get('values') or []
            if len(times) >= 24 and len(times) == len(vals):
                self.ts = np.asarray(times, dtype=float)
                self.vals = np.asarray(vals, dtype=float)
                self.harmonics = _fit_harmonics(self.ts, self.vals)
                self.fetched_at_utc = doc.get('fetched_at_utc')
        except Exception:
            pass

    def _save_cache(self):
        try:
            doc = {
                'source': self.source,
                'lat': PORT_KLANG_LAT,
                'lon': PORT_KLANG_LON,
                'fetched_at_utc': self.fetched_at_utc,
                'times': [float(x) for x in self.ts],
                'values': [round(float(v), 3) for v in self.vals],
            }
            self.cache_path.write_text(json.dumps(doc), encoding='utf-8')
        except Exception:
            pass

    def _needs_refresh(self):
        if not self.ready:
            return True
        now_ts = time.time()
        # Refresh if forecast tail has < 24h left or fetched > REFRESH_SECONDS ago.
        if float(self.ts[-1]) < now_ts + 24 * 3600:
            return True
        if self.fetched_at_utc:
            try:
                age = now_ts - _parse_utc_iso(self.fetched_at_utc)
                if age < REFRESH_SECONDS:
                    return False
            except Exception:
                pass
        return True

    def ensure_fresh(self):
        with self.lock:
            if not self._needs_refresh():
                return True
            if time.monotonic() - self.last_attempt_mono < 300.0 and self.ready:
                return True
        return self.refresh(past_days=16, forecast_days=3)

    def refresh(self, past_days=16, forecast_days=3, timeout=12):
        with self.lock:
            self.last_attempt_mono = time.monotonic()
        url = (
            f'https://marine-api.open-meteo.com/v1/marine'
            f'?latitude={PORT_KLANG_LAT}&longitude={PORT_KLANG_LON}'
            f'&hourly=sea_level_height_msl&past_days={int(past_days)}&forecast_days={int(forecast_days)}&timezone=UTC'
        )
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'SelangorFloodDashboard/1.0'})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode('utf-8'))
            hourly = data.get('hourly') or {}
            raw_t = hourly.get('time') or []
            raw_v = hourly.get('sea_level_height_msl') or []
            pairs = []
            for t_str, v in zip(raw_t, raw_v):
                if v is None:
                    continue
                try:
                    pairs.append((_parse_utc_iso(t_str), float(v)))
                except (ValueError, TypeError):
                    continue
            if len(pairs) < 24:
                return False
            pairs.sort(key=lambda x: x[0])
            ts_new = np.asarray([p[0] for p in pairs], dtype=float)
            vals_new = np.asarray([p[1] for p in pairs], dtype=float)
            harm = _fit_harmonics(ts_new, vals_new)
            with self.lock:
                self.ts = ts_new
                self.vals = vals_new
                self.harmonics = harm
                self.fetched_at_utc = datetime.now(timezone.utc).isoformat(timespec='minutes')
                self._save_cache()
            return True
        except Exception:
            return self.ready

    def height_at(self, ts_sec):
        """Return interpolated Port Klang sea-level height (m MSL) at UNIX timestamp ts_sec."""
        with self.lock:
            ts = self.ts
            vals = self.vals
            harm = self.harmonics
        if len(ts) < 2:
            return None
        t = float(ts_sec)
        if ts[0] <= t <= ts[-1]:
            return float(np.interp(t, ts, vals))
        if harm is not None:
            return _eval_harmonics(harm, t)
        return None

    def delta(self, ts_sec, horizon_hours, lag_hours=0.0):
        """Expected astronomical sea-level change from t to t + horizon_hours (shifted by upstream lag)."""
        t0 = float(ts_sec) - float(lag_hours) * 3600.0
        h0 = self.height_at(t0)
        h1 = self.height_at(t0 + float(horizon_hours) * 3600.0)
        if h0 is None or h1 is None:
            return 0.0
        return float(h1 - h0)

    def slope_1h(self, ts_sec, lag_hours=0.0):
        """Instantaneous past-1h astronomical tide rate (m/hr) at timestamp ts_sec."""
        t0 = float(ts_sec) - float(lag_hours) * 3600.0
        h_now = self.height_at(t0)
        h_prev = self.height_at(t0 - 3600.0)
        if h_now is None or h_prev is None:
            return 0.0
        return float(h_now - h_prev)

    def current_summary(self, now_utc=None):
        """Return live Port Klang tide height, state, and next high/low tide times in MYT."""
        self.ensure_fresh()
        if not self.ready:
            return {'ready': False, 'source': self.source}
        now_dt = now_utc or datetime.now(timezone.utc)
        now_ts = now_dt.timestamp()
        h_now = self.height_at(now_ts)
        h_prev = self.height_at(now_ts - 1800.0)
        h_next = self.height_at(now_ts + 1800.0)
        if h_now is None:
            return {'ready': False, 'source': self.source}
        rate_hr = round((h_next - h_prev), 2) if (h_prev is not None and h_next is not None) else 0.0

        # Scan next 18 hours in 15-min steps for next high tide peak and low tide trough.
        step_s = 900.0
        grid_t = [now_ts + i * step_s for i in range(0, 73)]
        grid_h = [self.height_at(t) for t in grid_t]
        next_high = None
        next_low = None
        for i in range(1, len(grid_h) - 1):
            a, b, c = grid_h[i - 1], grid_h[i], grid_h[i + 1]
            if a is None or b is None or c is None:
                continue
            if next_high is None and b >= a and b > c:
                dt_myt = datetime.fromtimestamp(grid_t[i], timezone.utc).astimezone(MYT)
                next_high = {'height_m': round(b, 2), 'time_myt': dt_myt.strftime('%H:%M MYT'), 'date_myt': dt_myt.strftime('%d %b, %H:%M MYT')}
            if next_low is None and b <= a and b < c:
                dt_myt = datetime.fromtimestamp(grid_t[i], timezone.utc).astimezone(MYT)
                next_low = {'height_m': round(b, 2), 'time_myt': dt_myt.strftime('%H:%M MYT'), 'date_myt': dt_myt.strftime('%d %b, %H:%M MYT')}
            if next_high and next_low:
                break

        max_24h = max((v for v in grid_h if v is not None), default=h_now)
        is_king = bool(h_now >= KING_TIDE_THRESHOLD_M or max_24h >= KING_TIDE_THRESHOLD_M)
        if abs(rate_hr) < 0.08:
            state = 'High tide peak' if h_now >= 0.7 else 'Low tide slack'
        elif rate_hr > 0:
            state = 'Rising tide'
        else:
            state = 'Falling tide'

        return {
            'ready': True,
            'source': self.source,
            'height_m': round(h_now, 2),
            'rate_m_hr': rate_hr,
            'state': state,
            'is_king_tide': is_king,
            'max_next_18h_m': round(max_24h, 2),
            'next_high': next_high,
            'next_low': next_low,
            'fetched_at_utc': self.fetched_at_utc,
        }
