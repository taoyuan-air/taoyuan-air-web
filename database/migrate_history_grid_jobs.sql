-- Background grid work and publication pointers. Does not schedule work,
-- create grid files, or change the existing history API.
BEGIN;

CREATE TABLE IF NOT EXISTS history_grid_target (
    target_time TIMESTAMPTZ PRIMARY KEY,
    desired_generation BIGINT NOT NULL DEFAULT 0 CHECK (desired_generation >= 0),
    published_snapshot_id UUID
);

CREATE TABLE IF NOT EXISTS history_grid_job (
    job_id UUID PRIMARY KEY,
    target_time TIMESTAMPTZ NOT NULL REFERENCES history_grid_target(target_time),
    generation BIGINT NOT NULL CHECK (generation > 0),
    model_version TEXT NOT NULL,
    geometry_version TEXT NOT NULL,
    input_version CHAR(64) NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('queued', 'processing', 'completed', 'failed')),
    attempt INTEGER NOT NULL DEFAULT 0 CHECK (attempt >= 0),
    available_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    lease_owner TEXT,
    lease_token BIGINT NOT NULL DEFAULT 0 CHECK (lease_token >= 0),
    lease_until TIMESTAMPTZ,
    error_code TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (target_time, generation),
    UNIQUE (target_time, model_version, geometry_version, input_version)
);

CREATE INDEX IF NOT EXISTS history_grid_job_queue_idx
    ON history_grid_job (state, available_at, target_time);

CREATE TABLE IF NOT EXISTS history_grid_snapshot (
    snapshot_id UUID PRIMARY KEY,
    job_id UUID NOT NULL UNIQUE REFERENCES history_grid_job(job_id),
    storage_key TEXT NOT NULL UNIQUE,
    content_sha256 CHAR(64) NOT NULL,
    published_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'history_grid_target_snapshot_fk'
          AND conrelid = 'history_grid_target'::regclass
    ) THEN
        ALTER TABLE history_grid_target ADD CONSTRAINT history_grid_target_snapshot_fk
            FOREIGN KEY (published_snapshot_id) REFERENCES history_grid_snapshot(snapshot_id);
    END IF;
END $$;

COMMIT;
