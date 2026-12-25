from contextlib import contextmanager

import numpy as np
import pandas as pd
import pytest

from taoyuan_ml.data import recent_observations as recent


@pytest.fixture
def observations():
    time = pd.Timestamp('2026-12-20 11:00')
    mapping = pd.DataFrame([{'source': 'moe', 'station_id': '1', 'latitude': 25.0,
                             'longitude': 121.0, 'cwa_station_id': 'C1'}])
    air = pd.DataFrame([{'source': 'moe', 'station_id': '1', 'monitor_date': time,
                          'pm25': 12.0, 'unit': 'ug/m3', 'observed_latitude': 25.0,
                          'observed_longitude': 121.0}])
    weather = pd.DataFrame([{'cwa_station_id': 'C1', 'monitor_date': time,
                              'observation_id': code, 'concentration_numeric': value}
                             for code, value in [('TX01', 20), ('RH01', 70),
                                                 ('WD01', 2), ('WD02', 90), ('PS01', 1010)]])
    return mapping, air, weather


def test_window_uses_fixed_mapping_and_matching_hour(observations):
    mapping, air, weather = observations
    result = recent.build_window(air, weather, mapping)
    assert result.iloc[0].pm25 == 12
    assert result.iloc[0].temperature == 20
    assert result.iloc[0].wind_u == pytest.approx(-2)
    assert result.iloc[0].wind_v == pytest.approx(0, abs=1e-10)
    # A different hour cannot be used as a weather substitute.
    weather['monitor_date'] += pd.Timedelta(hours=1)
    result = recent.build_window(air, weather, mapping)
    assert np.isnan(result.iloc[0].temperature)


def test_window_rejects_ambiguous_input(observations):
    mapping, air, weather = observations
    with pytest.raises(ValueError, match='Duplicate air'):
        recent.build_window(pd.concat([air, air]), weather, mapping)
    with pytest.raises(ValueError, match='Duplicate weather'):
        recent.build_window(air, pd.concat([weather, weather]), mapping)
    wrong_unit = air.assign(unit='ppb')
    with pytest.raises(ValueError, match='unit'):
        recent.build_window(wrong_unit, weather, mapping)
    shifted = air.assign(observed_latitude=26.0)
    with pytest.raises(ValueError, match='coordinates'):
        recent.build_window(shifted, weather, mapping)


@pytest.mark.parametrize('value', [None, np.nan, np.inf, -1, 'invalid', True])
def test_window_rejects_invalid_pm25_even_when_source_marks_it_good(observations, value):
    mapping, air, weather = observations
    with pytest.raises(ValueError, match='finite non-negative'):
        recent.build_window(air.assign(pm25=value), weather, mapping)


def test_window_preserves_valid_zero_pm25(observations):
    mapping, air, weather = observations
    assert recent.build_window(air.assign(pm25=0), weather, mapping).iloc[0].pm25 == 0


@pytest.mark.parametrize('code,value,missing', [
    ('WD02', 990, ['wind_u', 'wind_v']),
    ('WD02', -99, ['wind_u', 'wind_v']),
    ('WD01', -1, ['wind_speed', 'wind_u', 'wind_v']),
    ('RH01', 101, ['humidity']),
    ('PS01', 0, ['pressure']),
    ('TX01', float('inf'), ['temperature']),
    ('TX01', -999, ['temperature']),
])
def test_invalid_weather_values_remain_missing(observations, code, value, missing):
    mapping, air, weather = observations
    weather['concentration_numeric'] = weather['concentration_numeric'].astype(float)
    weather.loc[weather.observation_id == code, 'concentration_numeric'] = value
    row = recent.build_window(air, weather, mapping).iloc[0]
    assert all(pd.isna(row[column]) for column in missing)


def test_zero_wind_and_north_remain_valid(observations):
    mapping, air, weather = observations
    weather.loc[weather.observation_id.isin(['WD01', 'WD02']), 'concentration_numeric'] = 0
    row = recent.build_window(air, weather, mapping).iloc[0]
    assert row.wind_speed == 0 and row.wind_u == 0 and row.wind_v == 0


def test_dataset_mapping_must_be_stable_and_complete(observations):
    mapping, _, _ = observations
    repeated = pd.concat([mapping, mapping], ignore_index=True)
    pd.testing.assert_frame_equal(recent.mapping_from_dataset(repeated), mapping)
    changed = mapping.assign(cwa_station_id='C2')
    with pytest.raises(ValueError, match='unique'):
        recent.mapping_from_dataset(pd.concat([mapping, changed], ignore_index=True))
    with pytest.raises(ValueError, match='incomplete'):
        recent.mapping_from_dataset(mapping.assign(cwa_station_id=None))


