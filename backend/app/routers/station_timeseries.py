"""
測站列表：單站 24 小時時序（過去 24 小時 + 未來 24 小時）

GET /api/explorer/timeseries?source=環境部&station=中壢
GET /api/explorer/timeseries?source=桃園市環保局&station=新興
GET /api/explorer/timeseries?source=中大空品站&station=NAQO 中大空品站
GET /api/explorer/timeseries?source=氣象署&station=中壢區      (station 傳行政區)

回傳：
{
  source, station,
  params: [{key, label, unit}],
  past:   [{t: "2026-12-07T18:00", pm25: 12, ...}],   # 時間皆為台灣時間
  future: [{t: "2026-12-08T03:00", temperature: 18, ...}],
  notes:  ["..."]                                    # 資料缺漏說明，前端直接顯示
}

資料來源
- 環境部       過去：環境部開放資料 AQI 歷史資料（MOE_HISTORY_DATASET），即時呼叫 API
- 桃園市環保局 過去：tydep_hourly_data（每小時匯入）
- 中大空品站   過去：NAQO Supabase，整點平均
- 氣象署       未來：F-D0047-005 鄉鎮逐 3 小時預報；過去：cwa_hourly_data
               （scripts/update_cwa_realtime.py 每小時存一筆 O-A0001-001 觀測）
空品目前沒有官方「逐站、逐時」預報，所以空品只有過去。
"""

import logging
import math
import time
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..core.deps import get_current_user
from ..core.limiter import limiter
from ..core.ssl_utils import make_gov_ssl_context
from ..database import get_db
from ..models.user import User
from ..services.naqo_client import (
    NaqoConfigError,
    _pollutant_raw_value,
    fetch_supabase_rows,
    normalize_observed_at,
)
from ..services.naqo_quality import parse_concentration
from .cwa import CWA_BASE, CWA_DISTRICT_STATION_MAP

router = APIRouter(prefix="/explorer", tags=["explorer"])
logger = logging.getLogger(__name__)

TZ = ZoneInfo("Asia/Taipei")
HTTP_TIMEOUT = 15.0
TTL_SECONDS = 10 * 60
WINDOW_HOURS = 24

# 環境部「空氣品質指標(AQI)(歷史資料)」每小時更新，欄位同 aqx_p_432，時間欄位為 datacreationdate
MOE_HISTORY_DATASET = "aqx_p_488"
MOE_HISTORY_URL = f"https://data.moenv.gov.tw/api/v2/{MOE_HISTORY_DATASET}"

SOURCES = {"環境部", "桃園市環保局", "中大空品站", "氣象署"}

AIR_PARAMS = [
    {"key": "aqi", "label": "AQI", "unit": ""},
    {"key": "pm25", "label": "PM2.5", "unit": "μg/m³"},
    {"key": "pm10", "label": "PM10", "unit": "μg/m³"},
    {"key": "o3", "label": "O3", "unit": "ppb"},
    {"key": "no2", "label": "NO2", "unit": "ppb"},
    {"key": "so2", "label": "SO2", "unit": "ppb"},
    {"key": "co", "label": "CO", "unit": "ppm"},
]
WEATHER_PARAMS = [
    {"key": "temperature", "label": "溫度", "unit": "°C"},
    {"key": "humidity", "label": "相對溼度", "unit": "%"},
    {"key": "pop", "label": "降雨機率", "unit": "%"},
    {"key": "windSpeed", "label": "風速", "unit": "m/s"},
]

# 資料庫 / NAQO 測項名稱 → 回傳 key
PARAM_KEY = {
    "PM2.5": "pm25", "PM25": "pm25", "PM10": "pm10", "O3": "o3",
    "NO2": "no2", "SO2": "so2", "CO": "co",
    # 環保局氣象測項（「空品＋氣象」與純「氣象」站）
    "AMB_TEMP": "temperature", "RH": "humidity", "WIND_SPEED": "windSpeed",
}

_cache: Dict[Tuple[str, str], Tuple[dict, float]] = {}


# ─── 小工具 ──────────────────────────────────────────────────────────

