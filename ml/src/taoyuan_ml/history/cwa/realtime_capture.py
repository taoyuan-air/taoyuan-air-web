"""Capture CWA source evidence for a model's weather stations without publishing it."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from taoyuan_ml import settings
from taoyuan_ml.data.datasets import read_dataset
from taoyuan_ml.data.recent_observations import mapping_from_dataset

URL = 'https://opendata.cwa.gov.tw/api/v1/rest/datastore/O-A0001-001'
MAX_BYTES = 25 * 1024 * 1024
FIELDS = ('AirTemperature', 'RelativeHumidity', 'AirPressure', 'WindSpeed', 'WindDirection')
RETRYABLE_HTTP = frozenset({429, 500, 502, 503, 504})
MAX_ATTEMPTS = 3
MAX_RETRY_WAIT_SECONDS = 30


def _read_with_retry(request, opener):
    """Read a bounded response; transport errors never expose the request URL."""
    for attempt in range(MAX_ATTEMPTS):
        delay = 2 ** attempt
        try:
            with opener(request, timeout=30) as response:
                return response.read(MAX_BYTES + 1)
        except urllib.error.HTTPError as error:
            status = error.code
            header = error.headers.get('Retry-After') if error.headers else None
            if error.fp is not None:
                error.close()
            if status not in RETRYABLE_HTTP or attempt + 1 == MAX_ATTEMPTS:
                raise RuntimeError(f'CWA request returned HTTP {status}.') from None
            if header is not None:
                if not (isinstance(header, str) and header.isascii() and header.isdigit() and len(header) <= 4):
                    raise RuntimeError(f'CWA request returned HTTP {status}.') from None
                delay = int(header)
                if delay > MAX_RETRY_WAIT_SECONDS:
                    raise RuntimeError(f'CWA request returned HTTP {status}.') from None
        except (urllib.error.URLError, TimeoutError, OSError):
            if attempt + 1 == MAX_ATTEMPTS:
                raise RuntimeError('CWA request failed after retries.') from None
        time.sleep(delay)


def field_status(field: str, value) -> str:
    """Diagnostic screening only; a candidate is not an approved observation."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return 'missing'
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return 'invalid'
    try:
        number = float(value)
    except ValueError:
        return 'invalid'
    if not math.isfinite(number) or number <= -90:
        return 'invalid'
    if ((field == 'WindDirection' and not 0 <= number <= 360)
            or (field == 'WindSpeed' and number < 0)
            or (field == 'RelativeHumidity' and not 0 <= number <= 100)
            or (field == 'AirPressure' and number <= 0)):
        return 'invalid'
    return 'candidate'


def capture(api_key: str, required_ids: set[str], *, opener=urllib.request.urlopen) -> dict:
    """Preserve exact upstream bytes; a station's presence does not prove its quality."""
    if not api_key or not required_ids or any(not isinstance(s, str) or not s.strip() for s in required_ids):
        raise ValueError('A CWA key and nonempty model station IDs are required.')
    query = urllib.parse.urlencode({'Authorization': api_key, 'format': 'JSON'})
    req = urllib.request.Request(f'{URL}?{query}', headers={'Accept': 'application/json'})
    raw = _read_with_retry(req, opener)
    if len(raw) > MAX_BYTES:
        raise ValueError('CWA response is too large.')
    if api_key.encode('utf-8') in raw:
        raise ValueError('CWA response unexpectedly contains the credential.')
    raw_text = raw.decode('utf-8-sig')
    body = json.loads(raw_text)
    if not isinstance(body, dict) or str(body.get('success')).lower() != 'true':
        raise ValueError('CWA did not report a successful response.')
    records = body.get('records')
    stations = records.get('Station') if isinstance(records, dict) else None
    if not isinstance(stations, list) or not stations:
        raise ValueError('CWA returned no station list.')
    found, fields = {}, {}
    for station in stations:
        if not isinstance(station, dict):
            raise ValueError('Invalid station record.')
        station_id = station.get('StationId') or station.get('StationID')
        if station_id not in required_ids:
            continue
        if station_id in found:
            raise ValueError('Duplicate required CWA station.')
        obs = station.get('ObsTime')
        raw_time = obs.get('DateTime') if isinstance(obs, dict) else None
        try:
            observed = datetime.fromisoformat(raw_time)
        except (TypeError, ValueError):
            raise ValueError('Required station has an invalid observation time.') from None
        if observed.tzinfo is None or observed.utcoffset() is None:
            raise ValueError('CWA observation time must include an offset.')
        found[station_id] = raw_time
        elements = station.get('WeatherElement')
        elements = elements if isinstance(elements, dict) else {}
        fields[station_id] = {field: field_status(field, elements.get(field)) for field in FIELDS}
    if not found:
        raise ValueError('No model weather stations are present in the response.')
    return {'schema_version': 1, 'source': 'CWA O-A0001-001', 'run_id': settings.RUN_ID,
            'dataset_id': settings.DATASET_ID, 'captured_at': datetime.now(timezone.utc).isoformat(),
            'required_station_ids': sorted(required_ids), 'station_times': dict(sorted(found.items())),
            'field_status': dict(sorted(fields.items())),
            'missing_station_ids': sorted(required_ids - set(found)),
            'raw_sha256': hashlib.sha256(raw).hexdigest(),
            # Hex preserves the exact bytes, including a possible UTF-8 BOM.
            'raw_response_hex': raw.hex()}


def save_capture(directory: Path, value: dict) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S%fZ}-{uuid.uuid4().hex}.json"
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=directory, suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(value, stream, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return destination


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, default=settings.DATA_ROOT / 'raw/cwa-realtime/captures')
    args = parser.parse_args()
    try:
        mapping = mapping_from_dataset(read_dataset('pm25'))
        result = capture(os.getenv('CWA_API_KEY', ''), set(mapping.cwa_station_id))
        destination = save_capture(args.output_dir, result)
    except Exception as error:
        # URLs, transport exceptions, and provider responses can contain credentials.
        print(f'CWA model capture failed: {type(error).__name__}')
        raise SystemExit(1) from None
    issues = sum(status != 'candidate' for fields in result.get('field_status', {}).values() for status in fields.values())
    print(f"CWA capture saved: {destination.name}; stations={len(result['station_times'])}; "
          f"missing={len(result['missing_station_ids'])}; screened_fields={issues}")
    if result['missing_station_ids']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
