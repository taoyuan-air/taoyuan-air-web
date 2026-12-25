#!/usr/bin/env python3
"""
氣象署（CWA）即時觀測入庫腳本：每小時存一筆，累積成「過去 24 小時」。

為什麼需要：
  氣象署開放資料 O-A0001-001 提供各測站逐時資料；此腳本只讀每次回應，
  不處理過去資料或中斷期間的回補。cwa_hourly_data 原本靠 CODiS 檔案每月匯入，
  沒有近期資料。測站列表的 24 小時時序圖（/api/explorer/timeseries）
  從 cwa_hourly_data 讀過去資料，所以由本腳本每小時補進去。

流程：
  scripts/run_data_imports.sh（systemd timer 每小時 :25）
    → 本腳本呼叫 O-A0001-001（CountyName=桃園市）
    → 寫入 cwa_hourly_data，source = 'realtime'

設計原則（比照 update_tydep_realtime.py）：
  - ON CONFLICT DO NOTHING：同一小時已存在（含月匯入的 history）就不覆蓋
  - 只寫 cwa_stations 已登錄的測站（外鍵）；其他桃園測站略過並列出
  - 時間區間規則沿用 import_cwa_stations.py：
      TX01 氣溫 / RH01 相對溼度 / PS01 氣壓：瞬時值，前 1 分鐘到該時刻
      WD01 風速 / WD02 風向：前 10 分鐘到前 1 分鐘
  - 降水量 PP01 不存：O-A0001-001 只有「本日累積」，不是時雨量

環境變數：
  CWA_API_KEY        氣象署授權碼（讀 repo 根目錄 .env，找不到再讀 backend/.env）
  POSTGRES_*         同其他匯入腳本

用法：
  python3 scripts/update_cwa_realtime.py
  python3 scripts/update_cwa_realtime.py --dry-run
"""

import argparse
import json
import math
import os
import ssl
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

ROOT_DIR = Path(__file__).parent.parent
sys.path.insert(0, str(Path(__file__).parent))

try:
    from dotenv import load_dotenv
    load_dotenv(ROOT_DIR / '.env')
    load_dotenv(ROOT_DIR / 'backend' / '.env')  # 後端的 CWA_API_KEY 放在這裡；不覆蓋已設定的值
except ImportError:
    pass

import psycopg2  # noqa: E402
from psycopg2.extras import execute_values  # noqa: E402

from import_cwa_stations import DB_CONFIG, clean_value, ensure_cwa_partitions  # noqa: E402

TZ = ZoneInfo('Asia/Taipei')
CWA_URL = 'https://opendata.cwa.gov.tw/api/v1/rest/datastore/O-A0001-001'
HTTP_TIMEOUT = 30

# O-A0001-001 WeatherElement 欄位 → cwa_observations 代碼
ELEMENT_MAP = {
    'AirTemperature':   'TX01',
    'RelativeHumidity': 'RH01',
    'AirPressure':      'PS01',
    'WindSpeed':        'WD01',
    'WindDirection':    'WD02',
}


def gov_ssl_context() -> ssl.SSLContext:
    """氣象署憑證缺 Subject Key Identifier，關閉 X509_STRICT（其餘驗證照常）。"""
    try:
        import certifi
        ctx = ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        ctx = ssl.create_default_context()
    ctx.verify_flags &= ~getattr(ssl, 'VERIFY_X509_STRICT', 0)
    return ctx


def fetch_stations(api_key: str) -> list[dict]:
    qs = urllib.parse.urlencode({'Authorization': api_key, 'CountyName': '桃園市', 'format': 'JSON'})
    req = urllib.request.Request(f'{CWA_URL}?{qs}', headers={'Accept': 'application/json'})
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT, context=gov_ssl_context()) as res:
        body = json.load(res)
    stations = (body.get('records') or {}).get('Station') or []
    # 氣象署有時不套用 CountyName 條件、回傳全台測站，這裡自己再篩一次
    return [s for s in stations if (s.get('GeoInfo') or {}).get('CountyName', '桃園市') == '桃園市']


def station_id_of(st: dict) -> Optional[str]:
    return st.get('StationId') or st.get('StationID')


def parse_obs_time(st: dict) -> Optional[datetime]:
    """'2026-12-07T19:00:00+08:00' → 台灣時間 naive datetime（與 history 資料一致）"""
    raw = (st.get('ObsTime') or {}).get('DateTime')
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw))
    except ValueError:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(TZ).replace(tzinfo=None)
    return dt.replace(second=0, microsecond=0)


