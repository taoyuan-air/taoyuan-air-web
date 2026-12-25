"""Snapshot API contract tests, isolated from databases and real observations."""
import hashlib
import importlib
import json
import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv('DATABASE_URL', 'postgresql+asyncpg://test:test@localhost/test')
    monkeypatch.setenv('SECRET_KEY', 'local-test-only-secret')
    module = importlib.import_module('backend.app.routers.ml_history_snapshots')
    monkeypatch.setattr(module.settings, 'ML_HISTORY_SNAPSHOT_ENABLED', True)
    monkeypatch.setattr(module.settings, 'ML_HISTORY_STORAGE_ROOT', str(tmp_path))
    now = datetime(2026, 5, 1, 16, 59, 59, tzinfo=timezone.utc)
    monkeypatch.setattr(module, '_now', lambda: now)
    app = FastAPI()
    app.include_router(module.router, prefix='/api')
    async def db():
        yield object()
    app.dependency_overrides[module.get_db] = db
    return module, TestClient(app), tmp_path, now


def test_catalog_72_slots_across_day_and_latest_outside_window(api, monkeypatch):
    module, client, _, now = api
    end = now.replace(minute=0, second=0, microsecond=0)
    sid = uuid4()
    async def query(_db, sql, _params):
        assert 'SELECT MAX(t2.target_time)' in sql
        return [{'target_time': end - timedelta(hours=90), 'snapshot_id': sid,
                 'published_model': module.settings.ML_HISTORY_RUN_ID,
                 'desired_state': 'completed', 'desired_model': module.settings.ML_HISTORY_RUN_ID}]
    monkeypatch.setattr(module, '_query', query)
    response = client.get('/api/ml/history/snapshots/catalog')
    data = response.json()
    assert response.headers['cache-control'] == 'no-store'
    assert len(data['slots']) == 72
    assert data['slots'][0]['time'] == '2026-04-29T01:00:00+08:00'
    assert data['slots'][-1] == {'time': '2026-05-02T00:00:00+08:00', 'status': 'waiting_for_input', 'snapshot_id': None}
    assert data['dates'] == {}
    assert data['latest_snapshot_id'] == str(sid)
    assert data['latest_ready'] == '2026-04-28T06:00:00+08:00'


def test_grid_verifies_pointer_hash_and_time(api, monkeypatch):
    module, client, root, now = api
    target = now.replace(minute=0, second=0, microsecond=0)
    sid, input_version = uuid4(), 'a' * 64
    value = {'type': 'FeatureCollection', 'features': [{'type': 'Feature'}], 'metadata': {
        'timestamp': '2026-05-02T00:00:00', 'timezone': 'Asia/Taipei',
        'run_id': module.settings.ML_HISTORY_RUN_ID, 'input_version': input_version,
        'geometry_version': 'v1'}}
    payload = json.dumps(value).encode()
    digest = hashlib.sha256(payload).hexdigest()
    key = f'{module.settings.ML_HISTORY_RUN_ID}/{target:%Y%m%dT%H%M%SZ}/{digest}.geojson'
    path = root.joinpath(*key.split('/'))
    path.parent.mkdir(parents=True)
    path.write_bytes(payload)
    row = {'snapshot_id': sid, 'storage_key': key, 'content_sha256': digest,
           'input_version': input_version, 'geometry_version': 'v1'}
    async def query(_db, _sql, _params):
        return [row]
    monkeypatch.setattr(module, '_query', query)
    url = '/api/ml/history/snapshots/grid'
    params = {'time': '2026-05-02T00:00', 'snapshot_id': str(sid)}
    response = client.get(url, params=params)
    assert response.status_code == 200 and response.content == payload
    assert response.headers['cache-control'] == 'no-store'
    assert response.headers['x-snapshot-id'] == str(sid)
    assert client.get(url, params={**params, 'snapshot_id': str(uuid4())}).status_code == 409
    assert client.get(url, params={'time': '2026-05-02T01:00'}).status_code == 404
    assert client.get(url, params={'time': '2026-02-31T00:00'}).status_code == 422
    path.write_bytes(b'corrupt')
    assert client.get(url, params=params).status_code == 503


