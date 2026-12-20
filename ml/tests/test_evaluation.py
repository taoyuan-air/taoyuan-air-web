import numpy as np
import pandas as pd
import pytest
from taoyuan_ml.evaluation import comparison, spatial_validation


class Model:
    def predict(self, frame):
        return np.zeros(len(frame))


def test_mape_uses_mean_of_percentages_and_excludes_only_zero_actuals():
    from taoyuan_ml.evaluation.metrics import percentage_metrics, _metrics
    result = percentage_metrics([0., 1., 20.], [50., 3., 24.])
    assert result['mape'] == pytest.approx(110.)
    assert result['mape_n'] == 2
    assert result['mape_excluded_zero'] == 1
    # Excluding zero actuals from MAPE must not change the MAE population.
    metrics = _metrics(np.array([0., 1., 20.]), np.array([50., 3., 24.]), 35.)
    assert metrics['mae'] == pytest.approx(56 / 3)
    assert percentage_metrics([0.1], [0.3])['mape'] == pytest.approx(200.)


def test_mape_all_zero_actuals_are_unavailable_and_json_safe():
    import json
    from taoyuan_ml.evaluation.metrics import percentage_metrics
    result = percentage_metrics([0., 0.], [0., 2.])
    assert result == {'mape': None, 'mape_n': 0, 'mape_excluded_zero': 2}
    json.dumps(result, allow_nan=False)


def test_mape_rejects_invalid_or_unpaired_arrays():
    from taoyuan_ml.evaluation.metrics import percentage_metrics
    for actual, predicted in [([1.], [float('nan')]), ([float('inf')], [1.]), ([1.], [1., 2.])]:
        with pytest.raises(ValueError):
            percentage_metrics(actual, predicted)
    with pytest.raises(ValueError, match='nonnegative'):
        percentage_metrics([-1.], [1.])


def test_concentration_groups_use_actuals_and_include_each_boundary_once():
    from taoyuan_ml.evaluation.metrics import concentration_metrics, percentage_metrics
    actual = np.array([0., 1., 4.999, 5., 9.999, 10., 15., 25., 35., 100.])
    predicted = actual + 2
    rows = concentration_metrics(actual, predicted)
    assert [row['n'] for row in rows] == [3, 2, 1, 1, 1, 2]
    assert rows[0]['mape_n'] == 2 and rows[0]['mape_excluded_zero'] == 1
    assert rows[-1]['upper'] is None
    # Reconciling by sample counts must recover the overall metrics.
    assert sum(row['n'] for row in rows) == len(actual)
    assert sum(row['mae'] * row['n'] for row in rows) / len(actual) == pytest.approx(2.)
    assert sum(row['mape'] * row['mape_n'] for row in rows) / 9 == pytest.approx(percentage_metrics(actual, predicted)['mape'])
    assert rows[0]['mape'] == pytest.approx((2 / 1 + 2 / 4.999) * 50)


def test_concentration_groups_preserve_empty_and_all_zero_groups():
    import json
    from taoyuan_ml.evaluation.metrics import concentration_metrics
    rows = concentration_metrics([0., 0.], [1., 3.])
    assert rows[0]['mae'] == 2.
    assert rows[0]['mape'] is None and rows[0]['mape_excluded_zero'] == 2
    assert all(row['n'] == 0 and row['mae'] is None and row['mape'] is None for row in rows[1:])
    json.dumps(rows, allow_nan=False)
    with pytest.raises(ValueError, match='nonnegative'):
        concentration_metrics([-1.], [1.])


def test_short_evaluation_range_preserves_historical_features(station_data, monkeypatch):
    monkeypatch.setattr(comparison, '_kriging_correction', lambda *args: 0.)
    monkeypatch.setattr(spatial_validation, '_kriging_correction', lambda *args: 0.)
    start = pd.Timestamp('2025-07-01 12:00')
    end = start + pd.Timedelta(hours=5)
    loo = spatial_validation.run_loo(station_data, Model(), (start,end), max_hours=10)
    assert len(loo) == 4
    assert loo.sample_count.tolist() == [6] * 4
    report = comparison.run_comparison(station_data, Model(), (start,end), max_hours=10)
    assert len(report) == 3
    assert report.n_samples.tolist() == [24] * 3


def test_point_rolling_uses_bounded_window_with_identical_values(station_data, monkeypatch):
    from taoyuan_ml.evaluation import point_features
    from taoyuan_ml.features.temporal import _add_station_rolling_stats
    target = pd.Timestamp('2025-07-01 12:00')
    remaining = station_data[station_data.station_id != 'S0']
    observed_sizes = []
    def bounded(stations, window, time, column):
        assert window.monitor_date.nunique() <= 9
        observed_sizes.append(len(window))
        actual = _add_station_rolling_stats(stations, window, time, column)
        expected = _add_station_rolling_stats(stations, remaining, time, column)
        pd.testing.assert_frame_equal(actual, expected)
        return actual
    monkeypatch.setattr(point_features, '_add_station_rolling_stats', bounded)
    stations, point = point_features._build_station_features(25.,121.1,target,remaining)
    assert stations is not None and point is not None
    assert observed_sizes and max(observed_sizes) < len(remaining)
