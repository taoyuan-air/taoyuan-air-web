"""Report local observation-table coverage; does not certify source provenance."""
import argparse
from collections import defaultdict
from contextlib import redirect_stdout
from datetime import datetime, timedelta
import json
import sys

from taoyuan_ml import settings
from taoyuan_ml.data.recent_observations import (AIR_QUERY, WEATHER_FIELDS, WEATHER_QUERY,
                                                  tydep_aliases, validate_timestamp_schema)

MAX_LOOKBACK_HOURS = 24 * 31


def inspect(conn, target: datetime, mapping) -> dict:
    """Count model-mapped source rows in 72 hours using one read-only snapshot.

    Counts alone do not establish complete hours, valid values, station mapping
    approval, source authenticity, or enough input for a model prediction.
    """
    from taoyuan_ml.data.recent_observations import _validate_mapping
    if not isinstance(target, datetime) or target.tzinfo is not None or target != target.replace(minute=0, second=0, microsecond=0):
        raise ValueError('Target must be a timezone-naive Asia/Taipei whole hour.')
    mapping = _validate_mapping(mapping)
    lags = settings.VARIABLES['pm25']['lag_hours']
    if not isinstance(lags, list) or not lags or any(type(value) is not int or value <= 0 for value in lags):
        raise ValueError('Model lag configuration is invalid.')
    lookback = max([6, *lags])
    if lookback > MAX_LOOKBACK_HOURS:
        raise ValueError('Model lag exceeds the supported diagnostic window.')
    start = target - timedelta(hours=71)
    warmup_start = start - timedelta(hours=lookback)
    moe = sorted(mapping.loc[mapping.source == 'moe', 'station_id'].tolist())
    tydep = sorted(mapping.loc[mapping.source == 'tydep', 'station_id'].tolist())
    aliases = tydep_aliases(tydep)
    tydep_query = tydep + [sid for sid in aliases if sid not in tydep]
    cwa = sorted(mapping.cwa_station_id.unique().tolist())
    with conn:
        with conn.cursor() as cur:
            cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            cur.execute("SET LOCAL statement_timeout = '30s'")
            validate_timestamp_schema(cur)
            cur.execute('SELECT source, COUNT(*), COUNT(DISTINCT station_id), MAX(monitor_date) FROM (' + AIR_QUERY + ') air GROUP BY source',
                        (moe, start, target, tydep_query, start, target))
            air_rows = cur.fetchall()
            cur.execute('SELECT COUNT(*), COUNT(DISTINCT cwa_station_id), MAX(monitor_date) FROM (' + WEATHER_QUERY + ') weather',
                        (cwa, start, target))
            weather = cur.fetchone()
            cur.execute('SELECT source, monitor_date, station_id, COUNT(*) FROM (' + AIR_QUERY +
                        ') air GROUP BY source, monitor_date, station_id',
                        (moe, warmup_start, target, tydep_query, warmup_start, target))
            air_detail = cur.fetchall()
            cur.execute('SELECT monitor_date, cwa_station_id, observation_id, COUNT(*) FROM (' + WEATHER_QUERY +
                        ') weather GROUP BY monitor_date, cwa_station_id, observation_id',
                        (cwa, warmup_start, target))
            weather_detail = cur.fetchall()
    air = {row[0]: row[1:] for row in air_rows}
    def item(required, row):
        count, stations, latest = row
        return {'mapped_station_count': len(required), 'observed_station_count': stations,
                'good_row_count': count, 'latest_local': latest.isoformat() if latest else None}
    air_hours = defaultdict(dict)
    weather_hours = defaultdict(dict)
    non_hour_rows = {'moe': 0, 'tydep': 0, 'cwa': 0}
    for source, when, station, count in air_detail:
        if when != when.replace(minute=0, second=0, microsecond=0):
            non_hour_rows[source] += count
        else:
            if source == 'tydep':
                station = aliases.get(station, station)
            hour = air_hours[(source, when)]
            hour[station] = hour.get(station, 0) + count
    for when, station, field, count in weather_detail:
        if when != when.replace(minute=0, second=0, microsecond=0):
            non_hour_rows['cwa'] += count
        else:
            weather_hours[when][(station, field)] = count
    fields = sorted(WEATHER_FIELDS)
    hours = []
    for offset in range(72 + lookback):
        when = warmup_start + timedelta(hours=offset)
        weather_counts = weather_hours[when]
        sources = {}
        for source, stations in (('moe', moe), ('tydep', tydep)):
            counts = air_hours[(source, when)]
            sources[source] = {'missing_station_ids': [sid for sid in stations if sid not in counts],
                               'duplicate_row_count': sum(max(count - 1, 0) for count in counts.values())}
        sources['cwa'] = {'missing_fields': {sid: missing for sid in cwa
                          if (missing := [field for field in fields if (sid, field) not in weather_counts])},
                          'duplicate_row_count': sum(max(count - 1, 0) for count in weather_counts.values())}
        hours.append({'time_local': when.isoformat(), 'warmup_only': when < start, 'sources': sources})
    return {'schema_version': 1, 'timezone_assumption': 'Asia/Taipei',
            'window_start_local': start.isoformat(), 'window_end_local': target.isoformat(),
            'input_lookback_hours': lookback, 'warmup_start_local': warmup_start.isoformat(),
            'non_hour_row_counts': non_hour_rows, 'hours': hours,
            'sources': {'moe': item(moe, air.get('moe', (0, 0, None))),
                        'tydep': item(tydep, air.get('tydep', (0, 0, None))),
                        'cwa': item(cwa, weather)}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--time', required=True, help='Whole local hour, e.g. 2026-12-22T12:00 (Asia/Taipei)')
    args = parser.parse_args()
    try:
        target = datetime.fromisoformat(args.time)
        from taoyuan_ml.data.database import connect
        from taoyuan_ml.data.datasets import read_dataset
        from taoyuan_ml.data.recent_observations import mapping_from_dataset
        # Keep stdout machine-readable; the dataset reader prints a progress line.
        with redirect_stdout(sys.stderr):
            mapping = mapping_from_dataset(read_dataset('pm25'))
        with connect() as conn:
            report = inspect(conn, target, mapping)
        print(json.dumps(report, separators=(',', ':')))
    except Exception as error:
        # Database exceptions may contain credentials or connection details.
        print(f'History source status failed: {type(error).__name__}', file=sys.stderr)
        raise SystemExit(1) from None
