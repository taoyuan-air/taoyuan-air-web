"""Process one claimed grid job; not installed as an automatic service.

The scheduler is responsible for supplying source-verified input bundles and
permitting the run. Hashing an input bundle does not authenticate its sources.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

import pandas as pd

from taoyuan_ml import settings
from taoyuan_ml.models.artifacts import sha256
from taoyuan_ml.history import artifacts as history_artifacts
from taoyuan_ml.history import inputs as history_inputs
from taoyuan_ml.history import jobs as history_jobs
from taoyuan_ml.history.validation import check_digest, check_name
from taoyuan_ml.history import grid_map

# A run of permanent failures suggests a broken deployment, not bad hours. These
# jobs cannot be recovered, so stop before failing the whole queue.
MAX_CONSECUTIVE_INVALID = 3


def geometry_version(cells: list[dict]) -> str:
    """Version exact canonical cell IDs and GeoJSON geometry."""
    entries = []
    seen = set()
    for cell in cells:
        if not isinstance(cell, dict) or not isinstance(cell.get('properties'), dict):
            raise ValueError('Invalid canonical grid cell.')
        cell_id = cell['properties'].get('cell_id')
        geometry = cell.get('geometry')
        if (not isinstance(cell_id, str) or not cell_id or cell_id in seen
                or cell.get('id') != cell_id or not isinstance(geometry, dict)):
            raise ValueError('Invalid or duplicate canonical grid cell ID.')
        entries.append({'cell_id': cell_id, 'geometry': geometry})
        seen.add(cell_id)
    if not entries:
        raise ValueError('Canonical grid is empty.')
    payload = {'schema_version': 1, 'grid_crs': 'EPSG:3826', 'cell_size_m': 3000,
               'cells': sorted(entries, key=lambda row: row['cell_id'])}
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')
    return 'sha256-' + hashlib.sha256(encoded).hexdigest()


def verify_model_files(model_sha256: str, schema_sha256: str) -> None:
    """Check independently pinned model and schema digests under a trusted run directory."""
    for name, expected in (('xgb_pm25.json', model_sha256), ('feature_schema.json', schema_sha256)):
        check_digest(expected)
        path = settings.MODELS_DIR / name
        if path.is_symlink() or not path.is_file() or sha256(path) != expected:
            raise ValueError('Pinned model artifact is missing or does not match.')


def run_once(conn, *, owner: str, input_root: Path, artifact_root: Path,
             model_sha256: str, schema_sha256: str,
             lease_seconds: int = 300, max_attempts: int = 3, retry_seconds: int = 60) -> dict:
    """Claim and execute at most one job, returning a non-sensitive status."""
    if type(max_attempts) is not int or not 1 <= max_attempts <= 20:
        raise ValueError('Invalid maximum attempt count.')
    if type(retry_seconds) is not int or not 0 <= retry_seconds <= 86400:
        raise ValueError('Invalid retry delay.')
    # Fail before claiming work if the deployment pins are not present or valid.
    verify_model_files(model_sha256, schema_sha256)
    job = history_jobs.claim(conn, owner, lease_seconds, model_version=settings.RUN_ID,
                             max_attempts=max_attempts)
    if job is None:
        return {'status': 'idle'}
    job_id = str(job['job_id'])
    if job.get('state') == 'failed':
        return {'status': 'failed', 'job_id': job_id, 'error_code': 'attempts_exhausted'}
    try:
        cells, _ = grid_map.build_cells()
        if geometry_version(cells) != job['geometry_version']:
            raise ValueError('Job geometry version does not match this worker.')
        data, source_versions = history_inputs.read_window(input_root, job['target_time'],
                                                           job['model_version'], job['input_version'])
        local_time = pd.Timestamp(job['target_time'].astimezone(history_artifacts.TAIPEI).replace(tzinfo=None))
        snapshot = grid_map.build_snapshot(local_time, station_data=data)
        # Detect changes during inference before writing or publishing a snapshot.
        verify_model_files(model_sha256, schema_sha256)
        snapshot['metadata']['source_versions'] = source_versions
        snapshot['metadata']['model_sha256'] = model_sha256
        snapshot['metadata']['feature_schema_sha256'] = schema_sha256
        result = history_artifacts.prepare_and_publish(conn, artifact_root, job, owner, snapshot, cells)
    except Exception as error:
        # Do not leak exception text: DB/network exceptions can contain credentials.
        transient = isinstance(error, OSError)
        code = 'storage_error' if transient else 'invalid_input_or_model'
        retry = retry_seconds if transient and job['attempt'] < max_attempts else None
        updated = history_jobs.fail(conn, job_id, owner, job['lease_token'], code, retry_seconds=retry)
        if not updated:
            return {'status': 'lease_lost', 'job_id': job_id}
        return {'status': 'retry' if retry is not None else 'failed', 'job_id': job_id, 'error_code': code}
    if result is None:
        return {'status': 'superseded_or_lease_lost', 'job_id': job_id}
    return {'status': 'published', 'job_id': job_id, **result}


def main() -> None:
    """Drain a bounded number of already-enqueued jobs; never enqueue work."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--owner', required=True, help='Unique worker identifier')
    parser.add_argument('--input-root', type=Path, required=True, help='Immutable input storage root')
    parser.add_argument('--artifact-root', type=Path, required=True, help='Published snapshot storage root')
    parser.add_argument('--model-sha256', required=True, help='Independently approved PM2.5 model file digest')
    parser.add_argument('--schema-sha256', required=True, help='Independently approved feature schema digest')
    parser.add_argument('--max-jobs', type=int, default=1, help='Maximum jobs to claim, 1–100')
    parser.add_argument('--lease-seconds', type=int, default=300, help='Lease duration, 1–86400 seconds')
    parser.add_argument('--max-attempts', type=int, default=3, help='Maximum transient attempts, 1–20')
    parser.add_argument('--retry-seconds', type=int, default=60, help='Transient retry delay, 0–86400 seconds')
    args = parser.parse_args()
    try:
        check_name(args.owner)
        check_digest(args.model_sha256)
        check_digest(args.schema_sha256)
        if not 1 <= args.max_jobs <= 100 or not 1 <= args.lease_seconds <= 86400:
            raise ValueError('Invalid job limit or lease duration.')
        if not 1 <= args.max_attempts <= 20 or not 0 <= args.retry_seconds <= 86400:
            raise ValueError('Invalid retry settings.')
    except ValueError as error:
        parser.error(str(error))

    from taoyuan_ml.data.database import connect
    try:
        with connect() as conn:
            any_failed, consecutive_invalid = False, 0
            for _ in range(args.max_jobs):
                result = run_once(conn, owner=args.owner, input_root=args.input_root,
                                  artifact_root=args.artifact_root, lease_seconds=args.lease_seconds,
                                  model_sha256=args.model_sha256, schema_sha256=args.schema_sha256,
                                  max_attempts=args.max_attempts, retry_seconds=args.retry_seconds)
                # Do not print file paths, database exceptions, or source data.
                print(json.dumps({key: result[key] for key in ('status', 'job_id', 'error_code')
                                  if key in result}, ensure_ascii=False))
                if result['status'] == 'idle':
                    break
                if result['status'] == 'published':
                    consecutive_invalid = 0
                    continue
                any_failed = True
                # Only failures confined to one job may continue; storage and lease
                # problems are likely to affect every remaining job.
                error_code = result.get('error_code')
                if result['status'] != 'failed' or error_code not in ('invalid_input_or_model', 'attempts_exhausted'):
                    break
                if error_code == 'invalid_input_or_model':
                    consecutive_invalid += 1
                    if consecutive_invalid >= MAX_CONSECUTIVE_INVALID:
                        break
            if any_failed:
                raise SystemExit(1)
    except SystemExit:
        raise
    except Exception as error:
        print(f'History worker failed: {type(error).__name__}', file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == '__main__':
    main()
