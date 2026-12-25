"""Capture recent official station-hour PM2.5 records for later verification.

Fetches complete local calendar days by default, optionally including the
current partial day. Output is raw evidence, not an automatic import or a
guarantee that the upstream has filled every hour.
"""
import argparse
from datetime import datetime, time, timedelta, timezone
import json
import math
import os
from pathlib import Path
import tempfile
import uuid
from zoneinfo import ZoneInfo

import requests

from taoyuan_ml import settings
from taoyuan_ml.data.moe_api import deduplicate_records, fetch_period

TZ = ZoneInfo('Asia/Taipei')
# Dataset and station identities already used by the training import scripts.
STATIONS = {
    '205': ('17', '桃園'), '206': ('18', '大園'), '207': ('19', '觀音'),
    '208': ('20', '平鎮'), '209': ('21', '龍潭'), '255': ('68', '中壢'),
    '197': ('9', '林口'), '195': ('7', '新莊'), '193': ('5', '土城'),
    '194': ('6', '板橋'), '210': ('22', '湖口'), '212': ('24', '新竹'),
}


def normalize_record(record: dict) -> dict:
    """Preserve the source value and mark unusable values without substituting zero."""
    raw = record.get('concentration')
    try:
        value = float(str(raw).strip())
    except (TypeError, ValueError):
        value = None
    # Match the currently deployed regional training import's accepted range;
    # this is a screening rule, not proof that a measurement is correct.
    if value is not None and (not math.isfinite(value) or not 0 <= value <= 1000):
        value = None
    return {'monitor_date': record['monitordate'], 'raw_value': raw, 'unit': record['itemunit'],
            'value': value, 'quality': 'candidate' if value is not None else 'invalid'}


def capture_period(session, api_key: str, start: datetime, end: datetime, *, latest_allowed: datetime | None = None) -> dict:
    if not api_key:
        raise ValueError('MOE_API_KEY is not configured.')
    if (start.tzinfo is not None or end.tzinfo is not None or start.time() != time.min
            or end.time() != time.min or not 1 <= (end - start).days <= 31):
        raise ValueError('Use local date boundaries with a range of 1 to 31 days.')
    if latest_allowed is not None and (latest_allowed.tzinfo is not None
            or latest_allowed != latest_allowed.replace(minute=0, second=0, microsecond=0)
            or not end - timedelta(days=1) <= latest_allowed < end):
        raise ValueError('Partial-day cutoff must be a whole local hour within the final day.')
    results = []
    for dataset, (station_id, station_name) in STATIONS.items():
        records = fetch_period(session, api_key, dataset, station_id, start, end)
        for record in records:
            if record.get('sitename') != station_name or not record.get('itemunit'):
                raise ValueError(f'AQX_P_{dataset}: station name or unit is missing or unexpected.')
            observed = datetime.fromisoformat(record['monitordate'])
            if observed.tzinfo is not None or observed != observed.replace(minute=0, second=0, microsecond=0):
                raise ValueError(f'AQX_P_{dataset}: observation time is not a local whole hour.')
            if latest_allowed is not None and observed > latest_allowed:
                raise ValueError(f'AQX_P_{dataset}: observation time is after the capture cutoff.')
        cleaned, quality = deduplicate_records(records)
        results.append({'dataset': f'AQX_P_{dataset}', 'station_id': station_id,
                        'station_name': station_name, 'raw_records': records,
                        'records': cleaned, 'normalized': [normalize_record(row) for row in cleaned],
                        'quality': quality})
    if not any(item['raw_records'] for item in results):
        raise ValueError('No station records were returned for the requested period.')
    return {'schema_version': 1, 'captured_at': datetime.now(timezone.utc).isoformat(),
            'timezone': 'Asia/Taipei', 'start_inclusive': start.isoformat(),
            'end_exclusive': end.isoformat(), 'stations': results,
            'window_is_partial': latest_allowed is not None,
            'latest_allowed_local': latest_allowed.isoformat() if latest_allowed is not None else None,
            'missing_station_ids': sorted(item['station_id'] for item in results if not item['raw_records'])}


def save_capture(directory: Path, payload: dict) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    name = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S%fZ}-{uuid.uuid4().hex}.json"
    target = directory / name
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=directory,
                                         suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(payload, stream, ensure_ascii=False, allow_nan=False)
            stream.write('\n')
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--days', type=int, default=5, help='Number of local calendar days, 1–31')
    parser.add_argument('--include-current-day', action='store_true', help='Include today as an explicitly partial day')
    parser.add_argument('--output-dir', type=Path, default=settings.DATA_ROOT / 'raw/moe-hourly/captures')
    args = parser.parse_args()
    now = datetime.now(TZ)
    end = datetime.combine(now.date(), time.min) + (timedelta(days=1) if args.include_current_day else timedelta())
    cutoff = now.replace(tzinfo=None, minute=0, second=0, microsecond=0) if args.include_current_day else None
    try:
        with requests.Session() as session:
            payload = capture_period(session, os.getenv('MOE_API_KEY', ''),
                                     end - timedelta(days=args.days), end, latest_allowed=cutoff)
        path = save_capture(args.output_dir, payload)
    except (OSError, ValueError, RuntimeError, TypeError, KeyError) as error:
        print(f'MOE station-hour capture failed: {type(error).__name__}')
        return 1
    count = sum(len(item['raw_records']) for item in payload['stations'])
    missing = len(payload['missing_station_ids'])
    print(f'MOE station-hour capture saved: {path.name}; records={count}; missing_stations={missing}')
    return 1 if missing else 0


if __name__ == '__main__':
    raise SystemExit(main())
