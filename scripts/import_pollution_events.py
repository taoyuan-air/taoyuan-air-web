#!/usr/bin/env python3
"""
歷史高污染事件匯入

CSV 欄位（前 7 欄；右側的統計表不讀）：
  區域事件編號, 開始日期, 結束日期, 達標測站數, 事件總天數, 達標測站, 季節
  1, 2008/3/21, 2008/3/21, 6, 1, "中壢, 大園, 平鎮, 桃園, 觀音, 龍潭", 春季

匯入前會逐筆檢查（任一筆不符就整個檔案不匯入）：
  - 編號是正整數、日期格式正確、結束日 ≥ 開始日
  - 事件總天數 = 結束 − 開始 + 1
  - 達標測站數 = 達標測站清單的數量，且測站都是桃園 6 站之一
  - 季節與開始月份一致（春 3–5、夏 6–8、秋 9–11、冬 12–2）

用法（專案根目錄）：
  python3 scripts/import_pollution_events.py --dry-run
  python3 scripts/import_pollution_events.py
  python3 scripts/import_pollution_events.py --pollutant O3 --file 某路徑/臭氧高污染事件列表.csv
"""

import argparse
import csv
import os
import sys
from datetime import date, datetime
from pathlib import Path

try:
    import psycopg2
    from psycopg2.extras import execute_values
except ImportError:
    print('[ERROR] 請先安裝 psycopg2：pip3 install psycopg2-binary')
    sys.exit(1)

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / '.env')
except ImportError:
    pass

ROOT_DIR = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT_DIR / 'data' / 'raw' / 'pollution-events'
DEFAULT_FILES = {
    'O3':    RAW_DIR / 'O3_events.csv',
    'PM2.5': RAW_DIR / 'PM25_events.csv',
}

DB_CONFIG = {
    'host':     os.getenv('POSTGRES_HOST',     'localhost'),
    'port':     os.getenv('POSTGRES_PORT',     '5432'),
    'database': os.getenv('POSTGRES_DB',       'taoyuan_air'),
    'user':     os.getenv('POSTGRES_USER',     'taoyuan_user'),
    'password': os.getenv('POSTGRES_PASSWORD'),
}

STATIONS = {'中壢', '大園', '平鎮', '桃園', '觀音', '龍潭'}
SEASON_OF_MONTH = {12: '冬季', 1: '冬季', 2: '冬季', 3: '春季', 4: '春季', 5: '春季',
                   6: '夏季', 7: '夏季', 8: '夏季', 9: '秋季', 10: '秋季', 11: '秋季'}
EXPECTED_HEADER = ['區域事件編號', '開始日期', '結束日期', '達標測站數', '事件總天數', '達標測站', '季節']


def parse_date(s: str) -> date:
    return datetime.strptime(s.strip(), '%Y/%m/%d').date()


def read_events(path: Path) -> tuple[list[dict], list[str]]:
    """讀檔並檢查，回傳 (事件清單, 錯誤訊息)。"""
    with open(path, encoding='utf-8-sig', newline='') as f:
        rows = list(csv.reader(f))
    if not rows:
        return [], ['檔案是空的']

    header = [h.strip() for h in rows[0][:7]]
    if header != EXPECTED_HEADER:
        return [], [f'表頭不符：{header}（應為 {EXPECTED_HEADER}）']

    events, errors = [], []
    for line_no, row in enumerate(rows[1:], start=2):
        if not row or not row[0].strip():
            continue                                    # 右側統計表下方的空列
        try:
            no, s, e, cnt, days, st, season = (c.strip() for c in row[:7])
            start, end = parse_date(s), parse_date(e)
            stations = [x.strip() for x in st.split(',') if x.strip()]
            ev = {
                'event_no': int(no), 'start_date': start, 'end_date': end,
                'station_count': int(cnt), 'total_days': int(days),
                'stations': stations, 'season': season,
            }
        except (ValueError, IndexError) as exc:
            errors.append(f'第 {line_no} 列格式錯誤：{exc}')
            continue

        tag = f"第 {line_no} 列（編號 {ev['event_no']}）"
        if end < start:
            errors.append(f'{tag}：結束日早於開始日')
        if ev['total_days'] != (end - start).days + 1:
            errors.append(f"{tag}：事件總天數 {ev['total_days']} ≠ {(end - start).days + 1}")
        if ev['station_count'] != len(stations):
            errors.append(f"{tag}：達標測站數 {ev['station_count']} ≠ 清單 {len(stations)} 站")
        unknown = set(stations) - STATIONS
        if unknown:
            errors.append(f'{tag}：未知測站 {sorted(unknown)}')
        if len(set(stations)) != len(stations):
            errors.append(f'{tag}：測站重複')
        if SEASON_OF_MONTH[start.month] != season:
            errors.append(f'{tag}：季節「{season}」與開始月份 {start.month} 月不符')
        events.append(ev)

    nos = [e['event_no'] for e in events]
    if len(nos) != len(set(nos)):
        errors.append('區域事件編號有重複')
    return events, errors


