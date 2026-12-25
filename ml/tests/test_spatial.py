import numpy as np
import pandas as pd
import pytest
from taoyuan_ml.evaluation.calibration import save_calibration
from taoyuan_ml.spatial.uncertainty import load_thresholds, assign_confidence_level
from taoyuan_ml.spatial.interpolation import _idw, kriging_residual


def test_calibration_survives_reload(storage):
    save_calibration({'high_dist_km': 6.0, 'med_dist_km': 10.0, 'corr': np.nan})
    load_thresholds()
    frame = pd.DataFrame({'nearest_station_distance':[5.0,9.0,12.0],
                          'station_count_within_5km':[2,0,0], 'station_count_within_10km':[3,2,0]})
    assert assign_confidence_level(frame).confidence_level.tolist() == ['high','medium','low']


def test_idw_constant_and_exact_station_values():
    grid = pd.DataFrame({'latitude':[25.0,25.5], 'longitude':[121.0,121.5]}, index=[5,9])
    stations = pd.DataFrame({'latitude':[25.0,26.0], 'longitude':[121.0,122.0], 'value':[10.0,30.0]})
    result = _idw(grid, stations, 'value')
    np.testing.assert_allclose(result, [10.0,20.0], atol=1e-8)


def test_constant_kriging_residuals_need_no_variogram_fit():
    stations = pd.DataFrame({'latitude':[25.,25.1,25.2], 'longitude':[121.,121.1,121.3]})
    grid = pd.DataFrame({'latitude':[25.,25.05], 'longitude':[121.05,121.15]})
    for value in (0.0, 2.5):
        stations['residual'] = value
        correction, variance = kriging_residual(grid, stations)
        np.testing.assert_allclose(correction, value)
        np.testing.assert_allclose(variance, 0.0)


def test_pm25_calibration_does_not_leak_into_other_variables(storage):
    save_calibration({'high_dist_km': 6., 'med_dist_km': 10., 'corr': 0.8})
    load_thresholds('pm25')
    grid = pd.DataFrame({'nearest_station_distance':[5.],
        'station_count_within_5km':[2], 'station_count_within_10km':[3]})
    assert assign_confidence_level(grid).confidence_level.tolist() == ['high']
    load_thresholds('humidity')
    assert assign_confidence_level(grid).confidence_level.tolist() == ['medium']


def test_non_pm25_grid_uses_all_six_rolling_hours(storage, station_data, monkeypatch):
    from taoyuan_ml.spatial import predict
    from taoyuan_ml.features.temporal import _add_station_rolling_stats
    station_data['is_raining'] = 0
    monkeypatch.setattr(predict, 'load_station_data', lambda variable: station_data)
    class Model:
        def predict(self, frame):
            return np.zeros(len(frame))
    monkeypatch.setattr(predict, 'load_model', lambda *args: Model())
    monkeypatch.setattr(predict, 'kriging_residual', lambda grid, stations: (np.zeros(len(grid)), np.zeros(len(grid))))
    monkeypatch.setattr(predict, 'build_grid', lambda: pd.DataFrame({'latitude':[25.01], 'longitude':[121.12]}))
    checked = []
    def check_window(stations, window, time, column):
        expected = _add_station_rolling_stats(stations, station_data, time, column)
        actual = _add_station_rolling_stats(stations, window, time, column)
        pd.testing.assert_frame_equal(actual, expected)
        checked.append(True)
        return actual
    monkeypatch.setattr(predict, '_add_station_rolling_stats', check_window)
    predict.predict_grid(pd.Timestamp('2025-07-01 12:00'), 'humidity')
    assert checked


def test_xgboost_only_prediction_skips_kriging(storage, station_data, monkeypatch):
    from taoyuan_ml.spatial import predict
    monkeypatch.setattr(predict, 'load_station_data', lambda variable: station_data)
    calls = []
    class Model:
        def predict(self, frame):
            calls.append(len(frame))
            return np.full(len(frame), 12.5)
    monkeypatch.setattr(predict, 'load_model', lambda *args: Model())
    monkeypatch.setattr(predict, 'kriging_residual', lambda *args: pytest.fail('Kriging must not run'))
    grid = pd.DataFrame({'latitude': [25.01], 'longitude': [121.12]}, index=[42])
    original = grid.copy()
    result = predict.predict_grid(pd.Timestamp('2025-07-01 12:00'), grid=grid, include_kriging=False)
    assert result.pm25_xgb.tolist() == [12.5]
    assert result.index.tolist() == [42]
    assert 'pm25_kriging' not in result and 'pm25_final' not in result
    assert calls == [1]
    pd.testing.assert_frame_equal(grid, original)


