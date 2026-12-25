-- Isolated CWA source evidence; never writes cwa_hourly_data or publishes grids.
BEGIN;

CREATE TABLE IF NOT EXISTS cwa_model_capture_batch (
    capture_sha256 CHAR(64) PRIMARY KEY,
    raw_sha256 CHAR(64) NOT NULL,
    run_id TEXT NOT NULL,
    dataset_id TEXT NOT NULL,
    captured_at TIMESTAMPTZ NOT NULL,
    filename TEXT NOT NULL,
    missing_station_ids JSONB NOT NULL,
    staged_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS cwa_model_station_revision (
    revision_sha256 CHAR(64) PRIMARY KEY,
    station_id TEXT NOT NULL,
    observed_at TIMESTAMPTZ NOT NULL,
    source_time TEXT NOT NULL,
    screening_version TEXT NOT NULL,
    field_status JSONB NOT NULL,
    raw_station JSONB NOT NULL
);

CREATE INDEX IF NOT EXISTS cwa_model_revision_station_time_idx
    ON cwa_model_station_revision (station_id, observed_at);

CREATE TABLE IF NOT EXISTS cwa_model_capture_revision (
    capture_sha256 CHAR(64) NOT NULL REFERENCES cwa_model_capture_batch(capture_sha256),
    revision_sha256 CHAR(64) NOT NULL REFERENCES cwa_model_station_revision(revision_sha256),
    PRIMARY KEY (capture_sha256, revision_sha256)
);

COMMIT;
