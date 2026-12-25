"""Read a bounded, consistent observation window for an approved model mapping.

This module deliberately does not decide which stations or weather mapping are
scientifically appropriate. Callers must supply an independently verified mapping.
Existing database timestamps are interpreted as naive Asia/Taipei local time.
"""

import numpy as np
import pandas as pd

from taoyuan_ml.data.database import connect
from taoyuan_ml.settings import VARIABLES


AIR_QUERY = """
SELECT h.station_id, 'moe' AS source, h.monitor_date, h.concentration_numeric AS pm25,
       h.unit, s.latitude AS observed_latitude, s.longitude AS observed_longitude
FROM moe_hourly_data h JOIN moe_stations s ON s.station_id = h.station_id
WHERE h.pollutant_eng_name = 'PM2.5' AND h.data_quality = 'good'
  AND h.station_id = ANY(%s) AND h.monitor_date >= %s AND h.monitor_date <= %s
UNION ALL
SELECT h.station_id, 'tydep' AS source, h.monitor_date, h.concentration_numeric AS pm25,
       h.unit, s.latitude AS observed_latitude, s.longitude AS observed_longitude
FROM tydep_hourly_data h JOIN tydep_stations s ON s.station_id = h.station_id
WHERE COALESCE(to_jsonb(h)->>'parameter_eng_name', to_jsonb(h)->>'pollutant_eng_name') = 'PM2.5'
  AND (to_jsonb(h)->>'parameter_eng_name' IS NULL OR to_jsonb(h)->>'pollutant_eng_name' IS NULL
       OR to_jsonb(h)->>'parameter_eng_name' = to_jsonb(h)->>'pollutant_eng_name')
  AND h.data_quality = 'good'
  AND h.station_id = ANY(%s) AND h.monitor_date >= %s AND h.monitor_date <= %s
"""

WEATHER_QUERY = """
SELECT station_id AS cwa_station_id, monitor_date, observation_id, concentration_numeric
FROM cwa_hourly_data
WHERE station_id = ANY(%s) AND monitor_date >= %s AND monitor_date <= %s
  AND observation_id IN ('TX01', 'RH01', 'WD01', 'WD02', 'PS01')
  AND data_quality = 'good'
"""

WEATHER_FIELDS = {'TX01': 'temperature', 'RH01': 'humidity', 'WD01': 'wind_speed',
                  'WD02': 'wind_direction', 'PS01': 'pressure'}
PM25_UNITS = {'ug/m3', 'µg/m3', 'μg/m3', 'µg/m³', 'μg/m³'}
# database/migrate_tydep_v2.sql renamed these stations; datasets exported earlier keep the old IDs.
TYDEP_RENAMED = {'0604616A0002': 'TYDEP_Xinxing', '0604316A0003': 'TYDEP_Neili',
                 '0604816I0005': 'TYDEP_Huaya', '0605316I0004': 'TYDEP_Guanyin'}
OBSERVATION_TABLES = ('moe_hourly_data', 'tydep_hourly_data', 'cwa_hourly_data')


def tydep_aliases(station_ids) -> dict[str, str]:
    """Map current database IDs back to the legacy IDs used by a model mapping."""
    return {TYDEP_RENAMED[sid]: sid for sid in station_ids if sid in TYDEP_RENAMED}


def validate_timestamp_schema(cursor) -> None:
    """Reject timestamp types that could silently change local-time comparisons.

    Column type alone cannot establish that stored values actually mean Taipei time.
    """
    for table in OBSERVATION_TABLES:
        cursor.execute('''SELECT a.atttypid = 'timestamp without time zone'::regtype
            FROM pg_attribute a WHERE a.attrelid=to_regclass(%s)
            AND a.attname='monitor_date' AND a.attnum > 0 AND NOT a.attisdropped''', (table,))
        row = cursor.fetchone()
        if row is None or not row[0]:
            raise ValueError('Observation timestamp schema is missing or unsupported.')


def mapping_from_dataset(frame: pd.DataFrame) -> pd.DataFrame:
    """Extract a stable candidate mapping from a verified historical dataset.

    A stable historical mapping is evidence, not approval for production use.
    Missing or changing station metadata must be investigated explicitly.
    """
    columns = ['source', 'station_id', 'latitude', 'longitude', 'cwa_station_id']
    if not set(columns).issubset(frame.columns):
        raise ValueError('Dataset does not contain the required station mapping columns.')
    candidates = frame[columns].drop_duplicates()
    if candidates.isna().any().any():
        raise ValueError('Dataset contains incomplete station mappings.')
    return _validate_mapping(candidates).sort_values(['source', 'station_id']).reset_index(drop=True)


def _validate_mapping(mapping: pd.DataFrame) -> pd.DataFrame:
    required = ['source', 'station_id', 'latitude', 'longitude', 'cwa_station_id']
    if not set(required).issubset(mapping.columns):
        raise ValueError('Approved mapping must identify air and weather stations and coordinates.')
    result = mapping[required].copy()
    if result.empty or result.isna().any().any() or result['station_id'].duplicated().any():
        raise ValueError('Approved mapping must contain unique, nonempty station IDs.')
    if not result['source'].isin(['moe', 'tydep']).all():
        raise ValueError('Unknown air observation source in approved mapping.')
    for column in ['latitude', 'longitude']:
        if result[column].map(lambda value: isinstance(value, (bool, np.bool_))).any():
            raise ValueError('Approved mapping coordinates must be numeric, not boolean.')
        result[column] = pd.to_numeric(result[column], errors='coerce')
    if not np.isfinite(result[['latitude', 'longitude']].to_numpy(dtype=float)).all():
        raise ValueError('Approved mapping must contain finite coordinates.')
    if not result['latitude'].between(-90, 90).all() or not result['longitude'].between(-180, 180).all():
        raise ValueError('Approved mapping coordinates are outside geographic bounds.')
    if any(not isinstance(value, str) or not value.strip()
           for col in ['station_id', 'cwa_station_id'] for value in result[col]):
        raise ValueError('Station IDs must be nonempty strings.')
    return result


