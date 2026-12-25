"""Capture CWA short-term historical XML as isolated evidence, not observations."""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from taoyuan_ml import settings
from taoyuan_ml.data.datasets import read_dataset
from taoyuan_ml.data.recent_observations import mapping_from_dataset
from taoyuan_ml.history.cwa.realtime_capture import FIELDS, MAX_BYTES, _read_with_retry, field_status

DATA_ID = 'O-A0001-001'
BASE = 'https://opendata.cwa.gov.tw/historyapi/v1'
MAX_PRODUCT_FAILURES = 3
PATH_PATTERN = re.compile(r'^/historyapi/v1/getData/O-A0001-001/[0-9/]+$')


class SafeHistoryRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        original = urllib.parse.urlsplit(req.full_url)
        target = urllib.parse.urlsplit(newurl)
        if (code not in (301, 302, 303, 307, 308) or original.hostname != 'opendata.cwa.gov.tw'
                or not PATH_PATTERN.fullmatch(original.path) or target.scheme != 'https'
                or target.hostname != 'cwaopendata.s3.ap-northeast-1.amazonaws.com'
                or target.port not in (None, 443) or target.username or target.password or target.fragment or target.query
                or not re.fullmatch(r'/history/Observation/[A-Za-z0-9._/-]+', target.path)
                or any(part in ('.', '..') for part in target.path.split('/'))):
            raise ValueError('CWA history redirect is not allowed.')
        # Create a fresh request: never forward the provider authorization or
        # headers from the original URL to the redirected host.
        return urllib.request.Request(newurl, headers={'Accept': 'application/xml'})


def _aware(value):
    try:
        result = datetime.fromisoformat(value)
        if result.tzinfo is None or result.utcoffset() is None:
            raise ValueError()
        return result
    except (TypeError, ValueError):
        raise ValueError('CWA history time must include a valid offset.') from None


def metadata(api_key, *, opener):
    params = urllib.parse.urlencode({'Authorization': api_key, 'format': 'JSON', 'limit': 100, 'offset': 0})
    request = urllib.request.Request(f'{BASE}/getMetadata/{DATA_ID}?{params}')
    raw = _read_with_retry(request, opener)
    if len(raw) > MAX_BYTES:
        raise ValueError('CWA history metadata is too large.')
    try:
        data = json.loads(raw.decode('utf-8-sig'))['dataset']
        if str(data['success']).lower() != 'true' or data['result']['resource_id'] != DATA_ID:
            raise ValueError()
        entries = data['resources']['resource']['data']['time']
    except (KeyError, TypeError, ValueError, UnicodeError):
        raise ValueError('CWA history metadata format or status is invalid.') from None
    if isinstance(entries, dict):
        entries = [entries]
    if not isinstance(entries, list) or len(entries) >= 100:
        raise ValueError('CWA history metadata requires pagination or has invalid entries.')
    output, seen = [], set()
    for entry in entries:
        try:
            product_time, updated = _aware(entry['DateTime']), _aware(entry['UpdateTime'])
            url = entry['ProductURL']
            parts = urllib.parse.urlsplit(url)
            query = urllib.parse.parse_qs(parts.query, keep_blank_values=True, strict_parsing=True)
            port = parts.port
        except (KeyError, TypeError, ValueError):
            raise ValueError('CWA history entry is invalid.') from None
        if (parts.scheme != 'https' or parts.hostname != 'opendata.cwa.gov.tw' or port not in (None, 443)
                or parts.username or parts.password or parts.fragment or not PATH_PATTERN.fullmatch(parts.path)
                or query != {'Authorization': [api_key]}):
            raise ValueError('CWA history download URL is not allowed.')
        instant = product_time.astimezone(timezone.utc)
        if instant.minute or instant.second or instant.microsecond or instant in seen:
            raise ValueError('CWA history product times must be unique whole hours.')
        seen.add(instant)
        output.append({'time': product_time, 'updated': updated, 'url': url})
    return sorted(output, key=lambda row: row['time'])


def parse_xml(raw, required_ids):
    if not isinstance(raw, bytes) or not raw or len(raw) > MAX_BYTES or re.search(br'<!\s*(?:DOCTYPE|ENTITY)', raw, re.I):
        raise ValueError('CWA historical XML is invalid or too large.')
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        raise ValueError('CWA historical XML is malformed.') from None
    def local(element): return element.tag.rsplit('}', 1)[-1]
    def child(element, name):
        matches = [item for item in element if local(item) == name]
        if len(matches) != 1:
            raise ValueError('CWA historical XML field is missing or duplicated.')
        return matches[0]
    if local(root) != 'cwaopendata' or child(root, 'dataid').text != DATA_ID:
        raise ValueError('CWA historical XML dataset identity is invalid.')
    dataset = child(root, 'dataset')
    found, statuses = {}, {}
    for station in dataset:
        if local(station) != 'Station':
            continue
        sid = child(station, 'StationId').text
        if sid not in required_ids:
            continue
        if sid in found:
            raise ValueError('Duplicate required CWA station.')
        raw_time = child(child(station, 'ObsTime'), 'DateTime').text
        _aware(raw_time)
        elements = child(station, 'WeatherElement')
        values = {}
        for field in FIELDS:
            matches = [item for item in elements if local(item) == field]
            if len(matches) > 1:
                raise ValueError('Duplicate CWA weather element.')
            values[field] = field_status(field, matches[0].text if matches else None)
        found[sid], statuses[sid] = raw_time, values
    if not found:
        raise ValueError('No required CWA weather stations found.')
    return found, statuses


