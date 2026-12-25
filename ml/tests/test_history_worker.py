from contextlib import closing
from datetime import datetime, timedelta, timezone
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import sys

import pandas as pd
import pytest

from taoyuan_ml.history import artifacts as history_artifacts

from taoyuan_ml.history import inputs as history_inputs

from taoyuan_ml.history import jobs as history_jobs

from taoyuan_ml.history import worker as history_worker

MODEL_PIN, SCHEMA_PIN = 'a'*64, 'b'*64
PIN_ARGS = ['--model-sha256', MODEL_PIN, '--schema-sha256', SCHEMA_PIN]


def cells():
    return [{'type': 'Feature', 'id': 'a', 'properties': {'cell_id': 'a'},
             'geometry': {'type': 'Point', 'coordinates': [121., 25.]}}]


def snapshot(target, data):
    assert target == pd.Timestamp('2025-07-01 12:00')
    assert len(data) > 0
    return {'type': 'FeatureCollection', 'features': [
        {'type': 'Feature', 'id': 'a', 'geometry': cells()[0]['geometry'],
         'properties': {'cell_id': 'a', 'pm25': 10., 'nearest_station_km': 1., 'confidence_level': 'low'}}],
        'metadata': {'schema_version': 1, 'timestamp': target.isoformat(), 'run_id': 'test-run',
                     'timezone': 'Asia/Taipei', 'unit': 'µg/m³', 'aggregation': 'hourly',
                     'method': 'xgboost', 'cell_size_m': 3000, 'grid_crs': 'EPSG:3826'}}


def test_geometry_version_is_stable_and_detects_changes():
    first = cells()
    second = cells()
    second[0]['geometry']['coordinates'] = (121., 25.)
    assert history_worker.geometry_version(first) == history_worker.geometry_version(second)
    second[0]['geometry']['coordinates'] = (122., 25.)
    assert history_worker.geometry_version(first) != history_worker.geometry_version(second)
    with pytest.raises(ValueError, match='duplicate'):
        history_worker.geometry_version(first + first)


def test_model_pins_detect_missing_and_modified_artifacts(tmp_path, monkeypatch):
    monkeypatch.setattr(history_worker.settings, 'MODELS_DIR', tmp_path)
    model, schema = tmp_path/'xgb_pm25.json', tmp_path/'feature_schema.json'
    model.write_bytes(b'model bytes')
    schema.write_bytes(b'schema bytes')
    digest = lambda data: hashlib.sha256(data).hexdigest()
    model_pin, schema_pin = digest(model.read_bytes()), digest(schema.read_bytes())
    history_worker.verify_model_files(model_pin, schema_pin)
    model.write_bytes(b'changed')
    with pytest.raises(ValueError, match='does not match'):
        history_worker.verify_model_files(model_pin, schema_pin)
    model.write_bytes(b'model bytes')
    schema.unlink()
    with pytest.raises(ValueError, match='missing'):
        history_worker.verify_model_files(model_pin, schema_pin)


def test_invalid_model_pin_does_not_claim_a_job(tmp_path, monkeypatch):
    monkeypatch.setattr(history_worker.settings, 'MODELS_DIR', tmp_path)
    (tmp_path/'xgb_pm25.json').write_bytes(b'unapproved model')
    (tmp_path/'feature_schema.json').write_bytes(b'schema')
    monkeypatch.setattr(history_worker.history_jobs, 'claim', lambda *a, **k: pytest.fail('must not claim'))
    with pytest.raises(ValueError, match='does not match'):
        history_worker.run_once(None, owner='worker', input_root=tmp_path, artifact_root=tmp_path,
                                model_sha256=MODEL_PIN, schema_sha256=SCHEMA_PIN)


