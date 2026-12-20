"""Compare paired spatial errors by station-network density and neighbor proximity."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from pyproj import Geod

ROOT = Path(__file__).resolve().parents[1]
GEOD = Geod(ellps='WGS84')


def calculate(study, baseline_stations, regional_stations, frame):
    def metadata(data):
        return data.drop_duplicates('station_id').set_index('station_id')

    baseline = metadata(baseline_stations)
    regional = metadata(regional_stations)
    targets = study['target_station_ids']
    neighbors = {s['station_id'] for s in study['neighbor_stations']}
    if not set(targets).issubset(baseline.index) or not (set(targets) | neighbors).issubset(regional.index):
        raise ValueError('Missing station coordinates')
    if frame.duplicated(['station_id', 'monitor_date']).any() or not set(frame.station_id).issubset(targets):
        raise ValueError('Invalid paired station/time observations')
    if not np.isfinite(frame[['pm25', 'baseline', 'regional']].to_numpy()).all():
        raise ValueError('Missing or non-finite paired predictions')

    def nearest(target, candidates):
        if candidates.empty:
            raise ValueError('No other stations')
        if not np.isfinite(candidates[['latitude', 'longitude']].to_numpy()).all():
            raise ValueError('Invalid station coordinates')
        _, _, distances = GEOD.inv(np.full(len(candidates), target.longitude), np.full(len(candidates), target.latitude),
                                  candidates.longitude.to_numpy(), candidates.latitude.to_numpy())
        i = int(np.argmin(distances))
        return float(distances[i] / 1000), candidates.index[i], candidates.iloc[i].station_name

    stations = []
    for sid in targets:
        target = baseline.loc[sid]
        if not np.isfinite([target.latitude, target.longitude]).all():
            raise ValueError('Invalid target coordinates')
        old = nearest(target, baseline.loc[baseline.index.isin(targets) & (baseline.index != sid)])
        new = nearest(target, regional.loc[regional.index.isin(set(targets) | neighbors) & (regional.index != sid)])
        stations.append({'station_id': sid, 'station_name': target.station_name,
                         'baseline_distance_km': old[0], 'baseline_nearest': old[2],
                         'regional_distance_km': new[0], 'regional_nearest': new[2],
                         'neighbor_nearest': new[1] in neighbors})

    threshold = float(np.median([s['baseline_distance_km'] for s in stations]))

    def metrics(rows):
        if rows.empty:
            return None
        errors = {name: rows[name].to_numpy() - rows.pm25.to_numpy() for name in ('baseline', 'regional')}
        result = {'n': len(rows), 'station_count': int(rows.station_id.nunique())}
        for name, error in errors.items():
            result[name] = {'mae': float(np.abs(error).mean()), 'rmse': float(np.sqrt((error ** 2).mean()))}
        return result

    for s in stations:
        s['metrics'] = metrics(frame[frame.station_id == s['station_id']])
    groups = []
    for group in ('dense', 'sparse', 'neighbor_nearest', 'other_nearest'):
        def selected(s):
            if group == 'dense': return s['baseline_distance_km'] <= threshold
            if group == 'sparse': return s['baseline_distance_km'] > threshold
            return s['neighbor_nearest'] == (group == 'neighbor_nearest')
        members = [s for s in stations if selected(s)]
        rows = frame[frame.station_id.isin([s['station_id'] for s in members])]
        result = metrics(rows)
        if result:
            delta = (rows.regional - rows.pm25).abs() - (rows.baseline - rows.pm25).abs()
            daily = pd.DataFrame({'date': pd.to_datetime(rows.monitor_date).dt.date, 'delta': delta}).groupby('date').delta.agg(['sum', 'count'])
            rng = np.random.default_rng(42)
            indexes = rng.integers(0, len(daily), size=(3000, len(daily)))
            samples = daily['sum'].to_numpy()[indexes].sum(axis=1) / daily['count'].to_numpy()[indexes].sum(axis=1)
            result['interval'] = [float(x) for x in np.quantile(samples, [.025, .975])]
        groups.append({'group': group, 'metrics': result})
    return {'median_km': threshold, 'bootstrap_repeats': 3000, 'stations': stations, 'groups': groups}


def generate(data_root, study_id):
    directory = data_root / 'exports/ml' / study_id
    study = json.loads((directory / 'study.json').read_text(encoding='utf-8'))
    frames = {}
    for name in ('baseline', 'regional'):
        metadata = json.loads((data_root / 'models' / (study_id + '-' + name) / 'metadata.json').read_text(encoding='utf-8'))
        frames[name] = pd.read_parquet(data_root / 'processed/ml' / metadata['dataset_id'] / 'pm25_hourly.parquet',
                                       columns=['station_id', 'station_name', 'latitude', 'longitude'])
    frame = pd.read_csv(directory / 'paired_spatial_predictions.csv', dtype={'station_id': str})
    result = calculate(study, frames['baseline'], frames['regional'], frame)
    (directory / 'sparse_metrics.json').write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--study-id', required=True)
    args = parser.parse_args()
    import sys
    sys.path.insert(0, str(ROOT / 'ml/src'))
    from taoyuan_ml import settings
    settings.validate_id(args.study_id)
    generate(settings.DATA_ROOT, args.study_id)
