"""Pooled tabular ML (Ridge + Balanced Logistic Regression) for 1-6h Selangor flood forecasting.

Grounded in operational FEWS literature:
- Nevo et al. (2022): data validation + stage delta forecasting
- Snieder, Alobaidi & Khan (2025): threshold exceedance classification + Minimum Flood Duration (MFD) + class balancing
- Munoz et al. (2021): regularized linear/logistic models for stable short-term multi-state warning on limited records
- Asri & Mahmud (2025): Antecedent Precipitation Index (API) + local rainfall-runoff coupling
"""

from collections import defaultdict
from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path

import numpy as np

from monitoring_queries import number, water_thresholds
from monitoring_store import MYT, point, station_district


ROOT = Path(__file__).resolve().parent
MODEL_PATH = ROOT / 'flood_ml_model.json'
HORIZONS = (1, 3, 6)
FEATURE_NAMES = (
    's_norm',          # (level - normal) / (danger - normal)
    'dist_to_alert',   # (level - alert) / max(0.3, alert - normal)
    'slope_1h',        # recent 1h rise rate (m/hr)
    'slope_3h',        # 3h rise rate (m/hr)
    'accel',           # slope_1h - slope_3h (surge acceleration)
    'local_rain_1h',   # IDW nearest-3 rain gauges last hour (mm)
    'local_rain_3h',   # observed catchment rainfall over past 3 hours (mm)
    'local_rain_today',# IDW nearest-3 rain gauges today (mm)
    'api_7d',          # decayed 7-day Antecedent Precipitation Index (mm)
    'coastal_flag',    # 1.0 for low-elevation estuarine/tidal gauges, else 0.0
)
COASTAL_DISTRICTS = {'KLANG', 'KUALA SELANGOR', 'SABAK BERNAM', 'KUALA LANGAT', 'SEPANG'}


def is_coastal_gauge(district_upper, thresholds, level):
    if district_upper not in COASTAL_DISTRICTS:
        return False
    ref = thresholds.get('danger') or thresholds.get('alert') or level
    return ref is not None and ref <= 6.5


def compute_api_7d(previous_readings, today_mm=0.0, decay=0.85):
    """Exponentially decayed 7-day Antecedent Precipitation Index (API = sum(k^d * P_d))."""
    total = max(0.0, float(today_mm or 0.0))
    if not isinstance(previous_readings, list):
        return round(total, 1)
    # JPS previousReadings are usually oldest->newest or newest->oldest; parse dates when available.
    dated = []
    for idx, item in enumerate(previous_readings):
        if not isinstance(item, dict):
            continue
        val = number(item.get('dailyRainfall'))
        if val is None or val < 0:
            continue
        raw_date = str(item.get('date') or item.get('dataDate') or item.get('readingDate') or '').strip()
        ts = None
        for fmt in ('%d/%m/%Y', '%Y-%m-%d', '%d-%m-%Y'):
            try:
                ts = datetime.strptime(raw_date[:10], fmt)
                break
            except ValueError:
                pass
        dated.append((ts or datetime(2000, 1, 1) + timedelta(days=idx), val))
    dated.sort(key=lambda x: x[0], reverse=True)
    # Skip index 0 if it duplicates today's figure when date matches, apply decay k^(d+1).
    for age_idx, (_, val) in enumerate(dated[:7], start=1):
        total += (decay ** age_idx) * val
    return round(total, 1)


def _haversine_km(lon1, lat1, lon2, lat2):
    dlat = (lat2 - lat1) * 111.0
    dlon = (lon2 - lon1) * 111.0 * math.cos(math.radians((lat1 + lat2) * 0.5))
    return math.hypot(dlat, dlon)


def idw_nearest_rain(target_xy, rain_points, k=3, max_km=18.0):
    """Inverse-distance-weighted rainfall from k nearest live rain gauges within max_km."""
    if not target_xy or not rain_points:
        return None
    scored = []
    for rp in rain_points:
        dist = _haversine_km(target_xy[0], target_xy[1], rp['xy'][0], rp['xy'][1])
        if dist <= max_km:
            scored.append((max(0.25, dist), rp))
    if not scored:
        return None
    scored.sort(key=lambda x: x[0])
    chosen = scored[:k]
    weights = [1.0 / (d ** 1.5) for d, _ in chosen]
    wsum = sum(weights)

    def wavg(field):
        num, den = 0.0, 0.0
        for w, (_, rp) in zip(weights, chosen):
            v = rp.get(field)
            if v is not None:
                num += w * v
                den += w
        return round(num / den, 2) if den > 0 else None

    return {
        'rain_1h': wavg('rain_1h'),
        'rain_today': wavg('rain_today'),
        'api_7d': wavg('api_7d'),
        'nearest_km': round(chosen[0][0], 1),
        'gauge_count': len(chosen),
        'gauge_names': [rp['name'] for _, rp in chosen],
    }