def _num(val: Any) -> Optional[float]:
    if isinstance(val, Decimal):
        val = float(val)
    try:
        n = float(val)
    except (TypeError, ValueError):
        return None
    if math.isnan(n) or n < 0:  # 環境部 / 氣象署 以負值（-99 等）表示無效
        return None
    return round(n, 3)


def _hour_key(dt: datetime) -> str:
    """台灣時間、對齊整點的 ISO 字串（不帶時區）"""
    if dt.tzinfo is not None:
        dt = dt.astimezone(TZ).replace(tzinfo=None)
    return dt.replace(minute=0, second=0, microsecond=0).strftime("%Y-%m-%dT%H:%M")


def _parse_tw(raw: Any) -> Optional[datetime]:
    """'2026-12-07 18:00[:00]' 或 ISO（可帶時區）→ 台灣時間 naive datetime"""
    if not raw:
        return None
    s = str(raw).strip().replace("/", "-")
    try:
        dt = datetime.fromisoformat(s.replace(" ", "T"))
    except ValueError:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(TZ).replace(tzinfo=None)
    return dt


def _rows_from_buckets(buckets: Dict[str, Dict[str, List[float]]]) -> List[dict]:
    rows = []
    for t in sorted(buckets):
        row: Dict[str, Any] = {"t": t}
        for key, vals in buckets[t].items():
            if vals:
                row[key] = round(sum(vals) / len(vals), 3)
        rows.append(row)
    return rows


# ─── 環境部：過去 24 小時（開放資料 API） ─────────────────────────────

async def _moe_past(station: str, hours: int = WINDOW_HOURS) -> Tuple[List[dict], List[str]]:
    key = settings.MOE_API_KEY
    if not key:
        return [], ["環境部 API 金鑰未設定，無法取得過去 24 小時資料。"]

    since = (datetime.now(TZ) - timedelta(hours=hours + 1)).strftime("%Y-%m-%d %H:%M:%S")
    params = urlencode({
        "format": "json", "offset": "0", "limit": str(hours + 36),
        "sort": "datacreationdate desc", "api_key": key,
    })
    # filters 的逗號要保持原樣，MOE API 不接受 %2C；多個條件用 | 串接
    # 先用「站名 + 時間」過濾；若 API 不支援時間條件（錯誤或空），改只用站名 + 排序
    site = f"SiteName,EQ,{quote(station)}"
    urls = [
        f"{MOE_HISTORY_URL}?{params}&filters={site}|DataCreationDate,GR,{quote(since)}",
        f"{MOE_HISTORY_URL}?{params}&filters={site}",
    ]
    records: List[dict] = []
    failed = False
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT, verify=make_gov_ssl_context()) as client:
        for url in urls:
            try:
                res = await client.get(url)
                if res.status_code != 200:
                    raise RuntimeError(f"HTTP {res.status_code}")
                body = res.json()
                records = body if isinstance(body, list) else (body.get("records") or [])
                failed = False
            except Exception as err:  # noqa: BLE001
                # 不把含金鑰的網址寫進 log
                logger.warning("[MOE history] %s 失敗: %s", station, type(err).__name__)
                failed = True
                records = []
            if records:
                break
    if failed:
        return [], ["環境部歷史資料 API 暫時無法取得。"]

    cutoff = datetime.now(TZ).replace(tzinfo=None) - timedelta(hours=hours)
    by_hour: Dict[str, dict] = {}
    for r in records:
        if (r.get("sitename") or "") != station:
            continue
        dt = _parse_tw(r.get("datacreationdate"))
        if not dt or dt < cutoff:
            continue
        by_hour[_hour_key(dt)] = {
            "t": _hour_key(dt),
            "aqi": _num(r.get("aqi")),
            "pm25": _num(r.get("pm2.5")),
            "pm10": _num(r.get("pm10")),
            "o3": _num(r.get("o3")),
            "no2": _num(r.get("no2")),
            "so2": _num(r.get("so2")),
            "co": _num(r.get("co")),
        }
    rows = [by_hour[k] for k in sorted(by_hour)]
    return rows, ([] if rows else ["環境部歷史資料 API 沒有回傳這個測站最近 24 小時的資料。"])


# ─── 桃園市環保局：過去 24 小時（資料庫） ─────────────────────────────