def test_worker_rechecks_model_before_publication(monkeypatch, tmp_path):
    job = {'job_id': '1', 'geometry_version': history_worker.geometry_version(cells()),
           'lease_token': 1, 'attempt': 1, 'target_time': datetime(2025, 7, 1, 4, tzinfo=timezone.utc),
           'model_version': 'test-run', 'input_version': 'c'*64}
    calls = []
    def verify(*args):
        calls.append(args)
        if len(calls) == 2:
            raise ValueError('model changed during inference')
    monkeypatch.setattr(history_worker, 'verify_model_files', verify)
    monkeypatch.setattr(history_worker.history_jobs, 'claim', lambda *a, **k: job)
    monkeypatch.setattr(history_worker.history_jobs, 'fail', lambda *a, **k: True)
    monkeypatch.setattr(history_worker.grid_map, 'build_cells', lambda: (cells(), None))
    monkeypatch.setattr(history_worker.history_inputs, 'read_window', lambda *a: (pd.DataFrame({'x': [1]}), {}))
    monkeypatch.setattr(history_worker.grid_map, 'build_snapshot', lambda *a, **k: {'metadata': {}})
    monkeypatch.setattr(history_worker.history_artifacts, 'prepare_and_publish',
                        lambda *a, **k: pytest.fail('changed model must not publish'))
    result = history_worker.run_once(None, owner='worker', input_root=tmp_path, artifact_root=tmp_path,
                                     model_sha256=MODEL_PIN, schema_sha256=SCHEMA_PIN)
    assert result['status'] == 'failed' and len(calls) == 2


def test_worker_records_transient_failure_without_leaking_exception(monkeypatch, tmp_path):
    monkeypatch.setattr(history_worker, 'verify_model_files', lambda *args: None)
    job = {'job_id': '1', 'geometry_version': history_worker.geometry_version(cells()),
           'lease_token': 1, 'attempt': 1, 'target_time': datetime(2025, 7, 1, 4, tzinfo=timezone.utc),
           'model_version': 'test-run', 'input_version': 'a'*64}
    monkeypatch.setattr(history_worker.history_jobs, 'claim', lambda *a, **k: job)
    monkeypatch.setattr(history_worker.grid_map, 'build_cells', lambda: (cells(), None))
    def fail_read(*args):
        raise OSError('sensitive information')
    monkeypatch.setattr(history_worker.history_inputs, 'read_window', fail_read)
    calls = []
    monkeypatch.setattr(history_worker.history_jobs, 'fail', lambda *a, **k: calls.append((a, k)) or True)
    result = history_worker.run_once(None, owner='worker', input_root=tmp_path, artifact_root=tmp_path,
                                     model_sha256=MODEL_PIN, schema_sha256=SCHEMA_PIN)
    assert result['status'] == 'retry' and result['error_code'] == 'storage_error'
    assert 'sensitive' not in str(result)
    assert calls[0][1]['retry_seconds'] == 60


def test_worker_reports_exhausted_leases_without_running_model(monkeypatch, tmp_path):
    monkeypatch.setattr(history_worker, 'verify_model_files', lambda *args: None)
    calls = []
    def claim(*args, **kwargs):
        calls.append(kwargs)
        return {'job_id': 'job-1', 'state': 'failed'}
    monkeypatch.setattr(history_worker.history_jobs, 'claim', claim)
    monkeypatch.setattr(history_worker.grid_map, 'build_cells', lambda: pytest.fail('must not run model'))
    result = history_worker.run_once(None, owner='worker', input_root=tmp_path, artifact_root=tmp_path,
        model_sha256=MODEL_PIN, schema_sha256=SCHEMA_PIN, max_attempts=2)
    assert calls[0]['max_attempts'] == 2
    assert result == {'status': 'failed', 'job_id': 'job-1', 'error_code': 'attempts_exhausted'}


def test_worker_refuses_mismatched_geometry_before_reading_inputs(monkeypatch, tmp_path):
    monkeypatch.setattr(history_worker, 'verify_model_files', lambda *args: None)
    job = {'job_id': '1', 'geometry_version': 'wrong', 'lease_token': 1, 'attempt': 1}
    monkeypatch.setattr(history_worker.history_jobs, 'claim', lambda *a, **k: job)
    monkeypatch.setattr(history_worker.grid_map, 'build_cells', lambda: (cells(), None))
    monkeypatch.setattr(history_worker.history_inputs, 'read_window', lambda *a: pytest.fail('must not read input'))
    calls = []
    monkeypatch.setattr(history_worker.history_jobs, 'fail', lambda *a, **k: calls.append((a, k)) or True)
    result = history_worker.run_once(None, owner='worker', input_root=tmp_path, artifact_root=tmp_path,
                                     model_sha256=MODEL_PIN, schema_sha256=SCHEMA_PIN)
    assert result['status'] == 'failed' and result['error_code'] == 'invalid_input_or_model'
    assert calls[0][1]['retry_seconds'] is None


