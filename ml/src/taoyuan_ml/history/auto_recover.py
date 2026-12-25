"""Requeue bounded recent storage failures; does not create jobs or inputs."""
import argparse
import json
import sys

from taoyuan_ml import settings
from taoyuan_ml.data.database import connect
from taoyuan_ml.history.jobs import recover_transient_once


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--actor', required=True)
    parser.add_argument('--max-jobs', type=int, default=5)
    parser.add_argument('--cooldown-seconds', type=int, default=3600)
    parser.add_argument('--max-recoveries', type=int, default=2)
    args = parser.parse_args()
    if not 1 <= args.max_jobs <= 50:
        parser.error('--max-jobs must be between 1 and 50')
    try:
        with connect() as conn:
            recovered = []
            for _ in range(args.max_jobs):
                job_id = recover_transient_once(conn, actor=args.actor, model_version=settings.RUN_ID,
                    cooldown_seconds=args.cooldown_seconds, max_recoveries=args.max_recoveries)
                if job_id is None:
                    break
                recovered.append(job_id)
        print(json.dumps({'status': 'ok', 'recovered_jobs': recovered}))
    except Exception as error:
        print(f'History automatic recovery failed: {type(error).__name__}', file=sys.stderr)
        raise SystemExit(1) from None