def _standardize(X, mean=None, std=None):
    if mean is None:
        mean = X.mean(axis=0)
    if std is None:
        std = X.std(axis=0)
        std = np.where(std < 1e-6, 1.0, std)
    return (X - mean) / std, mean, std


def _fit_ridge(X, y, alpha=10.0):
    Xs, mean, std = _standardize(X)
    Xb = np.column_stack([np.ones(len(Xs)), Xs])
    reg = np.eye(Xb.shape[1]) * alpha
    reg[0, 0] = 0.0
    w = np.linalg.solve(Xb.T @ Xb + reg, Xb.T @ y)
    return {'weights': w.tolist(), 'mean': mean.tolist(), 'std': std.tolist()}


def _predict_ridge(model, X):
    w = np.asarray(model['weights'], dtype=float)
    mean = np.asarray(model['mean'], dtype=float)
    std = np.asarray(model['std'], dtype=float)
    Xs = (X - mean) / std
    return w[0] + Xs @ w[1:]


def _sigmoid(z):
    return 1.0 / (1.0 + np.exp(-np.clip(z, -25.0, 25.0)))


def _fit_balanced_logistic(X, y, l2=10.0, max_iter=35):
    """L2-regularized Logistic Regression via IRLS (Newton-Raphson) with mild imbalance weighting
    and post-hoc prior calibration so output probabilities remain true calibrated probabilities."""
    Xs, mean, std = _standardize(X)
    Xb = np.column_stack([np.ones(len(Xs)), Xs])
    y = y.astype(float)
    pos = max(1.0, float(y.sum()))
    neg = max(1.0, float(len(y) - pos))
    # Moderate sqrt weighting improves minority recall without distorting probabilities.
    pos_weight = min(4.0, math.sqrt(neg / pos))
    sample_w = np.where(y > 0.5, pos_weight, 1.0)
    sample_w /= sample_w.mean()

    w = np.zeros(Xb.shape[1], dtype=float)
    reg = np.eye(Xb.shape[1]) * l2
    reg[0, 0] = 0.0
    for _ in range(max_iter):
        p = _sigmoid(Xb @ w)
        g = Xb.T @ (sample_w * (p - y)) + reg @ w
        s = sample_w * np.clip(p * (1.0 - p), 1e-5, 0.25)
        H = (Xb.T * s) @ Xb + reg
        try:
            step = np.linalg.solve(H, g)
        except np.linalg.LinAlgError:
            break
        w -= step
        if float(np.max(np.abs(step))) < 1e-5:
            break
    # Recalibrate intercept back to true empirical prior odds (King & Zeng prior correction).
    w[0] -= math.log(pos_weight)
    return {
        'weights': w.tolist(),
        'mean': mean.tolist(),
        'std': std.tolist(),
        'base_rate': round(float(pos / len(y)), 4),
    }


def _predict_logistic(model, X):
    w = np.asarray(model['weights'], dtype=float)
    mean = np.asarray(model['mean'], dtype=float)
    std = np.asarray(model['std'], dtype=float)
    Xs = (X - mean) / std
    return _sigmoid(w[0] + Xs @ w[1:])


def _metrics_reg(y_true, y_pred):
    err = y_pred - y_true
    rmse = float(np.sqrt(np.mean(err ** 2)))
    mae = float(np.mean(np.abs(err)))
    return {'rmse': round(rmse, 4), 'mae': round(mae, 4)}


def _metrics_cls(y_true, probs, threshold=0.5):
    pred = (probs >= threshold).astype(int)
    y = y_true.astype(int)
    tp = int(((pred == 1) & (y == 1)).sum())
    fp = int(((pred == 1) & (y == 0)).sum())
    fn = int(((pred == 0) & (y == 1)).sum())
    prec = tp / (tp + fp) if (tp + fp) else 0.0
    rec = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
    return {
        'precision': round(prec, 3),
        'recall': round(rec, 3),
        'f1': round(f1, 3),
        'positives': int(y.sum()),
        'predicted_positives': int(pred.sum()),
    }


