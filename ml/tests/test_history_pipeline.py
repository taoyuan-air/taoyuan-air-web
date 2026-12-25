"""Observation import and 72-hour planning, isolated from real APIs and databases."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import os

import numpy as np
import pandas as pd
import pytest

from taoyuan_ml.history import observation_import as obs
from taoyuan_ml.history import plan as history_plan
from taoyuan_ml.history.cwa import history_capture as cwa_capture
from taoyuan_ml.history.moe.hourly_capture import STATIONS


def moe_capture(records_by_station, captured='2026-12-22T14:20:00+00:00'):
    stations = []
    for dataset_id, (station_id, station_name) in STATIONS.items():
        raw = [{'siteid': station_id, 'sitename': station_name, 'itemengname': 'PM2.5', 'itemunit': 'μg/m3',
                'monitordate': time, 'concentration': value}
               for time, value in records_by_station.get(station_id, [])]
        stations.append({'dataset': f'AQX_P_{dataset_id}', 'station_id': station_id,
                         'station_name': station_name, 'raw_records': raw})
    return json.dumps({'schema_version': 1, 'timezone': 'Asia/Taipei', 'captured_at': captured,
                       'start_inclusive': '2026-12-21T00:00:00', 'end_exclusive': '2026-12-22T00:00:00',
                       'stations': stations}, ensure_ascii=False).encode()


def test_moe_rows_keep_raw_invalid_values_and_skip_conflicting_hours():
    rows = obs.moe_rows(moe_capture({'17': [('2026-12-21 10:00', '7'), ('2026-12-21 11:00', 'x'),
                                            ('2026-12-21 12:00', '5'), ('2026-12-21 12:00', '6')],
                                     '18': [('2026-12-21 10:00', '0')]}))
    by_key = {(row[0], row[1]): row for row in rows}
    assert set(by_key) == {('17', datetime(2026, 12, 21, 10)), ('17', datetime(2026, 12, 21, 11)),
                           ('18', datetime(2026, 12, 21, 10))}
    station, observed, unit, raw, value, quality, start, end = by_key[('17', datetime(2026, 12, 21, 10))]
    assert (raw, value, quality, unit) == ('7', 7.0, 'good', 'μg/m3')
    assert (start, end) == (observed, observed + timedelta(minutes=59))
    assert by_key[('17', datetime(2026, 12, 21, 11))][3:6] == ('x', None, 'invalid')
    assert by_key[('18', datetime(2026, 12, 21, 10))][4:6] == (0.0, 'good')


@pytest.mark.parametrize('obs_id,raw,expected', [
    ('TX01', '12.5', ('12.5', 12.5, 'good')), ('TX01', '-99.5', ('-99.5', None, 'invalid')),
    ('TX01', 'X', ('X', None, 'invalid')), ('TX01', None, (None, None, 'invalid')),
    ('WD02', '990', ('990', None, 'invalid')), ('WD02', '360', ('360', 360.0, 'good')),
    ('RH01', '101', ('101', None, 'invalid')), ('WD01', '-1', ('-1', None, 'invalid')),
    ('PS01', '0', ('0', None, 'invalid')), ('TX01', 'nan', ('nan', None, 'invalid')),
])
def test_cwa_values_follow_training_invalid_codes_and_ranges(obs_id, raw, expected):
    assert obs._cwa_value(obs_id, raw) == expected


def test_cwa_history_rows_convert_time_and_fields(tmp_path, monkeypatch):
    monkeypatch.setattr(obs.settings, 'RUN_ID', 'default', raising=False)
    raw = b'''<cwaopendata xmlns="urn:cwa:gov:tw:cwacommon:0.1"><dataid>O-A0001-001</dataid><dataset>
<Station><StationId>C1</StationId><ObsTime><DateTime>2026-12-22T13:00:00+08:00</DateTime></ObsTime>
<WeatherElement><AirTemperature>18.2</AirTemperature><RelativeHumidity>80</RelativeHumidity><AirPressure>1015.1</AirPressure>
<WindSpeed>3.1</WindSpeed><WindDirection>990</WindDirection></WeatherElement></Station>
<Station><StationId>OTHER</StationId><ObsTime><DateTime>2026-12-22T13:00:00+08:00</DateTime></ObsTime>
<WeatherElement><AirTemperature>1</AirTemperature></WeatherElement></Station></dataset></cwaopendata>'''
    when = datetime(2026, 12, 22, 5, tzinfo=timezone.utc)
    found, statuses = cwa_capture.parse_xml(raw, {'C1'})
    cwa_capture.save_evidence(tmp_path, raw, {'time': when, 'updated': when}, {'C1'}, found, statuses)
    content = next(tmp_path.glob('*.json')).read_bytes()
    rows = obs.cwa_history_rows(content, {'C1'})
    by_obs = {row[2]: row for row in rows}
    assert set(by_obs) == {'TX01', 'RH01', 'PS01', 'WD01', 'WD02'}
    assert all(row[0] == 'C1' and row[1] == datetime(2026, 12, 22, 13) for row in rows)
    assert by_obs['TX01'][3:6] == ('18.2', 18.2, 'good')
    assert by_obs['TX01'][6:] == (datetime(2026, 12, 22, 12, 59), datetime(2026, 12, 22, 13))
    assert by_obs['WD01'][6:] == (datetime(2026, 12, 22, 12, 50), datetime(2026, 12, 22, 12, 59))
    assert by_obs['WD02'][3:6] == ('990', None, 'invalid')
    tampered = json.loads(content)
    tampered['raw_response_hex'] = b'<x/>'.hex()
    with pytest.raises(ValueError):
        obs.cwa_history_rows(json.dumps(tampered).encode(), {'C1'})
    # One invalid capture is skipped instead of blocking the valid ones.
    bad = json.dumps(tampered).encode()
    parse = lambda item: obs.cwa_history_rows(item, {'C1'})
    assert obs.usable_captures([bad, content, b'not json'], parse) == [content]


def window(target, stations=('a', 'b', 'c', 'd'), *, pm25=10.0, drop=()):
    rows = []
    for index, station in enumerate(stations):
        for hour in range(25):
            time = target - pd.Timedelta(hours=hour)
            if (station, hour) in drop:
                continue
            rows.append({'source': 'moe', 'station_id': station, 'cwa_station_id': f'C{index}',
                         'monitor_date': time, 'latitude': 24.9 + index / 100, 'longitude': 121.2,
                         'pm25': pm25 + index, 'temperature': 20.0, 'humidity': 70.0, 'wind_speed': 2.0,
                         'wind_u': -1.0, 'wind_v': -1.0, 'pressure': 1010.0})
    return pd.DataFrame(rows)


def test_usable_window_drops_incomplete_target_inputs_and_counts_full_lags():
    target = pd.Timestamp('2026-12-22 12:00')
    frame = window(target)
    frame.loc[(frame.station_id == 'a') & (frame.monitor_date == target), 'humidity'] = np.nan
    usable, ready = history_plan.usable_window(frame, target)
    assert set(usable.station_id) == {'b', 'c', 'd'} and ready == 3
    usable, ready = history_plan.usable_window(window(target, drop={('b', 24), ('c', 6)}), target)
    assert set(usable.station_id) == {'a', 'b', 'c', 'd'} and ready == 2


def test_plan_enqueues_ready_hours_idempotently_and_requeues_revisions(tmp_path, monkeypatch):
    now = datetime(2026, 12, 22, 4, 30, tzinfo=timezone.utc)  # 12:30 Taipei
    calls, jobs = [], {}
    def enqueue(conn, target, model, geometry, version):
        calls.append((target, version))
        key = (target, version)
        created = key not in jobs
        jobs.setdefault(key, (f'job-{len(jobs)}', sum(t == target for t, _ in jobs) + 1))
        return jobs[key][0], jobs[key][1], created
    monkeypatch.setattr(history_plan.history_jobs, 'enqueue', enqueue)
    values = {'pm25': 10.0}
    def reader(local, mapping):
        if local == pd.Timestamp('2026-12-22 10:00'):
            raise ValueError(history_plan.NO_OBSERVATIONS)
        if local == pd.Timestamp('2026-12-22 09:00'):
            raise ValueError('Duplicate air observations for station and hour.')
        if local == pd.Timestamp('2026-12-22 11:00'):
            return window(local, stations=('a', 'b'))
        return window(local, pm25=values['pm25'])
    options = dict(now=now, hours=4, input_root=tmp_path, mapping=None, geometry='geom-v1', reader=reader)
    first = history_plan.plan(None, **options)
    assert [(r['target'], r['status']) for r in first] == [
        ('2026-12-22T09:00:00', 'invalid_input'), ('2026-12-22T10:00:00', 'waiting_for_input'),
        ('2026-12-22T11:00:00', 'waiting_for_input'), ('2026-12-22T12:00:00', 'enqueued')]
    assert first[-1]['stations'] == 4
    assert [r['status'] for r in history_plan.plan(None, **options)][-1] == 'unchanged'
    values['pm25'] = 11.0  # a revised observation changes the frozen input version
    revised = history_plan.plan(None, **options)[-1]
    assert revised['status'] == 'enqueued' and revised['generation'] == 2
    assert len({version for _, version in calls}) == 2
    assert len(list(tmp_path.rglob('*.json'))) == 2


def test_plan_reports_superseded_input_without_enqueueing(tmp_path, monkeypatch):
    def enqueue(*_args):
        raise ValueError('Input version was superseded; rollback requires an explicit ordering policy.')
    monkeypatch.setattr(history_plan.history_jobs, 'enqueue', enqueue)
    result = history_plan.plan(None, now=datetime(2026, 12, 22, 4, tzinfo=timezone.utc), hours=1,
                               input_root=tmp_path, mapping=None, geometry='g',
                               reader=lambda local, mapping: window(local))
    assert result[0]['status'] == 'superseded_input'


def test_plan_isolates_an_hour_whose_window_cannot_be_frozen(tmp_path, monkeypatch):
    monkeypatch.setattr(history_plan.history_jobs, 'enqueue', lambda *args: ('job', 1, True))
    def reader(local, mapping):
        frame = window(local)
        if local.hour == 11:
            frame.loc[(frame.station_id == 'd') & (frame.monitor_date == local - pd.Timedelta(hours=5)),
                      'monitor_date'] += pd.Timedelta(minutes=30)
        return frame
    result = history_plan.plan(None, now=datetime(2026, 12, 22, 4, tzinfo=timezone.utc), hours=2,
                               input_root=tmp_path, mapping=None, geometry='g', reader=reader)
    assert [item['status'] for item in result] == ['invalid_input', 'enqueued']


def test_plan_fences_a_concurrent_generation(tmp_path, monkeypatch):
    target = datetime(2026, 12, 22, 4, tzinfo=timezone.utc)
    def enqueue(_conn, _target, _model, _geometry, _version, *, expected_generation):
        assert expected_generation == 3
        raise ValueError('Target generation changed')
    monkeypatch.setattr(history_plan.history_jobs, 'enqueue', enqueue)
    result = history_plan.plan(None, now=target, hours=1, input_root=tmp_path,
                               mapping=None, geometry='g', reader=lambda local, mapping: window(local),
                               expected_generations={target: 3})
    assert result[0]['status'] == 'superseded_input'


@pytest.mark.skipif(not os.getenv('HISTORY_STAGING_TEST_URL'), reason='isolated PostgreSQL test URL not supplied')
def test_moe_import_never_overwrites_history_and_applies_realtime_revisions():
    import psycopg2
    stations = [{'station_id': sid, 'latitude': 24.9 + i / 100, 'longitude': 121.2, 'station_name': name,
                 'county': '桃園市'} for i, (sid, name) in enumerate(STATIONS.values())]
    with closing(psycopg2.connect(os.environ['HISTORY_STAGING_TEST_URL'], connect_timeout=5)) as conn:
        with conn.cursor() as cur:
            # Connection-local tables shadow any persistent tables with the same names.
            cur.execute('''CREATE TEMP TABLE moe_stations (station_id varchar PRIMARY KEY, station_name varchar,
                county varchar, location geometry, latitude numeric, longitude numeric, is_active boolean)''')
            cur.execute('''CREATE TEMP TABLE moe_hourly_data (station_id varchar, monitor_date timestamp,
                pollutant_id varchar, pollutant_name varchar, pollutant_eng_name varchar, unit varchar,
                concentration varchar, concentration_numeric numeric, data_quality varchar,
                period_start timestamp, period_end timestamp, source varchar,
                UNIQUE (station_id, monitor_date, pollutant_id))''')
            cur.execute('''INSERT INTO moe_hourly_data VALUES ('17','2026-12-21 10:00','33','細懸浮微粒','PM2.5',
                'μg/m3','9',9,'good','2026-12-21 10:00','2026-12-21 10:59','history')''')
        conn.commit()
        first = moe_capture({'17': [('2026-12-21 10:00', '7'), ('2026-12-21 11:00', '8')]})
        result = obs.import_moe(conn, [first], stations)
        assert result == {'rows': 2, 'inserted': 1, 'updated': 0, 'stations_added': len(stations)}
        assert obs.import_moe(conn, [first], stations) == {'rows': 2, 'inserted': 0, 'updated': 0, 'stations_added': 0}
        revised = moe_capture({'17': [('2026-12-21 11:00', '12')]}, captured='2026-12-22T15:20:00+00:00')
        assert obs.import_moe(conn, [first, revised], stations)['updated'] == 1
        with conn.cursor() as cur:
            cur.execute("SELECT to_char(monitor_date,'HH24'), concentration, source FROM moe_hourly_data ORDER BY 1")
            assert cur.fetchall() == [('10', '9', 'history'), ('11', '12', 'realtime')]
            cur.execute("UPDATE moe_stations SET latitude = latitude + 1 WHERE station_id='17'")
        conn.commit()
        with pytest.raises(ValueError, match='coordinates'):
            obs.import_moe(conn, [first], stations)


def test_range_reader_slices_one_read_into_per_hour_windows():
    calls = []
    now = datetime(2026, 12, 22, 4, 30, tzinfo=timezone.utc)
    full = window(pd.Timestamp('2026-12-22 12:00'))
    def read_range(start, end, mapping):
        calls.append((start, end))
        return full
    reader = history_plan.range_reader(now, 2, None, read_range, 24)
    assert calls == [(pd.Timestamp('2026-12-21 11:00'), pd.Timestamp('2026-12-22 12:00'))]
    part = reader(pd.Timestamp('2026-12-22 11:00'), None)
    assert part.monitor_date.min() == pd.Timestamp('2026-12-21 12:00')
    assert part.monitor_date.max() == pd.Timestamp('2026-12-22 11:00')
    with pytest.raises(ValueError, match='No approved'):
        reader(pd.Timestamp('2026-12-20 00:00'), None)
    def empty(*_args):
        raise ValueError(history_plan.NO_OBSERVATIONS)
    with pytest.raises(ValueError, match='No approved'):
        history_plan.range_reader(now, 2, None, empty, 24)(pd.Timestamp('2026-12-22 12:00'), None)
    def broken(*_args):
        raise ValueError('Duplicate air observations for station and hour.')
    with pytest.raises(ValueError, match='Duplicate'):
        history_plan.range_reader(now, 2, None, broken, 24)
