"""Inspect bounded history-grid gaps without creating or publishing work.

This report describes queue and database pointer state, not source availability,
artifact integrity, source revision ordering, or whether a gap can be backfilled.
"""
import argparse
from datetime import datetime, timedelta, timezone
import json
import sys

from taoyuan_ml import settings
from taoyuan_ml.history.validation import check_name, check_target

MAX_HOURS = 24 * 31


def scan(conn, start: datetime, end: datetime, model_version: str) -> dict:
    """Read one consistent database statement and return inclusive hourly slots."""
    start, end, model_version = check_target(start), check_target(end), check_name(model_version)
    count = int((end - start).total_seconds() // 3600) + 1
    if count < 1 or count > MAX_HOURS:
        raise ValueError('Target interval must contain 1 to 744 hours.')
    if end > datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0):
        raise ValueError('Target interval cannot include future hours.')
    with conn:
        with conn.cursor() as cur:
            cur.execute('''SELECT t.target_time, t.desired_generation,
                p.model_version, s.snapshot_id, j.model_version, j.state,
                j.available_at <= CURRENT_TIMESTAMP, j.lease_until <= CURRENT_TIMESTAMP
                FROM history_grid_target t
                LEFT JOIN history_grid_snapshot s ON s.snapshot_id=t.published_snapshot_id
                LEFT JOIN history_grid_job p ON p.job_id=s.job_id AND p.target_time=t.target_time
                LEFT JOIN history_grid_job j ON j.target_time=t.target_time
                    AND j.generation=t.desired_generation
                WHERE t.target_time BETWEEN %s AND %s''', (start, end))
            rows = cur.fetchall()
    by_time = {row[0]: row for row in rows}
    slots = []
    for hour in range(count):
        target = start + timedelta(hours=hour)
        row = by_time.get(target)
        published = bool(row and row[2] == model_version and row[3])
        desired = 'missing'
        generation = 0
        if row:
            _, generation, _, _, desired_model, state, available, expired = row
            if desired_model is not None and desired_model != model_version:
                desired = 'other_model'
            elif desired_model == model_version:
                if state == 'queued':
                    desired = 'queued' if available else 'retry_wait'
                elif state == 'processing':
                    desired = 'lease_expired' if expired else 'processing'
                elif state == 'failed':
                    desired = 'failed'
                elif state == 'completed':
                    desired = 'completed'
                else:
                    desired = 'inconsistent'
            elif generation:
                desired = 'inconsistent'
        slots.append({'time': target.isoformat(), 'published': published,
                      'snapshot_id': str(row[3]) if published else None,
                      'desired_generation': generation, 'desired_state': desired})
    return {'schema_version': 1, 'model_version': model_version,
            'window_start': start.isoformat(), 'window_end': end.isoformat(), 'slots': slots}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--start', required=True, help='Inclusive hour with UTC offset')
    parser.add_argument('--end', required=True, help='Inclusive hour with UTC offset')
    args = parser.parse_args()
    try:
        start, end = datetime.fromisoformat(args.start), datetime.fromisoformat(args.end)
    except ValueError:
        parser.error('Start and end must be valid ISO timestamps.')
    try:
        from taoyuan_ml.data.database import connect
        with connect() as conn:
            report = scan(conn, start, end, settings.RUN_ID)
        print(json.dumps(report, separators=(',', ':')))
    except Exception as error:
        print(f'History gap scan failed: {type(error).__name__}', file=sys.stderr)
        raise SystemExit(1) from None
