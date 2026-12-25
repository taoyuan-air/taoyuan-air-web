"""Promote validated MOE and CWA captures into the observation tables the model reads.

Verified on 2026-12-22 with real responses: MOE station-hour datasets (AQX_P_205 etc.)
use the same local `monitordate` labels as the existing `moe_hourly_data` history
(435/435 overlapping values identical with no hour shift), and CWA O-A0001-001 hourly
products carry ISO-8601 times that the existing realtime importer stores as naive
Asia/Taipei hours.  These checks are evidence, not a guarantee of upstream quality.

Rules:
- Capture files are re-validated from their raw records; precomputed fields are ignored.
- Rows written here use ``source = 'realtime'``.  Existing ``history`` rows are never
  modified.  A later MOE capture that revises a realtime value replaces it, so the
  planner sees a new input version and re-queues the affected hours.
- Unusable values are stored as ``invalid`` with their raw text, never as zero.
"""
import argparse
from datetime import datetime, timedelta
import json
import math
from pathlib import Path
import sys
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

from psycopg2 import sql

from taoyuan_ml import settings
from taoyuan_ml.history.moe.hourly_stage import parse_capture as parse_moe_capture

TAIPEI = ZoneInfo('Asia/Taipei')
SOURCE = 'realtime'
PM25_POLLUTANT_ID = '33'
CWA_FIELDS = {'AirTemperature': 'TX01', 'RelativeHumidity': 'RH01', 'AirPressure': 'PS01',
              'WindSpeed': 'WD01', 'WindDirection': 'WD02'}
# Same codes as scripts/import_cwa_stations.py, used for the training history.
CWA_INVALID_STR = {'NONE', 'X', '', 'NULL'}
CWA_INVALID_FLOAT = {-999.1, -9991, -9.6, -999.6, -9996, -9.5, -99.5, -999.5, -9995, -9999.5,
                     -9.7, -99.7, -999.7, -9997, -9999.7, -9999, -9.8, -9998}


def moe_rows(content: bytes) -> list[tuple]:
    """Return one row per station-hour; hours with conflicting source values are skipped."""
    _, revisions = parse_moe_capture(content)
    rows = []
    for item in revisions:
        if item['conflict']:
            continue
        observed = item['monitor_local']
        value = item['candidate_value']
        rows.append((item['station_id'], observed, item['unit'], item['raw_value'], value,
                     'good' if item['value_quality'] == 'candidate' else 'invalid',
                     observed, observed + timedelta(minutes=59)))
    return rows