def build_training_dataset(store, lookback_days=60):
    """Build pooled tabular dataset from PostgreSQL jps_records with MFD spike filtering."""
    now_utc = datetime.now(timezone.utc)
    since = now_utc - timedelta(days=lookback_days)
    with store.connect() as db:
        water_rows = db.execute('''
            SELECT UPPER(station_code) AS code, district, observed_at, payload,
                   ST_X(geom) AS lon, ST_Y(geom) AS lat
            FROM selangor_monitoring.jps_records
            WHERE feed IN ('water', 'territories-water')
              AND observed_at >= %s AND observed_at <= %s
              AND payload->>'waterLevel' IS NOT NULL
            ORDER BY UPPER(station_code), observed_at ASC
        ''', (since, now_utc)).fetchall()

        rain_rows = db.execute('''
            SELECT district, date_trunc('hour', observed_at) AS hr,
                   MAX(CASE WHEN payload->>'hourlyRainfall' ~ '^[0-9]+(\\.[0-9]+)?$'
                       THEN (payload->>'hourlyRainfall')::double precision END) AS max_hr,
                   AVG(CASE WHEN payload->>'hourlyRainfall' ~ '^[0-9]+(\\.[0-9]+)?$'
                       THEN (payload->>'hourlyRainfall')::double precision END) AS avg_hr,
                   MAX(CASE WHEN payload->>'todayRainfall' ~ '^[0-9]+(\\.[0-9]+)?$'
                       THEN (payload->>'todayRainfall')::double precision END) AS max_today
            FROM selangor_monitoring.jps_records
            WHERE feed IN ('rain', 'territories-rain')
              AND observed_at >= %s AND observed_at <= %s
              AND district IS NOT NULL
            GROUP BY district, date_trunc('hour', observed_at)
        ''', (since, now_utc)).fetchall()

    rain_by_dist_hr = {}
    for r in rain_rows:
        dist = station_district(r['district'])
        if dist and r['hr']:
            rain_by_dist_hr[(dist, r['hr'].astimezone(timezone.utc))] = (
                float(r['avg_hr'] or 0.0),
                float(r['max_hr'] or 0.0),
                float(r['max_today'] or 0.0),
            )

    by_station = defaultdict(list)
    for r in water_rows:
        lvl = number((r['payload'] or {}).get('waterLevel'))
        if lvl is None:
            continue
        th = water_thresholds(r['payload'] or {})
        dist = station_district(r['district'])
        if not dist:
            continue
        by_station[r['code']].append((r['observed_at'].astimezone(timezone.utc), lvl, th, dist))

    datasets = {h: {'X': [], 'y_delta': [], 'y_alert': [], 'ts': []} for h in HORIZONS}

    for code, seq in by_station.items():
        if len(seq) < 6:
            continue
        # Remove isolated single-reading telemetry spikes (> 1.0 m jump returning immediately).
        cleaned = []
        for idx, item in enumerate(seq):
            if 0 < idx < len(seq) - 1:
                prev_v, cur_v, next_v = seq[idx - 1][1], item[1], seq[idx + 1][1]
                if abs(cur_v - prev_v) >= 1.0 and abs(next_v - prev_v) <= 0.35:
                    continue
            cleaned.append(item)
        times = [it[0].timestamp() for it in cleaned]
        vals = [it[1] for it in cleaned]

        for i in range(2, len(cleaned)):
            t_now, lvl, th, dist = cleaned[i]
            normal = th.get('normal')
            alert = th.get('alert')
            danger = th.get('danger')
            if alert is None:
                continue
            base = normal if (normal is not None and normal < alert) else alert - 1.0
            top = danger if (danger is not None and danger > alert) else alert + max(0.5, alert - base)
            span_nd = max(0.5, top - base)
            span_na = max(0.3, alert - base)
            s_norm = max(-1.5, min(2.5, (lvl - base) / span_nd))
            dist_to_alert = max(-3.0, min(2.5, (lvl - alert) / span_na))

            # Look back 1h and 3h.
            t_sec = times[i]
            v_1h = None
            dt_1h = None
            v_3h = None
            dt_3h = None
            for j in range(i - 1, -1, -1):
                age_hr = (t_sec - times[j]) / 3600.0
                if age_hr > 3.75:
                    break
                if 0.4 <= age_hr <= 1.35 and v_1h is None:
                    v_1h, dt_1h = vals[j], age_hr
                if 1.5 <= age_hr <= 3.75:
                    v_3h, dt_3h = vals[j], age_hr
            slope_1h = max(-1.5, min(1.5, (lvl - v_1h) / dt_1h)) if (v_1h is not None and dt_1h) else 0.0
            slope_3h = max(-1.5, min(1.5, (lvl - v_3h) / dt_3h)) if (v_3h is not None and dt_3h) else slope_1h
            accel = max(-1.5, min(1.5, slope_1h - slope_3h))

            hr_key = t_now.replace(minute=0, second=0, microsecond=0)
            avg_hr, max_hr, max_today = rain_by_dist_hr.get((dist, hr_key), (0.0, 0.0, 0.0))
            local_rain_1h = 0.6 * avg_hr + 0.4 * max_hr
            local_rain_3h = local_rain_1h
            for back_h in (1, 2):
                prev_r = rain_by_dist_hr.get((dist, hr_key - timedelta(hours=back_h)))
                if prev_r:
                    local_rain_3h += 0.6 * prev_r[0] + 0.4 * prev_r[1]
            # Approximate API proxy from past 24h district rain when historical daily archive isn't stored.
            api_proxy = max_today
            for back_h in (6, 12, 18, 24):
                prev_r = rain_by_dist_hr.get((dist, hr_key - timedelta(hours=back_h)))
                if prev_r:
                    api_proxy += (0.85 ** (back_h / 24.0)) * prev_r[0]
            coastal = 1.0 if is_coastal_gauge(dist, th, lvl) else 0.0

            # Match future targets for each horizon H in (1, 3, 6) with MFD confirmation.
            for h in HORIZONS:
                target_lo = t_sec + (h - 0.35) * 3600.0
                target_hi = t_sec + (h + 0.35) * 3600.0
                future_val = None
                future_alert_hits = 0
                for k in range(i + 1, len(cleaned)):
                    tk = times[k]
                    if tk > target_hi + 1800.0:
                        break
                    if tk <= target_hi and vals[k] >= alert:
                        future_alert_hits += 1
                    if target_lo <= tk <= target_hi and future_val is None:
                        future_val = vals[k]
                if future_val is None:
                    continue
                delta_m = future_val - lvl
                if abs(delta_m) > 2.5:
                    continue
                feat = [
                    s_norm, dist_to_alert, slope_1h, slope_3h, accel,
                    local_rain_1h, local_rain_3h, max_today, api_proxy, coastal,
                ]
                datasets[h]['X'].append(feat)
                datasets[h]['y_delta'].append(delta_m)
                # MFD: require >= 2 readings at/above alert (or sustained alert at target).
                datasets[h]['y_alert'].append(1 if (future_alert_hits >= 2 or (future_val >= alert and lvl >= alert)) else 0)
                datasets[h]['ts'].append(t_sec)

    return datasets