def test_worker_cli_processes_bounded_jobs_and_stops_when_idle(monkeypatch, tmp_path, capsys):
    from taoyuan_ml.data import database
    @contextmanager
    def connection():
        yield object()
    monkeypatch.setattr(database, 'connect', connection)
    results = iter([{'status': 'published', 'job_id': 'job-1', 'storage_key': 'private/path'},
                    {'status': 'idle'}])
    calls = []
    def once(conn, **kwargs):
        calls.append(kwargs)
        return next(results)
    monkeypatch.setattr(history_worker, 'run_once', once)
    monkeypatch.setattr(sys, 'argv', ['history-worker', '--owner', 'worker-a',
        '--input-root', str(tmp_path/'input'), '--artifact-root', str(tmp_path/'grid'), '--max-jobs', '3', *PIN_ARGS])
    history_worker.main()
    output = capsys.readouterr().out
    assert len(calls) == 2 and calls[0]['owner'] == 'worker-a'
    assert 'published' in output and 'idle' in output and 'private/path' not in output


INVALID = ('failed', 'invalid_input_or_model')
EXHAUSTED = ('failed', 'attempts_exhausted')
PUBLISHED = ('published', None)


@pytest.mark.parametrize('results, expected_calls', [
    # Storage and lease problems stop the run at once.
    ([('failed', 'storage_error'), PUBLISHED], 1),
    ([('retry', 'storage_error'), PUBLISHED], 1),
    ([('lease_lost', None), PUBLISHED], 1),
    ([('superseded_or_lease_lost', None), PUBLISHED], 1),
    # A failure confined to one job does not block the others.
    ([INVALID, PUBLISHED, ('idle', None)], 3),
    ([EXHAUSTED] * 4 + [PUBLISHED, ('idle', None)], 6),
    ([INVALID, INVALID, PUBLISHED, INVALID, INVALID, ('idle', None)], 6),
    # The job limit still applies, and still reports the failure.
    ([INVALID] + [PUBLISHED] * 9, 8),
    # Repeated permanent failures stop before the whole queue is failed.
    ([INVALID] * 9, 3),
    ([INVALID, INVALID, EXHAUSTED, INVALID, PUBLISHED], 4),
])
def test_worker_cli_continues_only_after_isolated_failures(monkeypatch, tmp_path, results, expected_calls):
    from taoyuan_ml.data import database
    @contextmanager
    def connection():
        yield object()
    monkeypatch.setattr(database, 'connect', connection)
    calls = []
    def once(*args, **kwargs):
        status, code = results[len(calls)]
        calls.append(True)
        return {'status': status, 'job_id': 'job-1', **({'error_code': code} if code else {})}
    monkeypatch.setattr(history_worker, 'run_once', once)
    monkeypatch.setattr(sys, 'argv', ['history-worker', '--owner', 'worker-a',
        '--input-root', str(tmp_path/'input'), '--artifact-root', str(tmp_path/'grid'), '--max-jobs', '8', *PIN_ARGS])
    with pytest.raises(SystemExit) as result:
        history_worker.main()
    assert result.value.code == 1 and len(calls) == expected_calls


def test_worker_cli_validates_before_connecting_and_hides_database_details(monkeypatch, tmp_path, capsys):
    from taoyuan_ml.data import database
    @contextmanager
    def connection():
        raise OSError('private database URL')
        yield
    monkeypatch.setattr(database, 'connect', connection)
    args = ['history-worker', '--owner', 'worker-a', '--input-root', str(tmp_path/'input'),
            '--artifact-root', str(tmp_path/'grid'), *PIN_ARGS]
    monkeypatch.setattr(sys, 'argv', args + ['--max-jobs', '101'])
    with pytest.raises(SystemExit) as invalid:
        history_worker.main()
    assert invalid.value.code == 2
    monkeypatch.setattr(sys, 'argv', args)
    with pytest.raises(SystemExit) as failure:
        history_worker.main()
    assert failure.value.code == 1
    assert 'private database URL' not in capsys.readouterr().err


