"""Generate paired spatial diagnostics grouped by distance to Taoyuan's outline."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from pyproj import Transformer
from shapely.geometry import Point, shape
from shapely.ops import transform, unary_union

ROOT = Path(__file__).resolve().parents[1]


def generate(data_root, study_id):
    directory = data_root / 'exports/ml' / study_id
    study = json.loads((directory / 'study.json').read_text(encoding='utf-8'))
    metadata = json.loads((data_root / 'models' / (study_id + '-baseline') / 'metadata.json').read_text(encoding='utf-8'))
    stations = pd.read_parquet(data_root / 'processed/ml' / metadata['dataset_id'] / 'pm25_hourly.parquet',
                               columns=['station_id', 'station_name', 'latitude', 'longitude'])
    stations = stations.drop_duplicates('station_id').set_index('station_id')
    geometry = shape(json.loads((ROOT / 'frontend-web/src/data/map-assets/TOWN_MOI_1140318-taoyuan.json').read_text(encoding='utf-8')))
    outline = unary_union(list(geometry.geoms)) if hasattr(geometry, 'geoms') else geometry
    project = Transformer.from_crs('EPSG:4326', 'EPSG:3826', always_xy=True).transform
    outline = transform(project, outline)
    station_rows = []
    for sid in study['target_station_ids']:
        row = stations.loc[sid]
        point = transform(project, Point(row.longitude, row.latitude))
        if not outline.covers(point):
            raise ValueError(f'Target station {sid} is outside the Taoyuan outline')
        station_rows.append({'station_id': sid, 'station_name': row.station_name,
                             'distance_km': outline.boundary.distance(point) / 1000})
    frame = pd.read_csv(directory / 'paired_spatial_predictions.csv', dtype={'station_id': str})
    if frame.duplicated(['station_id', 'monitor_date']).any():
        raise ValueError('Duplicate paired station/time observations')
    if not set(frame.station_id).issubset({row['station_id'] for row in station_rows}):
        raise ValueError('Unexpected spatial diagnostic station')
    if not np.isfinite(frame[['pm25', 'baseline', 'regional']].to_numpy()).all():
        raise ValueError('Missing or non-finite paired predictions')

    def metrics(rows):
        if rows.empty:
            return None
        errors = {name: rows[name].to_numpy() - rows.pm25.to_numpy() for name in ('baseline', 'regional')}
        result = {'n': len(rows), 'station_count': int(rows.station_id.nunique())}
        for name, error in errors.items():
            result[name] = {'mae': float(np.abs(error).mean()), 'rmse': float(np.sqrt((error ** 2).mean()))}
        return result

    for station in station_rows:
        station['metrics'] = metrics(frame[frame.station_id == station['station_id']])
    groups = []
    for threshold in (3, 5, 10):
        for group in ('boundary', 'interior'):
            ids = [s['station_id'] for s in station_rows if (s['distance_km'] <= threshold) == (group == 'boundary')]
            rows = frame[frame.station_id.isin(ids)]
            result = metrics(rows)
            if result:
                delta = (rows.regional - rows.pm25).abs() - (rows.baseline - rows.pm25).abs()
                daily = pd.DataFrame({'date': pd.to_datetime(rows.monitor_date).dt.date, 'delta': delta}).groupby('date').delta.agg(['sum', 'count'])
                rng = np.random.default_rng(42)
                indexes = rng.integers(0, len(daily), size=(3000, len(daily)))
                samples = daily['sum'].to_numpy()[indexes].sum(axis=1) / daily['count'].to_numpy()[indexes].sum(axis=1)
                result['interval'] = [float(x) for x in np.quantile(samples, [.025, .975])]
            groups.append({'threshold_km': threshold, 'group': group, 'metrics': result})
    output = {'thresholds_km': [3, 5, 10], 'bootstrap_repeats': 3000, 'stations': station_rows, 'groups': groups}
    (directory / 'boundary_metrics.json').write_text(json.dumps(output, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--study-id', required=True)
    args = parser.parse_args()
    import sys
    sys.path.insert(0, str(ROOT / 'ml/src'))
    from taoyuan_ml import settings
    settings.validate_id(args.study_id)
    generate(settings.DATA_ROOT, args.study_id)
