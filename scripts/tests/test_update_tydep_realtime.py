"""The scheduled importer must retain work after infrastructure failures."""
from pathlib import Path
import importlib.util
import sys
from types import ModuleType
from unittest.mock import patch

import psycopg2
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
dependency = ModuleType('import_tydep_stations')
dependency.PARAMETER_MAP = {}
dependency.connect_db = lambda: None
dependency.ensure_tydep_partitions = lambda *args: None
spec = importlib.util.spec_from_file_location('tydep_recovery_under_test',
    Path(__file__).resolve().parents[2] / 'scripts' / 'update_tydep_realtime.py')
importer = importlib.util.module_from_spec(spec)
with patch.dict(sys.modules, {'import_tydep_stations': dependency}):
    spec.loader.exec_module(importer)


class Connection:
    def __init__(self):
        self.rollbacks = self.commits = 0
        self.closed = False

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def rollback(self):
        self.rollbacks += 1

    def commit(self):
        self.commits += 1

    def close(self):
        self.closed = True


@pytest.fixture
def pending(tmp_path, monkeypatch):
    from datetime import datetime
    first = tmp_path / 'a.csv'
    second = tmp_path / 'b.csv'
    first.write_text('first', encoding='utf-8')
    second.write_text('second', encoding='utf-8')
    row = ('station', datetime(2026, 12, 20, 12), 1, 'name', 'PM2.5',
           'ug/m3', '12', 12., 'good', datetime(2026, 12, 20, 12), datetime(2026, 12, 20, 12, 59))
    conn = Connection()
    monkeypatch.setattr(importer, 'connect_db', lambda: conn)
    monkeypatch.setattr(importer, 'ensure_tydep_partitions', lambda *args: None)
    monkeypatch.setattr(importer, 'parse_file', lambda path: ([row], []))
    monkeypatch.setattr(sys, 'argv', ['update_tydep_realtime', '--dir', str(tmp_path)])
    return conn, first, second


def test_database_failure_preserves_pending_files_and_returns_failure(pending, monkeypatch, capsys):
    conn, first, second = pending
    def fail(*args, **kwargs):
        raise psycopg2.OperationalError('private database URL')
    monkeypatch.setattr(importer, 'execute_batch', fail)
    assert importer.main() == 1
    assert first.exists() and second.exists()
    assert not (first.parent / 'failed').exists()
    assert conn.rollbacks == 1 and conn.commits == 0 and conn.closed
    assert 'private database URL' not in capsys.readouterr().out


@pytest.mark.parametrize('error', [psycopg2.DataError, psycopg2.IntegrityError])
def test_file_rejected_by_database_is_quarantined_without_blocking_later_files(pending, monkeypatch, error):
    conn, first, second = pending
    results = iter([error('value too long'), None])
    def execute(*args, **kwargs):
        result = next(results)
        if result:
            raise result
    monkeypatch.setattr(importer, 'execute_batch', execute)
    assert importer.main() == 1
    assert (first.parent / 'failed' / first.name).exists() and not first.exists()
    assert not second.exists() and len(list((first.parent / 'imported').rglob('*.csv'))) == 1
    assert conn.rollbacks == 1 and conn.commits == 1


def test_next_scheduled_run_retries_retained_files(pending, monkeypatch):
    conn, first, second = pending
    monkeypatch.setattr(importer, 'execute_batch',
                        lambda *args, **kwargs: (_ for _ in ()).throw(psycopg2.OperationalError('offline')))
    assert importer.main() == 1
    monkeypatch.setattr(importer, 'execute_batch', lambda *args, **kwargs: None)
    assert importer.main() == 0
    assert not first.exists() and not second.exists()
    assert len(list((first.parent / 'imported').rglob('*.csv'))) == 2
    assert conn.commits == 2


def test_archive_failure_retains_committed_file_for_idempotent_retry(pending, monkeypatch):
    conn, first, second = pending
    monkeypatch.setattr(importer, 'execute_batch', lambda *args, **kwargs: None)
    monkeypatch.setattr(importer, 'archive', lambda *args, **kwargs: (_ for _ in ()).throw(OSError('disk error')))
    assert importer.main() == 1
    assert first.exists() and second.exists()
    assert conn.commits == 1 and conn.closed


def test_bad_file_is_quarantined_and_nonzero_is_reported(pending, monkeypatch):
    conn, first, second = pending
    def parse(path):
        raise ValueError('bad file')
    monkeypatch.setattr(importer, 'parse_file', parse)
    assert importer.main() == 1
    assert not first.exists() and not second.exists()
    assert (first.parent / 'failed' / first.name).exists()
    assert (first.parent / 'failed' / second.name).exists()
    assert conn.closed


