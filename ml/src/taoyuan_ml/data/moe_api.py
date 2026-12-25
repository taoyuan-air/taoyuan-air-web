"""MOE open-data API client: bounded retries and station-hour PM2.5 downloads.

Shared by the regional training download script and the history-grid capture.
The API key travels in a query parameter, so errors never include request text.
"""
from datetime import datetime, timedelta
import json
import time

import requests

API_ROOT = 'https://data.moenv.gov.tw/api/v2'
RETRYABLE = frozenset({429, 500, 502, 503, 504})
MAX_ATTEMPTS = 3
MAX_WAIT_SECONDS = 30
PAGE_LIMIT = 1000


def get_with_retry(session, url, *, params, timeout):
    """Retry transient failures; never include transport exception text in errors.

    Retry-After delta seconds are respected only within the configured wait
    budget. Unsupported or longer Retry-After values leave retry to the next run.
    """
    for attempt in range(MAX_ATTEMPTS):
        try:
            response = session.get(url, params=params, timeout=timeout)
        except requests.RequestException:
            if attempt + 1 == MAX_ATTEMPTS:
                raise RuntimeError('MOE request failed after retries.') from None
            time.sleep(2 ** attempt)
            continue
        if response.status_code not in RETRYABLE or attempt + 1 == MAX_ATTEMPTS:
            return response
        retry_after = getattr(response, 'headers', {}).get('Retry-After')
        if retry_after is None:
            delay = 2 ** attempt
        elif isinstance(retry_after, str) and retry_after.isascii() and retry_after.isdigit() and len(retry_after) <= 4:
            delay = int(retry_after)
            if delay > MAX_WAIT_SECONDS:
                return response
        else:
            return response
        close = getattr(response, 'close', None)
        if callable(close):
            close()
        time.sleep(delay)


def deduplicate_records(records):
    """Merge identical duplicate hours; exclude hours whose value or unit conflicts."""
    groups = {}
    for record in records:
        groups.setdefault(record['monitordate'], []).append(record)
    clean, conflicts, identical = [], {}, 0
    for timestamp, group in sorted(groups.items()):
        values = {str(record.get('concentration', '')).strip() for record in group}
        units = {str(record.get('itemunit', '')).strip() for record in group}
        if len(values) > 1 or len(units) > 1:
            conflicts[timestamp] = sorted(values) if len(values) > 1 else sorted(
                f'{value} [{unit}]' for value, unit in
                {(str(row.get('concentration', '')).strip(), str(row.get('itemunit', '')).strip()) for row in group})
        else:
            clean.append(group[0])
            identical += len(group) - 1
    return clean, {'identical_duplicate_records_removed': identical, 'conflicting_hours_excluded': conflicts}


def fetch_period(session, key, dataset, sid, start, stop):
    """Download PM2.5 station hours in [start, stop), splitting capped responses."""
    lower = (start - timedelta(minutes=1)).strftime('%Y-%m-%d %H:%M')
    response = get_with_retry(session, f'{API_ROOT}/aqx_p_{dataset}', params={
        'api_key': key, 'format': 'json', 'limit': PAGE_LIMIT,
        'filters': f'MonitorDate,GR,{lower}|MonitorDate,LE,{stop:%Y-%m-%d}|ItemEngName,EQ,PM2.5'}, timeout=90)
    if response.status_code != 200:
        raise RuntimeError(f'AQX_P_{dataset}: HTTP {response.status_code}')
    try:
        page = response.json()
    except ValueError:
        raise ValueError(f'AQX_P_{dataset}: response is not valid JSON.') from None
    # Refuse even an otherwise valid response if it echoes the credential anywhere.
    if key and key in json.dumps(page, ensure_ascii=False):
        raise ValueError('MOE response unexpectedly contains the credential.')
    total = page.get('total') if isinstance(page, dict) else None
    page = page.get('records') if isinstance(page, dict) else page
    if not isinstance(page, list):
        raise ValueError('Unexpected MOE response type.')
    if total is not None:
        try:
            count = int(total)
        except (TypeError, ValueError):
            raise ValueError('Invalid MOE response total.') from None
        if count < 0 or count < len(page) or (len(page) < PAGE_LIMIT and count != len(page)):
            raise ValueError('MOE response is incomplete or has an inconsistent total.')
    if len(page) >= PAGE_LIMIT:
        days = (stop - start).days
        if days <= 1:
            raise ValueError('Daily response exceeds limit; inspect source filters.')
        middle = start + timedelta(days=days // 2)
        return fetch_period(session, key, dataset, sid, start, middle) + fetch_period(session, key, dataset, sid, middle, stop)
    result = []
    for record in page:
        if str(record.get('siteid')) != sid or record.get('itemengname') != 'PM2.5':
            raise ValueError('Station/pollutant filter mismatch.')
        observed = datetime.fromisoformat(record['monitordate'])
        if observed < start or observed > stop:
            raise ValueError('MOE returned records outside requested period.')
        if observed < stop:
            result.append(record)
    return result