def test_injected_observation_window_matches_saved_dataset(storage, station_data, monkeypatch):
    from taoyuan_ml.spatial import predict

    class Model:
        def predict(self, frame):
            return frame['lag_1h'].to_numpy()

    monkeypatch.setattr(predict, 'load_station_data', lambda variable: station_data)
    monkeypatch.setattr(predict, 'load_model', lambda *args: Model())
    verified = []
    monkeypatch.setattr(predict, 'verify_run', lambda: verified.append(True))
    target = pd.Timestamp('2025-07-01 12:00')
    grid = pd.DataFrame({'latitude': [25.01], 'longitude': [121.12]})
    expected = predict.predict_grid(target, grid=grid, include_kriging=False)
    window = station_data[station_data.monitor_date.between(target - pd.Timedelta(hours=24), target)].copy()
    original = window.copy(deep=True)
    actual = predict.predict_grid(target, grid=grid, include_kriging=False, station_data=window)
    pd.testing.assert_frame_equal(actual, expected)
    pd.testing.assert_frame_equal(window, original)
    assert verified == [True]
    assert actual.attrs['stations'] == expected.attrs['stations']
    at_target = station_data[station_data.monitor_date == target].drop_duplicates('station_id')
    assert {item['station_id'] for item in actual.attrs['stations']} <= set(at_target.station_id.astype(str))
    assert len(actual.attrs['stations']) >= 3


def test_injected_observations_reject_duplicate_and_ambiguous_times(storage, station_data, monkeypatch):
    from taoyuan_ml.spatial import predict

    monkeypatch.setattr(predict, 'load_model', lambda *args: pytest.fail('invalid input must not load a model'))
    target = pd.Timestamp('2025-07-01 12:00')
    duplicate = pd.concat([station_data, station_data.iloc[[0]]], ignore_index=True)
    with pytest.raises(ValueError, match='unique'):
        predict.predict_grid(target, station_data=duplicate)
    zoned = station_data.copy()
    zoned['monitor_date'] = zoned['monitor_date'].dt.tz_localize('Asia/Taipei')
    with pytest.raises(ValueError, match='timezone-naive'):
        predict.predict_grid(target, station_data=zoned)


def test_injected_observations_reject_missing_model_features(storage, station_data, monkeypatch):
    from taoyuan_ml.spatial import predict

    monkeypatch.setattr(predict, 'verify_run', lambda: None)
    monkeypatch.setattr(predict, 'load_model', lambda *args: object())
    target = pd.Timestamp('2025-07-01 12:00')
    station_data.loc[station_data.monitor_date == target, 'temperature'] = np.nan
    with pytest.raises(ValueError, match='non-finite'):
        predict.predict_grid(target, station_data=station_data)


@pytest.mark.parametrize('invalid', [np.inf, np.nan, -1.0])
def test_injected_observations_reject_invalid_rolling_values(storage, station_data, monkeypatch, invalid):
    from taoyuan_ml.spatial import predict

    monkeypatch.setattr(predict, 'verify_run', lambda: None)
    monkeypatch.setattr(predict, 'load_model', lambda *args: object())
    target = pd.Timestamp('2025-07-01 12:00')
    # Four hours back participates in rolling features but is not a configured lag.
    station_data.loc[(station_data.station_id == 'S0') &
                     (station_data.monitor_date == target - pd.Timedelta(hours=4)), 'pm25'] = invalid
    with pytest.raises(ValueError, match='non-finite|non-negative'):
        predict.predict_grid(target, station_data=station_data)


