"""Freeze recent observation windows and enqueue grid jobs for the last 72 hours.

For each target hour the planner reads the model's fixed station mapping from the
database, keeps only stations whose target-hour model inputs are complete (the same
rule as the legacy catalog's complete-feature filter), and enqueues a job only when at
least three stations also have every PM2.5 lag.  The frozen bundle is content
addressed, so re-running the planner is idempotent; late or revised observations
produce a new input version and therefore a new job generation for that hour.

The planner never runs the model or publishes anything; the worker does that.
"""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from taoyuan_ml import settings
from taoyuan_ml.settings import VARIABLES
from taoyuan_ml.history import inputs as history_inputs
from taoyuan_ml.history import jobs as history_jobs
from taoyuan_ml.history.artifacts import TAIPEI

WEATHER = ('temperature', 'humidity', 'wind_speed', 'wind_u', 'wind_v', 'pressure')
MIN_STATIONS = 3
NO_OBSERVATIONS = 'No approved PM2.5 observations in the requested window.'


def _floor_hour(value: datetime) -> datetime:
    return value.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)


def usable_window(window: pd.DataFrame, local_target: pd.Timestamp) -> tuple[pd.DataFrame, int]:
    """Drop stations without complete target-hour inputs; return the count with all lags."""
    lags = VARIABLES['pm25']['lag_hours']
    current = window[window.monitor_date == local_target]
    complete = current.dropna(subset=['pm25', *WEATHER])
    complete = complete[np.isfinite(complete[['pm25', *WEATHER]].to_numpy(dtype=float)).all(axis=1)]
    keep = set(complete.station_id)
    window = window[window.station_id.isin(keep)]
    ready = keep
    for lag in lags:
        ready &= set(window.loc[window.monitor_date == local_target - pd.Timedelta(hours=lag), 'station_id'])
    return window.reset_index(drop=True), len(ready)


def source_versions(window: pd.DataFrame) -> dict[str, str]:
    """Content digests of each source's rows in the frozen window (not authentication)."""
    def digest(frame, columns):
        rows = frame.sort_values(['station_id', 'monitor_date'])[columns].astype(str).values.tolist()
        return hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode('utf-8')).hexdigest()
    versions = {source: digest(group, ['station_id', 'monitor_date', 'pm25'])
                for source, group in window.groupby('source')}
    versions['cwa'] = digest(window, ['cwa_station_id', 'monitor_date', *WEATHER])
    return versions


def range_reader(now: datetime, hours: int, mapping: pd.DataFrame, read_range, lookback: int):
    """Read the whole planning range once (one consistent snapshot), then slice per hour."""
    end = pd.Timestamp(_floor_hour(now).astimezone(TAIPEI).replace(tzinfo=None))
    start = end - pd.Timedelta(hours=hours - 1 + lookback)
    try:
        frame = read_range(start, end, mapping)
    except ValueError as error:
        if str(error) != NO_OBSERVATIONS:
            raise
        frame = None

    def reader(local: pd.Timestamp, _mapping) -> pd.DataFrame:
        if frame is None:
            raise ValueError(NO_OBSERVATIONS)
        part = frame[frame.monitor_date.between(local - pd.Timedelta(hours=lookback), local)]
        if part.empty:
            raise ValueError(NO_OBSERVATIONS)
        return part.reset_index(drop=True)
    return reader


def plan(conn, *, now: datetime, hours: int, input_root: Path, mapping: pd.DataFrame,
         geometry: str, reader, expected_generations: dict | None = None) -> list[dict]:
    if now.tzinfo is None:
        raise ValueError('Planning time must include an offset.')
    end = _floor_hour(now)
    results = []
    for offset in range(hours - 1, -1, -1):
        target = end - timedelta(hours=offset)
        local = pd.Timestamp(target.astimezone(TAIPEI).replace(tzinfo=None))
        entry = {'target': local.isoformat()}
        try:
            window = reader(local, mapping)
        except ValueError as error:
            # Only an empty window means "not yet"; other reader errors are data problems.
            status = 'waiting_for_input' if str(error) == NO_OBSERVATIONS else 'invalid_input'
            results.append({**entry, 'status': status, 'stations': 0})
            continue
        window, ready = usable_window(window, local)
        if ready < MIN_STATIONS:
            results.append({**entry, 'status': 'waiting_for_input', 'stations': ready})
            continue
        try:
            version = history_inputs.freeze_window(input_root, window, target, settings.RUN_ID, source_versions(window))
        except ValueError:
            # A bad row in this window must not block the other hours.
            results.append({**entry, 'status': 'invalid_input', 'stations': ready})
            continue
        try:
            options = {} if expected_generations is None else {'expected_generation': expected_generations.get(target, 0)}
            job_id, generation, created = history_jobs.enqueue(conn, target, settings.RUN_ID, geometry, version, **options)
        except ValueError:
            # An older input reappeared after a newer one; ordering needs an explicit policy.
            results.append({**entry, 'status': 'superseded_input', 'stations': ready})
            continue
        results.append({**entry, 'status': 'enqueued' if created else 'unchanged', 'stations': ready,
                        'generation': generation, 'job_id': job_id})
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--input-root', type=Path, required=True, help='Immutable input storage root')
    parser.add_argument('--hours', type=int, default=72, help='Hours to plan back from now, 1–72')
    args = parser.parse_args()
    if not 1 <= args.hours <= 72:
        parser.error('Invalid --hours.')
    from taoyuan_ml.data.database import connect
    from taoyuan_ml.data.datasets import read_dataset
    from taoyuan_ml.data.recent_observations import lookback_hours, mapping_from_dataset, read_range_window
    from taoyuan_ml.history import grid_map
    from taoyuan_ml.history.worker import geometry_version
    try:
        mapping = mapping_from_dataset(read_dataset('pm25'))
        cells, _ = grid_map.build_cells()
        now = datetime.now(timezone.utc)
        with connect() as conn:
            # Capture the generations before reading observations. A concurrent
            # planner that publishes a newer input must fence this read's results.
            end = _floor_hour(now)
            start = end - timedelta(hours=args.hours - 1)
            with conn:
                with conn.cursor() as cursor:
                    cursor.execute('SELECT target_time, desired_generation FROM history_grid_target '
                                   'WHERE target_time BETWEEN %s AND %s', (start, end))
                    expected_generations = dict(cursor.fetchall())
            reader = range_reader(now, args.hours, mapping, read_range_window, lookback_hours())
            results = plan(conn, now=now, hours=args.hours, input_root=args.input_root,
                           mapping=mapping, geometry=geometry_version(cells), reader=reader,
                           expected_generations=expected_generations)
        counts = {}
        for item in results:
            counts[item['status']] = counts.get(item['status'], 0) + 1
        print(json.dumps({'planned_hours': len(results), **counts}))
        if counts.get('invalid_input'):
            raise SystemExit(1)
    except SystemExit:
        raise
    except Exception as error:
        print(f'History planning failed: {type(error).__name__}', file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == '__main__':
    main()