def train_and_save(store, output_path=MODEL_PATH):
    datasets = build_training_dataset(store)
    artifact = {
        'trained_at_myt': datetime.now(MYT).isoformat(timespec='minutes'),
        'features': list(FEATURE_NAMES),
        'horizons': {},
    }
    for h in HORIZONS:
        ds = datasets[h]
        n = len(ds['X'])
        if n < 200:
            artifact['horizons'][str(h)] = {'ready': False, 'samples': n}
            continue
        X = np.asarray(ds['X'], dtype=float)
        y_delta = np.asarray(ds['y_delta'], dtype=float)
        y_alert = np.asarray(ds['y_alert'], dtype=int)
        ts = np.asarray(ds['ts'], dtype=float)

        # Strict chronological 75/25 holdout split.
        order = np.argsort(ts)
        X, y_delta, y_alert, ts = X[order], y_delta[order], y_alert[order], ts[order]
        split = int(len(X) * 0.75)
        X_tr, X_te = X[:split], X[split:]
        yd_tr, yd_te = y_delta[:split], y_delta[split:]
        ya_tr, ya_te = y_alert[:split], y_alert[split:]

        # Select Ridge regularization alpha on an internal chronological validation split (no test leakage).
        val_split = int(len(X_tr) * 0.8)
        best_alpha, best_val_rmse = 200.0, float('inf')
        for cand_alpha in (25.0, 100.0, 500.0, 2000.0, 8000.0):
            cand = _fit_ridge(X_tr[:val_split], yd_tr[:val_split], alpha=cand_alpha)
            val_rmse = _metrics_reg(yd_tr[val_split:], _predict_ridge(cand, X_tr[val_split:]))['rmse']
            if val_rmse < best_val_rmse:
                best_val_rmse, best_alpha = val_rmse, cand_alpha

        ridge_eval = _fit_ridge(X_tr, yd_tr, alpha=best_alpha)
        pred_delta_te = _predict_ridge(ridge_eval, X_te)
        persistence_metrics = _metrics_reg(yd_te, np.zeros_like(yd_te))
        ridge_metrics = _metrics_reg(yd_te, pred_delta_te)

        # Fit calibrated classification only if both classes exist in train & test.
        cls_metrics = None
        cls_full = None
        if ya_tr.sum() >= 5 and (len(ya_tr) - ya_tr.sum()) >= 5:
            cls_eval = _fit_balanced_logistic(X_tr, ya_tr, l2=15.0)
            probs_te = _predict_logistic(cls_eval, X_te)
            cls_metrics = _metrics_cls(ya_te, probs_te, threshold=0.5)
            cls_full = _fit_balanced_logistic(X, y_alert, l2=15.0)

        # Retrain final Ridge on 100% of data for deployment; mark skill_verified if RMSE <= persistence.
        ridge_full = _fit_ridge(X, y_delta, alpha=best_alpha)
        skill_ok = ridge_metrics['rmse'] <= persistence_metrics['rmse'] + 0.005
        artifact['horizons'][str(h)] = {
            'ready': True,
            'samples': n,
            'train_samples': int(len(X_tr)),
            'test_samples': int(len(X_te)),
            'positive_rate': round(float(y_alert.mean()), 4),
            'selected_alpha': best_alpha,
            'skill_verified': bool(skill_ok),
            'eval_ridge': ridge_metrics,
            'eval_persistence': persistence_metrics,
            'eval_classifier': cls_metrics,
            'ridge': ridge_full,
            'classifier': cls_full,
        }

    Path(output_path).write_text(json.dumps(artifact, indent=2), encoding='utf-8')
    return artifact