async def _tydep_past(db: AsyncSession, station: str) -> Tuple[List[dict], List[str]]:
    # 以該站最新一筆往前推 24 小時，避免 DB 時區與 NOW() 不一致；monitor_date 為台灣時間
    query = text(
        """
        WITH st AS (
            SELECT station_id FROM tydep_stations WHERE station_name = :station LIMIT 1
        ), latest AS (
            SELECT MAX(h.monitor_date) AS max_date
            FROM tydep_hourly_data h JOIN st ON st.station_id = h.station_id
            WHERE h.data_quality = 'good'
        )
        SELECT h.monitor_date, h.parameter_eng_name AS parameter, h.concentration_numeric AS value
        FROM tydep_hourly_data h
        JOIN st ON st.station_id = h.station_id, latest
        WHERE h.monitor_date > latest.max_date - INTERVAL '24 hours'
          AND h.data_quality = 'good'
          AND h.concentration_numeric IS NOT NULL
          AND h.parameter_eng_name IN ('PM2.5', 'PM10', 'O3', 'NO2', 'SO2', 'CO',
                                       'AMB_TEMP', 'RH', 'WIND_SPEED')
        ORDER BY h.monitor_date
        """
    )
    result = await db.execute(query, {"station": station})
    buckets: Dict[str, Dict[str, List[float]]] = defaultdict(lambda: defaultdict(list))
    latest: Optional[datetime] = None
    for row in result.mappings().all():
        v = _num(row["value"])
        k = PARAM_KEY.get(row["parameter"])
        if v is None or not k:
            continue
        buckets[_hour_key(row["monitor_date"])][k].append(v)
        latest = row["monitor_date"]

    rows = _rows_from_buckets(buckets)
    notes: List[str] = []
    if not rows:
        notes.append("資料庫中沒有這個測站的資料。")
    elif latest and datetime.now(TZ).replace(tzinfo=None) - latest > timedelta(hours=3):
        notes.append(f"環保局資料最新到 {latest:%m/%d %H:%M}，顯示的是該時間往前 24 小時。")
    return rows, notes


# ─── 中大空品站：過去 24 小時（Supabase，整點平均） ──────────────────

async def _naqo_past(hours: int = WINDOW_HOURS) -> Tuple[List[dict], List[str]]:
    try:
        rows = await fetch_supabase_rows({
            "select": "*",
            "order": "observed_at.desc",
            "limit": "1000",
        })
    except NaqoConfigError:
        return [], ["中大空品站資料來源尚未設定。"]
    except httpx.HTTPError as err:
        logger.warning("[NAQO timeseries] %s", type(err).__name__)
        return [], ["中大空品站資料暫時無法取得。"]

    parsed = [(normalize_observed_at(r.get("observed_at")), r) for r in rows]
    parsed = [(dt, r) for dt, r in parsed if dt]
    if not parsed:
        return [], ["中大空品站沒有資料。"]

    latest = max(dt for dt, _ in parsed)
    cutoff = latest - timedelta(hours=hours)
    buckets: Dict[str, Dict[str, List[float]]] = defaultdict(lambda: defaultdict(list))
    for dt, r in parsed:
        if dt <= cutoff:
            continue
        for pid in ("PM25", "O3", "CO", "SO2", "NO2"):
            value, quality = parse_concentration(_pollutant_raw_value(r, pid), pid)
            if quality == "good" and value is not None:
                buckets[_hour_key(dt)][PARAM_KEY[pid]].append(float(value))

    notes: List[str] = []
    if datetime.now(TZ) - latest > timedelta(hours=3):
        notes.append(f"中大空品站資料最新到 {latest.astimezone(TZ):%m/%d %H:%M}，顯示的是該時間往前 24 小時。")
    return _rows_from_buckets(buckets), notes


# ─── 氣象署：未來 24 小時（F-D0047-005）＋ 過去（資料庫） ─────────────

def _elem_value(t: dict, field: str) -> Any:
    vals = t.get("ElementValue") or [{}]
    return (vals[0] or {}).get(field)