def _month_partitions(cursor, table: str, times) -> None:
    for month in sorted({datetime(t.year, t.month, 1) for t in times}):
        following = datetime(month.year + month.month // 12, month.month % 12 + 1, 1)
        cursor.execute('SAVEPOINT partition_check')
        try:
            cursor.execute(sql.SQL('CREATE TABLE IF NOT EXISTS {} PARTITION OF {} FOR VALUES FROM (%s) TO (%s)').format(
                sql.Identifier(f'{table}_{month:%Y_%m}'), sql.Identifier(table)), (month, following))
            cursor.execute('RELEASE SAVEPOINT partition_check')
        except Exception:
            # A default partition that already holds this month prevents a new
            # monthly partition; rows still land in the default partition.
            cursor.execute('ROLLBACK TO SAVEPOINT partition_check')


def ensure_moe_stations(cursor, stations) -> int:
    """Register model stations missing from moe_stations using the versioned dataset.

    Existing rows are never changed; a coordinate mismatch is an error to investigate.
    """
    cursor.execute('SELECT station_id, latitude, longitude FROM moe_stations WHERE station_id = ANY(%s)',
                   ([s['station_id'] for s in stations],))
    existing = {row[0]: row[1:] for row in cursor.fetchall()}
    cursor.execute('SELECT COALESCE((SELECT ST_SRID(location) FROM moe_stations WHERE location IS NOT NULL LIMIT 1), 4326)')
    srid = cursor.fetchone()[0]
    added = 0
    for station in stations:
        found = existing.get(station['station_id'])
        if found is not None:
            if abs(float(found[0]) - station['latitude']) > 1e-5 or abs(float(found[1]) - station['longitude']) > 1e-5:
                raise ValueError('Registered MOE station coordinates differ from the model dataset.')
            continue
        cursor.execute('''INSERT INTO moe_stations (station_id, station_name, county, location, latitude, longitude, is_active)
                          VALUES (%s, %s, %s, ST_SetSRID(ST_MakePoint(%s, %s), %s), %s, %s, TRUE)''',
                       (station['station_id'], station['station_name'], station['county'], station['longitude'],
                        station['latitude'], srid, station['latitude'], station['longitude']))
        added += 1
    return added


def import_moe(conn, contents: list[bytes], stations) -> dict:
    """Write capture rows oldest first so the newest revision wins; one transaction per call."""
    rows = {}
    for content in contents:
        for row in moe_rows(content):
            rows[(row[0], row[1])] = row
    inserted = updated = 0
    with conn:
        with conn.cursor() as cursor:
            added = ensure_moe_stations(cursor, stations)
            if rows:
                _month_partitions(cursor, 'moe_hourly_data', [key[1] for key in rows])
            for station_id, observed, unit, raw, value, quality, start, end in rows.values():
                # Partitioned tables do not expose xmax, so check the existing row explicitly.
                cursor.execute('''SELECT source, concentration, unit FROM moe_hourly_data
                                  WHERE station_id=%s AND monitor_date=%s AND pollutant_id=%s FOR UPDATE''',
                               (station_id, observed, PM25_POLLUTANT_ID))
                existing = cursor.fetchone()
                if existing is None:
                    cursor.execute('''INSERT INTO moe_hourly_data
                        (station_id, monitor_date, pollutant_id, pollutant_name, pollutant_eng_name, unit,
                         concentration, concentration_numeric, data_quality, period_start, period_end, source)
                        VALUES (%s,%s,%s,'細懸浮微粒','PM2.5',%s,%s,%s,%s,%s,%s,%s)
                        ON CONFLICT (station_id, monitor_date, pollutant_id) DO NOTHING''',
                        (station_id, observed, PM25_POLLUTANT_ID, unit, raw, value, quality, start, end, SOURCE))
                    inserted += cursor.rowcount
                elif existing[0] == SOURCE and (existing[1], existing[2]) != (raw, unit):
                    cursor.execute('''UPDATE moe_hourly_data SET unit=%s, concentration=%s,
                                      concentration_numeric=%s, data_quality=%s
                                      WHERE station_id=%s AND monitor_date=%s AND pollutant_id=%s AND source=%s''',
                                   (unit, raw, value, quality, station_id, observed, PM25_POLLUTANT_ID, SOURCE))
                    updated += cursor.rowcount
    return {'rows': len(rows), 'inserted': inserted, 'updated': updated, 'stations_added': added}


def _cwa_value(obs_id: str, raw) -> tuple[str | None, float | None, str]:
    if raw is None:
        return None, None, 'invalid'
    text = str(raw).strip()
    if text.upper() in CWA_INVALID_STR:
        return text or None, None, 'invalid'
    try:
        number = float(text)
    except ValueError:
        return text, None, 'invalid'
    if (number in CWA_INVALID_FLOAT or not math.isfinite(number) or number <= -90
            or (obs_id == 'WD02' and not 0 <= number <= 360) or (obs_id == 'WD01' and number < 0)
            or (obs_id == 'RH01' and not 0 <= number <= 100) or (obs_id == 'PS01' and number <= 0)):
        # 990 is CWA's code for variable wind direction, not an angle.
        return text, None, 'invalid'
    return text, number, 'good'


def _cwa_period(obs_id: str, observed: datetime) -> tuple[datetime, datetime]:
    if obs_id in ('WD01', 'WD02'):
        return observed - timedelta(minutes=10), observed - timedelta(minutes=1)
    return observed - timedelta(minutes=1), observed


def cwa_history_rows(content: bytes, required_ids: set[str]) -> list[tuple]:
    """Re-validate a CWA history capture and extract the five model weather fields."""
    from taoyuan_ml.history.cwa.history_stage import parse_capture
    parse_capture(content, required_ids)  # identity, digest and XML structure checks
    payload = json.loads(content)
    root = ET.fromstring(bytes.fromhex(payload['raw_response_hex']))
    local = lambda element: element.tag.rsplit('}', 1)[-1]
    child = lambda element, name: next(item for item in element if local(item) == name)
    rows = []
    for station in child(root, 'dataset'):
        if local(station) != 'Station':
            continue
        sid = child(station, 'StationId').text
        if sid not in required_ids:
            continue
        observed = datetime.fromisoformat(child(child(station, 'ObsTime'), 'DateTime').text)
        observed = observed.astimezone(TAIPEI).replace(tzinfo=None, second=0, microsecond=0)
        if observed.minute:
            raise ValueError('CWA observation time is not a whole hour.')
        elements = child(station, 'WeatherElement')
        for field, obs_id in CWA_FIELDS.items():
            match = next((item for item in elements if local(item) == field), None)
            if match is None:
                continue
            text, number, quality = _cwa_value(obs_id, match.text)
            start, end = _cwa_period(obs_id, observed)
            rows.append((sid, observed, obs_id, text, number, quality, start, end))
    return rows


def import_cwa(conn, rows: list[tuple]) -> dict:
    """Insert missing station-hour fields; existing rows (history or realtime) win."""
    inserted = 0
    with conn:
        with conn.cursor() as cursor:
            if rows:
                _month_partitions(cursor, 'cwa_hourly_data', [row[1] for row in rows])
            for row in rows:
                cursor.execute('''INSERT INTO cwa_hourly_data
                    (station_id, monitor_date, observation_id, concentration, concentration_numeric,
                     data_quality, period_start, period_end, source)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    ON CONFLICT (station_id, monitor_date, observation_id) DO NOTHING RETURNING 1''',
                    (*row, SOURCE))
                inserted += cursor.fetchone() is not None
    return {'rows': len(rows), 'inserted': inserted}


def model_stations() -> tuple[list[dict], set[str]]:
    from taoyuan_ml.data.datasets import read_dataset
    from taoyuan_ml.data.recent_observations import mapping_from_dataset
    frame = read_dataset('pm25')
    mapping = mapping_from_dataset(frame)
    names = frame[frame.source == 'moe'].drop_duplicates('station_id').set_index('station_id')
    stations = [{'station_id': row.station_id, 'latitude': float(row.latitude), 'longitude': float(row.longitude),
                 'station_name': str(names.loc[row.station_id, 'station_name']),
                 'county': str(names.loc[row.station_id, 'county'])}
                for row in mapping[mapping.source == 'moe'].itertuples()]
    return stations, set(mapping.cwa_station_id)


def _read_all(paths: list[Path], limit: int) -> list[bytes]:
    contents = []
    for path in paths:
        with path.open('rb') as stream:
            data = stream.read(limit + 1)
        if len(data) > limit:
            raise ValueError('Capture file is too large.')
        contents.append(data)
    return contents


def usable_captures(contents: list[bytes], parse) -> list[bytes]:
    """Drop captures that fail re-validation so one bad file cannot block the others."""
    usable = []
    for content in contents:
        try:
            parse(content)
        except (ValueError, KeyError, TypeError, ET.ParseError, StopIteration):
            continue
        usable.append(content)
    return usable


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('source', choices=['moe', 'cwa-history'])
    parser.add_argument('--directory', type=Path, help='Capture directory (defaults per source)')
    parser.add_argument('--recent-files', type=int, default=48,
                        help='Only import the newest N capture files, 1–1000')
    args = parser.parse_args()
    if not 1 <= args.recent_files <= 1000:
        parser.error('Invalid --recent-files.')
    from taoyuan_ml.data.database import connect
    default = {'moe': settings.DATA_ROOT / 'raw/moe-hourly/captures',
               'cwa-history': settings.DATA_ROOT / 'raw/cwa-history/captures'}[args.source]
    directory = args.directory or default
    try:
        stations, required_ids = model_stations()
        paths = sorted(directory.glob('*.json'), key=lambda p: p.stat().st_mtime)[-args.recent_files:]
        if not paths:
            raise ValueError('No capture files found.')
        contents = _read_all(paths, 64 * 1024 * 1024)
        parse = moe_rows if args.source == 'moe' else lambda content: cwa_history_rows(content, required_ids)
        usable = usable_captures(contents, parse)
        if not usable:
            raise ValueError('No capture file passed validation.')
        skipped = len(contents) - len(usable)
        if skipped:
            print(f'Observation import skipped {skipped} invalid capture file(s).', file=sys.stderr)
        with connect() as conn:
            if args.source == 'moe':
                result = import_moe(conn, usable, stations)
            else:
                result = import_cwa(conn, [row for content in usable for row in parse(content)])
        print(json.dumps({'source': args.source, 'files': len(paths), 'skipped_files': skipped, **result}))
    except Exception as error:
        # Database and source errors can contain credentials; report the type only.
        print(f'Observation import failed: {type(error).__name__}', file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == '__main__':
    main()