@pytest.mark.skipif(not os.getenv('HISTORY_STAGING_TEST_URL'), reason='isolated PostgreSQL test URL not supplied')
def test_worker_processes_frozen_input_in_temporary_database(tmp_path, station_data, monkeypatch, capsys):
    import psycopg2
    from taoyuan_ml.data import database
    migration = (Path(__file__).resolve().parents[2]/'database/migrate_history_grid_jobs.sql').read_text(encoding='utf-8')
    sql = migration.replace('BEGIN;', '').replace('COMMIT;', '').replace(
        'CREATE TABLE IF NOT EXISTS', 'CREATE TEMP TABLE')
    monkeypatch.setattr(history_worker.settings, 'RUN_ID', 'test-run')
    monkeypatch.setattr(history_worker, 'verify_model_files', lambda *args: None)
    monkeypatch.setattr(history_worker.grid_map, 'build_cells', lambda: (cells(), None))
    monkeypatch.setattr(history_worker.grid_map, 'build_snapshot', lambda time, station_data: snapshot(time, station_data))
    target = datetime(2025, 7, 1, 4, tzinfo=timezone.utc)
    local = pd.Timestamp('2025-07-01 12:00')
    window = station_data[station_data.monitor_date.between(local - pd.Timedelta(hours=24), local)].copy()
    window['source'] = 'moe'
    window['cwa_station_id'] = 'C1'
    sources = {'moe': 'a'*64, 'cwa': 'b'*64}
    input_root, artifact_root = tmp_path/'inputs', tmp_path/'outputs'
    version = history_inputs.freeze_window(input_root, window, target, 'test-run', sources)
    geometry = history_worker.geometry_version(cells())
    with closing(psycopg2.connect(os.environ['HISTORY_STAGING_TEST_URL'], connect_timeout=5)) as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
        conn.commit()
        # A job for another model must not be consumed by this worker.
        history_jobs.enqueue(conn, target + timedelta(hours=1), 'other-run', geometry, 'c'*64)
        job_id, _, _ = history_jobs.enqueue(conn, target, 'test-run', geometry, version)
        @contextmanager
        def use_test_connection():
            yield conn
        monkeypatch.setattr(database, 'connect', use_test_connection)
        monkeypatch.setattr(sys, 'argv', ['history-worker', '--owner', 'worker', '--input-root', str(input_root),
                                        '--artifact-root', str(artifact_root), '--max-jobs', '2', *PIN_ARGS])
        history_worker.main()
        output = capsys.readouterr().out
        assert 'published' in output and 'idle' in output and job_id in output
        with conn.cursor() as cur:
            cur.execute('''SELECT s.storage_key, s.content_sha256 FROM history_grid_target t
                           JOIN history_grid_snapshot s ON s.snapshot_id=t.published_snapshot_id
                           WHERE t.target_time=%s''', (target,))
            key, digest = cur.fetchone()
        saved = history_artifacts.verify_stored(artifact_root, key, digest,
                                                cells(), target, 'test-run', version, geometry)
        assert saved['metadata']['source_versions'] == sources
        assert saved['metadata']['model_sha256'] == MODEL_PIN
        assert saved['metadata']['feature_schema_sha256'] == SCHEMA_PIN
        assert history_worker.run_once(conn, owner='worker', input_root=input_root, artifact_root=artifact_root,
                                       model_sha256=MODEL_PIN, schema_sha256=SCHEMA_PIN) == {'status': 'idle'}


