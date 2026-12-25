"""Stage a verified-format MOE capture without writing production observations."""
import argparse
from collections import defaultdict
from datetime import datetime, time, timedelta
import hashlib
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg2
from psycopg2.extras import Json

from taoyuan_ml.history.moe.hourly_capture import STATIONS, normalize_record

ALLOWED_UNITS = {'ug/m3', 'µg/m3', 'μg/m3', 'µg/m³', 'μg/m³'}


def _json_bytes(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'),
                      allow_nan=False).encode('utf-8')


def parse_capture(content: bytes) -> tuple[dict, list[dict]]:
    """Revalidate raw records; never trust a capture's precomputed quality fields."""
    payload = json.loads(content)
    if not isinstance(payload, dict) or payload.get('schema_version') != 1 or payload.get('timezone') != 'Asia/Taipei':
        raise ValueError('Unsupported capture format or timezone.')
    captured = datetime.fromisoformat(payload['captured_at'])
    start = datetime.fromisoformat(payload['start_inclusive'])
    end = datetime.fromisoformat(payload['end_exclusive'])
    if (captured.tzinfo is None or start.tzinfo is not None or end.tzinfo is not None
            or start.time() != time.min or end.time() != time.min or not 1 <= (end-start).days <= 31):
        raise ValueError('Invalid capture time or date window.')
    captured_local = captured.astimezone(ZoneInfo('Asia/Taipei')).replace(tzinfo=None)
    partial = payload.get('window_is_partial', False)
    if type(partial) is not bool:
        raise ValueError('Invalid partial-day flag.')
    cutoff = None
    if partial:
        cutoff = datetime.fromisoformat(payload['latest_allowed_local'])
        if (cutoff.tzinfo is not None or cutoff != cutoff.replace(minute=0, second=0, microsecond=0)
                or not end - timedelta(days=1) <= cutoff < end or cutoff > captured_local):
            raise ValueError('Invalid partial-day capture cutoff.')
    elif end > datetime.combine(captured_local.date(), time.min):
        raise ValueError('Complete-day capture extends beyond its capture date.')
    stations = payload['stations']
    if not isinstance(stations, list) or len(stations) != len(STATIONS):
        raise ValueError('Capture does not contain the complete station list.')
    seen = set()
    groups = defaultdict(list)
    for entry in stations:
        dataset = entry['dataset']
        dataset_id = dataset.removeprefix('AQX_P_')
        if dataset != f'AQX_P_{dataset_id}' or dataset_id not in STATIONS or dataset_id in seen:
            raise ValueError('Unknown or duplicate station dataset.')
        seen.add(dataset_id)
        station_id, station_name = STATIONS[dataset_id]
        if entry['station_id'] != station_id or entry['station_name'] != station_name or not isinstance(entry['raw_records'], list):
            raise ValueError('Capture station identity is invalid.')
        for record in entry['raw_records']:
            if (not isinstance(record, dict) or str(record.get('siteid')) != station_id
                    or record.get('sitename') != station_name or record.get('itemengname') != 'PM2.5'):
                raise ValueError('Raw observation identity is invalid.')
            unit = record.get('itemunit')
            if not isinstance(unit, str) or unit.strip() not in ALLOWED_UNITS:
                raise ValueError('Raw observation unit is unsupported.')
            observed = datetime.fromisoformat(record['monitordate'])
            if (observed.tzinfo is not None or observed != observed.replace(minute=0, second=0, microsecond=0)
                    or not start <= observed < end or (cutoff is not None and observed > cutoff)):
                raise ValueError('Raw observation time is outside the capture window.')
            raw = record.get('concentration')
            if raw is not None and not isinstance(raw, (str, int, float)):
                raise ValueError('Raw observation value must be a scalar.')
            normalized = normalize_record(record)
            revision = hashlib.sha256(_json_bytes({'dataset': dataset, 'record': record})).hexdigest()
            groups[(dataset, station_id, observed)].append({
                'revision_sha256': revision, 'dataset': dataset, 'station_id': station_id,
                'monitor_local': observed, 'raw_value': None if raw is None else str(raw),
                'unit': unit.strip(), 'candidate_value': normalized['value'],
                'value_quality': normalized['quality'], 'raw_record': record,
            })
    if not groups:
        raise ValueError('Capture has no station observations.')
    revisions = []
    for items in groups.values():
        conflict = len({(item['raw_value'], item['unit']) for item in items}) > 1
        unique = {item['revision_sha256']: item for item in items}
        revisions.extend({**item, 'conflict': conflict} for item in unique.values())
    return {'captured_at': captured, 'start_local': start, 'end_local': end}, revisions


def stage_capture(conn, content: bytes, filename: str) -> tuple[bool, int]:
    """Idempotently stage one complete capture in a single transaction."""
    metadata, revisions = parse_capture(content)
    digest = hashlib.sha256(content).hexdigest()
    with conn:
        with conn.cursor() as cursor:
            cursor.execute('''INSERT INTO moe_hourly_capture_batch
                (capture_sha256, captured_at, start_local, end_local, filename)
                VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING capture_sha256''',
                (digest, metadata['captured_at'], metadata['start_local'], metadata['end_local'], Path(filename).name))
            if cursor.fetchone() is None:
                return False, 0
            for row in revisions:
                cursor.execute('''INSERT INTO moe_hourly_observation_revision
                    (revision_sha256, dataset, station_id, monitor_local, raw_value, unit,
                     candidate_value, value_quality, raw_record)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING''',
                    (row['revision_sha256'], row['dataset'], row['station_id'], row['monitor_local'],
                     row['raw_value'], row['unit'], row['candidate_value'], row['value_quality'], Json(row['raw_record'])))
                cursor.execute('''INSERT INTO moe_hourly_capture_revision
                    (capture_sha256, revision_sha256, conflict) VALUES (%s,%s,%s)''',
                    (digest, row['revision_sha256'], row['conflict']))
    return True, len(revisions)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--capture', type=Path, help='One capture JSON')
    source.add_argument('--directory', type=Path, help='Retry every capture in this directory')
    args = parser.parse_args()
    from taoyuan_ml.data.database import connect
    try:
        paths = [args.capture] if args.capture else sorted(args.directory.glob('*.json'))
        if not paths:
            raise ValueError('No capture files found.')
        failed = 0
        with connect() as conn:
            for path in paths:
                try:
                    inserted, count = stage_capture(conn, path.read_bytes(), path.name)
                    print(f'Staging {path.name}: {"new" if inserted else "already staged"}; revisions={count}')
                except (OSError, ValueError, KeyError, TypeError, psycopg2.Error) as error:
                    failed += 1
                    print(f'Staging {path.name} failed: {type(error).__name__}')
    except (OSError, ValueError, KeyError, TypeError, psycopg2.Error) as error:
        print(f'Staging failed: {type(error).__name__}')
        return 1
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
