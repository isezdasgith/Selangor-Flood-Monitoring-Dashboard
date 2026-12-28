"""Read-only summaries of the dashboard's saved station observations."""

from collections import Counter, defaultdict
from datetime import timedelta
from math import isfinite
import re

from monitoring_store import MYT, point, source_time, station_code, station_district, station_snapshot


STALE_AFTER = timedelta(minutes=90)
FUTURE_CLOCK_SKEW = timedelta(minutes=16)
WATER_THRESHOLDS = ('danger', 'warning', 'alert')
SEVERITY = {'danger': 3, 'warning': 2, 'alert': 1, 'normal': 0}


def number(value):
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed if not isinstance(value, bool) and isfinite(parsed) else None


def water_thresholds(payload):
    values = {level: number(payload.get('wlth_' + level)) for level in ('normal', *WATER_THRESHOLDS)}
    # Reject sentinel values (e.g. -9999) and JPS 0.0 unset-threshold placeholders.
    normal_v = values['normal']
    if normal_v is not None and (normal_v <= -50.0 or normal_v >= 500.0):
        values['normal'] = None
        normal_v = None
    all_zero = all(values[k] is None or values[k] == 0.0 for k in WATER_THRESHOLDS)
    for k in WATER_THRESHOLDS:
        v = values[k]
        if v is None:
            continue
        if v <= -50.0 or v >= 500.0 or (v == 0.0 and (all_zero or normal_v is None or normal_v >= 0.0)):
            values[k] = None
    # The national feed supplies only the threshold corresponding to its reported status.
    reported = str(payload.get('nationalStatus') or '').strip().lower()
    if reported in values and values[reported] is None:
        th = number(payload.get('threshold'))
        if th is not None and -50.0 < th < 500.0 and th != 0.0:
            values[reported] = th
    return values


def restricted_status(row, metric):
    status = str(row.get('stationStatus') or '').strip().upper()
    if status in ('OFF', 'OFFLINE') or number(row.get('stationStatus')) in (0, 2):
        return 'offline'
    if metric == 'water' and number(row.get('stationStatus')) == 3:
        return 'under_test'
    return None


def snapshot_record(row, metric, now):
    observed = source_time(row.get('lastUpdate')) or source_time(row.get('dateTime'))
    local_time = observed.astimezone(MYT) if observed else None
    restricted = restricted_status(row, metric)
    freshness = restricted or ('current' if observed else 'missing_time')
    if freshness == 'current' and not now - STALE_AFTER <= observed <= now + FUTURE_CLOCK_SKEW:
        freshness = 'stale' if observed < now else 'future_timestamp'
    record = {'station_code': station_code(row), 'station_name': row.get('stationName'),
              'observed_at_myt': local_time, 'freshness': freshness}
    if metric == 'water':
        level = number(row.get('waterLevel'))
        if level is not None and (level <= -50.0 or level >= 500.0):
            level = None
        if freshness == 'current' and level is None:
            record['freshness'] = 'missing_reading'
        thresholds = water_thresholds(row)
        reported = str(row.get('nationalStatus') or '').strip().lower()
        available = [(name, thresholds[name]) for name in WATER_THRESHOLDS if thresholds[name] is not None]
        category = None
        if freshness == 'current' and level is not None:
            category = (reported if reported in SEVERITY else
                        next((name for name, threshold in available if level >= threshold),
                             'normal' if thresholds['alert'] is not None else None))
        record.update(water_level_m=level, thresholds_m=thresholds, category=category)
    else:
        hourly = number(row.get('hourlyRainfall'))
        today = number(row.get('todayRainfall'))
        hourly = hourly if hourly is not None and hourly >= 0 else None
        today = today if today is not None and today >= 0 and local_time and local_time.date() == now.astimezone(MYT).date() else None
        # In the first hour after midnight the hourly window can include rain from yesterday.
        conflict = hourly is not None and today is not None and local_time.hour >= 1 and hourly > today
        record.update(rain_last_hour_mm=hourly, rain_since_midnight_mm=today, rainfall_totals_conflict=conflict)
        if freshness == 'current' and hourly is None and today is None:
            record['freshness'] = 'missing_reading'
    return record


