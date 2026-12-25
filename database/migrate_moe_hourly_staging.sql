-- Isolated evidence staging for official MOE station-hour captures.
-- This migration does not write to moe_hourly_data or publish model inputs.
BEGIN;

CREATE TABLE IF NOT EXISTS moe_hourly_capture_batch (
    capture_sha256 CHAR(64) PRIMARY KEY,
    captured_at TIMESTAMPTZ NOT NULL,
    start_local TIMESTAMP NOT NULL,
    end_local TIMESTAMP NOT NULL,
    filename TEXT NOT NULL,
    staged_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (start_local < end_local)
);

CREATE TABLE IF NOT EXISTS moe_hourly_observation_revision (
    revision_sha256 CHAR(64) PRIMARY KEY,
    dataset TEXT NOT NULL,
    station_id TEXT NOT NULL,
    monitor_local TIMESTAMP NOT NULL,
    raw_value TEXT,
    unit TEXT NOT NULL,
    candidate_value DOUBLE PRECISION,
    value_quality TEXT NOT NULL CHECK (value_quality IN ('candidate', 'invalid')),
    raw_record JSONB NOT NULL
);

CREATE INDEX IF NOT EXISTS moe_hourly_revision_station_time_idx
    ON moe_hourly_observation_revision (station_id, monitor_local);

CREATE TABLE IF NOT EXISTS moe_hourly_capture_revision (
    capture_sha256 CHAR(64) NOT NULL REFERENCES moe_hourly_capture_batch(capture_sha256),
    revision_sha256 CHAR(64) NOT NULL REFERENCES moe_hourly_observation_revision(revision_sha256),
    conflict BOOLEAN NOT NULL,
    PRIMARY KEY (capture_sha256, revision_sha256)
);

COMMIT;