def build_window(air: pd.DataFrame, weather: pd.DataFrame, mapping: pd.DataFrame) -> pd.DataFrame:
    """Combine source rows with the fixed mapping, leaving missing weather as NaN."""
    mapping = _validate_mapping(mapping)
    if air.duplicated(['source', 'station_id', 'monitor_date']).any():
        raise ValueError('Duplicate air observations for station and hour.')
    if weather.duplicated(['cwa_station_id', 'monitor_date', 'observation_id']).any():
        raise ValueError('Duplicate weather observations for station, hour and parameter.')
    air = air.merge(mapping, on=['source', 'station_id'], how='inner', validate='many_to_one')
    if air.empty:
        raise ValueError('No approved PM2.5 observations in the requested window.')
    if not air['unit'].astype(str).str.strip().isin(PM25_UNITS).all():
        raise ValueError('Unsupported PM2.5 unit in observation window.')
    if air['pm25'].map(lambda value: isinstance(value, (bool, np.bool_))).any():
        raise ValueError('PM2.5 observations must be finite non-negative numbers.')
    air['pm25'] = pd.to_numeric(air['pm25'], errors='coerce')
    if not np.isfinite(air['pm25'].to_numpy(dtype=float, na_value=np.nan)).all() or (air['pm25'] < 0).any():
        raise ValueError('PM2.5 observations must be finite non-negative numbers.')
    for col in ['latitude', 'longitude']:
        recorded = pd.to_numeric(air[f'observed_{col}'], errors='coerce')
        if recorded.isna().any() or not np.isclose(recorded, air[col], atol=1e-5, rtol=0).all():
            raise ValueError('Observed station coordinates differ from the approved model mapping.')

    weather = weather[weather['observation_id'].isin(WEATHER_FIELDS)].copy()
    weather['concentration_numeric'] = pd.to_numeric(weather['concentration_numeric'], errors='coerce')
    values = weather['concentration_numeric']
    code = weather['observation_id']
    invalid = (~np.isfinite(values) | values.le(-90)
               | (code.eq('WD02') & ~values.between(0, 360))
               | (code.eq('WD01') & (values < 0))
               | (code.eq('RH01') & ~values.between(0, 100))
               | (code.eq('PS01') & (values <= 0)))
    # Never convert invalid values into zero or synthesize a wind vector.
    weather.loc[invalid, 'concentration_numeric'] = np.nan
    wide = weather.pivot(index=['cwa_station_id', 'monitor_date'], columns='observation_id',
                         values='concentration_numeric').rename(columns=WEATHER_FIELDS).reset_index()
    for name in WEATHER_FIELDS.values():
        if name not in wide:
            wide[name] = np.nan
    angle = np.deg2rad(wide['wind_direction'])
    wide['wind_u'] = -wide['wind_speed'] * np.sin(angle)
    wide['wind_v'] = -wide['wind_speed'] * np.cos(angle)
    result = air.merge(wide.drop(columns='wind_direction'), on=['cwa_station_id', 'monitor_date'],
                       how='left', validate='many_to_one')
    return result.drop(columns=['unit', 'observed_latitude', 'observed_longitude'])


def read_range_window(start: pd.Timestamp, end: pd.Timestamp, approved_mapping: pd.DataFrame) -> pd.DataFrame:
    """Read every hour in [start, end] within one read-only DB snapshot."""
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    for value in (start, end):
        if pd.isna(value) or value.tzinfo is not None or value != value.floor('h'):
            raise ValueError('Window bounds must be whole, timezone-naive Asia/Taipei hours.')
    if end < start:
        raise ValueError('Window end precedes its start.')
    mapping = _validate_mapping(approved_mapping)
    moe_ids = mapping.loc[mapping.source == 'moe', 'station_id'].tolist()
    tydep_ids = mapping.loc[mapping.source == 'tydep', 'station_id'].tolist()
    aliases = tydep_aliases(tydep_ids)
    tydep_ids += [sid for sid in aliases if sid not in tydep_ids]
    cwa_ids = mapping.cwa_station_id.unique().tolist()
    first, last = start.to_pydatetime(), end.to_pydatetime()
    with connect() as conn:
        with conn.cursor() as cursor:
            cursor.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            validate_timestamp_schema(cursor)
        air = pd.read_sql_query(AIR_QUERY, conn, params=(moe_ids, first, last, tydep_ids, first, last),
                                parse_dates=['monitor_date'])
        weather = pd.read_sql_query(WEATHER_QUERY, conn, params=(cwa_ids, first, last),
                                    parse_dates=['monitor_date'])
        renamed = air['source'].eq('tydep') & air['station_id'].isin(aliases)
        air.loc[renamed, 'station_id'] = air.loc[renamed, 'station_id'].map(aliases)
        return build_window(air, weather, mapping)


def lookback_hours() -> int:
    return max([6, *VARIABLES['pm25']['lag_hours']])


def read_recent_window(target_time: pd.Timestamp, approved_mapping: pd.DataFrame) -> pd.DataFrame:
    """Read the target and model lag window within one read-only DB snapshot."""
    target = pd.Timestamp(target_time)
    if pd.isna(target) or target.tzinfo is not None or target != target.floor('h'):
        raise ValueError('Target must be a whole, timezone-naive Asia/Taipei hour.')
    return read_range_window(target - pd.Timedelta(hours=lookback_hours()), target, approved_mapping)
