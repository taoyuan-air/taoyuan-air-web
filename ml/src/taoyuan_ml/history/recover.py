"""Explicitly requeue one eligible failed job; never create or validate inputs."""
import argparse
import json
import sys

from taoyuan_ml import settings
from taoyuan_ml.data.database import connect
from taoyuan_ml.history.jobs import recover_failed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--job-id', required=True)
    parser.add_argument('--generation', required=True, type=int)
    parser.add_argument('--actor', required=True, help='Auditable operator or service identifier')
    args = parser.parse_args()
    try:
        with connect() as conn:
            changed = recover_failed(conn, args.job_id, expected_generation=args.generation,
                                     actor=args.actor, model_version=settings.RUN_ID)
        print(json.dumps({'status': 'queued' if changed else 'not_recovered'}))
        if not changed:
            raise SystemExit(1)
    except SystemExit:
        raise
    except Exception as error:
        # Driver exceptions can include sensitive connection details.
        print(f'History recovery failed: {type(error).__name__}', file=sys.stderr)
        raise SystemExit(1) from None