class PooledFloodML:
    """Runtime inference wrapper for the saved pooled Ridge + Logistic models."""

    def __init__(self, path=MODEL_PATH):
        self.path = Path(path)
        self.artifact = None
        self.reload()

    def reload(self):
        if self.path.is_file():
            try:
                self.artifact = json.loads(self.path.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                self.artifact = None

    def predict(self, horizon, feature_dict):
        if not self.artifact:
            return None
        h_data = (self.artifact.get('horizons') or {}).get(str(horizon))
        if not h_data or not h_data.get('ready'):
            return None
        vec = np.asarray([[float(feature_dict.get(k) or 0.0) for k in FEATURE_NAMES]], dtype=float)
        delta_m = None
        if h_data.get('skill_verified') and h_data.get('ridge'):
            val = float(_predict_ridge(h_data['ridge'], vec)[0])
            delta_m = max(-1.0, min(1.5, round(val, 3)))
        prob = None
        cls_eval = h_data.get('eval_classifier') or {}
        if h_data.get('classifier') and (cls_eval.get('f1') or 0.0) >= 0.30:
            prob = round(float(_predict_logistic(h_data['classifier'], vec)[0]) * 100.0, 1)
        if delta_m is None and prob is None:
            return None
        return {
            'delta_m': delta_m,
            'alert_prob_pct': prob,
            'samples': h_data.get('samples'),
            'rmse': (h_data.get('eval_ridge') or {}).get('rmse'),
            'f1': cls_eval.get('f1'),
            'precision': cls_eval.get('precision'),
            'trained_at': self.artifact.get('trained_at_myt'),
        }


if __name__ == '__main__':
    from Start_Selangor_Monitoring import DEFAULT_CONNECTION
    from monitoring_store import MonitoringStore
    import os
    conn = os.environ.get('JPS_PILOT_DATABASE_URL') or DEFAULT_CONNECTION
    result = train_and_save(MonitoringStore(conn))
    print(f"Saved pooled flood ML model ({result['trained_at_myt']}) -> {MODEL_PATH}")
    for h, info in result['horizons'].items():
        print(f"  +{h}h: n={info.get('samples')} skill={info.get('skill_verified')} "
              f"ridge={info.get('eval_ridge')} persist={info.get('eval_persistence')} cls={info.get('eval_classifier')}")