def test_successful_files_are_archived_and_report_success(pending, monkeypatch):
    conn, first, second = pending
    monkeypatch.setattr(importer, 'execute_batch', lambda *args, **kwargs: None)
    assert importer.main() == 0
    assert not first.exists() and not second.exists()
    assert len(list((first.parent / 'imported').rglob('*.csv'))) == 2
    assert conn.commits == 2 and conn.closed


@pytest.mark.parametrize('bad_row,error', [
    ('not-a-time,(局)新興國小,12', '時間無法解析'),
    ('2026/12/20 12:30,(局)新興國小,12', '不是整點'),
    ('2026/12/20 12:00,(局)內壢,12', '不一致'),
    ('2026/12/20 12:00,unknown,12', '未知測站'),
    ('2026/12/20 12:00,(局)新興國小,13', '重複測站'),
])
def test_inconsistent_rows_reject_the_whole_csv(tmp_path, monkeypatch, bad_row, error):
    monkeypatch.setattr(importer, 'PARAMETER_MAP', {
        'pm25': {'id': '33', 'name': '細懸浮微粒', 'eng': 'PM2.5', 'unit': 'ug/m3'}})
    path = tmp_path / 'TYDEP_Xinxing_2026122012.csv'
    path.write_text(',,PM2.5\n,,μg/m3\n2026/12/20 12:00,(局)新興國小,12\n' + bad_row + '\n', encoding='utf-8')
    with pytest.raises(ValueError, match=error):
        importer.parse_file(path)


def test_valid_station_and_time_are_retained_without_replacing_invalid_values(tmp_path, monkeypatch):
    monkeypatch.setattr(importer, 'PARAMETER_MAP', {
        'pm25': {'id': '33', 'name': '細懸浮微粒', 'eng': 'PM2.5', 'unit': 'ug/m3'}})
    path = tmp_path / 'TYDEP_Xinxing_2026122012.csv'
    path.write_text(',,PM2.5\n,,μg/m3\n2026/12/20 12:00,(局)新興國小,12*\n', encoding='utf-8')
    rows, warnings = importer.parse_file(path)
    assert not warnings and len(rows) == 1
    assert rows[0][0] == 'TYDEP_Xinxing'
    assert rows[0][6:9] == ('12*', None, 'invalid')


def test_bad_row_prevents_partial_database_import(tmp_path, monkeypatch):
    monkeypatch.setattr(importer, 'PARAMETER_MAP', {
        'pm25': {'id': '33', 'name': '細懸浮微粒', 'eng': 'PM2.5', 'unit': 'ug/m3'}})
    path = tmp_path / 'TYDEP_Xinxing_2026122012.csv'
    path.write_text(',,PM2.5\n,,μg/m3\n2026/12/20 12:00,(局)新興國小,12\n'
                    '2026/12/20 12:00,(局)內壢,13\n', encoding='utf-8')
    conn = Connection()
    monkeypatch.setattr(importer, 'connect_db', lambda: conn)
    monkeypatch.setattr(importer, 'execute_batch', lambda *args, **kwargs: pytest.fail('must not import'))
    monkeypatch.setattr(sys, 'argv', ['update_tydep_realtime', '--dir', str(tmp_path)])
    assert importer.main() == 1
    assert conn.commits == 0 and (tmp_path / 'failed' / path.name).exists()


def test_unknown_station_in_standard_filename_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(importer, 'PARAMETER_MAP', {
        'pm25': {'id': '33', 'name': '細懸浮微粒', 'eng': 'PM2.5', 'unit': 'ug/m3'}})
    path = tmp_path / 'TYDEP_Unknown_2026122012.csv'
    path.write_text(',,PM2.5\n,,μg/m3\n2026/12/20 12:00,(局)新興國小,12\n', encoding='utf-8')
    with pytest.raises(ValueError, match='檔名含未知測站'):
        importer.parse_file(path)


@pytest.mark.parametrize('unit_row', [',,ppb', ',,', None])
def test_pm25_unit_must_be_explicit_and_supported(tmp_path, monkeypatch, unit_row):
    monkeypatch.setattr(importer, 'PARAMETER_MAP', {
        'pm25': {'id': '33', 'name': '細懸浮微粒', 'eng': 'PM2.5', 'unit': 'ug/m3'}})
    path = tmp_path / 'TYDEP_Xinxing_2026122012.csv'
    path.write_text(',,PM2.5\n' + (unit_row + '\n' if unit_row is not None else '')
                    + '2026/12/20 12:00,(局)新興國小,12\n', encoding='utf-8')
    with pytest.raises(ValueError, match='來源單位'):
        importer.parse_file(path)


