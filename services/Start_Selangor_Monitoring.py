"""Collect JPS and flood news into PostGIS and serve the combined dashboard."""

from argparse import ArgumentParser
from contextlib import ExitStack
from getpass import getpass
from threading import Event, Thread
from urllib.parse import urlsplit
import os

import Flood_News_Collector as news
import Pothole_Collector as potholes
import X_Flood_Collector as x_flood
from flood_forecast import FloodForecaster
from flood_hotspots import FloodHotspotsService
from road_impact import RoadImpactService
from storm_replay import StormReplayService
from storm_watch import StormWatchService
from satellite_change import SatelliteChangeService
from hosted_map import JpsMap
from monitoring_http import DashboardServer, LOCAL_PORT, PUBLIC_PORT, collect_jps
from monitoring_store import MonitoringStore

DEFAULT_CONNECTION = "host=127.0.0.1 port=5432 dbname='Selangor Geolibre Dashboard' user=postgres"


def public_address(value):
    if not value:
        return f'http://127.0.0.1:{PUBLIC_PORT}'
    url = urlsplit(value)
    if (url.scheme != 'https' or not url.hostname or url.username is not None or url.password is not None
            or url.path not in ('', '/') or url.query or url.fragment):
        raise ValueError('Use the HTTPS tunnel origin without a path, query, or credentials.')
    return value.rstrip('/')


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--public-base', default=os.environ.get('SELANGOR_PUBLIC_BASE'), help='HTTPS origin of the read-only viewer.')
    parser.add_argument('--x-demo', action='store_true', help='Preview simulated EN/BM/ZH X social reports with zero X API calls.')
    parser.add_argument('--x-prompt', action='store_true', help='Prompt for an X API bearer token for hourly auto-collection.')
    args = parser.parse_args()
    stop = Event()
    try:
        base = public_address(args.public_base)
        connection = os.environ.get('JPS_PILOT_DATABASE_URL') or DEFAULT_CONNECTION
        if connection == DEFAULT_CONNECTION and 'PGPASSWORD' not in os.environ:
            os.environ['PGPASSWORD'] = getpass('PostgreSQL password: ')
        x_token = None
        if not args.x_demo:
            x_token = os.environ.get('X_BEARER_TOKEN')
            if not x_token and args.x_prompt:
                x_token = getpass('X API bearer token (leave blank to skip): ').strip() or None
        store = MonitoringStore(connection)
        store.initialize()
        with ExitStack() as resources:
            collector = news.Collector(store=store)
            x_collector = x_flood.XCollector(store=store, token=x_token, demo=args.x_demo)
            pothole_collector = potholes.PotholeCollector(store=store, places=x_collector.places, token=x_token, demo=args.x_demo)
            storm_watch = StormWatchService()
            forecaster = FloodForecaster(store=store, storm_watch=storm_watch)
            road_impact = RoadImpactService()
            flood_hotspots = FloodHotspotsService(store=store)
            storm_replay = StormReplayService(store=store)
            sat_change = SatelliteChangeService(flood_hotspots=flood_hotspots)
            renderer = JpsMap(store)
            local = resources.enter_context(DashboardServer(
                LOCAL_PORT, store, collector, renderer, x_collector=x_collector,
                pothole_collector=pothole_collector, flood_forecaster=forecaster, storm_watch=storm_watch,
                road_impact=road_impact, flood_hotspots=flood_hotspots, storm_replay=storm_replay,
                sat_change=sat_change,
            ))
            viewer = resources.enter_context(DashboardServer(
                PUBLIC_PORT, store, collector, renderer, base, x_collector=x_collector,
                pothole_collector=pothole_collector, flood_forecaster=forecaster, storm_watch=storm_watch,
                road_impact=road_impact, flood_hotspots=flood_hotspots, storm_replay=storm_replay,
                sat_change=sat_change,
            ))
            workers = [Thread(target=collect_jps, args=(store, stop), daemon=True),
                       Thread(target=collector.run, args=(stop,), daemon=True),
                       Thread(target=x_collector.run, args=(stop,), daemon=True),
                       Thread(target=pothole_collector.run, args=(stop,), daemon=True)]
            servers = [Thread(target=server.serve_forever, daemon=True) for server in (local, viewer)]
            for thread in workers + servers:
                thread.start()
            print(f'PostGIS dashboard feeds: http://127.0.0.1:{LOCAL_PORT}/', flush=True)
            print(f'Read-only map: {base}/', flush=True)
            if viewer.web_dist.joinpath('index.html').is_file():
                print(f'Full GeoLibre dashboard: {base}/full/', flush=True)
            print(f'Social Media News (X): {x_collector.status}', flush=True)
            print(f'Pothole Monitoring: {pothole_collector.status}', flush=True)
            print('Flood Risk Forecast (1-6h): Experimental hybrid nowcast active (pure JPS telemetry + tide-aware ML).', flush=True)
            print('Storm Watch (48h AI Ensemble): Combined WeatherNext 3 (64) + ECMWF AIFS (51) = 115 members (BMA mixture) + METMalaysia warnings.', flush=True)
            if road_impact.ready:
                c = road_impact.counts
                print(f"Road & Facility Exposure (OSM + 30m DEM): Loaded {c['roads']} roads, {c['hospitals']} hospitals, {c['bomba']} Bomba, {c['shelters']} PPS sites.", flush=True)
            if flood_hotspots.ready:
                hs = flood_hotspots.history_stats
                print(f"Flood Hotspots (HAND + TWI + PostGIS): Ready ({hs['jps_stations']} JPS alert stations, {hs['news_reports']} flood news reports).", flush=True)
            print('Storm Replay (Time Machine): Ready (replays archived PostGIS JPS rain, rivers, news & X reports).', flush=True)
            print('Satellite Change Detection (Sentinel-2 Optical + Sentinel-1 SAR): Ready (11 Selangor/KL scan zones + custom map scan).', flush=True)
            Thread(target=storm_watch.refresh_now, name='storm-watch-startup', daemon=True).start()
            if not renderer.node:
                print("Node.js is required for the web viewer's JPS layers. Local GeoLibre can still use the saved feeds.", flush=True)
            print('Keep this window open while collecting. Press Ctrl+C to stop.', flush=True)
            try:
                while not stop.wait(1):
                    pass
            except KeyboardInterrupt:
                print('\nStopping dashboard services.', flush=True)
            finally:
                stop.set()
                collector.refresh_requested.set()
                local.shutdown()
                viewer.shutdown()
                for thread in workers + servers:
                    thread.join(timeout=2)
    except (OSError, ValueError) as error:
        print(f'Could not start the dashboard: {error}', flush=True)
        return 1
    except Exception as error:
        print(f'Could not start the dashboard ({type(error).__name__}). Check the database name, password, and PostGIS.', flush=True)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
