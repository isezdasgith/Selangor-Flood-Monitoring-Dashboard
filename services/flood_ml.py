"""Tide-aware Pooled & Split Tabular ML (Ridge + Balanced Logistic Regression) for 1-6h Selangor flood forecasting.

Grounded in operational FEWS literature:
- Nevo et al. (2022): data validation + stage delta forecasting
- Snieder, Alobaidi & Khan (2025): threshold exceedance classification + Minimum Flood Duration (MFD) + class balancing
- Munoz et al. (2021): regularized linear/logistic models for stable short-term multi-state warning on limited records
- Asri & Mahmud (2025): Antecedent Precipitation Index (API) + local rainfall-runoff coupling
- Selangor estuarine tidal decomposition: station-specific Port Klang sea-level coupling (alpha, lag_h) so normal
  astronomical tides are separated from rainfall-driven river surges and compound coastal floods.
"""

from collections import defaultdict
from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path

import numpy as np

from monitoring_queries import number, water_thresholds
from monitoring_store import MYT, station_district
from tide_service import TideService


ROOT = Path(__file__).resolve().parent
MODEL_PATH = ROOT / 'flood_ml_model.json'
HORIZONS = (1, 3, 6)
FEATURE_NAMES = (
    's_norm',               # (level - normal) / (danger - normal)
    'dist_to_alert',        # (level - alert) / max(0.3, alert - normal)
    'tidal_dist_to_alert',  # (level + tide_delta_expected - alert) / max(0.3, alert - normal)
    'non_tidal_slope_1h',   # observed 1h slope minus astronomical tide slope (m/hr)
    'slope_3h',             # 3h rise rate (m/hr)
    'accel',                # slope_1h - slope_3h (surge acceleration)
    'local_rain_1h',        # IDW nearest-3 rain gauges last hour (mm)
    'local_rain_3h',        # observed catchment rainfall over past 3 hours (mm)
    'local_rain_today',     # IDW nearest-3 rain gauges today (mm)
    'api_7d',               # decayed 7-day Antecedent Precipitation Index (mm)
    'tide_delta_expected',  # alpha_s * (tide(t + H - lag_s) - tide(t - lag_s)) in meters
    'is_tidal',             # 1.0 if station has empirically verified Port Klang tidal coupling
)
COASTAL_DISTRICTS = {'KLANG', 'KUALA SELANGOR', 'SABAK BERNAM', 'KUALA LANGAT', 'SEPANG'}
TIDAL_LAG_CANDIDATES = (-0.5, 0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0)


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


def _select_and_fit_ridge(X_tr, y_tr, X_full, y_full, alphas=(15.0, 75.0, 300.0, 1500.0, 6000.0)):
    val_split = max(10, int(len(X_tr) * 0.8))
    best_alpha, best_val = 200.0, float('inf')
    for cand_alpha in alphas:
        cand = _fit_ridge(X_tr[:val_split], y_tr[:val_split], alpha=cand_alpha)
        val_rmse = _metrics_reg(y_tr[val_split:], _predict_ridge(cand, X_tr[val_split:]))['rmse']
        if val_rmse < best_val:
            best_val, best_alpha = val_rmse, cand_alpha
    eval_model = _fit_ridge(X_tr, y_tr, alpha=best_alpha)
    full_model = _fit_ridge(X_full, y_full, alpha=best_alpha)
    return eval_model, full_model, best_alpha


def _sigmoid(z):
    return 1.0 / (1.0 + np.exp(-np.clip(z, -25.0, 25.0)))


