CREATE EXTENSION IF NOT EXISTS postgis;
CREATE SCHEMA IF NOT EXISTS selangor_monitoring;

CREATE TABLE IF NOT EXISTS selangor_monitoring.feed_state (
    feed text PRIMARY KEY,
    collected_at timestamptz NOT NULL,
    payload jsonb NOT NULL
);

CREATE TABLE IF NOT EXISTS selangor_monitoring.jps_records (
    feed text NOT NULL,
    record_key text NOT NULL,
    district text NOT NULL,
    station_code text NOT NULL,
    station_name text NOT NULL,
    observed_at timestamptz,
    first_collected_at timestamptz,
    payload jsonb NOT NULL,
    geom geometry(Point, 4326),
    PRIMARY KEY (feed, record_key)
);

CREATE INDEX IF NOT EXISTS jps_records_station_time ON selangor_monitoring.jps_records
    (upper(station_code), feed, observed_at DESC);
CREATE INDEX IF NOT EXISTS jps_records_geom ON selangor_monitoring.jps_records USING gist (geom);

CREATE TABLE IF NOT EXISTS selangor_monitoring.flood_reports (
    url text PRIMARY KEY,
    publisher text NOT NULL,
    headline text NOT NULL,
    published_at timestamptz NOT NULL,
    first_collected_at timestamptz NOT NULL,
    report jsonb NOT NULL,
    geom geometry(GeometryCollection, 4326)
);

CREATE INDEX IF NOT EXISTS flood_reports_published_at ON selangor_monitoring.flood_reports (published_at DESC);
CREATE INDEX IF NOT EXISTS flood_reports_geom ON selangor_monitoring.flood_reports USING gist (geom);

CREATE TABLE IF NOT EXISTS selangor_monitoring.x_flood_reports (
    post_id text PRIMARY KEY,
    url text NOT NULL,
    language text NOT NULL,
    published_at timestamptz NOT NULL,
    first_collected_at timestamptz NOT NULL,
    report jsonb NOT NULL,
    geom geometry(GeometryCollection, 4326)
);

CREATE INDEX IF NOT EXISTS x_flood_reports_published_at ON selangor_monitoring.x_flood_reports (published_at DESC);
CREATE INDEX IF NOT EXISTS x_flood_reports_geom ON selangor_monitoring.x_flood_reports USING gist (geom);
