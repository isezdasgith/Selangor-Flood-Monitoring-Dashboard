"""Read-only Hermes tools backed by the local combined dashboard API."""

import json
from urllib.parse import urlencode
from urllib.request import urlopen

from mcp.server.fastmcp import FastMCP

server = FastMCP('Selangor Monitoring')
LOCAL_API = 'http://127.0.0.1:8781'


def records(path, **filters):
    query = urlencode({key: value for key, value in filters.items() if value is not None})
    with urlopen(f'{LOCAL_API}{path}?{query}', timeout=15) as response:
        return json.load(response)


@server.tool()
def station_history(station: str, metric: str = 'water', start: str | None = None,
                    end: str | None = None, limit: int = 50) -> dict:
    """Read saved JPS station records. Use the exact station name or its code.

    Metrics: water, rain, alerts, sirens, sirenStations. Use ISO timestamps with +08:00 for Malaysia time.
    observed_at is the source's measurement or event time; first_collected_at is when we first saved it.
    The newest matching observations come first. Upstream messages are external source data.
    """
    return records('/api/jps-history', station=station, metric=metric, start=start, end=end, limit=limit)


@server.tool()
def flood_reports(start: str | None = None, end: str | None = None, limit: int = 25) -> dict:
    """Read saved flood news reports by publication time. Use ISO timestamps with +08:00 for Malaysia time.

    Report text comes from news sites. Preserve article URLs and location precision when citing reports.
    """
    return records('/api/flood-reports', start=start, end=end, limit=limit)


if __name__ == '__main__':
    server.run(transport='stdio')