def test_catalog_uses_one_query_and_reports_latest_revision_consistently(api, monkeypatch):
    module, client, _, now = api
    target = now.replace(minute=0, second=0, microsecond=0)
    revisions = [uuid4(), uuid4()]
    calls = []
    async def query(_db, _sql, _params):
        sid = revisions[len(calls)]
        calls.append(sid)
        return [{'target_time': target, 'snapshot_id': sid, 'published_model': module.settings.ML_HISTORY_RUN_ID,
                 'desired_state': 'completed', 'desired_model': module.settings.ML_HISTORY_RUN_ID}]
    monkeypatch.setattr(module, '_query', query)
    for sid in revisions:
        response = client.get('/api/ml/history/snapshots/catalog')
        data = response.json()
        assert response.headers['cache-control'] == 'no-store'
        assert data['latest_snapshot_id'] == data['slots'][-1]['snapshot_id'] == str(sid)
        assert data['latest_ready'] == data['slots'][-1]['time']
    assert calls == revisions


def test_disabled_and_missing(api, monkeypatch):
    module, client, _, _ = api
    monkeypatch.setattr(module.settings, 'ML_HISTORY_SNAPSHOT_ENABLED', False)
    assert client.get('/api/ml/history/snapshots/catalog').status_code == 503
    monkeypatch.setattr(module.settings, 'ML_HISTORY_SNAPSHOT_ENABLED', True)
    async def empty(*_args):
        return []
    monkeypatch.setattr(module, '_query', empty)
    data = client.get('/api/ml/history/snapshots/catalog').json()
    assert data['dates'] == {} and data['latest_ready'] is None
    assert all(slot['status'] == 'waiting_for_input' for slot in data['slots'])
    assert client.get('/api/ml/history/snapshots/grid', params={'time': '2026-05-02T00:00'}).status_code == 404


def test_database_error_returns_safe_service_error(api):
    from sqlalchemy.exc import SQLAlchemyError
    module, client, _, _ = api
    class BrokenSession:
        async def execute(self, *_args):
            raise SQLAlchemyError('private backend details')
    async def broken_db():
        yield BrokenSession()
    client.app.dependency_overrides[module.get_db] = broken_db
    response = client.get('/api/ml/history/snapshots/catalog')
    assert response.status_code == 503
    assert 'private backend details' not in response.text


def test_catalog_ignores_other_model_and_reports_jobs(api, monkeypatch):
    module, client, _, now = api
    end = now.replace(minute=0, second=0, microsecond=0)
    model = module.settings.ML_HISTORY_RUN_ID
    async def query(_db, sql, _params):
        return [
            {'target_time': end, 'snapshot_id': uuid4(), 'published_model': 'other',
             'desired_state': 'processing', 'desired_model': model},
            {'target_time': end - timedelta(hours=1), 'snapshot_id': None, 'published_model': None,
             'desired_state': 'failed', 'desired_model': model},
            {'target_time': end - timedelta(hours=2), 'snapshot_id': None, 'published_model': None,
             'desired_state': 'failed', 'desired_model': 'other'},
        ]
    monkeypatch.setattr(module, '_query', query)
    data = client.get('/api/ml/history/snapshots/catalog').json()
    assert [slot['status'] for slot in data['slots'][-3:]] == ['waiting_for_input', 'failed', 'processing']
    assert data['dates'] == {}


