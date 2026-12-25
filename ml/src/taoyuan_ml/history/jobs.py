"""Transactional coordination for background history-grid jobs.

Callers own the PostgreSQL connection. Each operation owns a short transaction;
do not invoke it inside another connection context or an existing transaction.
Publishing only records a pointer: the caller must first persist and independently
validate the immutable object, including its content hash and grid metadata.
"""
from datetime import datetime
import uuid

from taoyuan_ml.history.validation import check_digest, check_key, check_name, check_target


def current_generation(conn, target_time: datetime) -> int:
    """Read the generation for a planner; enqueue must still compare it atomically.

    This does not check whether the upstream source changed during planning.
    """
    target_time = check_target(target_time)
    with conn:
        with conn.cursor() as cur:
            cur.execute('SELECT desired_generation FROM history_grid_target WHERE target_time = %s', (target_time,))
            row = cur.fetchone()
            return row[0] if row else 0


def enqueue(conn, target_time: datetime, model_version: str, geometry_version: str,
            input_version: str, *, expected_generation: int | None = None) -> tuple[str, int, bool]:
    """Return current work idempotently, optionally fencing concurrent planners.

    The generation check cannot establish upstream source revision ordering.
    Callers must separately verify that the input represents the latest revision.
    """
    target_time = check_target(target_time)
    model_version, geometry_version, input_version = check_name(model_version), check_name(geometry_version), check_digest(input_version)
    if expected_generation is not None and (type(expected_generation) is not int or expected_generation < 0):
        raise ValueError('Expected generation must be a non-negative integer.')
    with conn:
        with conn.cursor() as cur:
            cur.execute('''INSERT INTO history_grid_target (target_time) VALUES (%s)
                           ON CONFLICT (target_time) DO NOTHING''', (target_time,))
            cur.execute('SELECT desired_generation FROM history_grid_target WHERE target_time = %s FOR UPDATE', (target_time,))
            current = cur.fetchone()[0]
            cur.execute('''SELECT job_id, generation FROM history_grid_job
                           WHERE target_time=%s AND model_version=%s AND geometry_version=%s AND input_version=%s''',
                        (target_time, model_version, geometry_version, input_version))
            existing = cur.fetchone()
            if existing:
                if existing[1] != current:
                    raise ValueError('Input version was superseded; rollback requires an explicit ordering policy.')
                return str(existing[0]), existing[1], False
            if expected_generation is not None and current != expected_generation:
                raise ValueError('Target generation changed; rebuild the input before enqueueing.')
            generation = current + 1
            job_id = str(uuid.uuid4())
            cur.execute('UPDATE history_grid_target SET desired_generation=%s WHERE target_time=%s', (generation, target_time))
            cur.execute('''INSERT INTO history_grid_job
                (job_id, target_time, generation, model_version, geometry_version, input_version, state)
                VALUES (%s,%s,%s,%s,%s,%s,'queued')''',
                (job_id, target_time, generation, model_version, geometry_version, input_version))
            return job_id, generation, True


def claim(conn, owner: str, lease_seconds: int = 300, *, model_version: str | None = None,
          max_attempts: int = 3):
    """Lease current work or fail an eligible job that exhausted its attempts.

    A running job is never failed merely because it has reached the limit: its
    lease must expire first. All workers for a queue must use the same limit.
    """
    owner = check_name(owner)
    if model_version is not None:
        model_version = check_name(model_version)
    if type(lease_seconds) is not int or not 1 <= lease_seconds <= 86400:
        raise ValueError('Invalid lease duration.')
    if type(max_attempts) is not int or not 1 <= max_attempts <= 20:
        raise ValueError('Invalid maximum attempt count.')
    with conn:
        with conn.cursor() as cur:
            cur.execute('''WITH candidate AS (
                SELECT j.job_id FROM history_grid_job j
                JOIN history_grid_target t ON t.target_time=j.target_time
                WHERE j.generation=t.desired_generation AND (%s::text IS NULL OR j.model_version=%s) AND (
                    (j.state='queued' AND j.available_at <= clock_timestamp()) OR
                    (j.state='processing' AND j.lease_until <= clock_timestamp()))
                ORDER BY j.target_time DESC FOR UPDATE OF j SKIP LOCKED LIMIT 1
            ) UPDATE history_grid_job j SET
                state=CASE WHEN j.attempt >= %s THEN 'failed' ELSE 'processing' END,
                lease_owner=CASE WHEN j.attempt >= %s THEN NULL ELSE %s END,
                lease_until=CASE WHEN j.attempt >= %s THEN NULL
                    ELSE clock_timestamp() + %s * interval '1 second' END,
                lease_token=j.lease_token + CASE WHEN j.attempt >= %s THEN 0 ELSE 1 END,
                attempt=j.attempt + CASE WHEN j.attempt >= %s THEN 0 ELSE 1 END,
                error_code=CASE WHEN j.attempt >= %s THEN 'attempts_exhausted' ELSE NULL END
              FROM candidate c WHERE j.job_id=c.job_id
              RETURNING j.job_id, j.target_time, j.generation, j.model_version,
                        j.geometry_version, j.input_version, j.lease_token, j.lease_until, j.attempt, j.state''',
                (model_version, model_version, max_attempts, max_attempts, owner,
                 max_attempts, lease_seconds, max_attempts, max_attempts, max_attempts))
            row = cur.fetchone()
            if not row:
                return None
            fields = ('job_id', 'target_time', 'generation', 'model_version', 'geometry_version',
                      'input_version', 'lease_token', 'lease_until', 'attempt', 'state')
            return dict(zip(fields, row))