def district_overview(store, district, now, limit):
    feeds = store.feeds()
    snapshots = {}
    breakdown = {}
    future_dated = {}
    for metric in ('water', 'rain'):
        stations = {}
        for row in station_snapshot(feeds, metric):
            code = station_code(row)
            if not code or station_district(row.get('districtName')) != district:
                continue
            record = snapshot_record(row, metric, now)
            prior = stations.get(code.upper())
            observed = record['observed_at_myt']
            if prior is None or (observed and (not prior['observed_at_myt'] or observed > prior['observed_at_myt'])):
                stations[code.upper()] = record
        breakdown[metric] = dict(Counter(row['freshness'] for row in stations.values()))
        snapshots[metric] = [row for row in stations.values() if row['freshness'] == 'current']
        future_dated[metric] = [row for row in stations.values() if row['freshness'] == 'future_timestamp'][:limit]

    water = [row for row in snapshots['water'] if row['water_level_m'] is not None]
    water.sort(key=lambda row: (SEVERITY.get(row['category'], -1), row['observed_at_myt']), reverse=True)
    rain = snapshots['rain']

    def highest_rain(field):
        return sorted((row for row in rain if row[field] is not None),
                      key=lambda row: (row[field], row['observed_at_myt']), reverse=True)[:limit]

    alerts = []
    for row in (feeds.get('alerts') or {}).get('payload', []):
        observed = source_time(row.get('lastUpdate')) or source_time(row.get('dateTime'))
        if station_district(row.get('districtName')) != district or not observed or not now - timedelta(days=1) <= observed <= now:
            continue
        messages = [str(row[field])[:250] for field in ('waterLevel1MessageEnglish', 'waterLevel2MessageEnglish',
                    'rainfallMessageEnglish') if row.get(field)]
        alerts.append({'station_code': station_code(row), 'station_name': row.get('stationName'),
                       'observed_at_myt': observed.astimezone(MYT), 'messages': messages})
    alerts.sort(key=lambda row: row['observed_at_myt'], reverse=True)
    return {
        'district': district, 'as_of_myt': now.astimezone(MYT), 'stale_after_minutes': 90,
        'feed_collected_at': {name: feed['collected_at'] for name, feed in feeds.items()
                              if name in ('water', 'rain', 'alerts', 'territories')},
        'station_freshness_counts': breakdown,
        'future_dated_observations': future_dated,
        'current_water_categories': dict(Counter(row['category'] or 'threshold_unavailable' for row in water)),
        'water_readings': water[:limit],
        'heaviest_rain_last_hour': highest_rain('rain_last_hour_mm'),
        'heaviest_rain_since_midnight': highest_rain('rain_since_midnight_mm'),
        'recent_telemetry_alerts': alerts[:limit],
    }


def threshold_history(store, district, level, start, end, limit):
    records = store.observations('water', start - STALE_AFTER, end, district=district)
    previous = {}
    active = {}
    stations = set()
    assessed = set()
    events = []
    for row in records:
        key = row['station_code']
        measurement = row['observed_at']
        if measurement >= start:
            stations.add(key)
        payload = row['payload']
        water = number(payload.get('waterLevel'))
        threshold = water_thresholds(payload)[level]
        if water is None or threshold is None or restricted_status(payload, 'water'):
            continue
        if measurement >= start:
            assessed.add(key)
        above = water >= threshold
        prior = previous.get(key)
        close = prior is not None and measurement - prior[0] <= STALE_AFTER
        previous[key] = (measurement, above, threshold)
        if measurement < start:
            continue

        event = active.get(key)
        if not above:
            if event and close:
                event['first_below_observed_at_myt'] = measurement.astimezone(MYT)
            active.pop(key, None)
            continue
        if not event or not close:
            if close and not prior[1] and prior[2] == threshold:
                basis = 'crossing_observed_between_samples'
            elif close and prior[1] and prior[0] < start:
                basis = 'already_at_or_above_at_window_start'
            else:
                basis = 'first_observed_at_or_above'
            event = {'station_code': key, 'station_name': row['station_name'], 'basis': basis,
                     'first_at_or_above_myt': measurement.astimezone(MYT),
                     'previous_observed_at_myt': prior[0].astimezone(MYT) if close else None,
                     'first_below_observed_at_myt': None, 'peak_margin_m': None}
            active[key] = event
            events.append(event)
        margin = round(water - threshold, 4)
        if event['peak_margin_m'] is None or margin > event['peak_margin_m']:
            event.update(peak_margin_m=margin, water_level_at_peak_m=water, threshold_at_peak_m=threshold,
                         peak_observed_at_myt=measurement.astimezone(MYT))
        event['last_at_or_above_myt'] = measurement.astimezone(MYT)
    events.sort(key=lambda event: event['first_at_or_above_myt'], reverse=True)
    return {'district': district, 'threshold': level, 'start_myt': start.astimezone(MYT),
            'end_myt': end.astimezone(MYT), 'stations_with_observations': len(stations),
            'stations_with_readable_thresholds': len(assessed), 'total_events': len(events), 'events': events[:limit]}