def _fit_balanced_logistic(X, y, l2=10.0, max_iter=35):
    """L2-regularized Logistic Regression via IRLS with mild imbalance weighting + King & Zeng prior correction."""
    Xs, mean, std = _standardize(X)
    Xb = np.column_stack([np.ones(len(Xs)), Xs])
    y = y.astype(float)
    pos = max(1.0, float(y.sum()))
    neg = max(1.0, float(len(y) - pos))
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
    if len(y_true) == 0:
        return {'rmse': None, 'mae': None, 'bias': None}
    err = y_pred - y_true
    rmse = float(np.sqrt(np.mean(err ** 2)))
    mae = float(np.mean(np.abs(err)))
    bias = float(np.mean(err))
    return {'rmse': round(rmse, 4), 'mae': round(mae, 4), 'bias': round(bias, 4)}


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
        'tp': tp,
        'fp': fp,
        'fn': fn,
        'positives': int(y.sum()),
        'predicted_positives': int(pred.sum()),
    }


def _fit_tidal_couplings(by_station, tide_service, max_ts=None):
    """Auto-detect empirically tidal JPS gauges by fitting (alpha, lag_h) against Port Klang sea-level height."""
    if tide_service is None or not tide_service.ready:
        return {}
    couplings = {}
    for code, seq in by_station.items():
        pts = [(it[0].timestamp(), it[1]) for it in seq if (max_ts is None or it[0].timestamp() < max_ts)]
        if len(pts) < 40:
            continue
        ts_arr = np.asarray([p[0] for p in pts], dtype=float)
        vs_arr = np.asarray([p[1] for p in pts], dtype=float)
        if float(np.std(vs_arr)) < 0.08:
            continue
        best = (0.0, 0.0, 0.0)
        for lag_h in TIDAL_LAG_CANDIDATES:
            t_ref = np.asarray([tide_service.height_at(t - lag_h * 3600.0) for t in ts_arr], dtype=float)
            if float(np.std(t_ref)) < 0.1:
                continue
            r = float(np.corrcoef(t_ref, vs_arr)[0, 1])
            if r > best[0]:
                cov = float(np.mean((t_ref - t_ref.mean()) * (vs_arr - vs_arr.mean())))
                alpha = cov / float(np.var(t_ref))
                best = (r, max(0.0, min(1.5, alpha)), lag_h)
        if best[0] >= 0.45 and best[1] >= 0.12:
            couplings[code] = {
                'r': round(best[0], 3),
                'alpha': round(best[1], 3),
                'lag_h': best[2],
            }
    return couplings