@pytest.mark.parametrize('failure', ['bad_input', 'model_error', 'nonfinite', 'missing_cell', 'storage_error'])
@pytest.mark.skipif(not os.getenv('HISTORY_STAGING_TEST_URL'), reason='isolated PostgreSQL test URL not supplied')
def test_worker_failure_preserves_published_snapshot_and_transient_retry_recovers(tmp_path, monkeypatch, failure):
    import psycopg2
    migration = (Path(__file__).resolve().parents[2]/'database/migrate_history_grid_jobs.sql').read_text(encoding='utf-8')
    sql = migration.replace('BEGIN;', '').replace('COMMIT;', '').replace('CREATE TABLE IF NOT EXISTS', 'CREATE TEMP TABLE')
    monkeypatch.setattr(history_worker.settings, 'RUN_ID', 'test-run')
    monkeypatch.setattr(history_worker, 'verify_model_files', lambda *args: None)
    monkeypatch.setattr(history_worker.grid_map, 'build_cells', lambda: (cells(), None))
    target = datetime(2025, 7, 1, 4, tzinfo=timezone.utc)
    local = pd.Timestamp('2025-07-01 12:00')
    data = pd.DataFrame({'x': [1]})
    geometry = history_worker.geometry_version(cells())
    with closing(psycopg2.connect(os.environ['HISTORY_STAGING_TEST_URL'], connect_timeout=5)) as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
        conn.commit()
        old_job, _, _ = history_jobs.enqueue(conn, target, 'test-run', geometry, 'a'*64)
        old_lease = history_jobs.claim(conn, 'old-worker')
        assert str(old_lease['job_id']) == old_job
        original = history_artifacts.prepare_and_publish(conn, tmp_path, old_lease, 'old-worker', snapshot(local, data), cells())
        old_file = tmp_path.joinpath(*original['storage_key'].split('/'))
        old_bytes = old_file.read_bytes()
        new_job, _, _ = history_jobs.enqueue(conn, target, 'test-run', geometry, 'b'*64)
        def read(*args):
            if failure == 'bad_input':
                raise ValueError('invalid frozen input')
            return data, {'moe': 'c'*64, 'cwa': 'd'*64}
        def build(time, station_data):
            if failure == 'model_error':
                raise ValueError('model failed')
            result = snapshot(time, station_data)
            if failure == 'nonfinite':
                result['features'][0]['properties']['pm25'] = float('nan')
            if failure == 'missing_cell':
                result['features'] = []
            return result
        monkeypatch.setattr(history_worker.history_inputs, 'read_window', read)
        monkeypatch.setattr(history_worker.grid_map, 'build_snapshot', build)
        store = history_artifacts.store_snapshot
        if failure == 'storage_error':
            def interrupted(*args, **kwargs):
                raise OSError('simulated storage interruption')
            monkeypatch.setattr(history_artifacts, 'store_snapshot', interrupted)
        result = history_worker.run_once(conn, owner='new-worker', input_root=tmp_path, artifact_root=tmp_path,
                                         model_sha256=MODEL_PIN, schema_sha256=SCHEMA_PIN, retry_seconds=0)
        assert result['status'] == ('retry' if failure == 'storage_error' else 'failed')
        with conn.cursor() as cur:
            cur.execute('SELECT published_snapshot_id FROM history_grid_target WHERE target_time=%s', (target,))
            assert str(cur.fetchone()[0]) == original['snapshot_id']
            cur.execute('SELECT state FROM history_grid_job WHERE job_id=%s', (new_job,))
            assert cur.fetchone()[0] == ('queued' if failure == 'storage_error' else 'failed')
            cur.execute('SELECT count(*) FROM history_grid_snapshot')
            assert cur.fetchone()[0] == 1
        conn.rollback()
        assert old_file.read_bytes() == old_bytes
        if failure == 'storage_error':
            monkeypatch.setattr(history_artifacts, 'store_snapshot', store)
            retry = history_worker.run_once(conn, owner='retry-worker', input_root=tmp_path, artifact_root=tmp_path,
                                            model_sha256=MODEL_PIN, schema_sha256=SCHEMA_PIN, retry_seconds=0)
            assert retry['status'] == 'published' and retry['snapshot_id'] != original['snapshot_id']
            with conn.cursor() as cur:
                cur.execute('SELECT published_snapshot_id FROM history_grid_target WHERE target_time=%s', (target,))
                assert str(cur.fetchone()[0]) == retry['snapshot_id']
            assert old_file.read_bytes() == old_bytes
