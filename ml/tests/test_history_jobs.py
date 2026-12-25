from contextlib import closing
from datetime import datetime, timezone
import os
from pathlib import Path

import pytest

from taoyuan_ml.history import jobs, validation


@pytest.mark.parametrize('value', ['../grid.geojson', '/grid.geojson', 'a/../b.geojson',
                                   'a//b.geojson', 'grid.json'])
def test_rejects_unsafe_snapshot_keys(value):
    with pytest.raises(ValueError, match='storage key'):
        validation.check_key(value)


def test_target_must_be_a_timezone_aware_whole_hour():
    with pytest.raises(ValueError, match='timezone-aware'):
        validation.check_target(datetime(2026, 12, 20, 12))
    with pytest.raises(ValueError, match='whole hour'):
        validation.check_target(datetime(2026, 12, 20, 12, 30, tzinfo=timezone.utc))


@pytest.mark.parametrize('value', [-1, True, 1.5])
def test_enqueue_rejects_invalid_expected_generation(value):
    with pytest.raises(ValueError, match='Expected generation'):
        jobs.enqueue(None, datetime(2026, 12, 20, tzinfo=timezone.utc), 'model', 'geometry',
                     'a'*64, expected_generation=value)


@pytest.mark.parametrize('value', [0, 21, True, 1.5])
def test_claim_rejects_invalid_attempt_limit(value):
    with pytest.raises(ValueError, match='attempt'):
        jobs.claim(None, 'worker', max_attempts=value)


@pytest.mark.skipif(not os.getenv('HISTORY_STAGING_TEST_URL'), reason='isolated PostgreSQL test URL not supplied')
def test_expired_leases_stop_at_limit_without_changing_published_snapshot():
    import psycopg2
    migration = (Path(__file__).resolve().parents[2]/'database/migrate_history_grid_jobs.sql').read_text(encoding='utf-8')
    sql = migration.replace('BEGIN;', '').replace('COMMIT;', '').replace(
        'CREATE TABLE IF NOT EXISTS', 'CREATE TEMP TABLE')
    with closing(psycopg2.connect(os.environ['HISTORY_STAGING_TEST_URL'], connect_timeout=5)) as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
        conn.commit()
        target = datetime(2026, 12, 20, 4, tzinfo=timezone.utc)
        previous, _, _ = jobs.enqueue(conn, target, 'model-v1', 'geometry-v1', 'a'*64)
        lease = jobs.claim(conn, 'previous', max_attempts=2)
        digest = 'd'*64
        key = f'model-v1/{target:%Y%m%dT%H%M%SZ}/{digest}.geojson'
        published = jobs.publish_verified(conn, previous, 'previous', lease['lease_token'], key, digest,
            target_time=target, model_version='model-v1', geometry_version='geometry-v1', input_version='a'*64)
        assert published is not None
        new_job, _, _ = jobs.enqueue(conn, target, 'model-v1', 'geometry-v1', 'b'*64)
        first = jobs.claim(conn, 'worker-a', max_attempts=2)
        assert first['attempt'] == 1
        assert jobs.claim(conn, 'worker-b', max_attempts=2) is None
        with conn.cursor() as cur:
            cur.execute("UPDATE history_grid_job SET lease_until=clock_timestamp()-interval '1 second' WHERE job_id=%s", (new_job,))
        conn.commit()
        second = jobs.claim(conn, 'worker-b', max_attempts=2)
        assert second['attempt'] == 2 and second['lease_token'] == 2
        assert jobs.claim(conn, 'worker-c', max_attempts=2) is None
        with conn.cursor() as cur:
            cur.execute("UPDATE history_grid_job SET lease_until=clock_timestamp()-interval '1 second' WHERE job_id=%s", (new_job,))
        conn.commit()
        exhausted = jobs.claim(conn, 'worker-c', max_attempts=2)
        assert exhausted['state'] == 'failed' and exhausted['attempt'] == 2
        assert jobs.claim(conn, 'worker-d', max_attempts=2) is None
        with conn.cursor() as cur:
            cur.execute('SELECT state, error_code, lease_owner, lease_until FROM history_grid_job WHERE job_id=%s', (new_job,))
            assert cur.fetchone() == ('failed', 'attempts_exhausted', None, None)
            cur.execute('SELECT published_snapshot_id FROM history_grid_target WHERE target_time=%s', (target,))
            assert str(cur.fetchone()[0]) == published