def _load_archive(store, lookback_days=21):
    now_utc = datetime.now(timezone.utc)
    since = now_utc - timedelta(days=lookback_days)
    with store.connect() as db:
        water_rows = db.execute('''
            SELECT UPPER(station_code) AS code,
                   MAX(payload->>'stationName') OVER (PARTITION BY UPPER(station_code)) AS sname,
                   district, observed_at, payload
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
    station_meta = {}
    all_ts = []
    for r in water_rows:
        lvl = number((r['payload'] or {}).get('waterLevel'))
        if lvl is None:
            continue
        th = water_thresholds(r['payload'] or {})
        dist = station_district(r['district'])
        if not dist:
            continue
        ts_dt = r['observed_at'].astimezone(timezone.utc)
        by_station[r['code']].append((ts_dt, lvl, th, dist))
        station_meta[r['code']] = {'name': r['sname'] or r['code'], 'district': dist.title()}
        all_ts.append(ts_dt.timestamp())

    return by_station, rain_by_dist_hr, station_meta, all_ts


def _extract_datasets(by_station, rain_by_dist_hr, tide_service, tidal_couplings):
    datasets = {
        h: {'X': [], 'y_delta': [], 'y_resid': [], 'y_alert': [], 'ts': [], 'is_tidal': [], 'lvl': [], 'alert': [], 'fval': []}
        for h in HORIZONS
    }

    for code, seq in by_station.items():
        if len(seq) < 6:
            continue
        cleaned = []
        for idx, item in enumerate(seq):
            if 0 < idx < len(seq) - 1:
                prev_v, cur_v, next_v = seq[idx - 1][1], item[1], seq[idx + 1][1]
                if abs(cur_v - prev_v) >= 1.0 and abs(next_v - prev_v) <= 0.35:
                    continue
            cleaned.append(item)
        times = [it[0].timestamp() for it in cleaned]
        vals = [it[1] for it in cleaned]
        tc = tidal_couplings.get(code)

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

            t_sec = times[i]
            v_1h = dt_1h = v_3h = dt_3h = None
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
            api_proxy = max_today
            for back_h in (6, 12, 18, 24):
                prev_r = rain_by_dist_hr.get((dist, hr_key - timedelta(hours=back_h)))
                if prev_r:
                    api_proxy += (0.85 ** (back_h / 24.0)) * prev_r[0]

            if tc and tide_service and tide_service.ready:
                tide_sl = tc['alpha'] * tide_service.slope_1h(t_sec, lag_hours=tc['lag_h'])
                non_tidal_s1 = max(-1.5, min(1.5, slope_1h - tide_sl))
                is_tidal = 1.0
            else:
                non_tidal_s1 = slope_1h
                is_tidal = 0.0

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

                tide_delta_exp = (
                    tc['alpha'] * tide_service.delta(t_sec, h, lag_hours=tc['lag_h'])
                    if (tc and tide_service and tide_service.ready) else 0.0
                )
                tidal_dist = max(-3.0, min(2.5, (lvl + tide_delta_exp - alert) / span_na))
                feat = [
                    s_norm, dist_to_alert, tidal_dist,
                    non_tidal_s1, slope_3h, accel,
                    local_rain_1h, local_rain_3h, max_today, api_proxy,
                    tide_delta_exp, is_tidal,
                ]
                datasets[h]['X'].append(feat)
                datasets[h]['y_delta'].append(delta_m)
                datasets[h]['y_resid'].append(delta_m - tide_delta_exp)
                datasets[h]['y_alert'].append(1 if (future_alert_hits >= 2 or (future_val >= alert and lvl >= alert)) else 0)
                datasets[h]['ts'].append(t_sec)
                datasets[h]['is_tidal'].append(int(is_tidal > 0.5))
                datasets[h]['lvl'].append(lvl)
                datasets[h]['alert'].append(alert)
                datasets[h]['fval'].append(future_val)

    return datasets


def train_and_save(store, output_path=MODEL_PATH, tide_service=None):
    tide_service = tide_service or TideService(auto_fetch=True)
    by_station, rain_by_dist_hr, station_meta, all_ts = _load_archive(store, lookback_days=21)
    if not all_ts:
        raise RuntimeError('No water-level history available in PostGIS to train flood ML.')

    split_ts = float(np.quantile(all_ts, 0.75))
    # Strict zero-leakage tidal couplings fitted ONLY on training split (t < split_ts) for holdout scoring,
    # and full couplings fitted on 100% of data for live deployment.
    couplings_eval = _fit_tidal_couplings(by_station, tide_service, max_ts=split_ts)
    couplings_full = _fit_tidal_couplings(by_station, tide_service, max_ts=None)

    ds_eval = _extract_datasets(by_station, rain_by_dist_hr, tide_service, couplings_eval)
    ds_full = _extract_datasets(by_station, rain_by_dist_hr, tide_service, couplings_full)

    tidal_stations_out = {}
    for code, params in couplings_full.items():
        meta = station_meta.get(code) or {}
        tidal_stations_out[code] = {
            **params,
            'name': meta.get('name', code),
            'district': meta.get('district', ''),
        }

    top_tidal_preview = sorted(
        [{'code': c, **v} for c, v in tidal_stations_out.items()],
        key=lambda x: x['r'],
        reverse=True,
    )[:8]

    artifact = {
        'model_version': 2,
        'trained_at_myt': datetime.now(MYT).isoformat(timespec='minutes'),
        'tide_source': tide_service.source if tide_service.ready else 'Unavailable',
        'holdout_split_utc': datetime.fromtimestamp(split_ts, timezone.utc).isoformat(timespec='minutes'),
        'features': list(FEATURE_NAMES),
        'tidal_station_count': len(tidal_stations_out),
        'top_tidal_stations': top_tidal_preview,
        'tidal_stations': tidal_stations_out,
        'horizons': {},
    }

    for h in HORIZONS:
        ev = ds_eval[h]
        fl = ds_full[h]
        n = len(fl['X'])
        if n < 200 or len(ev['X']) < 200:
            artifact['horizons'][str(h)] = {'ready': False, 'samples': n}
            continue

        X_ev = np.asarray(ev['X'], dtype=float)
        yd_ev = np.asarray(ev['y_delta'], dtype=float)
        yr_ev = np.asarray(ev['y_resid'], dtype=float)
        ya_ev = np.asarray(ev['y_alert'], dtype=int)
        ts_ev = np.asarray(ev['ts'], dtype=float)
        it_ev = np.asarray(ev['is_tidal'], dtype=bool)
        lvl_ev = np.asarray(ev['lvl'], dtype=float)
        al_ev = np.asarray(ev['alert'], dtype=float)
        fv_ev = np.asarray(ev['fval'], dtype=float)

        tr_m = ts_ev < split_ts
        te_m = ~tr_m
        if tr_m.sum() < 100 or te_m.sum() < 50:
            artifact['horizons'][str(h)] = {'ready': False, 'samples': n}
            continue

        X_fl = np.asarray(fl['X'], dtype=float)
        yr_fl = np.asarray(fl['y_resid'], dtype=float)
        ya_fl = np.asarray(fl['y_alert'], dtype=int)
        it_fl = np.asarray(fl['is_tidal'], dtype=bool)

        # Fit pooled fallback + separate Tidal and Inland residual Ridge models.
        ridge_pool_ev, ridge_pool_fl, alpha_pool = _select_and_fit_ridge(X_ev[tr_m], yr_ev[tr_m], X_fl, yr_fl)
        ridge_tidal_ev = ridge_tidal_fl = None
        ridge_inland_ev = ridge_inland_fl = None

        if (tr_m & it_ev).sum() >= 120 and it_fl.sum() >= 150:
            ridge_tidal_ev, ridge_tidal_fl, _ = _select_and_fit_ridge(
                X_ev[tr_m & it_ev], yr_ev[tr_m & it_ev], X_fl[it_fl], yr_fl[it_fl]
            )
        if (tr_m & ~it_ev).sum() >= 120 and (~it_fl).sum() >= 150:
            ridge_inland_ev, ridge_inland_fl, _ = _select_and_fit_ridge(
                X_ev[tr_m & ~it_ev], yr_ev[tr_m & ~it_ev], X_fl[~it_fl], yr_fl[~it_fl]
            )

        # Out-of-sample holdout predictions (tidal delta + split residual Ridge).
        X_te = X_ev[te_m]
        yd_te = yd_ev[te_m]
        ya_te = ya_ev[te_m]
        it_te = it_ev[te_m]
        tide_d_te = X_te[:, 10]
        pred_resid = np.zeros(len(X_te), dtype=float)
        if ridge_tidal_ev is not None and it_te.any():
            pred_resid[it_te] = _predict_ridge(ridge_tidal_ev, X_te[it_te])
        elif it_te.any():
            pred_resid[it_te] = _predict_ridge(ridge_pool_ev, X_te[it_te])
        if ridge_inland_ev is not None and (~it_te).any():
            pred_resid[~it_te] = _predict_ridge(ridge_inland_ev, X_te[~it_te])
        elif (~it_te).any():
            pred_resid[~it_te] = _predict_ridge(ridge_pool_ev, X_te[~it_te])

        pred_delta_te = np.clip(tide_d_te + pred_resid, -2.0, 2.0)

        persist_all = _metrics_reg(yd_te, np.zeros_like(yd_te))
        model_all = _metrics_reg(yd_te, pred_delta_te)
        persist_tidal = _metrics_reg(yd_te[it_te], np.zeros(int(it_te.sum())))
        model_tidal = _metrics_reg(yd_te[it_te], pred_delta_te[it_te])
        persist_inland = _metrics_reg(yd_te[~it_te], np.zeros(int((~it_te).sum())))
        model_inland = _metrics_reg(yd_te[~it_te], pred_delta_te[~it_te])

        skill_pct = round((1.0 - model_all['rmse'] / persist_all['rmse']) * 100.0, 1) if persist_all['rmse'] else 0.0
        skill_ok = model_all['rmse'] <= persist_all['rmse'] + 0.005

        cls_metrics = None
        cls_crossing = None
        cls_full = None
        if ya_ev[tr_m].sum() >= 5 and (tr_m.sum() - ya_ev[tr_m].sum()) >= 5:
            cls_ev = _fit_balanced_logistic(X_ev[tr_m], ya_ev[tr_m], l2=15.0)
            probs_te = _predict_logistic(cls_ev, X_te)
            cls_metrics = _metrics_cls(ya_te, probs_te, threshold=0.5)
            cls_full = _fit_balanced_logistic(X_fl, ya_fl, l2=15.0)

            # Evaluate brand-new Alert crossings (stations currently Normal -> crossing Alert within H hours)
            norm_m = lvl_ev[te_m] < al_ev[te_m]
            if norm_m.any():
                pred_cross = ((lvl_ev[te_m][norm_m] + pred_delta_te[norm_m]) >= al_ev[te_m][norm_m]) | (probs_te[norm_m] >= 0.65)
                true_cross = fv_ev[te_m][norm_m] >= al_ev[te_m][norm_m]
                tp = int((pred_cross & true_cross).sum())
                fp = int((pred_cross & ~true_cross).sum())
                fn = int((~pred_cross & true_cross).sum())
                prec = tp / (tp + fp) if (tp + fp) else 0.0
                rec = tp / (tp + fn) if (tp + fn) else 0.0
                f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
                cls_crossing = {
                    'tp': tp, 'fp': fp, 'fn': fn,
                    'precision': round(prec, 3), 'recall': round(rec, 3), 'f1': round(f1, 3),
                }

        artifact['horizons'][str(h)] = {
            'ready': True,
            'samples': n,
            'train_samples': int(tr_m.sum()),
            'test_samples': int(te_m.sum()),
            'tidal_test_samples': int(it_te.sum()),
            'inland_test_samples': int((~it_te).sum()),
            'positive_rate': round(float(ya_fl.mean()), 4),
            'selected_alpha': alpha_pool,
            'skill_verified': bool(skill_ok),
            'skill_vs_persistence_pct': skill_pct,
            'eval_ridge': model_all,
            'eval_persistence': persist_all,
            'eval_tidal': {'model': model_tidal, 'persistence': persist_tidal},
            'eval_inland': {'model': model_inland, 'persistence': persist_inland},
            'eval_classifier': cls_metrics,
            'eval_new_crossings': cls_crossing,
            'ridge': ridge_pool_fl,
            'ridge_tidal': ridge_tidal_fl,
            'ridge_inland': ridge_inland_fl,
            'classifier': cls_full,
        }

    Path(output_path).write_text(json.dumps(artifact, indent=2), encoding='utf-8')
    return artifact


class PooledFloodML:
    """Runtime inference wrapper for the tide-aware split Ridge + Logistic models."""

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

    def tidal_coupling(self, station_code_upper):
        if not self.artifact:
            return None
        return (self.artifact.get('tidal_stations') or {}).get(str(station_code_upper or '').upper())

    def scorecard(self):
        """Return clean holdout verification metrics for dashboard UI & Ask Hermes."""
        if not self.artifact:
            return {'ready': False}
        out_h = {}
        for h in HORIZONS:
            hd = (self.artifact.get('horizons') or {}).get(str(h)) or {}
            if not hd.get('ready'):
                continue
            out_h[str(h)] = {
                'samples': hd.get('samples'),
                'test_samples': hd.get('test_samples'),
                'skill_verified': hd.get('skill_verified'),
                'skill_pct': hd.get('skill_vs_persistence_pct'),
                'model_rmse_cm': round((hd.get('eval_ridge') or {}).get('rmse', 0) * 100.0, 1),
                'model_mae_cm': round((hd.get('eval_ridge') or {}).get('mae', 0) * 100.0, 1),
                'persist_rmse_cm': round((hd.get('eval_persistence') or {}).get('rmse', 0) * 100.0, 1),
                'tidal_rmse_cm': round((((hd.get('eval_tidal') or {}).get('model') or {}).get('rmse') or 0) * 100.0, 1),
                'tidal_persist_cm': round((((hd.get('eval_tidal') or {}).get('persistence') or {}).get('rmse') or 0) * 100.0, 1),
                'inland_rmse_cm': round((((hd.get('eval_inland') or {}).get('model') or {}).get('rmse') or 0) * 100.0, 1),
                'inland_persist_cm': round((((hd.get('eval_inland') or {}).get('persistence') or {}).get('rmse') or 0) * 100.0, 1),
                'classifier': hd.get('eval_classifier'),
                'new_crossings': hd.get('eval_new_crossings'),
            }
        return {
            'ready': True,
            'model_version': self.artifact.get('model_version', 1),
            'trained_at_myt': self.artifact.get('trained_at_myt'),
            'holdout_split_utc': self.artifact.get('holdout_split_utc'),
            'tide_source': self.artifact.get('tide_source'),
            'tidal_station_count': self.artifact.get('tidal_station_count', 0),
            'top_tidal_stations': self.artifact.get('top_tidal_stations') or [],
            'horizons': out_h,
        }

    def predict(self, horizon, feature_dict):
        if not self.artifact:
            return None
        h_data = (self.artifact.get('horizons') or {}).get(str(horizon))
        if not h_data or not h_data.get('ready'):
            return None
        feat_names = self.artifact.get('features') or list(FEATURE_NAMES)
        vec = np.asarray([[float(feature_dict.get(k) or 0.0) for k in feat_names]], dtype=float)
        is_tidal = float(feature_dict.get('is_tidal') or 0.0) > 0.5
        tide_delta = float(feature_dict.get('tide_delta_expected') or 0.0)

        delta_m = None
        if h_data.get('skill_verified'):
            model = (
                h_data.get('ridge_tidal') if (is_tidal and h_data.get('ridge_tidal'))
                else (h_data.get('ridge_inland') if (not is_tidal and h_data.get('ridge_inland')) else h_data.get('ridge'))
            )
            if model:
                resid = float(_predict_ridge(model, vec)[0])
                total = tide_delta + resid if self.artifact.get('model_version', 1) >= 2 else resid
                delta_m = max(-1.8, min(1.8, round(total, 3)))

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
            'skill_pct': h_data.get('skill_vs_persistence_pct'),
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
    print(f"Saved tide-aware flood ML v{result['model_version']} ({result['trained_at_myt']}) -> {MODEL_PATH}")
    print(f"Auto-coupled {result['tidal_station_count']} tidal gauges against {result['tide_source']}")
    for h, info in result['horizons'].items():
        if not info.get('ready'):
            print(f"  +{h}h: NOT READY (n={info.get('samples')})")
            continue
        er = info['eval_ridge']
        ep = info['eval_persistence']
        et = info['eval_tidal']
        ei = info['eval_inland']
        print(
            f"  +{h}h: n={info['samples']} (test={info['test_samples']}) skill={info['skill_vs_persistence_pct']:+.1f}% "
            f"| ALL {er['rmse']*100:.1f}cm vs {ep['rmse']*100:.1f}cm "
            f"| TIDAL {et['model']['rmse']*100:.1f}cm vs {et['persistence']['rmse']*100:.1f}cm "
            f"| INLAND {ei['model']['rmse']*100:.1f}cm vs {ei['persistence']['rmse']*100:.1f}cm "
            f"| new_cross={info.get('eval_new_crossings')}"
        )
