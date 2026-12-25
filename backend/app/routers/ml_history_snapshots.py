"""Read only published, immutable history snapshots; never generate on GET."""
import asyncio
import hashlib
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..database import get_db

router = APIRouter(prefix='/ml/history/snapshots', tags=['ml-history'])
logger = logging.getLogger(__name__)
TAIPEI = ZoneInfo('Asia/Taipei')
ROOT = Path(__file__).resolve().parents[3]
LEGEND = [{'color': c, 'range': r} for c, r in (
    ('#00a65a', '0–12.4'), ('#ffff00', '12.5–30.4'),
    ('#ff7e00', '30.5–50.4'), ('#ff0000', '50.5–125.4'),
    ('#8f3f97', '125.5–225.4'), ('#7e0023', '225.5–325.4'),
    ('#000000', '325.5+'))]


def _enabled():
    if not settings.ML_HISTORY_SNAPSHOT_ENABLED:
        raise HTTPException(503, '快照查詢尚未啟用。')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,99}', settings.ML_HISTORY_RUN_ID):
        raise HTTPException(503, '快照模型設定無效。')


def _now():
    return datetime.now(timezone.utc)


def _local(value):
    return value.astimezone(TAIPEI).isoformat()


async def _query(db, statement, params):
    try:
        return (await db.execute(text(statement), params)).mappings().all()
    except SQLAlchemyError as error:
        # Driver errors can contain connection details or statement parameters.
        logger.warning('History snapshot database query failed (%s)', type(error).__name__)
        raise HTTPException(503, '網格資料服務尚未準備完成。') from None


@router.get('/catalog')
async def catalog(response: Response, db: AsyncSession = Depends(get_db)):
    _enabled()
    response.headers['Cache-Control'] = 'no-store'
    now = _now()
    end = now.replace(minute=0, second=0, microsecond=0)
    start = end - timedelta(hours=71)
    params = {'start': start, 'end': end, 'model': settings.ML_HISTORY_RUN_ID}
    rows = await _query(db, """
        SELECT t.target_time, s.snapshot_id, p.model_version AS published_model,
               j.state AS desired_state, j.model_version AS desired_model
        FROM history_grid_target t
        LEFT JOIN history_grid_snapshot s ON s.snapshot_id = t.published_snapshot_id
        LEFT JOIN history_grid_job p ON p.job_id = s.job_id AND p.target_time = t.target_time
        LEFT JOIN history_grid_job j ON j.target_time = t.target_time AND j.generation = t.desired_generation
        WHERE t.target_time BETWEEN :start AND :end OR t.target_time = (
            SELECT MAX(t2.target_time)
            FROM history_grid_target t2
            JOIN history_grid_snapshot s2 ON s2.snapshot_id = t2.published_snapshot_id
            JOIN history_grid_job p2 ON p2.job_id = s2.job_id AND p2.target_time = t2.target_time
            WHERE t2.target_time <= :end AND p2.model_version = :model
        )
    """, params)
    by_time = {row['target_time']: row for row in rows}
    published = [row for row in rows if row['published_model'] == params['model'] and row['snapshot_id']]
    latest = max(published, key=lambda row: row['target_time'], default=None)
    slots, dates = [], {}
    for i in range(72):
        target = start + timedelta(hours=i)
        row = by_time.get(target)
        snapshot_id = None
        state = 'waiting_for_input'
        if row and row['published_model'] == params['model'] and row['snapshot_id']:
            state, snapshot_id = 'ready', str(row['snapshot_id'])
            local = target.astimezone(TAIPEI)
            dates.setdefault(local.strftime('%Y-%m-%d'), []).append(local.strftime('%H:00'))
        elif row and row['desired_model'] == params['model']:
            state = {'queued': 'processing', 'processing': 'processing', 'failed': 'failed'}.get(
                row['desired_state'], 'waiting_for_input')
        slots.append({'time': _local(target), 'status': state, 'snapshot_id': snapshot_id})
    return {'schema_version': 1, 'run_id': params['model'], 'timezone': 'Asia/Taipei',
            'cell_size_m': 3000, 'method': 'xgboost', 'aggregation': 'hourly',
            'server_time': _local(now), 'slots': slots, 'dates': dates, 'legend': LEGEND,
            'latest_ready': _local(latest['target_time']) if latest else None,
            'latest_snapshot_id': str(latest['snapshot_id']) if latest else None}