@pytest.mark.parametrize('lag', [1, 2, 3, 6, 12, 24])
def test_injected_lags_require_three_complete_stations(storage, station_data, monkeypatch, lag):
    from taoyuan_ml.spatial import predict
    monkeypatch.setattr(predict, 'verify_run', lambda: None)
    monkeypatch.setattr(predict, 'load_model', lambda *args: object())
    target = pd.Timestamp('2025-07-01 12:00')
    three = station_data[station_data.station_id.isin(['S0', 'S1', 'S2'])].copy()
    missing = (three.station_id == 'S0') & (three.monitor_date == target - pd.Timedelta(hours=lag))
    with pytest.raises(ValueError, match='Not enough stations'):
        predict.predict_grid(target, station_data=three.loc[~missing])


def test_injected_features_follow_hourly_lags_rolling_and_neighbors(storage, station_data, monkeypatch):
    from taoyuan_ml.spatial import predict
    monkeypatch.setattr(predict, 'verify_run', lambda: None)
    captured = []
    class Model:
        def predict(self, features):
            captured.append(features.copy())
            return np.zeros(len(features))
    monkeypatch.setattr(predict, 'load_model', lambda *args: Model())
    target = pd.Timestamp('2025-07-01 12:00')
    # The grid is exactly on S0. Leave a non-lag hour missing to check that
    # rolling windows use available observations rather than older rows.
    frame = station_data.loc[~((station_data.station_id == 'S0') &
        (station_data.monitor_date == target - pd.Timedelta(hours=4)))].copy()
    grid = pd.DataFrame({'latitude': [25.0], 'longitude': [121.1]})
    predict.predict_grid(target, grid=grid, include_kriging=False, station_data=frame)
    features = captured[0].iloc[0]
    for lag in [1, 2, 3, 6, 12, 24]:
        value = frame.loc[(frame.station_id == 'S0') &
                          (frame.monitor_date == target - pd.Timedelta(hours=lag)), 'pm25'].iloc[0]
        assert features[f'lag_{lag}h'] == pytest.approx(value)
    def values(hours):
        return [frame.loc[(frame.station_id == 'S0') &
                (frame.monitor_date == target - pd.Timedelta(hours=h)), 'pm25'].iloc[0] for h in hours]
    assert features.rolling_mean_3h == pytest.approx(np.mean(values([1, 2, 3])))
    assert features.rolling_mean_6h == pytest.approx(np.mean(values([1, 2, 3, 5, 6])))
    assert features.rolling_std_6h == pytest.approx(np.std(values([1, 2, 3, 5, 6]), ddof=1))
    for index, station in [(1, 'S0'), (2, 'S2')]:
        for lag in (1, 24):
            value = frame.loc[(frame.station_id == station) &
                              (frame.monitor_date == target - pd.Timedelta(hours=lag)), 'pm25'].iloc[0]
            assert features[f'neighbor{index}_lag_{lag}h'] == pytest.approx(value)


def test_injected_features_follow_nondefault_lag_configuration(storage, station_data, monkeypatch):
    from taoyuan_ml.spatial import predict
    config = {**predict.VARIABLES['pm25'], 'lag_hours': [1, 4, 8]}
    monkeypatch.setitem(predict.VARIABLES, 'pm25', config)
    monkeypatch.setattr(predict, 'verify_run', lambda: None)
    captured = []
    class Model:
        def predict(self, features):
            captured.append(features.copy())
            return np.zeros(len(features))
    monkeypatch.setattr(predict, 'load_model', lambda *args: Model())
    target = pd.Timestamp('2025-07-01 12:00')
    grid = pd.DataFrame({'latitude': [25.0], 'longitude': [121.1]})
    predict.predict_grid(target, grid=grid, include_kriging=False, station_data=station_data)
    features = captured[0].iloc[0]
    def value(station, hour):
        return station_data.loc[(station_data.station_id == station) &
                                (station_data.monitor_date == target - pd.Timedelta(hours=hour)), 'pm25'].iloc[0]
    for lag in [1, 4, 8]:
        assert features[f'lag_{lag}h'] == pytest.approx(value('S0', lag))
    assert features.rolling_mean_6h == pytest.approx(np.mean([value('S0', lag) for lag in range(1, 7)]))
    for index, station in [(1, 'S0'), (2, 'S2')]:
        for lag in [1, 8]:
            assert features[f'neighbor{index}_lag_{lag}h'] == pytest.approx(value(station, lag))
    assert 'lag_24h' not in features and 'neighbor1_lag_24h' not in features

    three = station_data[station_data.station_id.isin(['S0', 'S1', 'S2'])]
    incomplete = three.loc[~((three.station_id == 'S0') &
                             (three.monitor_date == target - pd.Timedelta(hours=8)))]
    with pytest.raises(ValueError, match='Not enough stations'):
        predict.predict_grid(target, grid=grid, include_kriging=False, station_data=incomplete)


