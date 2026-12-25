"""Plan conservative affected hours from verified observation-change events.

This does not discover, order, authenticate, enqueue or publish changes. The
caller must supply verified observation times and source revision ordering.
"""
import argparse
from datetime import datetime, timedelta
import json
from pathlib import Path

from taoyuan_ml import settings
from taoyuan_ml.features.definitions import FEATURE_VERSION
from taoyuan_ml.spatial.predict import _ROLLING_EXTRA_HOURS
from taoyuan_ml.history.validation import check_target

MAX_CHANGES = 10000
MAX_WINDOW_HOURS = 24 * 366
MAX_FILE_BYTES = 2 * 1024 * 1024
SOURCES = frozenset(('moe', 'tydep', 'cwa'))


def _parse_time(value):
    if not isinstance(value, str):
        raise ValueError('Observation time must be an ISO timestamp with an offset.')
    try:
        return check_target(datetime.fromisoformat(value))
    except (ValueError, TypeError, OverflowError):
        raise ValueError('Observation time must be a timezone-aware whole hour.') from None


def plan_changes(changes: list[dict], start: datetime, end: datetime, *, window_scoped_source_versions: bool) -> dict:
    """Return UTC target hours whose complete frozen input window may change.

    Air and weather observations are serialized for every hour in the input
    window, even where a particular feature does not use them. Therefore all
    target hours from the changed hour through the maximum lookback are kept.
    Mapping/model/geometry changes and source-ordering are outside this API.
    This bounded plan is valid only if each source version identifies the
    relevant window rather than a global version shared across unrelated hours.
    """
    if window_scoped_source_versions is not True:
        raise ValueError('Window-scoped source version policy is required for bounded planning.')
    start, end = check_target(start), check_target(end)
    if end < start or end - start > timedelta(hours=MAX_WINDOW_HOURS):
        raise ValueError('Target window is reversed or too large.')
    if not isinstance(changes, list) or len(changes) > MAX_CHANGES:
        raise ValueError('Observation change list is invalid or too large.')
    lags = settings.VARIABLES['pm25']['lag_hours']
    if not isinstance(lags, list) or not lags or any(type(h) is not int or h <= 0 for h in lags):
        raise ValueError('PM2.5 lag configuration is invalid.')
    lookback = max([*lags, *_ROLLING_EXTRA_HOURS])
    if lookback > MAX_WINDOW_HOURS:
        raise ValueError('PM2.5 lookback exceeds the supported planning limit.')
    # read_recent_window and the frozen-input contract use the same lookback.
    affected: dict[datetime, set[str]] = {}
    unique = set()
    for item in changes:
        if (not isinstance(item, dict) or set(item) != {'source', 'time'}
                or not isinstance(item['source'], str) or item['source'] not in SOURCES):
            raise ValueError('Each change must specify a supported observation source and time.')
        observed = _parse_time(item['time'])
        unique.add((item['source'], observed))
    for source, observed in unique:
        first, last = max(start, observed), min(end, observed + timedelta(hours=lookback))
        if first > last:
            continue
        for offset in range(int((last - first).total_seconds() // 3600) + 1):
            target = first + timedelta(hours=offset)
            affected.setdefault(target, set()).add(source)
    return {'schema_version': 1, 'run_id': settings.RUN_ID, 'feature_version': FEATURE_VERSION,
            'source_version_scope': 'window',
            'window_start': start.isoformat(), 'window_end': end.isoformat(),
            'input_lookback_hours': lookback, 'change_count': len(unique),
            'targets': [{'time': target.isoformat(), 'sources': sorted(sources)}
                        for target, sources in sorted(affected.items())]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--changes', required=True, type=Path, help='JSON array of source and offset-aware time')
    parser.add_argument('--start', required=True, help='Inclusive target hour with UTC offset')
    parser.add_argument('--end', required=True, help='Inclusive target hour with UTC offset')
    parser.add_argument('--window-scoped-source-versions', action='store_true',
                        help='Source versions change only for windows containing the affected observations')
    args = parser.parse_args()
    with args.changes.open('rb') as stream:
        content = stream.read(MAX_FILE_BYTES + 1)
    if len(content) > MAX_FILE_BYTES:
        raise ValueError('Change file is too large.')
    changes = json.loads(content)
    result = plan_changes(changes, _parse_time(args.start), _parse_time(args.end),
                          window_scoped_source_versions=args.window_scoped_source_versions)
    print(json.dumps(result, ensure_ascii=False, separators=(',', ':')))


if __name__ == '__main__':
    main()