async def _cwa_future(district: str) -> Tuple[List[dict], List[str]]:
    key = settings.CWA_API_KEY
    if not key:
        return [], ["氣象署 API 金鑰未設定，無法取得預報。"]
    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT, verify=make_gov_ssl_context()) as client:
            res = await client.get(
                f"{CWA_BASE}/F-D0047-005",
                params={"Authorization": key, "LocationsName": "桃園市", "LocationName": district, "format": "JSON"},
            )
        if res.status_code != 200:
            raise RuntimeError(f"HTTP {res.status_code}")
        locations = ((res.json().get("records") or {}).get("Locations") or [{}])[0].get("Location") or []
    except Exception as err:  # noqa: BLE001
        logger.warning("[CWA forecast] %s 失敗: %s", district, type(err).__name__)
        return [], ["氣象署預報暫時無法取得。"]

    loc = next((l for l in locations if l.get("LocationName") == district), None)
    if not loc:
        return [], ["氣象署預報沒有這個行政區。"]

    elems = {e.get("ElementName"): e.get("Time") or [] for e in (loc.get("WeatherElement") or [])}
    now = datetime.now(TZ).replace(tzinfo=None)
    end = now + timedelta(hours=WINDOW_HOURS)
    rows: Dict[str, Dict[str, Any]] = {}

    def put(dt: Optional[datetime], k: str, v: Optional[float]) -> None:
        if dt is None or v is None or dt < now - timedelta(hours=1) or dt > end:
            return
        hk = _hour_key(dt)
        rows.setdefault(hk, {"t": hk})[k] = v

    for t in elems.get("溫度", []):
        put(_parse_tw(t.get("DataTime")), "temperature", _num(_elem_value(t, "Temperature")))
    for t in elems.get("相對濕度", []):
        put(_parse_tw(t.get("DataTime")), "humidity", _num(_elem_value(t, "RelativeHumidity")))
    for t in elems.get("風速", []):
        put(_parse_tw(t.get("DataTime") or t.get("StartTime")), "windSpeed", _num(_elem_value(t, "WindSpeed")))
    for t in elems.get("3小時降雨機率", []):
        put(_parse_tw(t.get("StartTime")), "pop", _num(_elem_value(t, "ProbabilityOfPrecipitation")))

    out = [rows[k] for k in sorted(rows)]
    return out, ([] if out else ["氣象署預報沒有未來 24 小時的資料。"])


async def _cwa_past(db: AsyncSession, district: str) -> Tuple[List[dict], List[str]]:
    note = ["氣象署沒有逐時歷史觀測 API，過去資料由每小時排程累積；目前尚無近 24 小時資料。"]
    station_id = CWA_DISTRICT_STATION_MAP.get(district)
    if not station_id:
        return [], note
    exists = await db.execute(text("SELECT to_regclass('public.cwa_hourly_data') IS NOT NULL"))
    if not exists.scalar():
        return [], note

    # 觀測代碼：TX01 氣溫、RH01 相對溼度、WD01 風速
    query = text(
        """
        SELECT monitor_date, observation_id, concentration_numeric AS value
        FROM cwa_hourly_data
        WHERE station_id = :sid
          AND monitor_date >= :since
          AND data_quality = 'good'
          AND observation_id IN ('TX01', 'RH01', 'WD01')
        ORDER BY monitor_date
        """
    )
    since = datetime.now(TZ).replace(tzinfo=None) - timedelta(hours=WINDOW_HOURS)
    result = await db.execute(query, {"sid": station_id, "since": since})
    key_map = {"TX01": "temperature", "RH01": "humidity", "WD01": "windSpeed"}
    buckets: Dict[str, Dict[str, List[float]]] = defaultdict(lambda: defaultdict(list))
    for row in result.mappings().all():
        v = _num(row["value"])
        if v is not None:
            buckets[_hour_key(row["monitor_date"])][key_map[row["observation_id"]]].append(v)
    rows = _rows_from_buckets(buckets)
    if not rows:
        return rows, note
    if len(rows) < WINDOW_HOURS - 2:
        return rows, [f"過去資料由每小時排程累積中，目前有 {len(rows)} 小時。"]
    return rows, []


# ─── Endpoint ────────────────────────────────────────────────────────