def test_injected_rejects_changed_coordinates_and_nonfinite_generated_features(storage, station_data, monkeypatch):
    from taoyuan_ml.spatial import predict
    monkeypatch.setattr(predict, 'verify_run', lambda: None)
    monkeypatch.setattr(predict, 'load_model', lambda *args: object())
    target = pd.Timestamp('2025-07-01 12:00')
    moved = station_data.copy()
    moved.loc[(moved.station_id == 'S0') & (moved.monitor_date == target - pd.Timedelta(hours=1)), 'latitude'] += .01
    with pytest.raises(ValueError, match='coordinates changed'):
        predict.predict_grid(target, station_data=moved)
    monkeypatch.setattr(predict, '_idw', lambda grid, stations, column: np.full(len(grid), np.inf))
    with pytest.raises(ValueError, match='generated model features'):
        predict.predict_grid(target, station_data=station_data, grid=pd.DataFrame({'latitude': [25.], 'longitude': [121.1]}))


@pytest.mark.parametrize('value', [np.nan, np.inf])
def test_injected_rejects_invalid_rolling_features_before_interpolation(storage, station_data, monkeypatch, value):
    from taoyuan_ml.spatial import predict
    monkeypatch.setattr(predict, 'verify_run', lambda: None)
    monkeypatch.setattr(predict, 'load_model', lambda *args: object())
    original = predict._add_station_rolling_stats
    def invalid_rolling(*args):
        result = original(*args)
        result.iloc[0, result.columns.get_loc('rolling_mean_3h')] = value
        return result
    monkeypatch.setattr(predict, '_add_station_rolling_stats', invalid_rolling)
    monkeypatch.setattr(predict, '_idw', lambda *args: pytest.fail('must reject before interpolation'))
    with pytest.raises(ValueError, match='rolling model features'):
        predict.predict_grid(pd.Timestamp('2025-07-01 12:00'), station_data=station_data,
                             grid=pd.DataFrame({'latitude': [25.], 'longitude': [121.1]}),
                             include_kriging=False)


def test_injected_stops_when_run_verification_fails(storage, station_data, monkeypatch):
    from taoyuan_ml.spatial import predict
    def reject():
        raise ValueError('run integrity failure')
    monkeypatch.setattr(predict, 'verify_run', reject)
    monkeypatch.setattr(predict, 'load_model', lambda *args: pytest.fail('unverified model must not load'))
    with pytest.raises(ValueError, match='run integrity failure'):
        predict.predict_grid(pd.Timestamp('2025-07-01 12:00'), station_data=station_data)


def test_injected_kriging_rejects_invalid_station_features(storage, station_data, monkeypatch):
    from taoyuan_ml.spatial import predict
    monkeypatch.setattr(predict, 'verify_run', lambda: None)
    calls = []
    class Model:
        def predict(self, features):
            calls.append(len(features))
            return np.zeros(len(features))
    monkeypatch.setattr(predict, 'load_model', lambda *args: Model())
    original = predict._add_station_neighbor_lags
    def invalid_neighbors(stations, lags):
        result = original(stations, lags)
        result.iloc[0, result.columns.get_loc('neighbor1_lag_1h')] = np.nan
        return result
    monkeypatch.setattr(predict, '_add_station_neighbor_lags', invalid_neighbors)
    with pytest.raises(ValueError, match='Stations contain missing or non-finite'):
        predict.predict_grid(pd.Timestamp('2025-07-01 12:00'), station_data=station_data,
                             grid=pd.DataFrame({'latitude': [25.], 'longitude': [121.1]}))
    assert calls == [1]
