"""Create a non-published diagnostic grid from recent database observations."""

import argparse
from datetime import datetime, timezone
import uuid

import pandas as pd

from taoyuan_ml import settings
from taoyuan_ml.data.datasets import read_dataset
from taoyuan_ml.data.recent_observations import mapping_from_dataset, read_recent_window
from taoyuan_ml.history.grid_map import atomic_json, build_snapshot


def create_candidate(target: pd.Timestamp):
    if pd.isna(target) or target.tzinfo is not None or target != target.floor('h'):
        raise ValueError('Use a whole local hour without a timezone offset (Asia/Taipei).')
    mapping = mapping_from_dataset(read_dataset('pm25'))
    observations = read_recent_window(target, mapping)
    snapshot = build_snapshot(target, station_data=observations)
    snapshot['metadata'].update(
        status='diagnostic_candidate',
        generated_at=datetime.now(timezone.utc).isoformat(),
        source='database_observations',
        mapping_source='versioned_dataset',
        candidate_note='Diagnostic only; station mapping and recent model accuracy require validation.',
    )
    # A UUID prevents concurrent runs from replacing another candidate. This
    # directory is separate from history-map-v1 and is not exposed by the API.
    path = settings.EXPORTS_DIR / 'history-candidates' / f'{target:%Y%m%d_%H00}-{uuid.uuid4().hex}.geojson'
    atomic_json(path, snapshot)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--time', required=True, help='Whole local hour in Asia/Taipei')
    args = parser.parse_args()
    print(create_candidate(pd.Timestamp(args.time)))
