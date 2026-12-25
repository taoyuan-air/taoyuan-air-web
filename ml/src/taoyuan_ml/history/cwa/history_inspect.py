"""Inspect CWA short-term history metadata; never download or publish observations.

The response schema and retention period must be confirmed with real credentials.
URLs and sensitive fields are removed from the local diagnostic report.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import urllib.parse
import urllib.request

from taoyuan_ml import settings
from taoyuan_ml.history.cwa.realtime_capture import MAX_BYTES, _read_with_retry, save_capture

DATA_ID = 'O-A0001-001'
BASE = 'https://opendata.cwa.gov.tw/historyapi/v1'
SENSITIVE_NAME = re.compile(r'authorization|api.?key|token|secret|password|credential', re.I)
URL_PATTERN = re.compile(r'(?i)(?:https?://|www\.)')
URL_FIELD = re.compile(r'(?i)(?:url|uri|href|link)')


def _redact(value, api_key):
    """Remove complete URLs and credential-like fields, not just query values."""
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if (not isinstance(key, str) or SENSITIVE_NAME.search(key) or URL_PATTERN.search(key)
                    or api_key.lower() in key.lower()):
                continue
            result[key] = '[redacted]' if URL_FIELD.search(key) else _redact(item, api_key)
        return result
    if isinstance(value, list):
        return [_redact(item, api_key) for item in value]
    if isinstance(value, str):
        if (api_key.lower() in value.lower() or URL_PATTERN.search(value)
                or SENSITIVE_NAME.search(value) or re.search(r'(?i)\bCWA-[A-Z0-9-]{8,}', value)):
            return '[redacted]'
        return value
    if value is None or type(value) in (bool, int, float):
        return value
    raise ValueError('Unsupported metadata value.')


def inspect(api_key, *, opener=urllib.request.urlopen):
    """Fetch dataset info and the first metadata page without following its URLs."""
    if not isinstance(api_key, str) or not api_key.strip() or api_key != api_key.strip():
        raise ValueError('A CWA API key is required.')
    outputs = {}
    for endpoint in ('getDataId', 'getMetadata'):
        params = {'Authorization': api_key}
        if endpoint == 'getMetadata':
            params.update({'format': 'JSON', 'limit': '100', 'offset': '0'})
        request = urllib.request.Request(f'{BASE}/{endpoint}/{DATA_ID}?{urllib.parse.urlencode(params)}',
                                         headers={'Accept': 'application/json'})
        raw = _read_with_retry(request, opener)
        if len(raw) > MAX_BYTES:
            raise ValueError('CWA history metadata response is too large.')
        try:
            body = json.loads(raw.decode('utf-8-sig'), parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
        except (UnicodeError, ValueError):
            raise ValueError('CWA history metadata is not valid JSON.') from None
        if not isinstance(body, dict) or ('success' in body and str(body['success']).lower() != 'true'):
            raise ValueError('CWA history metadata request did not succeed.')
        outputs[endpoint] = {'raw_sha256': hashlib.sha256(raw).hexdigest(),
                             'raw_bytes': len(raw), 'redacted_response': _redact(body, api_key)}
    return {'schema_version': 1, 'data_id': DATA_ID, 'captured_at': datetime.now(timezone.utc).isoformat(),
            'metadata_scope': 'first_page_only', 'status': 'diagnostic_unverified', 'responses': outputs}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, default=settings.DATA_ROOT / 'raw/cwa-history/diagnostics')
    args = parser.parse_args()
    try:
        result = inspect(os.getenv('CWA_API_KEY', ''))
        destination = save_capture(args.output_dir, result)
        print(f'CWA history metadata diagnostic saved: {destination.name}; first page only; not observations')
    except Exception as error:
        # Exceptions and source URLs can contain authorization or private details.
        print(f'CWA history metadata inspection failed: {type(error).__name__}')
        raise SystemExit(1) from None