@pytest.mark.skipif(not os.getenv('HISTORY_STAGING_TEST_URL'), reason='isolated PostgreSQL test URL not supplied')
def test_leases_generations_and_atomic_publication_in_temporary_tables(tmp_path):
    import psycopg2
    migration = (Path(__file__).resolve().parents[2]/'database/migrate_history_grid_jobs.sql').read_text(encoding='utf-8')
    sql = migration.replace('BEGIN;', '').replace('COMMIT;', '').replace(
        'CREATE TABLE IF NOT EXISTS', 'CREATE TEMP TABLE')
    with closing(psycopg2.connect(os.environ['HISTORY_STAGING_TEST_URL'], connect_timeout=5)) as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
        conn.commit()
        target = datetime(2026, 12, 20, 4, tzinfo=timezone.utc)
        assert jobs.current_generation(conn, target) == 0
        def publish(job_id, owner, token, digest, input_version):
            key = f'model-v1/{target:%Y%m%dT%H%M%SZ}/{digest}.geojson'
            return jobs.publish_verified(conn, job_id, owner, token, key, digest, target_time=target,
                                         model_version='model-v1', geometry_version='geometry-v1',
                                         input_version=input_version)
        job1, gen1, created = jobs.enqueue(conn, target, 'model-v1', 'geometry-v1', 'a'*64, expected_generation=0)
        assert (gen1, created) == (1, True)
        assert jobs.current_generation(conn, target) == 1
        assert jobs.enqueue(conn, target, 'model-v1', 'geometry-v1', 'a'*64, expected_generation=0) == (job1, 1, False)
        with pytest.raises(ValueError, match='generation changed'):
            jobs.enqueue(conn, target, 'model-v1', 'geometry-v1', 'd'*64, expected_generation=0)
        with conn.cursor() as cur:
            cur.execute('SELECT desired_generation FROM history_grid_target WHERE target_time=%s', (target,))
            assert cur.fetchone()[0] == 1
        conn.rollback()
        first = jobs.claim(conn, 'worker-a', lease_seconds=60)
        assert str(first['job_id']) == job1 and first['lease_token'] == 1
        with conn.cursor() as cur:
            cur.execute("UPDATE history_grid_job SET lease_until=clock_timestamp()-interval '1 second' WHERE job_id=%s", (job1,))
        conn.commit()
        second = jobs.claim(conn, 'worker-b', lease_seconds=60)
        assert str(second['job_id']) == job1 and second['lease_token'] == 2
        assert publish(job1, 'worker-a', 1, '1'*64, 'a'*64) is None
        job2, gen2, _ = jobs.enqueue(conn, target, 'model-v1', 'geometry-v1', 'b'*64, expected_generation=1)
        assert gen2 == 2
        assert jobs.current_generation(conn, target) == 2
        with pytest.raises(ValueError, match='superseded'):
            jobs.enqueue(conn, target, 'model-v1', 'geometry-v1', 'a'*64)
        with conn.cursor() as cur:
            cur.execute('SELECT desired_generation FROM history_grid_target WHERE target_time=%s', (target,))
            assert cur.fetchone()[0] == 2
        conn.rollback()
        assert publish(job1, 'worker-b', 2, '1'*64, 'a'*64) is None
        latest = jobs.claim(conn, 'worker-c', lease_seconds=60)
        assert str(latest['job_id']) == job2
        assert jobs.fail(conn, job2, 'worker-c', latest['lease_token'], 'source_unavailable', retry_seconds=0)
        latest = jobs.claim(conn, 'worker-d', lease_seconds=60)
        assert publish(job2, 'worker-d', latest['lease_token'], '2'*64, 'a'*64) is None
        snapshot = publish(job2, 'worker-d', latest['lease_token'], '2'*64, 'b'*64)
        assert snapshot is not None
        job3, gen3, _ = jobs.enqueue(conn, target, 'model-v1', 'geometry-v1', 'c'*64)
        lease3 = jobs.claim(conn, 'worker-e', lease_seconds=60)
        # An object-key collision must roll back without changing the existing pointer.
        with pytest.raises(psycopg2.errors.UniqueViolation):
            publish(job3, 'worker-e', lease3['lease_token'], '2'*64, 'c'*64)
        with conn.cursor() as cur:
            cur.execute('SELECT desired_generation, published_snapshot_id FROM history_grid_target WHERE target_time=%s', (target,))
            generation, pointer = cur.fetchone()
            assert generation == gen3 == 3 and str(pointer) == snapshot
            cur.execute('SELECT count(*) FROM history_grid_snapshot')
            assert cur.fetchone()[0] == 1
            cur.execute('SELECT state FROM history_grid_job WHERE job_id=%s', (job3,))
            assert cur.fetchone()[0] == 'processing'
        from taoyuan_ml.history.artifacts import prepare_and_publish
        cells = [{'type': 'Feature', 'id': 'a', 'properties': {'cell_id': 'a'},
                  'geometry': {'type': 'Point', 'coordinates': [121., 25.]}}]
        snapshot_data = {'type': 'FeatureCollection', 'features': [
            {'type': 'Feature', 'id': 'a', 'geometry': cells[0]['geometry'],
             'properties': {'cell_id': 'a', 'pm25': 10., 'nearest_station_km': 1., 'confidence_level': 'low'}}],
            'metadata': {'schema_version': 1, 'timestamp': '2026-12-20T12:00:00', 'run_id': 'model-v1',
                         'timezone': 'Asia/Taipei', 'unit': 'µg/m³', 'aggregation': 'hourly',
                         'method': 'xgboost', 'cell_size_m': 3000, 'grid_crs': 'EPSG:3826'}}
        conn.rollback()  # close the read-only transaction before the helper owns one
        published = prepare_and_publish(conn, tmp_path, lease3, 'worker-e', snapshot_data, cells)
        assert published is not None
        assert tmp_path.joinpath(*published['storage_key'].split('/')).is_file()
        with conn.cursor() as cur:
            cur.execute('SELECT published_snapshot_id FROM history_grid_target WHERE target_time=%s', (target,))
            assert str(cur.fetchone()[0]) == published['snapshot_id']