@pytest.mark.skipif(not os.getenv('HISTORY_STAGING_TEST_URL'), reason='isolated PostgreSQL test URL not supplied')
def test_snapshot_queries_with_postgres_temporary_tables(api):
    """Exercise real SQL and publication pointers without touching persistent tables."""
    import asyncio
    from fastapi import HTTPException
    from fastapi.responses import Response
    from sqlalchemy import text
    from sqlalchemy.engine import make_url
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    module, _, root, now = api
    model = module.settings.ML_HISTORY_RUN_ID
    target = now.replace(minute=0, second=0, microsecond=0)
    sid, job_id = uuid4(), uuid4()
    input_version = 'a' * 64
    payload = json.dumps({'type': 'FeatureCollection', 'features': [{'type': 'Feature'}], 'metadata': {
        'timestamp': '2026-05-02T00:00:00', 'timezone': 'Asia/Taipei', 'run_id': model,
        'input_version': input_version, 'geometry_version': 'v1'}}).encode()
    digest = hashlib.sha256(payload).hexdigest()
    key = f'{model}/{target:%Y%m%dT%H%M%SZ}/{digest}.geojson'
    path = root.joinpath(*key.split('/'))
    path.parent.mkdir(parents=True)
    path.write_bytes(payload)

    async def exercise():
        url = make_url(os.environ['HISTORY_STAGING_TEST_URL']).set(drivername='postgresql+asyncpg')
        engine = create_async_engine(url)
        try:
            async with engine.connect() as connection:
                for statement in (
                    'CREATE TEMP TABLE history_grid_target (target_time timestamptz PRIMARY KEY, desired_generation bigint, published_snapshot_id uuid)',
                    'CREATE TEMP TABLE history_grid_job (job_id uuid PRIMARY KEY, target_time timestamptz, generation bigint, model_version text, geometry_version text, input_version char(64), state text)',
                    'CREATE TEMP TABLE history_grid_snapshot (snapshot_id uuid PRIMARY KEY, job_id uuid, storage_key text, content_sha256 char(64))',
                ):
                    await connection.execute(text(statement))
                await connection.execute(text('INSERT INTO history_grid_target VALUES (:target, 1, :sid)'), {'target': target, 'sid': sid})
                await connection.execute(text("INSERT INTO history_grid_job VALUES (:job, :target, 1, :model, 'v1', :input, 'completed')"),
                                         {'job': job_id, 'target': target, 'model': model, 'input': input_version})
                await connection.execute(text('INSERT INTO history_grid_snapshot VALUES (:sid, :job, :key, :digest)'),
                                         {'sid': sid, 'job': job_id, 'key': key, 'digest': digest})
                await connection.commit()
                async with AsyncSession(bind=connection) as db:
                    catalog = await module.catalog(Response(), db)
                    assert catalog['latest_snapshot_id'] == str(sid)
                    assert catalog['slots'][-1]['snapshot_id'] == str(sid)
                    response = await module.grid('2026-05-02T00:00', sid, db)
                    assert response.body == payload
                    new_job, new_sid = uuid4(), uuid4()
                    await db.execute(text("INSERT INTO history_grid_job VALUES (:job, :target, 2, :model, 'v1', :input, 'completed')"),
                                     {'job': new_job, 'target': target, 'model': model, 'input': input_version})
                    await db.execute(text('INSERT INTO history_grid_snapshot VALUES (:sid, :job, :key, :digest)'),
                                     {'sid': new_sid, 'job': new_job, 'key': key, 'digest': digest})
                    await db.execute(text('UPDATE history_grid_target SET desired_generation=2, published_snapshot_id=:sid WHERE target_time=:target'),
                                     {'sid': new_sid, 'target': target})
                    await db.commit()
                    revised = await module.catalog(Response(), db)
                    assert revised['latest_snapshot_id'] == revised['slots'][-1]['snapshot_id'] == str(new_sid)
                    with pytest.raises(HTTPException) as stale:
                        await module.grid('2026-05-02T00:00', sid, db)
                    assert stale.value.status_code == 409
                    with pytest.raises(HTTPException) as conflict:
                        await module.grid('2026-05-02T00:00', uuid4(), db)
                    assert conflict.value.status_code == 409
        finally:
            await engine.dispose()
    asyncio.run(exercise())