@pytest.mark.parametrize('column,value', [('latitude', 91.), ('latitude', -91.),
                                          ('longitude', 181.), ('longitude', -181.),
                                          ('latitude', True), ('longitude', False)])
def test_mapping_rejects_invalid_coordinates(observations, column, value):
    mapping, _, _ = observations
    with pytest.raises(ValueError, match='coordinates'):
        recent.mapping_from_dataset(mapping.assign(**{column: value}))


def test_read_uses_bounded_consistent_snapshot(observations, monkeypatch):
    mapping, air, weather = observations
    calls = []

    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def execute(self, statement, params=None):
            if params is None: calls.append(statement)
        def fetchone(self): return (True,)

    class Connection:
        def cursor(self): return Cursor()

    @contextmanager
    def connection():
        yield Connection()

    def query(sql, conn, params, **kwargs):
        calls.append(params)
        return air.copy() if sql == recent.AIR_QUERY else weather.copy()

    monkeypatch.setattr(recent, 'connect', connection)
    monkeypatch.setattr(pd, 'read_sql_query', query)
    result = recent.read_recent_window(pd.Timestamp('2026-12-20 11:00'), mapping)
    assert len(result) == 1
    assert calls[0] == 'SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'
    assert calls[1][0] == ['1'] and calls[1][3] == []
    assert calls[1][1] == pd.Timestamp('2026-12-19 11:00')
    assert calls[2][0] == ['C1']
    with pytest.raises(ValueError, match='whole'):
        recent.read_recent_window(pd.Timestamp('2026-12-20 11:30'), mapping)


def test_read_matches_renamed_tydep_stations_to_the_dataset_ids(observations, monkeypatch):
    mapping, air, weather = observations
    mapping = mapping.assign(source='tydep', station_id='0604316A0003')
    air = air.assign(source='tydep', station_id='TYDEP_Neili')
    calls = []
    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def execute(self, statement, params=None): pass
        def fetchone(self): return (True,)
    class Connection:
        def cursor(self): return Cursor()
    @contextmanager
    def connection():
        yield Connection()
    def query(sql, conn, params, **kwargs):
        calls.append(params)
        return air.copy() if sql == recent.AIR_QUERY else weather.copy()
    monkeypatch.setattr(recent, 'connect', connection)
    monkeypatch.setattr(pd, 'read_sql_query', query)
    result = recent.read_recent_window(pd.Timestamp('2026-12-20 11:00'), mapping)
    assert calls[0][3] == ['0604316A0003', 'TYDEP_Neili']
    assert result.station_id.tolist() == ['0604316A0003'] and result.iloc[0].temperature == 20


@pytest.mark.parametrize('lags,expected_hours', [([1, 4, 8], 8), ([1, 2], 6)])
def test_read_window_uses_model_lags_and_minimum_rolling_window(observations, monkeypatch, lags, expected_hours):
    mapping, air, weather = observations
    monkeypatch.setitem(recent.VARIABLES, 'pm25', {'lag_hours': lags})
    calls = []
    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def execute(self, statement, params=None): pass
        def fetchone(self): return (True,)
    class Connection:
        def cursor(self): return Cursor()
    @contextmanager
    def connection():
        yield Connection()
    def query(sql, conn, params, **kwargs):
        calls.append(params)
        return air.copy() if sql == recent.AIR_QUERY else weather.copy()
    monkeypatch.setattr(recent, 'connect', connection)
    monkeypatch.setattr(pd, 'read_sql_query', query)
    target = pd.Timestamp('2026-12-20 11:00')
    recent.read_recent_window(target, mapping)
    assert calls[0][1] == target - pd.Timedelta(hours=expected_hours)
    assert calls[1][1] == target - pd.Timedelta(hours=expected_hours)


@pytest.mark.parametrize('schema_row', [None, (False,)])
def test_read_rejects_missing_or_timezone_aware_database_timestamp(observations, monkeypatch, schema_row):
    mapping, _, _ = observations
    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def execute(self, statement, params=None): pass
        def fetchone(self): return schema_row
    class Connection:
        def cursor(self): return Cursor()
    @contextmanager
    def connection():
        yield Connection()
    monkeypatch.setattr(recent, 'connect', connection)
    monkeypatch.setattr(pd, 'read_sql_query', lambda *args, **kwargs: pytest.fail('must reject before observations are read'))
    with pytest.raises(ValueError, match='timestamp schema'):
        recent.read_recent_window(pd.Timestamp('2026-12-20 11:00'), mapping)