def import_events(conn, pollutant: str, events: list[dict], source_file: str) -> int:
    with conn.cursor() as cur:
        cur.execute('DELETE FROM pollution_events WHERE pollutant = %s', (pollutant,))
        deleted = cur.rowcount
        for ev in events:
            cur.execute(
                """
                INSERT INTO pollution_events
                    (pollutant, event_no, start_date, end_date, total_days,
                     station_count, season, source_file)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING event_id
                """,
                (pollutant, ev['event_no'], ev['start_date'], ev['end_date'],
                 ev['total_days'], ev['station_count'], ev['season'], source_file),
            )
            event_id = cur.fetchone()[0]
            execute_values(
                cur,
                'INSERT INTO pollution_event_stations (event_id, station) VALUES %s',
                [(event_id, st) for st in ev['stations']],
            )
    return deleted


def main():
    ap = argparse.ArgumentParser(description='歷史高污染事件 CSV → pollution_events')
    ap.add_argument('--pollutant', choices=['O3', 'PM2.5'], default=None,
                    help='只匯入指定污染物（不填則兩個都匯入）')
    ap.add_argument('--file', type=Path, default=None,
                    help='指定 CSV 路徑（需搭配 --pollutant）')
    ap.add_argument('--dry-run', action='store_true', help='只檢查，不寫入資料庫')
    args = ap.parse_args()

    if args.file and not args.pollutant:
        ap.error('--file 需要搭配 --pollutant')

    targets = {args.pollutant: args.file or DEFAULT_FILES[args.pollutant]} if args.pollutant \
        else dict(DEFAULT_FILES)

    print('=' * 60)
    print('歷史高污染事件匯入工具')
    print('=' * 60)

    parsed = {}
    failed = False
    for pollutant, path in targets.items():
        if not path.is_file():
            print(f'[ERROR] {pollutant}：找不到檔案 {path}')
            failed = True
            continue
        events, errors = read_events(path)
        if errors:
            print(f'[ERROR] {pollutant}：{path.name} 檢查失敗，不匯入')
            for msg in errors[:20]:
                print(f'        {msg}')
            failed = True
            continue
        first, last = events[0]['start_date'], events[-1]['end_date']
        print(f'[OK] {pollutant}：{path.name}，{len(events)} 個事件（{first} ～ {last}）')
        parsed[pollutant] = (events, path.name)

    if failed:
        sys.exit(1)
    if args.dry_run:
        print('\n試跑完成（未寫入）')
        return

    if not DB_CONFIG['password']:
        print('[ERROR] 未設定 POSTGRES_PASSWORD（請確認 .env）')
        sys.exit(1)

    conn = psycopg2.connect(**DB_CONFIG)
    try:
        for pollutant, (events, name) in parsed.items():
            deleted = import_events(conn, pollutant, events, name)
            msg = f'寫入 {len(events)} 個事件'
            if deleted:
                msg += f'（取代舊資料 {deleted} 個）'
            print(f'  {pollutant}：{msg}')
        conn.commit()
    except Exception as exc:
        conn.rollback()
        print(f'[ERROR] 寫入失敗，已回滾：{exc}')
        sys.exit(1)
    finally:
        conn.close()

    print('\n匯入完成')


if __name__ == '__main__':
    main()
