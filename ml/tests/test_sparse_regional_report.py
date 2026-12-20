import importlib.util
from pathlib import Path

import pandas as pd
import pytest


spec = importlib.util.spec_from_file_location('sparse_report', Path(__file__).resolve().parents[2] / 'scripts/sparse_regional_pm25.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_holdout_distances_and_paired_group_errors():
    baseline = pd.DataFrame([
        ['a', 'A', 25., 121.], ['b', 'B', 25., 121.1], ['c', 'C', 25., 121.3],
    ], columns=['station_id', 'station_name', 'latitude', 'longitude'])
    regional = pd.concat([baseline, pd.DataFrame([['n', 'N', 25., 120.99]], columns=baseline.columns)])
    study = {'target_station_ids': ['a', 'b', 'c'], 'neighbor_stations': [{'station_id': 'n'}]}
    paired = pd.DataFrame([
        ['a', '2025-01-01', 10., 12., 11.], ['b', '2025-01-01', 10., 11., 12.],
        ['c', '2025-01-02', 10., 14., 12.],
    ], columns=['station_id', 'monitor_date', 'pm25', 'baseline', 'regional'])
    result = module.calculate(study, baseline, regional, paired)
    a = result['stations'][0]
    assert a['baseline_nearest'] == 'B' and a['regional_nearest'] == 'N'
    assert a['baseline_distance_km'] > a['regional_distance_km'] > 0
    assert a['neighbor_nearest'] is True
    group = next(g['metrics'] for g in result['groups'] if g['group'] == 'neighbor_nearest')
    assert group['station_count'] == 1 and group['n'] == 1
    assert group['baseline']['mae'] == 2 and group['regional']['mae'] == 1
    assert group['interval'] == [-1., -1.]
    with pytest.raises(ValueError, match='Invalid paired'):
        module.calculate(study, baseline, regional, pd.concat([paired, paired.iloc[[0]]]))
