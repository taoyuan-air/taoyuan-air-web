"""Capture official MOE AQI responses without treating publication time as observation time.

The saved payload is an audit record, not a verified hourly model input. It must
not be imported into moe_hourly_data until the source time semantics are confirmed.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
import uuid

import requests

from taoyuan_ml import settings
from taoyuan_ml.data.moe_api import get_with_retry

URL = 'https://data.moenv.gov.tw/api/v2/aqx_p_432'
PAGE_SIZE = 1000
MAX_PAGES = 100


def fetch_records(session, api_key: str) -> list[dict]:
    if not api_key:
        raise ValueError('MOE_API_KEY is not configured.')
    records = []
    seen_pages = set()
    expected_total = None
    for page in range(MAX_PAGES):
        response = get_with_retry(session, URL, params={'api_key': api_key, 'format': 'json',
                                  'limit': PAGE_SIZE, 'offset': page * PAGE_SIZE}, timeout=30)
        if response.status_code != 200:
            raise RuntimeError(f'MOE request returned HTTP {response.status_code}.')
        try:
            body = response.json()
        except ValueError:
            raise ValueError('MOE response is not valid JSON.') from None
        if api_key in json.dumps(body, ensure_ascii=False):
            raise ValueError('MOE response unexpectedly contains the credential.')
        if not isinstance(body, dict) or not isinstance(body.get('records'), list):
            raise ValueError('MOE response has no records list.')
        items = body['records']
        if len(items) > PAGE_SIZE or any(not isinstance(item, dict) for item in items):
            raise ValueError('MOE returned an invalid page.')
        if any(not item.get('siteid') or not item.get('sitename') or not item.get('publishtime')
               or 'pm2.5' not in item for item in items):
            raise ValueError('MOE records are missing required source fields.')
        if body.get('total') is not None:
            try:
                total = int(body['total'])
            except (ValueError, TypeError):
                raise ValueError('MOE response has an invalid total.') from None
            if total < 0 or (expected_total is not None and total != expected_total):
                raise ValueError('MOE response total changed while paging.')
            expected_total = total
        if items:
            page_key = json.dumps(items, sort_keys=True, ensure_ascii=False)
            if page_key in seen_pages:
                raise ValueError('MOE repeated a page; pagination may have failed.')
            seen_pages.add(page_key)
        records.extend(items)
        if expected_total is not None and len(records) > expected_total:
            raise ValueError('MOE returned more records than its stated total.')
        if len(items) < PAGE_SIZE:
            if expected_total is not None and len(records) != expected_total:
                raise ValueError('MOE returned an incomplete set of pages.')
            if not records:
                raise ValueError('MOE returned no observations.')
            return records
    raise ValueError('MOE pagination exceeded the configured limit.')


def save_capture(directory: Path, records: list[dict]) -> Path:
    """Write a complete immutable capture; no credentials or request URL are stored."""
    if not records:
        raise ValueError('Cannot save an empty capture.')
    directory.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    target = directory / f'{now:%Y%m%dT%H%M%S%fZ}-{uuid.uuid4().hex}.json'
    payload = {'dataset': 'AQX_P_432', 'captured_at': now.isoformat(),
               'source': URL, 'records': records}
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
    parser.add_argument('--output-dir', type=Path, default=settings.DATA_ROOT / 'raw/moe-realtime/captures')
    args = parser.parse_args()
    try:
        with requests.Session() as session:
            records = fetch_records(session, os.getenv('MOE_API_KEY', ''))
        path = save_capture(args.output_dir, records)
    except (OSError, ValueError, RuntimeError) as error:
        print(f'MOE capture failed: {type(error).__name__}')
        return 1
    print(f'MOE capture saved: {path.name}; records={len(records)}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