def save_evidence(directory, raw, entry, required_ids, found, statuses):
    digest = hashlib.sha256(raw).hexdigest()
    payload = {'schema_version': 1, 'source': 'CWA O-A0001-001 history XML',
        'run_id': settings.RUN_ID, 'dataset_id': settings.DATASET_ID,
        'captured_at': datetime.now(timezone.utc).isoformat(),
        'product_time': entry['time'].isoformat(), 'updated_at': entry['updated'].isoformat(),
        'required_station_ids': sorted(required_ids), 'station_times': dict(sorted(found.items())),
        'field_status': dict(sorted(statuses.items())), 'missing_station_ids': sorted(required_ids - set(found)),
        'raw_sha256': digest, 'raw_response_hex': raw.hex()}
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    # Evidence records the model run, so another run must not reuse this file.
    destination = directory / f'{settings.RUN_ID}-{digest}.json'
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=directory, suffix='.tmp', delete=False) as stream:
            temp = Path(stream.name)
            json.dump(payload, stream, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temp, destination)
            return True
        except FileExistsError:
            if destination.is_symlink() or not destination.is_file():
                raise ValueError('Existing history capture is invalid.') from None
            existing = json.loads(destination.read_text(encoding='utf-8'))
            if (existing.get('source') != payload['source'] or existing.get('run_id') != settings.RUN_ID
                    or existing.get('dataset_id') != settings.DATASET_ID
                    or existing.get('required_station_ids') != sorted(required_ids)
                    or existing.get('product_time') != payload['product_time']
                    or existing.get('raw_sha256') != digest
                    or hashlib.sha256(bytes.fromhex(existing.get('raw_response_hex', ''))).hexdigest() != digest):
                raise ValueError('Existing history capture does not match its content.') from None
            return False
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def capture(api_key, required_ids, directory, *, max_files=24, opener=None, now=None):
    if not isinstance(api_key, str) or not api_key.strip() or api_key != api_key.strip():
        raise ValueError('A CWA API key is required.')
    if not isinstance(required_ids, set) or not required_ids or any(not isinstance(s, str) or not s.strip() for s in required_ids):
        raise ValueError('Model station IDs are required.')
    if type(max_files) is not int or not 1 <= max_files <= 99:
        raise ValueError('Invalid capture file limit.')
    opener = opener or urllib.request.build_opener(SafeHistoryRedirect()).open
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('Capture time must include an offset.')
    entries = [entry for entry in metadata(api_key, opener=opener)
               if now - timedelta(hours=72) <= entry['time'] <= now]
    if not entries:
        raise ValueError('No CWA history products available in the requested window.')
    created = missing = failed = 0
    selected = entries[-max_files:]
    # Newest first: neither the file limit nor a bad older product may hide recent hours.
    for entry in reversed(selected):
        try:
            raw = _read_with_retry(urllib.request.Request(entry['url']), opener)
            if api_key.encode('utf-8') in raw:
                raise ValueError('CWA history response unexpectedly contains the credential.')
            found, statuses = parse_xml(raw, required_ids)
            created += save_evidence(directory, raw, entry, required_ids, found, statuses)
        except (RuntimeError, ValueError):
            failed += 1
            # Bound the retries spent on an upstream outage.
            if failed >= min(MAX_PRODUCT_FAILURES, len(selected)):
                raise
            continue
        missing += bool(required_ids - set(found))
    return {'available_products': len(entries), 'processed': len(selected) - failed, 'failed': failed,
            'created': created, 'products_missing_stations': missing}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, default=settings.DATA_ROOT / 'raw/cwa-history/captures')
    parser.add_argument('--max-files', type=int, default=24)
    args = parser.parse_args()
    try:
        mapping = mapping_from_dataset(read_dataset('pm25'))
        result = capture(os.getenv('CWA_API_KEY', ''), set(mapping.cwa_station_id), args.output_dir,
                         max_files=args.max_files)
        print(json.dumps(result))
        if result['products_missing_stations'] or result['processed'] < result['available_products']:
            raise SystemExit(1)
    except SystemExit:
        raise
    except Exception as error:
        message = str(error)
        if isinstance(error, RuntimeError) and (re.fullmatch(r'CWA request returned HTTP \d{3}\.', message)
                                               or message == 'CWA request failed after retries.'):
            print(f'CWA history capture failed: {message}')
        else:
            print(f'CWA history capture failed: {type(error).__name__}')
        raise SystemExit(1) from None