@pytest.mark.parametrize('unit', ['ug/m3', 'µg/m3', 'μg/m3', 'µg/m³', 'μg/m³'])
def test_pm25_supported_source_units_are_accepted(tmp_path, monkeypatch, unit):
    monkeypatch.setattr(importer, 'PARAMETER_MAP', {
        'pm25': {'id': '33', 'name': '細懸浮微粒', 'eng': 'PM2.5', 'unit': 'ug/m3'}})
    path = tmp_path / 'TYDEP_Xinxing_2026122012.csv'
    path.write_text(f',,PM2.5\n,,{unit}\n2026/12/20 12:00,(局)新興國小,12\n', encoding='utf-8')
    rows, _ = importer.parse_file(path)
    assert rows[0][5:9] == ('ug/m3', '12', 12., 'good')


def test_ambiguous_duplicate_pm25_columns_are_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(importer, 'PARAMETER_MAP', {
        'pm25': {'id': '33', 'name': '細懸浮微粒', 'eng': 'PM2.5', 'unit': 'ug/m3'}})
    path = tmp_path / 'TYDEP_Xinxing_2026122012.csv'
    path.write_text(',,PM2.5,PM25\n,,ug/m3,ug/m3\n2026/12/20 12:00,(局)新興國小,12,13\n', encoding='utf-8')
    with pytest.raises(ValueError, match='重複欄位'):
        importer.parse_file(path)


def test_unknown_pm25_unit_never_reaches_database(tmp_path, monkeypatch):
    monkeypatch.setattr(importer, 'PARAMETER_MAP', {
        'pm25': {'id': '33', 'name': '細懸浮微粒', 'eng': 'PM2.5', 'unit': 'ug/m3'}})
    path = tmp_path / 'TYDEP_Xinxing_2026122012.csv'
    path.write_text(',,PM2.5\n,,ppb\n2026/12/20 12:00,(局)新興國小,12\n', encoding='utf-8')
    conn = Connection()
    monkeypatch.setattr(importer, 'connect_db', lambda: conn)
    monkeypatch.setattr(importer, 'execute_batch', lambda *args, **kwargs: pytest.fail('must not import'))
    monkeypatch.setattr(sys, 'argv', ['update_tydep_realtime', '--dir', str(tmp_path)])
    assert importer.main() == 1
    assert conn.commits == 0 and (tmp_path / 'failed' / path.name).exists()


@pytest.mark.parametrize('filename,row,error', [
    ('TYDEP_Xinxing_2026122012.csv', '2026/12/20 13:00,(局)新興國小,12', '時間與檔名不一致'),
    ('TYDEP_Xinxing_2026134012.csv', '2026/12/20 12:00,(局)新興國小,12', '檔名時間無法解析'),
    ('TYDEP_Xinxing_2026122012.csv', ',(局)新興國小,12', '缺少時間'),
    ('TYDEP_Xinxing_2026122012.csv', ',,12', '缺少時間'),
])
def test_rejects_missing_and_inconsistent_filename_times(tmp_path, monkeypatch, filename, row, error):
    monkeypatch.setattr(importer, 'PARAMETER_MAP', {
        'pm25': {'id': '33', 'name': '細懸浮微粒', 'eng': 'PM2.5', 'unit': 'ug/m3'}})
    path = tmp_path / filename
    path.write_text(',,PM2.5\n,,ug/m3\n' + row + '\n', encoding='utf-8')
    with pytest.raises(ValueError, match=error):
        importer.parse_file(path)


def test_filename_is_compared_before_period_end_adjustment(tmp_path, monkeypatch):
    from datetime import datetime
    monkeypatch.setattr(importer, 'TIME_IS_PERIOD_END', True)
    monkeypatch.setattr(importer, 'PARAMETER_MAP', {
        'pm25': {'id': '33', 'name': '細懸浮微粒', 'eng': 'PM2.5', 'unit': 'ug/m3'}})
    path = tmp_path / 'TYDEP_Xinxing_2026122012.csv'
    path.write_text(',,PM2.5\n,,ug/m3\n2026/12/20 12:00,(局)新興國小,12\n', encoding='utf-8')
    rows, _ = importer.parse_file(path)
    assert rows[0][1] == datetime(2026, 12, 20, 11)


@pytest.mark.parametrize('raw,expected,quality', [('-1', None, 'invalid'), ('0', 0., 'good'),
                                                   ('12*', None, 'invalid')])
def test_pm25_quality_preserves_raw_value(tmp_path, monkeypatch, raw, expected, quality):
    monkeypatch.setattr(importer, 'PARAMETER_MAP', {
        'pm25': {'id': '33', 'name': '細懸浮微粒', 'eng': 'PM2.5', 'unit': 'ug/m3'}})
    path = tmp_path / 'TYDEP_Xinxing_2026122012.csv'
    path.write_text(f',,PM2.5\n,,ug/m3\n2026/12/20 12:00,(局)新興國小,{raw}\n', encoding='utf-8')
    rows, _ = importer.parse_file(path)
    assert rows[0][6:9] == (raw, expected, quality)