def period_for(obs_id: str, t: datetime) -> tuple[datetime, datetime]:
    if obs_id in ('WD01', 'WD02'):
        return t - timedelta(minutes=10), t - timedelta(minutes=1)
    return t - timedelta(minutes=1), t


def build_rows(stations: list[dict], known_ids: set[str]) -> tuple[list[tuple], list[str]]:
    rows: list[tuple] = []
    skipped: list[str] = []
    for st in stations:
        sid = station_id_of(st)
        if not sid:
            continue
        if sid not in known_ids:
            skipped.append(f"{sid}({st.get('StationName', '')})")
            continue
        t = parse_obs_time(st)
        if t is None:
            continue
        elems = st.get('WeatherElement') or {}
        for field, obs_id in ELEMENT_MAP.items():
            raw: Any = elems.get(field)
            if raw is None:
                continue
            conc_str, conc_num, quality = clean_value(raw)
            if conc_num is not None and (
                not math.isfinite(conc_num) or conc_num <= -90
                or (obs_id == 'WD02' and not 0 <= conc_num <= 360)
                or (obs_id == 'WD01' and conc_num < 0)
                or (obs_id == 'RH01' and not 0 <= conc_num <= 100)
                or (obs_id == 'PS01' and conc_num <= 0)
            ):
                # 990 is the CWA code for variable wind direction, not degrees.
                conc_num, quality = None, 'invalid'
            p_start, p_end = period_for(obs_id, t)
            rows.append((sid, t, obs_id, conc_str, conc_num, quality, p_start, p_end, 'realtime'))
    return rows, skipped


def main() -> int:
    parser = argparse.ArgumentParser(description='氣象署即時觀測每小時入庫')
    parser.add_argument('--dry-run', action='store_true', help='只抓資料、不寫入資料庫')
    args = parser.parse_args()

    api_key = os.getenv('CWA_API_KEY')
    if not api_key:
        print('[ERROR] 找不到 CWA_API_KEY（請確認 .env 或 backend/.env）')
        return 1

    try:
        stations = fetch_stations(api_key)
    except Exception as err:  # noqa: BLE001
        # 只印錯誤類型，避免把含授權碼的網址印進 log
        print(f'[ERROR] 氣象署 API 請求失敗：{type(err).__name__}')
        return 1
    print(f'[CWA] 取得桃園市 {len(stations)} 個測站')
    if not stations:
        return 1

    conn = psycopg2.connect(**DB_CONFIG)
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT station_id FROM cwa_stations')
            known_ids = {r[0] for r in cur.fetchall()}

        rows, skipped = build_rows(stations, known_ids)
        times = sorted({r[1] for r in rows})
        print(f'[CWA] 可寫入 {len(rows)} 筆，觀測時間：{", ".join(f"{t:%m/%d %H:%M}" for t in times) or "無"}')
        if skipped:
            print(f'[CWA] 略過未登錄於 cwa_stations 的測站：{", ".join(skipped)}')

        if args.dry_run:
            for r in rows[:10]:
                print('  ', r[0], f'{r[1]:%Y-%m-%d %H:%M}', r[2], r[4], r[5])
            print('[DRY-RUN] 未寫入資料庫')
            return 0

        if not rows:
            return 0

        # 本月與下個月的分區先建好，避免跨月時資料掉進 default 分區
        now = datetime.now(TZ).replace(tzinfo=None)
        try:
            ensure_cwa_partitions(conn, [*times, now + timedelta(days=32)])
            conn.commit()
        except psycopg2.Error as err:
            # default 分區已有該月資料時無法再建月分區；資料仍會寫進 default，不中斷
            conn.rollback()
            print(f'[WARN] 建立分區失敗，資料將寫入 default 分區：{err.pgerror or err}')
        with conn.cursor() as cur:
            execute_values(
                cur,
                """
                INSERT INTO cwa_hourly_data
                (station_id, monitor_date, observation_id, concentration, concentration_numeric,
                 data_quality, period_start, period_end, source)
                VALUES %s
                ON CONFLICT (station_id, monitor_date, observation_id) DO NOTHING
                """,
                rows,
            )
            inserted = cur.rowcount if cur.rowcount > 0 else 0
        conn.commit()
        print(f'[CWA] 新增 {inserted} 筆（重複的已略過）')
        return 0
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == '__main__':
    sys.exit(main())
