"""Build the read-only GeoLibre Web project using the combined map styles."""

from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
import json
import shutil
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parent.parent
JPS_LAYERS = {
    'selangor-jps-rain': 'rain', 'selangor-jps-water': 'water', 'selangor-jps-alerts': 'alerts',
    'selangor-jps-sirens': 'sirens', 'selangor-jps-sirenStations': 'sirenStations',
}
NEWS_LAYERS = {'selangor-flood-news': 'flood-news', 'selangor-flood-news-areas': 'flood-news-areas'}
SOCIAL_LAYERS = {'selangor-x-flood': 'x-flood', 'selangor-x-flood-areas': 'x-flood-areas'}
POTHOLE_LAYERS = {'selangor-potholes': 'potholes'}
FORECAST_LAYERS = {
    'selangor-flood-forecast-districts': 'flood-forecast-districts',
    'selangor-flood-forecast-stations': 'flood-forecast-stations',
}
CONTEXT_LAYERS = {'selangor-jps-rivers', 'selangor-district-boundaries', 'jps-camera-locations', 'selangor-state-mask'}
PUBLIC_LAYERS = JPS_LAYERS.keys() | NEWS_LAYERS.keys() | SOCIAL_LAYERS.keys() | POTHOLE_LAYERS.keys() | FORECAST_LAYERS.keys() | CONTEXT_LAYERS
PUBLIC_FEEDS = set(JPS_LAYERS.values()) | {'flood-news', 'x-flood', 'potholes', 'flood-forecast'}
MONITORING_PLUGIN = 'selangor-monitoring-dashboard'
FULL_WEB_LAYERS = PUBLIC_LAYERS | {'selangor-district-rainfall-live-layer'}
FULL_WEB_PROJECT_FIELDS = (
    'version', 'name', 'mapView', 'basemapStyleUrl', 'basemapVisible', 'basemapOpacity',
    'selectedLayerId', 'legend', 'blankBackgroundColor', 'interaction', 'bookmarks', 'layerGroups',
)
NODE_RENDER = '''
import { readFileSync } from "node:fs";
const { module, feeds, now } = JSON.parse(readFileSync(0, "utf8"));
const { renderSavedJps } = await import("data:text/javascript;base64," + Buffer.from(module).toString("base64"));
process.stdout.write(JSON.stringify(renderSavedJps(feeds, now)));
'''


def hosted_project(base):
    original = json.loads((ROOT / 'SelangorMonitoring.geolibre').read_text(encoding='utf-8-sig'))
    project = {key: original[key] for key in ('version', 'mapView', 'basemapStyleUrl', 'basemapVisible', 'basemapOpacity')}
    project.update(name='Selangor Monitoring Live', layers=[], preferences={}, metadata={})
    project['styles'] = {key: value for key, value in original.get('styles', {}).items() if key in PUBLIC_LAYERS}
    for old_layer in original['layers']:
        layer_id = old_layer['id']
        if layer_id not in PUBLIC_LAYERS:
            continue
        layer = deepcopy(old_layer)
        layer.pop('groupId', None)
        feed = (JPS_LAYERS.get(layer_id) or NEWS_LAYERS.get(layer_id) or SOCIAL_LAYERS.get(layer_id)
                or POTHOLE_LAYERS.get(layer_id) or FORECAST_LAYERS.get(layer_id))
        if feed:
            layer.pop('geojson', None)
            layer['source'] = {'type': 'geojson', 'url': f'{base}/map/{feed}.geojson'}
            interval = 60 if layer_id in JPS_LAYERS or layer_id in SOCIAL_LAYERS or layer_id in POTHOLE_LAYERS or layer_id in FORECAST_LAYERS else 30
            layer['connection'] = {'layerId': layer_id, 'interval': interval,
                                   'lastSyncedAt': None, 'lastError': None, 'onFailure': 'keep-last'}
            layer['metadata'] = {'refresh': {'enabled': True, 'intervalMs': interval * 1000}}
            layer['capabilities'] = {'export': False}
            if layer_id in JPS_LAYERS:
                layer['visible'] = feed == 'water'
                layer['popup']['fields'].append({'field': 'Collected time (MYT)', 'hover': False})
        project['layers'].append(layer)
    project['selectedLayerId'] = 'selangor-jps-water'
    return project


