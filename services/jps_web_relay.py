"""Local read-only relay for the GeoLibre Web monitoring plugin."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import ssl
from threading import Lock
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


CLOUD = "https://www.infobanjirselangor.cloud/data/"
CLOUD_FALLBACK = "https://infobanjirselangor.cloud/data/"
GOV = "https://infobanjirjps.selangor.gov.my/JPSAPI/api/"
SOURCES = {
    "/feed/alerts": GOV + "LatestAlert/Telemetry",
    "/feed/rain": GOV + "StationRainfalls/GetRFStationData/-1",
    "/feed/water": GOV + "StationRiverLevels/GetWLStationData/-1",
    "/feed/sirens": GOV + "LatestAlert/Siren",
    "/feed/sirenStations": GOV + "StationSirens/GetSirenStationData/-1",
    "/feed/territories": "https://publicinfobanjir.water.gov.my/wp-content/themes/enlighten/data/latestreadingstrendabc.json",
}
TERRITORIES = {"WILAYAH PERSEKUTUAN KUALA LUMPUR", "WILAYAH PERSEKUTUAN PUTRAJAYA"}
TERRITORY_FIELDS = "a b c d f i m n o q u w y gg hh jj kk".split()
CLOUD_FILES = {"/feed/alerts": "TelemetryAlert.json", "/feed/rain": "RF.json",
               "/feed/water": "WL.json", "/feed/sirens": "SirenAlert.json", "/feed/sirenStations": "Siren.json"}
NOTIFICATIONS = {"/feed/alerts", "/feed/sirens"}
ORIGINS = {"https://web.geolibre.app", "https://share.geolibre.app", "https://geolibre.app"}
CACHE_SECONDS = 60
MAX_BYTES = 2 * 1024 * 1024
CACHE = {}
LOCKS = {path: Lock() for path in SOURCES}
TLS = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
TLS.load_default_certs()


def read_source(url):
    request = Request(url, headers={"Accept": "application/json", "User-Agent": "GeoLibre Selangor Monitoring"})
    national = url == SOURCES["/feed/territories"]
    limit = 4 * MAX_BYTES if national else MAX_BYTES
    with urlopen(request, timeout=13 if national else 7, context=TLS) as response:
        body = response.read(limit + 1)
    if len(body) > limit:
        raise ValueError("JPS response too large")
    payload = json.loads(body)
    return json.loads(payload) if isinstance(payload, str) else payload


def read_jps(path):
    addresses = [SOURCES[path]]
    if path in CLOUD_FILES:
        addresses.extend(base + CLOUD_FILES[path] for base in (CLOUD, CLOUD_FALLBACK))
    for index, address in enumerate(addresses, start=1):
        try:
            payload = read_source(address)
            rows = payload.get("stations") if isinstance(payload, dict) else payload
            if not ((path in NOTIFICATIONS and rows is None and payload is None) or
                    (isinstance(rows, list) and (rows or path in NOTIFICATIONS))):
                raise ValueError("Unexpected JPS data")
            return payload
        except (OSError, ValueError):
            if index == len(addresses):
                raise


def upstream_reason(error):
    if isinstance(error, HTTPError):
        return f"JPS returned HTTP {error.code}"
    underlying = error.reason if isinstance(error, URLError) else error
    if isinstance(underlying, TimeoutError):
        return "JPS connection timed out"
    if isinstance(underlying, ssl.SSLCertVerificationError):
        return "JPS certificate verification failed"
    if isinstance(error, ValueError):
        return "JPS returned unreadable data"
    return "Could not connect to JPS"


def fetch_json(path):
    with LOCKS[path]:
        now = monotonic()
        if path in CACHE and now - CACHE[path][0] < CACHE_SECONDS:
            return CACHE[path][1]
        value = read_jps(path)
        if path == "/feed/territories":
            value = [{field: row.get(field) for field in TERRITORY_FIELDS} for row in value
                     if isinstance(row, dict) and str(row.get("f", "")).strip().upper() in TERRITORIES]
            if not value:
                raise ValueError("Public InfoBanjir returned no territory stations")
        # Equipment contact fields are outside the dashboard's data model.
        rows = value if isinstance(value, list) else value.get("stations", []) if isinstance(value, dict) else []
        for row in rows:
            if isinstance(row, dict):
                row.pop("gsmNumber", None)
        clean = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
        CACHE[path] = (monotonic(), clean)
        return clean


class Relay(BaseHTTPRequestHandler):
    def response(self, status, body=b""):
        self.send_response(status)
        origin = self.headers.get("Origin")
        if origin in ORIGINS:
            self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Vary", "Origin")
        if origin in ORIGINS:
            self.send_header("Access-Control-Allow-Private-Network", "true")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

    def do_GET(self):
        origin = self.headers.get("Origin")
        if origin is not None and origin not in ORIGINS:
            return self.response(403, b'{"error":"Origin not allowed"}')
        if self.path == "/":
            return self.response(200, b'{"service":"Selangor JPS relay","status":"ready"}')
        if self.path not in SOURCES:
            return self.response(404, b'{"error":"Unknown feed"}')
        try:
            return self.response(200, fetch_json(self.path))
        except (HTTPError, URLError, OSError, ValueError) as error:
            self.log_message("JPS feed %s unavailable: %s", self.path, error)
            return self.response(502, json.dumps({"error": upstream_reason(error)}).encode())

    def do_OPTIONS(self):
        if self.path not in SOURCES or self.headers.get("Origin") not in ORIGINS:
            return self.response(403)
        return self.response(204)


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 8765), Relay) as server:
        print("JPS relay running on http://127.0.0.1:8765")
        print("Keep this window open. Click Refresh in the JPS Selangor panel in GeoLibre Web.")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
