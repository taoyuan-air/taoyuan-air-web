"""Stage CWA evidence in isolation; never approve observations or publish grids."""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path

from psycopg2.extras import Json

from taoyuan_ml import settings
from taoyuan_ml.data.database import connect
from taoyuan_ml.data.datasets import read_dataset
from taoyuan_ml.data.recent_observations import mapping_from_dataset
from taoyuan_ml.history.cwa.realtime_capture import FIELDS, MAX_BYTES, field_status

MAX_CAPTURE_BYTES = MAX_BYTES * 2 + 1024 * 1024
SCREENING_VERSION = 'cwa-basic-v1'


def _json_bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')


def _invalid_constant(_value):
    raise ValueError('Non-finite JSON values are not supported.')


def parse_capture(content: bytes, required_ids: set[str]) -> tuple[dict, list[dict]]:
    """Rebuild station identity, times and quality flags from the archived upstream bytes."""
    if not isinstance(content, bytes) or len(content) > MAX_CAPTURE_BYTES:
        raise ValueError('Capture is invalid or too large.')
    if not required_ids or any(not isinstance(s, str) or not s.strip() for s in required_ids):
        raise ValueError('Model weather station IDs are required.')
    payload = json.loads(content, parse_constant=_invalid_constant)
    if (not isinstance(payload, dict) or payload.get('schema_version') != 1
            or payload.get('source') != 'CWA O-A0001-001'
            or payload.get('run_id') != settings.RUN_ID or payload.get('dataset_id') != settings.DATASET_ID):
        raise ValueError('Capture source or model identity is invalid.')
    ids = payload.get('required_station_ids')
    if not isinstance(ids, list) or ids != sorted(required_ids):
        raise ValueError('Capture station list differs from the verified dataset.')
    captured_at = datetime.fromisoformat(payload['captured_at'])
    if captured_at.tzinfo is None or captured_at.utcoffset() is None:
        raise ValueError('Capture time must include a timezone.')
    raw_hex = payload.get('raw_response_hex')
    if not isinstance(raw_hex, str) or len(raw_hex) > MAX_BYTES * 2:
        raise ValueError('Raw response is invalid or too large.')
    raw = bytes.fromhex(raw_hex)
    if hashlib.sha256(raw).hexdigest() != payload.get('raw_sha256'):
        raise ValueError('Raw response digest mismatch.')
    body = json.loads(raw.decode('utf-8-sig'), parse_constant=_invalid_constant)
    if not isinstance(body, dict) or str(body.get('success')).lower() != 'true':
        raise ValueError('CWA response was not successful.')
    records = body.get('records')
    stations = records.get('Station') if isinstance(records, dict) else None
    if not isinstance(stations, list) or not stations:
        raise ValueError('CWA response has no stations.')
    found, revisions = set(), []
    for station in stations:
        if not isinstance(station, dict):
            raise ValueError('Invalid station record.')
        sid = station.get('StationId') or station.get('StationID')
        if not isinstance(sid, str):
            raise ValueError('Invalid station identifier.')
        if sid not in required_ids:
            continue
        if sid in found:
            raise ValueError('Duplicate required station.')
        found.add(sid)
        obs = station.get('ObsTime')
        source_time = obs.get('DateTime') if isinstance(obs, dict) else None
        observed_at = datetime.fromisoformat(source_time)
        if observed_at.tzinfo is None or observed_at.utcoffset() is None:
            raise ValueError('Observation time must include a timezone.')
        elements = station.get('WeatherElement')
        elements = elements if isinstance(elements, dict) else {}
        revision = hashlib.sha256(_json_bytes({'source': 'CWA O-A0001-001', 'station': station,
                                               'screening_version': SCREENING_VERSION})).hexdigest()
        revisions.append({'revision_sha256': revision, 'station_id': sid, 'observed_at': observed_at,
                          'source_time': source_time, 'raw_station': station,
                          'field_status': {field: field_status(field, elements.get(field)) for field in FIELDS}})
    if not found:
        raise ValueError('No required weather stations are present.')
    return {'captured_at': captured_at, 'raw_sha256': payload['raw_sha256'],
            'missing_station_ids': sorted(required_ids - found)}, revisions


def stage_capture(conn, content: bytes, filename: str, required_ids: set[str]) -> tuple[bool, int]:
    meta, revisions = parse_capture(content, required_ids)
    capture_sha256 = hashlib.sha256(content).hexdigest()
    with conn:
        with conn.cursor() as cursor:
            cursor.execute('''INSERT INTO cwa_model_capture_batch
                (capture_sha256, raw_sha256, run_id, dataset_id, captured_at, filename, missing_station_ids)
                VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING capture_sha256''',
                (capture_sha256, meta['raw_sha256'], settings.RUN_ID, settings.DATASET_ID,
                 meta['captured_at'], Path(filename).name, Json(meta['missing_station_ids'])))
            if cursor.fetchone() is None:
                return False, 0
            for row in revisions:
                cursor.execute('''INSERT INTO cwa_model_station_revision
                    (revision_sha256, station_id, observed_at, source_time, screening_version, field_status, raw_station)
                    VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING''',
                    (row['revision_sha256'], row['station_id'], row['observed_at'], row['source_time'],
                     SCREENING_VERSION, Json(row['field_status']), Json(row['raw_station'])))
                cursor.execute('''INSERT INTO cwa_model_capture_revision (capture_sha256, revision_sha256)
                                  VALUES (%s,%s)''', (capture_sha256, row['revision_sha256']))
    return True, len(revisions)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--capture', type=Path)
    source.add_argument('--directory', type=Path)
    args = parser.parse_args()
    try:
        mapping = mapping_from_dataset(read_dataset('pm25'))
        required_ids = set(mapping.cwa_station_id)
        directory = args.directory or settings.DATA_ROOT / 'raw/cwa-realtime/captures'
        paths = [args.capture] if args.capture else sorted(directory.glob('*.json'))
        if not paths:
            raise ValueError('No capture files found.')
        failed = 0
        with connect() as conn:
            for path in paths:
                try:
                    with path.open('rb') as stream:
                        content = stream.read(MAX_CAPTURE_BYTES + 1)
                    inserted, count = stage_capture(conn, content, path.name, required_ids)
                    print(f'CWA staging {path.name}: {"new" if inserted else "already staged"}; revisions={count}')
                except Exception as error:
                    failed += 1
                    print(f'CWA staging failed: {type(error).__name__}')
        if failed:
            raise SystemExit(1)
    except SystemExit:
        raise
    except Exception as error:
        print(f'CWA staging failed: {type(error).__name__}')
        raise SystemExit(1) from None


if __name__ == '__main__':
    main()
