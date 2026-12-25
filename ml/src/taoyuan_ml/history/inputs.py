"""Freeze a PM2.5 observation window as a content-addressed input bundle.

Source version identifiers are supplied by the caller. This module verifies the
bundle's consistency and bytes; it cannot authenticate or approve those sources.
"""
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from taoyuan_ml.settings import VARIABLES
from taoyuan_ml.history.validation import check_digest, check_name, check_target

TAIPEI = ZoneInfo('Asia/Taipei')
NUMERIC = ('latitude', 'longitude', 'pm25', 'temperature', 'humidity', 'wind_speed', 'wind_u', 'wind_v', 'pressure')
REQUIRED = ('source', 'station_id', 'cwa_station_id', 'monitor_date', *NUMERIC)


def _serialize(frame: pd.DataFrame, target: datetime, run_id: str, sources: dict[str, str]) -> bytes:
    target, run_id = check_target(target), check_name(run_id)
    if not isinstance(sources, dict) or not sources:
        raise ValueError('Source version identifiers are required.')
    source_versions = {check_name(name): check_digest(value) for name, value in sources.items()}
    if not isinstance(frame, pd.DataFrame) or frame.empty or not set(REQUIRED).issubset(frame.columns):
        raise ValueError('Observation window is empty or is missing required fields.')
    frame = frame[list(REQUIRED)].copy()
    try:
        frame['monitor_date'] = pd.to_datetime(frame['monitor_date'], errors='raise')
        tz = frame['monitor_date'].dt.tz
    except (TypeError, ValueError, AttributeError):
        raise ValueError('Observation timestamps must be local timezone-naive hours.') from None
    if frame['monitor_date'].isna().any() or tz is not None:
        raise ValueError('Observation timestamps must be local timezone-naive hours.')
    local = pd.Timestamp(target.astimezone(TAIPEI).replace(tzinfo=None))
    earliest = local - pd.Timedelta(hours=max([6, *VARIABLES['pm25']['lag_hours']]))
    if (not frame['monitor_date'].between(earliest, local).all()
            or not (frame['monitor_date'] == frame['monitor_date'].dt.floor('h')).all()):
        raise ValueError('Observations fall outside the requested whole-hour window.')
    if frame.duplicated(['station_id', 'monitor_date']).any():
        raise ValueError('Observation station and hour pairs must be unique.')
    for field in ('station_id', 'cwa_station_id'):
        if any(not isinstance(value, str) or not value.strip() for value in frame[field]):
            raise ValueError('Observation station IDs must be nonempty strings.')
    if not frame['source'].isin(['moe', 'tydep']).all() or not set(frame['source']).issubset(source_versions) or 'cwa' not in source_versions:
        raise ValueError('Observation sources do not match source version identifiers.')

    for column in NUMERIC:
        raw = frame[column]
        if raw.map(lambda value: isinstance(value, (bool, np.bool_))).any():
            raise ValueError('Boolean values are not numeric observations.')
        converted = pd.to_numeric(raw, errors='coerce')
        if (raw.notna() & converted.isna()).any():
            raise ValueError('Observation contains a non-numeric value.')
        present = converted.dropna()
        if not present.map(math.isfinite).all():
            raise ValueError('Observation contains a non-finite value.')
        if column in ('latitude', 'longitude', 'pm25') and converted.isna().any():
            raise ValueError('Observation coordinates and PM2.5 must be present.')
        if column == 'pm25' and (present < 0).any():
            raise ValueError('PM2.5 observations must be non-negative.')
        frame[column] = converted
    if not frame['latitude'].between(-90, 90).all() or not frame['longitude'].between(-180, 180).all():
        raise ValueError('Observation coordinates are outside geographic bounds.')
    for _, group in frame.groupby('station_id', sort=False):
        if group['source'].nunique() != 1 or group['cwa_station_id'].nunique() != 1:
            raise ValueError('Station source or weather mapping changed within the observation window.')
        if any(group[column].max() - group[column].min() > 1e-5 for column in ('latitude', 'longitude')):
            raise ValueError('Station coordinates changed within the observation window.')
    rows = []
    for _, row in frame.sort_values(['monitor_date', 'station_id', 'source']).iterrows():
        item = {key: row[key] for key in ('source', 'station_id', 'cwa_station_id')}
        item['monitor_date'] = row['monitor_date'].isoformat()
        for key in NUMERIC:
            item[key] = None if pd.isna(row[key]) else float(row[key])
        rows.append(item)
    payload = {'schema_version': 1, 'timezone': 'Asia/Taipei', 'target_time': target.isoformat(),
               'run_id': run_id, 'sources': source_versions, 'records': rows}
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')


def freeze_window(root: Path, frame: pd.DataFrame, target: datetime, run_id: str,
                  sources: dict[str, str]) -> str:
    """Persist a deterministic bundle, return its SHA-256 input version."""
    target, run_id = check_target(target), check_name(run_id)
    data = _serialize(frame, target, run_id, sources)
    digest = hashlib.sha256(data).hexdigest()
    root = Path(root).resolve()
    parent = root / run_id / f'{target:%Y%m%dT%H%M%SZ}'
    # Resolve existing ancestors before creating anything: a run directory may
    # already be a symlink to a location outside the trusted storage root.
    if not parent.resolve().is_relative_to(root):
        raise ValueError('Input directory escapes the storage root.')
    parent.mkdir(parents=True, exist_ok=True)
    if not parent.resolve().is_relative_to(root):
        raise ValueError('Input directory escapes the storage root.')
    destination = parent / f'{digest}.json'
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='wb', dir=parent, suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, destination)
        except FileExistsError:
            if destination.is_symlink() or not destination.is_file() or hashlib.sha256(destination.read_bytes()).hexdigest() != digest:
                raise ValueError('Existing input bundle does not match its hash.') from None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return digest


def read_window(root: Path, target: datetime, run_id: str, version: str) -> tuple[pd.DataFrame, dict[str, str]]:
    """Verify and read the exact version; never silently fall back to live data."""
    target, run_id, version = check_target(target), check_name(run_id), check_digest(version)
    root = Path(root).resolve()
    path = root / run_id / f'{target:%Y%m%dT%H%M%SZ}' / f'{version}.json'
    if path.is_symlink() or not path.resolve().is_relative_to(root) or not path.is_file():
        raise ValueError('Input bundle is missing or outside the storage root.')
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != version:
        raise ValueError('Input bundle content hash mismatch.')
    try:
        payload = json.loads(data)
        if payload['schema_version'] != 1 or payload['timezone'] != 'Asia/Taipei':
            raise ValueError('Unsupported input bundle schema.')
        if payload['target_time'] != target.isoformat() or payload['run_id'] != run_id:
            raise ValueError('Input bundle target or model differs from the job.')
        frame = pd.DataFrame(payload['records'])
        if _serialize(frame, target, run_id, payload['sources']) != data:
            raise ValueError('Input bundle is not canonical.')
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError('Input bundle format is invalid.') from exc
    frame['monitor_date'] = pd.to_datetime(frame['monitor_date'])
    return frame, payload['sources']