def _read_artifact(row, target):
    digest = row['content_sha256'].strip()
    if not re.fullmatch(r'[0-9a-f]{64}', digest):
        raise ValueError('Invalid digest')
    expected = f"{settings.ML_HISTORY_RUN_ID}/{target:%Y%m%dT%H%M%SZ}/{digest}.geojson"
    if row['storage_key'] != expected:
        raise ValueError('Invalid storage key')
    root = Path(settings.ML_HISTORY_STORAGE_ROOT or
                (Path(settings.ML_DATA_ROOT or ROOT / 'data') / 'exports/ml/history-snapshots')).resolve()
    path = root.joinpath(*expected.split('/'))
    if path.is_symlink() or not path.resolve().is_relative_to(root):
        raise ValueError('Invalid storage path')
    with path.open('rb') as stream:
        data = stream.read(32 * 1024 * 1024 + 1)
    if len(data) > 32 * 1024 * 1024 or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError('Invalid artifact contents')
    def invalid_constant(_):
        raise ValueError('Invalid JSON number')
    value = json.loads(data, parse_constant=invalid_constant)
    metadata = value['metadata']
    local = target.astimezone(TAIPEI).replace(tzinfo=None)
    if (value.get('type') != 'FeatureCollection' or not isinstance(value.get('features'), list)
            or not value['features'] or datetime.fromisoformat(metadata['timestamp']) != local
            or metadata.get('timezone') != 'Asia/Taipei'
            or metadata.get('run_id') != settings.ML_HISTORY_RUN_ID
            or metadata.get('input_version') != row['input_version'].strip()
            or metadata.get('geometry_version') != row['geometry_version']):
        raise ValueError('Artifact metadata mismatch')
    return data, digest


@router.get('/grid')
async def grid(time: str = Query(..., pattern=r'^\d{4}-\d{2}-\d{2}T\d{2}:00$'),
               snapshot_id: UUID | None = None, db: AsyncSession = Depends(get_db)):
    _enabled()
    try:
        target = datetime.strptime(time, '%Y-%m-%dT%H:%M').replace(tzinfo=TAIPEI).astimezone(timezone.utc)
    except ValueError:
        raise HTTPException(422, '時間格式無效。') from None
    if target > _now().replace(minute=0, second=0, microsecond=0):
        raise HTTPException(404, '此時間尚無發布網格。')
    rows = await _query(db, """
        SELECT s.snapshot_id, s.storage_key, s.content_sha256, p.geometry_version, p.input_version
        FROM history_grid_target t
        JOIN history_grid_snapshot s ON s.snapshot_id = t.published_snapshot_id
        JOIN history_grid_job p ON p.job_id = s.job_id AND p.target_time = t.target_time
        WHERE t.target_time = :target AND p.model_version = :model
    """, {'target': target, 'model': settings.ML_HISTORY_RUN_ID})
    if not rows:
        raise HTTPException(404, '此時間尚無發布網格。')
    row = rows[0]
    if snapshot_id is not None and snapshot_id != row['snapshot_id']:
        raise HTTPException(409, '網格版本已更新，請重新取得目錄。')
    try:
        data, digest = await asyncio.to_thread(_read_artifact, row, target)
    except (OSError, ValueError, TypeError, KeyError, UnicodeError):
        logger.warning('Published history snapshot failed verification')
        raise HTTPException(503, '已發布網格暫時無法讀取。') from None
    return Response(data, media_type='application/geo+json', headers={
        'Cache-Control': 'no-store', 'ETag': f'"{digest}"', 'X-Snapshot-ID': str(row['snapshot_id'])})
