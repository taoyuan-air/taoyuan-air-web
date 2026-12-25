"""Stage captured CWA historical XML revisions without publishing observations."""
import argparse
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET

from psycopg2.extras import Json

from taoyuan_ml import settings
from taoyuan_ml.data.database import connect
from taoyuan_ml.data.datasets import read_dataset
from taoyuan_ml.data.recent_observations import mapping_from_dataset
from taoyuan_ml.history.cwa.history_capture import DATA_ID, MAX_BYTES, _aware, parse_xml
from taoyuan_ml.history.cwa.realtime_stage import _json_bytes

MAX_CAPTURE_BYTES = MAX_BYTES * 2 + 1024 * 1024
SCREENING_VERSION = 'cwa-history-xml-v1'


def parse_capture(content, required_ids):
    if not isinstance(content, bytes) or len(content) > MAX_CAPTURE_BYTES:
        raise ValueError('Historical capture is invalid or too large.')
    if not isinstance(required_ids, set) or not required_ids:
        raise ValueError('Model weather station IDs are required.')
    payload = json.loads(content, parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
    if (not isinstance(payload, dict) or payload.get('schema_version') != 1
            or payload.get('source') != 'CWA O-A0001-001 history XML'
            or payload.get('run_id') != settings.RUN_ID or payload.get('dataset_id') != settings.DATASET_ID
            or payload.get('required_station_ids') != sorted(required_ids)):
        raise ValueError('Historical capture identity differs from the model.')
    captured_at = _aware(payload.get('captured_at'))
    product_time, updated_at = _aware(payload.get('product_time')), _aware(payload.get('updated_at'))
    if product_time.minute or product_time.second or product_time.microsecond or product_time > captured_at:
        raise ValueError('Historical product time is invalid.')
    raw_hex = payload.get('raw_response_hex')
    if not isinstance(raw_hex, str) or len(raw_hex) > MAX_BYTES * 2:
        raise ValueError('Historical XML is invalid or too large.')
    raw = bytes.fromhex(raw_hex)
    if hashlib.sha256(raw).hexdigest() != payload.get('raw_sha256'):
        raise ValueError('Historical XML digest mismatch.')
    found, statuses = parse_xml(raw, required_ids)
    root = ET.fromstring(raw)
    local = lambda item: item.tag.rsplit('}', 1)[-1]
    dataset = next(item for item in root if local(item) == 'dataset')
    revisions = []
    for station in dataset:
        if local(station) != 'Station':
            continue
        sid = next((item.text for item in station if local(item) == 'StationId'), None)
        if sid not in found:
            continue
        # Full provider XML is retained in the immutable capture file. This
        # station fragment is a normalized XML representation for auditing.
        station_data = {'format': 'xml', 'xml': ET.tostring(station, encoding='unicode')}
        digest = hashlib.sha256(_json_bytes({'source': DATA_ID, 'station': station_data,
                                             'screening_version': SCREENING_VERSION})).hexdigest()
        revisions.append({'revision_sha256': digest, 'station_id': sid,
                          'observed_at': _aware(found[sid]), 'source_time': found[sid],
                          'field_status': statuses[sid], 'raw_station': station_data})
    return {'captured_at': captured_at, 'product_time': product_time, 'updated_at': updated_at,
            'raw_sha256': payload['raw_sha256'], 'missing_station_ids': sorted(required_ids - set(found))}, revisions


def stage_capture(conn, content, filename, required_ids):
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--capture', type=Path)
    source.add_argument('--directory', type=Path)
    args = parser.parse_args()
    try:
        mapping = mapping_from_dataset(read_dataset('pm25'))
        required_ids = set(mapping.cwa_station_id)
        directory = args.directory or settings.DATA_ROOT / 'raw/cwa-history/captures'
        paths = [args.capture] if args.capture else sorted(directory.glob('*.json'))
        if not paths:
            raise ValueError('No historical capture files found.')
        failed = 0
        with connect() as conn:
            for path in paths:
                try:
                    with path.open('rb') as stream:
                        content = stream.read(MAX_CAPTURE_BYTES + 1)
                    inserted, count = stage_capture(conn, content, path.name, required_ids)
                    print(f'CWA history staging: {"new" if inserted else "already staged"}; revisions={count}')
                except Exception as error:
                    failed += 1
                    print(f'CWA history staging failed: {type(error).__name__}')
        if failed:
            raise SystemExit(1)
    except SystemExit:
        raise
    except Exception as error:
        print(f'CWA history staging failed: {type(error).__name__}')
        raise SystemExit(1) from None