def fail(conn, job_id: str, owner: str, token: int, error_code: str, retry_seconds: int | None = None) -> bool:
    """Record a failure or schedule a retry, only while the lease is valid."""
    uuid.UUID(str(job_id))
    owner, error_code = check_name(owner), check_name(error_code)
    if type(token) is not int or token < 1 or (retry_seconds is not None and
       (type(retry_seconds) is not int or not 0 <= retry_seconds <= 86400)):
        raise ValueError('Invalid lease token or retry delay.')
    state = 'failed' if retry_seconds is None else 'queued'
    with conn:
        with conn.cursor() as cur:
            cur.execute('''UPDATE history_grid_job SET state=%s, error_code=%s,
                available_at=clock_timestamp() + %s * interval '1 second', lease_owner=NULL, lease_until=NULL
                WHERE job_id=%s AND state='processing' AND lease_owner=%s AND lease_token=%s
                  AND lease_until > clock_timestamp() RETURNING job_id''',
                (state, error_code, retry_seconds or 0, str(job_id), owner, token))
            return cur.fetchone() is not None


def recover_failed(conn, job_id: str, *, expected_generation: int, actor: str, model_version: str) -> bool:
    """Explicitly retry a current recoverable failure, recording an audit event.

    A lease can expire for unknown reasons, including a crashing model. The
    caller must diagnose it; source/model validation and revision ordering also
    remain the caller's duty. This
    never changes the desired generation or the currently published snapshot.
    """
    job_id = str(uuid.UUID(str(job_id)))
    actor, model_version = check_name(actor), check_name(model_version)
    if type(expected_generation) is not int or expected_generation < 1:
        raise ValueError('Expected generation must be a positive integer.')
    with conn:
        with conn.cursor() as cur:
            cur.execute('SELECT target_time FROM history_grid_job WHERE job_id=%s', (job_id,))
            row = cur.fetchone()
            if not row:
                return False
            cur.execute('SELECT desired_generation FROM history_grid_target WHERE target_time=%s FOR UPDATE', (row[0],))
            target = cur.fetchone()
            if not target or target[0] != expected_generation:
                return False
            cur.execute('''SELECT attempt, error_code FROM history_grid_job
                WHERE job_id=%s AND generation=%s AND model_version=%s AND state='failed'
                  AND error_code IN ('storage_error', 'attempts_exhausted') FOR UPDATE''',
                (job_id, expected_generation, model_version))
            job = cur.fetchone()
            if not job or job[0] < 1:
                return False
            cur.execute('''INSERT INTO history_grid_recovery_audit
                (recovery_id, job_id, generation, previous_attempt, previous_error, actor)
                VALUES (%s,%s,%s,%s,%s,%s)''',
                (str(uuid.uuid4()), job_id, expected_generation, job[0], job[1], actor))
            cur.execute('''UPDATE history_grid_job SET state='queued', attempt=0,
                available_at=clock_timestamp(), error_code=NULL, lease_owner=NULL, lease_until=NULL
                WHERE job_id=%s''', (job_id,))
            return True