def compare_stations(store, codes, metric, start, end):
    comparable = defaultdict(list)
    for row in store.observations(metric, start, end, codes=codes):
        value = number(row['payload'].get('waterLevel' if metric == 'water' else 'hourlyRainfall'))
        if value is not None and not restricted_status(row['payload'], metric) and (metric == 'water' or value >= 0):
            comparable[(row['station_code'], row['district'])].append((row, value))

    elapsed_minutes = (end - start).total_seconds() / 60
    minutes = next(size for size in (15, 30, 60, 120, 240, 360) if elapsed_minutes <= size * 48)
    start_myt = start.astimezone(MYT)
    midnight = start_myt.replace(hour=0, minute=0, second=0, microsecond=0)
    step = timedelta(minutes=minutes)
    first_bucket = midnight + ((start_myt - midnight) // step) * step
    keys = sorted(comparable, key=lambda key: (codes.index(key[0]), key[1]))
    stations = []
    buckets = {}
    for index, key in enumerate(keys):
        series = comparable[key]
        earliest, latest = series[0], series[-1]
        values = [value for _, value in series]
        stations.append({'station_code': key[0], 'station_name': latest[0]['station_name'], 'district': key[1],
                         'reading_count': len(values), 'min': min(values), 'max': max(values),
                         'first_at_myt': earliest[0]['observed_at'].astimezone(MYT), 'first_value': earliest[1],
                         'last_at_myt': latest[0]['observed_at'].astimezone(MYT), 'last_value': latest[1],
                         'change': round(latest[1] - earliest[1], 4),
                         **({'latest_thresholds_m': water_thresholds(latest[0]['payload'])} if metric == 'water' else {})})
        for row, value in series:
            bucket = (row['observed_at'] - first_bucket) // step
            buckets.setdefault(bucket, [None] * len(keys))[index] = value
    end_myt = end.astimezone(MYT)
    return {'metric': metric, 'unit': 'm' if metric == 'water' else 'mm in the past hour',
            'start_myt': start_myt, 'end_myt': end_myt, 'bucket_minutes': minutes,
            'method': 'latest observation in each shared bucket; null means no usable sample in that bucket',
            'stations': stations, 'codes_without_readings': [code for code in codes if not any(key[0] == code for key in keys)],
            'rows': [{'bucket_start_myt': first_bucket + index * step,
                      'values': buckets.get(index, [None] * len(keys))}
                     for index in range((end_myt - first_bucket) // step + 1)] if keys else []}


def station_map_action(store, code, metric):
    feeds = store.feeds()
    for feed in (metric,) if metric else ('water', 'rain'):
        matches = [row for row in station_snapshot(feeds, feed) if station_code(row).upper() == code]
        if matches:
            metric = feed
            break
    if not matches:
        return {'station_code': code, 'metric': metric, 'found': False}
    entries = {(station_district(row.get('districtName')), row.get('stationName')) for row in matches}
    if len(entries) != 1:
        return {'station_code': code, 'metric': metric, 'found': True, 'ambiguous': True}
    district, name = entries.pop()
    return {'station_code': code, 'station_name': name, 'district': district, 'metric': metric,
            'found': True, 'map_action': f'[[map:{metric}:{code}]]'}


def _site_key(district, name, lon=None, lat=None):
    if lon is not None and lat is not None:
        return ('xy', district, round(float(lon), 3), round(float(lat), 3))
    base = re.sub(r'\(\s*F\d+\s*\)$', '', str(name or ''), flags=re.I)
    base = re.sub(r'[^a-z0-9]+', ' ', base.lower()).strip()
    return ('name', district, base)


def _dedupe_colocated(rows):
    seen = {}
    unique = []
    for row in rows:
        key = _site_key(row.get('district', ''), row.get('station_name', ''), row.get('lon'), row.get('lat'))
        existing = seen.get(key)
        if existing is None:
            item = {k: v for k, v in row.items() if k not in ('lon', 'lat')}
            seen[key] = item
            unique.append(item)
        else:
            existing.setdefault('colocated_stations', []).append(row['station_code'])
    return unique


def _latest_stations_by_metric(feeds, metric, now, district=None):
    stations = {}
    for row in station_snapshot(feeds, metric):
        code = station_code(row)
        area = station_district(row.get('districtName'))
        if not code or (district and area != district):
            continue
        record = snapshot_record(row, metric, now)
        record['district'] = area
        lon, lat = point(row.get('longitude'), row.get('latitude'))
        if lon is not None and lat is not None:
            record['lon'], record['lat'] = lon, lat
        key = (code.upper(), area)
        prior = stations.get(key)
        observed = record['observed_at_myt']
        if prior is None or (observed and (not prior['observed_at_myt'] or observed > prior['observed_at_myt'])):
            stations[key] = record
    return list(stations.values())


def rainfall_ranking(store, period, now, district=None, limit=8):
    feeds = store.feeds()
    all_rows = _latest_stations_by_metric(feeds, 'rain', now, district=district)
    field = 'rain_since_midnight_mm' if period == 'today' else 'rain_last_hour_mm'
    current = [row for row in all_rows if row['freshness'] == 'current' and row[field] is not None]
    current.sort(key=lambda row: (row[field], row['observed_at_myt']), reverse=True)
    raining = [row for row in current if row[field] > 0]
    deduped = _dedupe_colocated(raining or current)

    by_district = defaultdict(list)
    for row in current:
        by_district[row['district']].append(row[field])
    district_summary = sorted(
        (
            {
                'district': area,
                'max_mm': max(values),
                'stations_with_rain': sum(v > 0 for v in values),
                'current_stations': len(values),
            }
            for area, values in by_district.items()
        ),
        key=lambda item: (item['max_mm'], item['stations_with_rain'], item['district']),
        reverse=True,
    )

    district_token = district.replace(' ', '_') if district else 'ALL'
    viz_count = min(max(limit, 1), 10)
    return {
        'period': 'since_midnight' if period == 'today' else 'last_hour',
        'district_filter': district or 'ALL',
        'as_of_myt': now.astimezone(MYT),
        'stale_after_minutes': 90,
        'freshness_counts': dict(Counter(row['freshness'] for row in all_rows)),
        'stations_with_positive_rain': len(raining),
        'distinct_raining_sites': len(_dedupe_colocated(raining)),
        'deduplication_note': 'Co-located legacy and (F2) gauges at the same physical site are grouped under the higher reading.',
        'top_districts': district_summary[:limit],
        'top_stations': deduped[:limit],
        'map_action': f'[[viz:top_rain:{period}:{viz_count}:{district_token}]]',
    }


def threshold_exceedance_summary(store, min_level, start, end, limit=10, district=None):
    raw = store.threshold_exceedance_ranking(start, end, min_level, min(limit * 2, 40), district=district)
    rows = _dedupe_colocated(raw['rows'])[:limit]
    for row in rows:
        if row.get('last_exceeded_at'):
            parsed = source_time(row.pop('last_exceeded_at'))
            if parsed is not None:
                row['last_exceeded_at_myt'] = parsed.astimezone(MYT)
    codes = [row['station_code'] for row in rows[:8] if row.get('station_code')]
    return {
        'min_threshold': min_level,
        'district_filter': district or 'ALL',
        'window_start_myt': start,
        'window_end_myt': end,
        'assessed_stations': raw['assessed_stations'],
        'stations_with_exceedances': raw['stations_with_exceedances'],
        'earliest_observed_at': raw['earliest_observed_at'],
        'latest_observed_at': raw['latest_observed_at'],
        'method': 'Evaluates each saved water-level reading against that station’s own JPS alert, warning, and danger thresholds; co-located legacy/(F2) gauges at the same physical site are grouped.',
        'rows': rows,
        **({'map_action': f'[[viz:stations:water:{",".join(codes)}]]'} if codes else {}),
    }


def water_alerts_overview(store, min_level, now, district=None, limit=15):
    feeds = store.feeds()
    all_rows = _latest_stations_by_metric(feeds, 'water', now, district=district)
    floor = SEVERITY.get(min_level, 1)
    current = [row for row in all_rows if row['freshness'] == 'current' and row['water_level_m'] is not None]
    exceeded = [row for row in current if SEVERITY.get(row['category'], -1) >= floor]
    exceeded.sort(key=lambda row: (SEVERITY.get(row['category'], -1), row['water_level_m'], row['observed_at_myt']), reverse=True)

    district_token = district.replace(' ', '_') if district else 'ALL'
    return {
        'min_threshold': min_level,
        'district_filter': district or 'ALL',
        'as_of_myt': now.astimezone(MYT),
        'stale_after_minutes': 90,
        'freshness_counts': dict(Counter(row['freshness'] for row in all_rows)),
        'category_counts': dict(Counter(row['category'] or 'threshold_unavailable' for row in current)),
        'total_matching_gauges': len(exceeded),
        'gauges': exceeded[:limit],
        'map_action': f'[[viz:water_alerts:{min_level}:{district_token}]]',
    }


VALID_VIZ_LAYERS = ('rain', 'water', 'alerts', 'sirens', 'sirenStations', 'news', 'social', 'potholes', 'cameras', 'forecast', 'floodForecast')


def map_visualize_action(mode, *, district=None, layers=None, period='hour', min_level='alert', limit=5, metric='rain', stations=None, horizon=3, include_historical=False):
    district_token = district.replace(' ', '_') if district else 'ALL'
    if mode in ('potholes', 'news', 'social'):
        scope = 'all' if include_historical else 'recent'
        return {'mode': mode, 'district': district or 'ALL', 'include_historical': bool(include_historical),
                'map_action': f'[[viz:{mode}:{district_token}:{scope}]]'}
    if mode == 'flood_forecast':
        h = int(horizon) if str(horizon or '3') in ('0', '1', '3', '6') else 3
        return {'mode': mode, 'horizon': h, 'district': district or 'ALL',
                'map_action': f'[[viz:flood_forecast:{h}:{district_token}]]'}
    if mode == 'top_rain':
        p = 'today' if period == 'today' else 'hour'
        n = min(max(int(limit or 5), 1), 10)
        return {'mode': mode, 'map_action': f'[[viz:top_rain:{p}:{n}:{district_token}]]'}
    if mode == 'water_alerts':
        lvl = min_level if min_level in WATER_THRESHOLDS else 'alert'
        return {'mode': mode, 'map_action': f'[[viz:water_alerts:{lvl}:{district_token}]]'}
    if mode == 'stations':
        m = 'water' if metric == 'water' else 'rain'
        codes = [code.strip().upper() for code in (stations or []) if code and code.strip()][:8]
        if not codes:
            raise ValueError('Provide at least one station code for station highlight visualization.')
        return {'mode': mode, 'metric': m, 'stations': codes, 'map_action': f'[[viz:stations:{m}:{",".join(codes)}]]'}
    if mode == 'focus':
        clean_layers = [name for name in (layers or []) if name in VALID_VIZ_LAYERS]
        layer_token = ','.join(dict.fromkeys(clean_layers)) if clean_layers else 'rain,news,social'
        return {'mode': mode, 'district': district or 'ALL', 'layers': layer_token.split(','),
                'map_action': f'[[viz:focus:{district_token}:{layer_token}]]'}
    raise ValueError('Choose visualization mode top_rain, water_alerts, flood_forecast, potholes, focus, or stations.')
