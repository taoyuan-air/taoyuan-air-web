-- Audited, explicit retries of failed history work. Does not schedule jobs.
BEGIN;
CREATE TABLE IF NOT EXISTS history_grid_recovery_audit (
    recovery_id UUID PRIMARY KEY,
    job_id UUID NOT NULL REFERENCES history_grid_job(job_id),
    generation BIGINT NOT NULL,
    previous_attempt INTEGER NOT NULL CHECK (previous_attempt > 0),
    previous_error TEXT NOT NULL,
    actor TEXT NOT NULL,
    recovered_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS history_grid_recovery_job_idx
    ON history_grid_recovery_audit (job_id, recovered_at);
COMMIT;