def recover_transient_once(conn, *, actor: str, model_version: str,
                           cooldown_seconds: int = 3600, max_recoveries: int = 2):
    """Requeue one recent storage failure with bounded, audited automatic retries.

    This does not diagnose exhausted leases or create observation inputs. All
    automatic schedulers for a queue must use the same limits.
    """
    actor, model_version = check_name(actor), check_name(model_version)
    if type(cooldown_seconds) is not int or not 60 <= cooldown_seconds <= 86400:
        raise ValueError('Invalid recovery cooldown.')
    if type(max_recoveries) is not int or not 1 <= max_recoveries <= 5:
        raise ValueError('Invalid recovery limit.')
    with conn:
        with conn.cursor() as cur:
            cur.execute('''SELECT t.target_time, j.job_id, j.generation
                FROM history_grid_target t JOIN history_grid_job j
                  ON j.target_time=t.target_time AND j.generation=t.desired_generation
                WHERE j.model_version=%s AND j.state='failed' AND j.error_code='storage_error'
                  AND j.attempt > 0 AND j.available_at <= clock_timestamp() - %s * interval '1 second'
                  AND t.target_time BETWEEN (date_trunc('hour', clock_timestamp() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC') - interval '71 hours'
                                        AND (date_trunc('hour', clock_timestamp() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC')
                  AND (SELECT COUNT(*) FROM history_grid_recovery_audit a WHERE a.job_id=j.job_id) < %s
                  AND NOT EXISTS (SELECT 1 FROM history_grid_recovery_audit a WHERE a.job_id=j.job_id
                    AND a.recovered_at > clock_timestamp() - %s * interval '1 second')
                ORDER BY t.target_time DESC FOR UPDATE OF t SKIP LOCKED LIMIT 1''',
                (model_version, cooldown_seconds, max_recoveries, cooldown_seconds))
            candidate = cur.fetchone()
            if not candidate:
                return None
            _, job_id, generation = candidate
            # Other transitions can lock the job without locking its target.
            cur.execute('''SELECT attempt, error_code FROM history_grid_job WHERE job_id=%s
                AND generation=%s AND model_version=%s AND state='failed' AND error_code='storage_error'
                AND attempt > 0 AND available_at <= clock_timestamp() - %s * interval '1 second'
                FOR UPDATE''', (job_id, generation, model_version, cooldown_seconds))
            job = cur.fetchone()
            if not job:
                return None
            cur.execute('''INSERT INTO history_grid_recovery_audit
                (recovery_id, job_id, generation, previous_attempt, previous_error, actor)
                VALUES (%s,%s,%s,%s,%s,%s)''',
                (str(uuid.uuid4()), job_id, generation, job[0], job[1], actor))
            cur.execute('''UPDATE history_grid_job SET state='queued', attempt=0,
                available_at=clock_timestamp(), error_code=NULL, lease_owner=NULL, lease_until=NULL
                WHERE job_id=%s''', (job_id,))
            return str(job_id)


def publish_verified(conn, job_id: str, owner: str, token: int, storage_key: str, content_sha256: str,
                     *, target_time: datetime, model_version: str, geometry_version: str, input_version: str):
    """Publish a previously validated object if both lease and generation remain current."""
    uuid.UUID(str(job_id))
    owner, storage_key, content_sha256 = check_name(owner), check_key(storage_key), check_digest(content_sha256)
    target_time, model_version = check_target(target_time), check_name(model_version)
    geometry_version, input_version = check_name(geometry_version), check_digest(input_version)
    if storage_key != f'{model_version}/{target_time:%Y%m%dT%H%M%SZ}/{content_sha256}.geojson':
        raise ValueError('Artifact key does not match its model, time and hash.')
    if type(token) is not int or token < 1:
        raise ValueError('Invalid lease token.')
    with conn:
        with conn.cursor() as cur:
            cur.execute('SELECT target_time FROM history_grid_job WHERE job_id=%s', (str(job_id),))
            row = cur.fetchone()
            if not row:
                return None
            if row[0] != target_time:
                return None
            # Keep the same lock order as enqueue: target first, then job.
            cur.execute('SELECT desired_generation FROM history_grid_target WHERE target_time=%s FOR UPDATE', (target_time,))
            desired = cur.fetchone()[0]
            cur.execute('''SELECT generation FROM history_grid_job WHERE job_id=%s AND state='processing'
                AND lease_owner=%s AND lease_token=%s AND lease_until > clock_timestamp()
                AND model_version=%s AND geometry_version=%s AND input_version=%s FOR UPDATE''',
                (str(job_id), owner, token, model_version, geometry_version, input_version))
            job = cur.fetchone()
            if not job or job[0] != desired:
                return None
            cur.execute("""UPDATE history_grid_job SET state='completed', lease_owner=NULL, lease_until=NULL
                           WHERE job_id=%s AND lease_until > clock_timestamp() RETURNING job_id""", (str(job_id),))
            if not cur.fetchone():
                return None
            snapshot_id = str(uuid.uuid4())
            cur.execute('''INSERT INTO history_grid_snapshot (snapshot_id, job_id, storage_key, content_sha256)
                           VALUES (%s,%s,%s,%s)''', (snapshot_id, str(job_id), storage_key, content_sha256))
            cur.execute('UPDATE history_grid_target SET published_snapshot_id=%s WHERE target_time=%s', (snapshot_id, target_time))
            return snapshot_id