def full_hosted_project():
    original = json.loads((ROOT / 'SelangorMonitoring.geolibre').read_text(encoding='utf-8-sig'))
    project = {key: original[key] for key in FULL_WEB_PROJECT_FIELDS if key in original}
    project['layers'] = [layer for layer in original['layers'] if layer['id'] in FULL_WEB_LAYERS]
    project['styles'] = {key: value for key, value in original.get('styles', {}).items() if key in FULL_WEB_LAYERS}
    map_settings = original.get('preferences', {}).get('map', {})
    project['preferences'] = {'map': {key: value for key, value in map_settings.items()
                                      if key not in ('mapboxStyleUrl', 'arcgisBasemap', 'cesiumBasemap')}}
    project['plugins'] = {'activePluginIds': [MONITORING_PLUGIN]}
    if project.get('selectedLayerId') not in FULL_WEB_LAYERS:
        project['selectedLayerId'] = 'selangor-jps-water'
    return project


def full_web_view(project, base):
    view = dict(project)
    hosted_feeds = {
        layer: {'type': 'geojson', 'url': f'{base}/full/{feed}.geojson'}
        for layer, feed in (NEWS_LAYERS | SOCIAL_LAYERS | POTHOLE_LAYERS | FORECAST_LAYERS).items()
    }
    view['layers'] = [dict(layer, source=hosted_feeds[layer['id']]) if layer['id'] in hosted_feeds else layer
                      for layer in project['layers']]
    return view


def hosted_view(project, feed=None, focus=None):
    """Set the visible measurement layer and initial camera for one web view."""
    view = dict(project)
    if feed in PUBLIC_FEEDS:
        selected = next(layer_id for layer_id, name in (JPS_LAYERS | NEWS_LAYERS | SOCIAL_LAYERS | POTHOLE_LAYERS).items() if name == feed)
        view['selectedLayerId'] = selected
        view['layers'] = [
            dict(layer, visible=(layer['id'] == selected or layer['id'] in NEWS_LAYERS or layer['id'] in SOCIAL_LAYERS or layer['id'] in POTHOLE_LAYERS))
            if layer['id'] in JPS_LAYERS or (feed == 'flood-news' and layer['id'] in NEWS_LAYERS) or (feed == 'x-flood' and layer['id'] in SOCIAL_LAYERS) or (feed == 'potholes' and layer['id'] in POTHOLE_LAYERS) else layer
            for layer in project['layers']
        ]
    if focus is not None:
        view['mapView'] = dict(project['mapView'], center=focus, zoom=15.5)
        view['mapView'].pop('bbox', None)
    return view


class JpsMap:
    def __init__(self, store):
        self.store = store
        self.node = shutil.which('node')
        with zipfile.ZipFile(ROOT / 'Selangor_Monitoring_Plugin.zip') as archive:
            self.module = archive.read('index.js').decode('utf-8-sig')
        self.lock = Lock()
        self.cache_key = None
        self.cached = {}

    def layers(self):
        if not self.node:
            raise RuntimeError('Node.js is missing. The hosted JPS map uses the combined plugin renderer.')
        with self.lock:
            feeds = self.store.feeds()
            now = int(datetime.now(timezone.utc).timestamp())
            cache_key = (now // 60, tuple(sorted((key, record['collected_at']) for key, record in feeds.items())))
            if cache_key != self.cache_key:
                snapshots = {key: {'data': record['payload'], 'collected_at': record['collected_at'].isoformat()}
                             for key, record in feeds.items()}
                result = subprocess.run([self.node, '--input-type=module', '-e', NODE_RENDER],
                                        input=json.dumps({'module': self.module, 'feeds': snapshots, 'now': now * 1000}),
                                        capture_output=True, encoding='utf-8', timeout=15, check=True)
                self.cached = json.loads(result.stdout)
                self.cache_key = cache_key
            return self.cached