@router.get("/timeseries")
@limiter.limit("30/minute")
async def get_station_timeseries(
    request: Request,
    source: str = Query(..., max_length=20),
    station: str = Query(..., min_length=1, max_length=40),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if source not in SOURCES:
        raise HTTPException(status_code=400, detail="未知的資料來源")

    cache_key = (source, station)
    cached = _cache.get(cache_key)
    if cached and time.time() - cached[1] < TTL_SECONDS:
        return cached[0]

    notes: List[str] = []
    future: List[dict] = []
    if source == "氣象署":
        if station not in CWA_DISTRICT_STATION_MAP:
            raise HTTPException(status_code=400, detail="氣象署請傳入桃園市行政區")
        params = WEATHER_PARAMS
        past, n1 = await _cwa_past(db, station)
        future, n2 = await _cwa_future(station)
        notes += n1 + n2
    else:
        # 環保局有「空品＋氣象」與純「氣象」站，空品與氣象測項都可能出現
        params = AIR_PARAMS + WEATHER_PARAMS if source == "桃園市環保局" else AIR_PARAMS
        if source == "環境部":
            past, n = await _moe_past(station)
        elif source == "桃園市環保局":
            try:
                past, n = await _tydep_past(db, station)
            except Exception as err:  # noqa: BLE001
                logger.warning("[TYDEP timeseries] %s", type(err).__name__)
                await db.rollback()
                past, n = [], ["環保局資料庫暫時無法連線。"]
        else:
            past, n = await _naqo_past()
        notes += n
        notes.append("環保局、環境部、中大空品站目前沒有官方的逐站逐時預報，只顯示過去 24 小時。")

    # 只回傳實際有資料的測項
    present = {k for r in past + future for k in r if k != "t"}
    response = {
        "source": source,
        "station": station,
        "params": [p for p in params if p["key"] in present],
        "past": past,
        "future": future,
        "notes": notes,
    }
    if past or future:
        _cache[cache_key] = (response, time.time())
    return response


# ─── 全部測站資料匯出（CSV，供分析用） ───────────────────────────────

_moe_export_cache: Dict[Tuple[str, int], Tuple[List[dict], float]] = {}


async def _moe_past_cached(station: str, hours: int) -> List[dict]:
    key = (station, hours)
    hit = _moe_export_cache.get(key)
    if hit and time.time() - hit[1] < TTL_SECONDS:
        return hit[0]
    rows, _ = await _moe_past(station, hours)
    if rows:
        _moe_export_cache[key] = (rows, time.time())
    return rows


EXPORT_HEADER = ["來源", "測站", "行政區", "時間", "測項", "數值", "單位", "資料品質", "原始值"]
AIR_UNITS = {p["key"]: p["unit"] for p in AIR_PARAMS}
AIR_LABELS = {p["key"]: p["label"] for p in AIR_PARAMS}
MOE_DISTRICT = {"桃園": "桃園區", "中壢": "中壢區", "平鎮": "平鎮區", "龍潭": "龍潭區", "大園": "大園區", "觀音": "觀音區"}


async def _export_tydep(db: AsyncSession, hours: int) -> List[list]:
    # 以資料庫最新時間往前推（環保局即時資料可能延遲），保留全部測項與資料品質
    query = text(
        """
        SELECT s.station_name, s.district, h.monitor_date, h.parameter_eng_name,
               h.concentration_numeric, h.unit, h.data_quality, h.concentration
        FROM tydep_hourly_data h
        JOIN tydep_stations s ON s.station_id = h.station_id
        WHERE h.monitor_date > (SELECT MAX(monitor_date) FROM tydep_hourly_data)
                               - (:hours * INTERVAL '1 hour')
        ORDER BY s.station_name, h.monitor_date, h.parameter_eng_name
        """
    )
    result = await db.execute(query, {"hours": hours})
    return [
        ["桃園市環保局", r["station_name"], r["district"] or "", r["monitor_date"].strftime("%Y-%m-%d %H:%M"),
         r["parameter_eng_name"], _num(r["concentration_numeric"]) if r["data_quality"] == "good" else "",
         r["unit"] or "", r["data_quality"] or "", r["concentration"] or ""]
        for r in result.mappings().all()
    ]


async def _export_cwa(db: AsyncSession, hours: int) -> List[list]:
    query = text(
        """
        SELECT s.station_name, s.address, h.monitor_date, o.observation_name, h.observation_id,
               h.concentration_numeric, o.unit, h.data_quality, h.concentration
        FROM cwa_hourly_data h
        JOIN cwa_stations s ON s.station_id = h.station_id
        JOIN cwa_observations o ON o.observation_id = h.observation_id
        WHERE h.monitor_date >= :since
        ORDER BY s.station_name, h.monitor_date, h.observation_id
        """
    )
    since = datetime.now(TZ).replace(tzinfo=None) - timedelta(hours=hours)
    result = await db.execute(query, {"since": since})
    out = []
    for r in result.mappings().all():
        district = ""
        addr = r["address"] or ""
        if "市" in addr and "區" in addr:
            district = addr[addr.index("市") + 1: addr.index("區") + 1]
        out.append([
            "氣象署", r["station_name"], district, r["monitor_date"].strftime("%Y-%m-%d %H:%M"),
            f'{r["observation_name"]}({r["observation_id"]})',
            _num(r["concentration_numeric"]) if r["data_quality"] == "good" else "",
            r["unit"] or "", r["data_quality"] or "", r["concentration"] or "",
        ])
    return out


def _wide_to_long(source: str, station: str, district: str, rows: List[dict]) -> List[list]:
    out = []
    for row in rows:
        t = row["t"].replace("T", " ")
        for key, label in AIR_LABELS.items():
            v = row.get(key)
            if v is None:
                continue
            out.append([source, station, district, t, label, v, AIR_UNITS[key], "good", ""])
    return out


@router.get("/export")
@limiter.limit("20/minute")
async def export_all_stations(
    request: Request,
    hours: int = Query(default=24, ge=1, le=168),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    匯出全部來源、全部測站的過去 N 小時資料（長表格式 CSV，UTF-8 BOM，Excel 可直接開）。
    - 環保局、氣象署：資料庫（含全部測項與資料品質）
    - 環境部：AQI 歷史 API（6 站，結果快取 10 分鐘；失敗時退回 gov_cache 最新一筆）
    - 中大空品站：NAQO Supabase 整點平均
    """
    import csv
    import io

    from fastapi.responses import Response

    from ..services.gov_cache import gov_cache

    rows: List[list] = []
    notes: List[str] = []

    for label, fn in (("桃園市環保局", _export_tydep), ("氣象署", _export_cwa)):
        try:
            rows += await fn(db, hours)
        except Exception as err:  # noqa: BLE001
            logger.warning("[export] %s 失敗：%s", label, type(err).__name__)
            await db.rollback()
            notes.append(f"{label}資料庫讀取失敗")

    # 環境部：gov_cache 只存「最新一小時」，過去 N 小時用歷史 API；
    # 結果快取 10 分鐘，連續下載不會重複打政府 API
    moe_latest = {r.get("sitename"): r for r in ((await gov_cache.get_moe()).get("data") or [])}
    for station, district in MOE_DISTRICT.items():
        past = await _moe_past_cached(station, hours)
        if not past and station in moe_latest:
            # 歷史 API 失敗時，至少放最新一筆
            r = moe_latest[station]
            dt = _parse_tw(r.get("datacreationdate"))
            if dt:
                past = [{"t": _hour_key(dt), **{k: _num(r.get(k)) for k in AIR_LABELS}}]
                notes.append(f"環境部{station}：歷史 API 無資料，只有最新一小時")
        rows += _wide_to_long("環境部", station, district, past)
        if not past:
            notes.append(f"環境部{station}：無資料")

    naqo, n = await _naqo_past(hours)
    rows += _wide_to_long("中大空品站", "NAQO 中大空品站", "中壢區", naqo)
    if not naqo:
        notes.append(f"中大空品站：{'；'.join(n) or '無資料'}")

    buf = io.StringIO()
    buf.write("﻿")
    w = csv.writer(buf)
    w.writerow(EXPORT_HEADER)
    w.writerows(rows)
    for note in notes:  # 缺漏說明放在最後，分析時可依「來源」欄過濾掉
        w.writerow(["#說明", note, "", "", "", "", "", "", ""])

    stamp = datetime.now(TZ).strftime("%Y%m%d%H")
    return Response(
        content=buf.getvalue().encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="taoyuan_air_{hours}h_{stamp}.csv"'},
    )
