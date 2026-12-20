"""Check active-model provenance and fair comparison without real ML artifacts."""
import json

import pytest

from backend.app.routers.ml_training_report import training_report


@pytest.fixture
def artifacts(tmp_path):
    study = {
        'study_id': 'experiment-v1', 'target_station_ids': ['a', 'b'],
        'neighbor_stations': [{'station_name': '鄰站', 'county': '新北市'}],
        'train_end_exclusive': '2025-07-01', 'validation_end_exclusive': '2025-10-01',
        'test_end_exclusive': '2026-01-01',
    }
    for name in ('baseline', 'regional'):
        directory = tmp_path/'models'/f'experiment-v1-{name}'
        directory.mkdir(parents=True)
        metadata = {'status': 'complete', 'regional_study': study,
                    'dataset_manifest': {'files': {'pm25_hourly.parquet': {
                        'rows': 200, 'time_start': '2019-01-01', 'private_path': 'hidden',
                    }}}, 'split_rows': {'train': 100, 'validation_taoyuan': 20, 'test_taoyuan': 30}}
        (directory/'metadata.json').write_text(json.dumps(metadata), encoding='utf-8')
    active = tmp_path/'models'/'deployment-v2'
    active.mkdir()
    (active/'metadata.json').write_text(json.dumps({
        'status': 'complete', 'run_type': 'inference-extension',
        'training_run_id': 'experiment-v1-regional', 'training_metadata': metadata,
    }), encoding='utf-8')
    directory = tmp_path/'exports/ml/experiment-v1'
    directory.mkdir(parents=True)
    (directory/'paired_metrics.csv').write_text(
        'task,model,n,mae,rmse,r2\n'
        'temporal,baseline,25,2.7,5.3,0.56\n'
        'temporal,regional,25,2.8,5.4,0.55\n'
        'spatial,baseline,10,3.6,7.0,0.41\n'
        'spatial,regional,10,3.5,6.9,0.42\n', encoding='utf-8')
    return tmp_path


def test_report_uses_parent_training_and_only_public_fields(artifacts):
    result = training_report(artifacts, 'deployment-v2')
    assert result['active_run_id'] == 'deployment-v2'
    assert result['training_run_id'] == 'experiment-v1-regional'
    assert result['inference_extension'] is True
    assert [version['station_count'] for version in result['study']['versions']] == [2, 3]
    assert result['study']['metrics'][0]['n'] == 25
    assert result['study']['metrics'][0]['mape'] is None
    assert result['study']['metrics'][0]['mape_n'] is None
    assert result['study']['uncertainty'] == []
    assert result['study']['concentration_metrics'] == []
    assert 'hidden' not in json.dumps(result)


def test_report_exposes_percentage_units_and_zero_counts(artifacts):
    import csv
    path = artifacts/'exports/ml/experiment-v1/paired_metrics.csv'
    with path.open(encoding='utf-8', newline='') as file:
        rows = list(csv.DictReader(file))
    for row in rows:
        row.update(mape='23.45', mape_n=str(int(row['n']) - 1), mape_excluded_zero='1')
    # All-zero actuals legitimately have an undefined MAPE and zero valid count.
    rows[-1].update(mape='', mape_n='0', mape_excluded_zero=rows[-1]['n'])
    with path.open('w', encoding='utf-8', newline='') as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    result = training_report(artifacts, 'deployment-v2')['study']['metrics']
    assert result[0]['mape'] == 23.45
    assert result[0]['mape_n'] == 24
    assert result[0]['mape_excluded_zero'] == 1
    assert result[-1]['mape'] is None
    assert result[-1]['mape_n'] == 0


def test_report_reads_concentration_groups_and_empty_metrics(artifacts):
    path = artifacts/'exports/ml/experiment-v1/concentration_metrics.csv'
    path.write_text('task,model,lower,upper,range,n,mae,mape,mape_n,mape_excluded_zero\n'
                    'temporal,regional,0,5,0-<5,3,2,110,2,1\n'
                    'temporal,regional,35,,>=35,0,,,0,0\n', encoding='utf-8')
    rows = training_report(artifacts, 'deployment-v2')['study']['concentration_metrics']
    assert rows[0]['mae'] == 2. and rows[0]['mape'] == 110.
    assert rows[0]['n'] == 3 and rows[0]['mape_n'] == 2 and rows[0]['mape_excluded_zero'] == 1
    assert rows[1]['upper'] is None and rows[1]['mae'] is None and rows[1]['mape'] is None
    assert rows[1]['mape_n'] == 0


def test_report_reads_optional_sparse_results(artifacts):
    path = artifacts/'exports/ml/experiment-v1/sparse_metrics.json'
    score = {'n': 1, 'station_count': 1, 'baseline': {'mae': 2, 'rmse': 2, 'hidden': 'secret'},
             'regional': {'mae': 1, 'rmse': 1}, 'interval': [-1, -1], 'hidden': 'secret'}
    station = {'station_id': 'a', 'station_name': 'A', 'baseline_distance_km': 5,
               'baseline_nearest': 'B', 'regional_distance_km': 2, 'regional_nearest': 'N',
               'neighbor_nearest': True, 'metrics': score, 'hidden': 'secret'}
    payload = {'median_km': 5, 'stations': [station], 'groups': [{'group': 'sparse', 'metrics': score,
               'hidden': 'secret'}], 'bootstrap_repeats': 3000, 'hidden': 'secret'}
    path.write_text(json.dumps(payload), encoding='utf-8')
    result = training_report(artifacts, 'deployment-v2')['study']['sparse_metrics']
    assert result['stations'][0]['metrics']['interval'] == [-1, -1]
    assert result['groups'][0]['metrics']['baseline']['mae'] == 2
    assert 'hidden' not in json.dumps(result)


def test_report_rejects_unpaired_comparison(artifacts):
    path = artifacts/'exports/ml/experiment-v1/paired_metrics.csv'
    path.write_text(path.read_text().replace('temporal,regional,25', 'temporal,regional,24'))
    with pytest.raises(ValueError, match='paired'):
        training_report(artifacts, 'deployment-v2')


def test_report_handles_no_comparison_and_rejects_unsafe_id(artifacts):
    path = artifacts/'models/deployment-v2/metadata.json'
    path.write_text(json.dumps({'status': 'complete'}))
    assert training_report(artifacts, 'deployment-v2')['study'] is None
    with pytest.raises(ValueError, match='identifier'):
        training_report(artifacts, '../secret')


def test_report_route_returns_data_and_handles_missing_artifacts(artifacts, monkeypatch):
    monkeypatch.setenv('DATABASE_URL', 'postgresql+asyncpg://test:test@localhost/test')
    monkeypatch.setenv('SECRET_KEY', 'local-test-only-secret')
    from backend.app.routers import ml_history
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    monkeypatch.setattr(ml_history, 'DATA_ROOT', artifacts)
    monkeypatch.setattr(ml_history, 'RUN_ID', 'deployment-v2')
    app = FastAPI()
    app.include_router(ml_history.router)
    client = TestClient(app)
    response = client.get('/ml/history/training-report')
    assert response.status_code == 200
    assert response.json()['study']['metrics'][0]['mae'] == 2.7
    monkeypatch.setattr(ml_history, 'DATA_ROOT', artifacts/'missing')
    response = client.get('/ml/history/training-report')
    assert response.status_code == 503
    assert str(artifacts) not in response.text
