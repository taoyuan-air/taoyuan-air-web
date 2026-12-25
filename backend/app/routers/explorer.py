from collections import defaultdict
from decimal import Decimal
import math
import re
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.deps import get_current_user
from ..core.limiter import limiter
from ..database import get_db
from ..models.user import User

router = APIRouter(prefix="/explorer", tags=["explorer"])


PARAMETER_LABELS = {
    "PM2.5": "PM2.5",
    "PM25": "PM2.5",
    "PM10": "PM10",
    "O3": "O3",
    "NOX": "NOx",
    "NOx": "NOx",
    "NO2": "NO2",
    "SO2": "SO2",
    "CO": "CO",
}

DISTRICT_BY_STATION_KEYWORD = {
    "桃園": "桃園區",
    "中壢": "中壢區",
    "平鎮": "平鎮區",
    "龍潭": "龍潭區",
    "大園": "大園區",
    "觀音": "觀音區",
    "蘆竹": "蘆竹區",
    "內壢": "中壢區",
    "華亞": "龜山區",
}


def _as_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return float(value)
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _district_for(station_name: str, fallback: Optional[str] = None) -> str:
    if fallback:
        return fallback
    for keyword, district in DISTRICT_BY_STATION_KEYWORD.items():
        if keyword in station_name:
            return district
    return "桃園市"


def _district_from_address(address: Optional[str]) -> Optional[str]:
    if not address:
        return None
    match = re.search(r"桃園市([\u4e00-\u9fff]{1,4}區)", address)
    return match.group(1) if match else None


def _history_record(row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    value = _as_float(row.get("value"))
    if value is None:
        return None

    observed_at = row["observed_at"]
    parameter = PARAMETER_LABELS.get(row["parameter"], row["parameter"])
    station_name = row["station_name"]
    source = row["source"]
    district = _district_for(
        station_name,
        row.get("district") or _district_from_address(row.get("address")),
    )

    return {
        "id": f"{source}:{row['station_id']}:{parameter}:{observed_at.isoformat()}",
        "source": source,
        "station": f"{source} {station_name}",
        "district": district,
        "region": district,
        "parameter": parameter,
        "value": round(value, 3),
        "unit": row.get("unit") or "",
        "time": observed_at.strftime("%m/%d %H:%M"),
        "observedAt": observed_at.isoformat(),
        "passed": value >= 0,
        "trend": "歷史資料",
        "version": "資料庫歷史資料",
        "aqi": 0,
    }


async def _table_exists(db: AsyncSession, table_name: str) -> bool:
    result = await db.execute(
        text("SELECT to_regclass(:table_name) IS NOT NULL"),
        {"table_name": f"public.{table_name}"},
    )
    return bool(result.scalar())


async def _get_latest(db: AsyncSession, table_name: str) -> Optional[str]:
    result = await db.execute(text(f"SELECT MAX(monitor_date) FROM {table_name}"))
    val = result.scalar()
    return val.strftime("%Y-%m-%d") if val else None


async def _fetch_air_history(
    db: AsyncSession,
    table_name: str,
    station_table: str,
    source_name: str,
    days: int,
    parameter_column: str = "pollutant_eng_name",
) -> List[Dict[str, Any]]:
    # TYDEP 的欄位叫 parameter_eng_name，MOE、NAQO 是 pollutant_eng_name
    if parameter_column not in {"pollutant_eng_name", "parameter_eng_name"}:
        raise ValueError(f"unsupported parameter column: {parameter_column}")
    if not await _table_exists(db, table_name):
        return []

    station_extra = ", s.district AS district" if station_table in {"tydep_stations", "naqo_stations"} else ", NULL AS district"
    query = text(
        f"""
        SELECT
            :source_name AS source,
            h.station_id,
            s.station_name,
            h.monitor_date AS observed_at,
            h.{parameter_column} AS parameter,
            h.concentration_numeric AS value,
            h.unit
            {station_extra}
        FROM {table_name} h
        JOIN {station_table} s ON s.station_id = h.station_id
        WHERE h.monitor_date >= NOW() - (:days * INTERVAL '1 day')
          AND h.data_quality = 'good'
          AND h.concentration_numeric IS NOT NULL
          AND h.{parameter_column} IN ('PM2.5', 'PM25', 'PM10', 'O3', 'NOx', 'NOX', 'NO2', 'SO2', 'CO')
        ORDER BY h.monitor_date DESC
        LIMIT 1200
        """
    )
    result = await db.execute(query, {"source_name": source_name, "days": days})
    records: List[Dict[str, Any]] = []
    for row in result.mappings().all():
        record = _history_record(dict(row))
        if record:
            records.append(record)
    return records


async def _fetch_cwa_history(db: AsyncSession, days: int) -> List[Dict[str, Any]]:
    if not await _table_exists(db, "cwa_hourly_data"):
        return []

    query = text(
        """
        SELECT
            '氣象署' AS source,
            h.station_id,
            s.station_name,
            h.monitor_date AS observed_at,
            '氣溫' AS parameter,
            h.concentration_numeric AS value,
            '°C' AS unit,
            NULL AS district,
            s.address
        FROM cwa_hourly_data h
        JOIN cwa_stations s ON s.station_id = h.station_id
        WHERE h.monitor_date >= NOW() - (:days * INTERVAL '1 day')
          AND h.data_quality = 'good'
          AND h.concentration_numeric IS NOT NULL
          AND h.observation_id = 'TX01'
        ORDER BY h.monitor_date DESC
        LIMIT 600
        """
    )
    result = await db.execute(query, {"days": days})
    records: List[Dict[str, Any]] = []
    for row in result.mappings().all():
        record = _history_record(dict(row))
        if record:
            records.append(record)
    return records


@router.get("/tydep/latest")
@limiter.limit("30/minute")
async def get_tydep_latest(
    request: Request,
    hours: int = Query(default=48, ge=1, le=168),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    回傳環保局（桃園市環保局）測站最近一次觀測資料（空品 + 氣象）。
    優先查 hours 小時內的資料；若無（如歷史資料庫尚無 realtime 資料），
    自動 fallback 到資料庫內各站的最新一筆，並標示資料時間。
    
    回傳格式包含：
    - airData: 空氣品質資料 (PM2.5, PM10, O3, NO2, SO2, CO, aqi)
    - weatherData: 氣象資料 (溫度, 風速, 風向, 相對濕度)

    aqi 依「即時空氣品質指標」公式推算（NowCast）：
      PM2.5、PM10：0.5 × 前12h平均 + 0.5 × 前4h平均（前4h需2筆、前12h需6筆有效）
      O3 8h：最近連續8小時移動平均（需6筆以上）
      O3 1h：即時濃度值
      CO 8h：最近連續8小時移動平均（需6筆以上）
      SO2、NO2：即時濃度值（ppb）
    最終 AQI = 各污染物副指標最大值。
    """
    if not await _table_exists(db, "tydep_hourly_data"):
        return {"airData": [], "weatherData": [], "airCount": 0, "weatherCount": 0, "latestAt": None}

    # 先查各測站的最新 monitor_date（空品+氣象 和 純氣象）
    # 只用 station_type 過濾，不限制時間（依賴分區表和索引加速）
    max_date_query = text(
        """
        SELECT s.station_id, s.station_type, MAX(h.monitor_date) AS max_date
        FROM tydep_hourly_data h
        JOIN tydep_stations s ON s.station_id = h.station_id
        WHERE s.station_type IN ('空品＋氣象', '氣象')
          AND h.data_quality = 'good'
          AND h.concentration_numeric IS NOT NULL
        GROUP BY s.station_id, s.station_type
        """
    )
    max_date_result = await db.execute(max_date_query)
    max_dates = {row["station_id"]: {"max_date": row["max_date"], "station_type": row["station_type"]} 
                 for row in max_date_result.mappings().all()}

    if not max_dates:
        return {"airData": [], "weatherData": [], "airCount": 0, "weatherCount": 0, "latestAt": None}

    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    # AQI NowCast 需要各站最新時間往前 12h 的資料。
    # 用 per-station subquery 確保每站都能拿到自己的最新 12h，
    # 避免某幾站資料較舊時被全域的 NOW() - 12h 截斷。
    NOWCAST_HOURS = 12

    query = text(
        """
        SELECT
            s.station_id,
            s.station_name,
            s.district,
            s.station_type,
            h.monitor_date AS observed_at,
            h.parameter_eng_name AS parameter,
            h.concentration_numeric AS value,
            h.unit
        FROM tydep_hourly_data h
        JOIN tydep_stations s ON s.station_id = h.station_id
        JOIN (
            -- 各站各自的最新時間（即時資料可能各站不同步）
            SELECT station_id, MAX(monitor_date) AS max_dt
            FROM tydep_hourly_data
            WHERE data_quality = 'good'
              AND concentration_numeric IS NOT NULL
            GROUP BY station_id
        ) latest ON latest.station_id = h.station_id
        WHERE s.station_type IN ('空品＋氣象', '氣象')
          AND h.monitor_date >= latest.max_dt - (:nowcast_hours * INTERVAL '1 hour')
          AND h.data_quality = 'good'
          AND h.concentration_numeric IS NOT NULL
          AND h.parameter_eng_name IN ('PM2.5', 'PM10', 'O3', 'NO2', 'SO2', 'CO',
                                       'AMB_TEMP', 'WIND_SPEED', 'WIND_ANGLE', 'RH')
        ORDER BY h.monitor_date DESC
        LIMIT 2000
        """
    )
    result = await db.execute(query, {"nowcast_hours": NOWCAST_HOURS})
    rows = result.mappings().all()

    # 分站整理歷史序列（用於 NowCast）
    # air_history: {station_id: {param: [(monitor_date, value), ...]}}（已按時間 DESC 排列）
    air_history: Dict[str, Dict[str, List[Tuple[Any, float]]]] = defaultdict(lambda: defaultdict(list))
    # 氣象只取最新一筆
    air_station_meta: Dict[str, Dict] = {}
    weather_station_map: Dict[str, Dict] = {}

    def format_time(dt) -> str:
        time_diff = abs((now - dt).days)
        if time_diff > 30:
            return dt.strftime("%Y/%m/%d %H:%M")
        return dt.strftime("%m/%d %H:%M")

    for row in rows:
        sid = row["station_id"]
        param = row["parameter"]
        val = _as_float(row["value"])
        if val is None:
            continue
        station_type = row["station_type"]
        obs_time = row["observed_at"]

        # 累積空品歷史序列
        if param in ("PM2.5", "PM10", "O3", "NO2", "SO2", "CO"):
            air_history[sid][param].append((obs_time, val))
            # 記錄站元資料（取第一次遇到的，即最新那筆）
            if sid not in air_station_meta:
                air_station_meta[sid] = {
                    "station": row["station_name"],
                    "district": row["district"] or "觀音區",
                    "latest_time": obs_time,
                    "station_type": station_type,
                }

        # 氣象：只取最新一筆
        elif param in ("AMB_TEMP", "WIND_SPEED", "WIND_ANGLE", "RH"):
            if sid not in weather_station_map:
                weather_station_map[sid] = {
                    "station": row["station_name"],
                    "district": row["district"] or "觀音區",
                    "time": format_time(obs_time),
                    "source": "桃園市環保局",
                    "station_type": station_type,
                    "temperature": None, "windSpeed": None,
                    "windAngle": None, "humidity": None,
                }
            card = weather_station_map[sid]
            if param == "AMB_TEMP" and card["temperature"] is None:
                card["temperature"] = val
            elif param == "WIND_SPEED" and card["windSpeed"] is None:
                card["windSpeed"] = val
            elif param == "WIND_ANGLE" and card["windAngle"] is None:
                card["windAngle"] = val
            elif param == "RH" and card["humidity"] is None:
                card["humidity"] = val

    # ── NowCast AQI 推算 ──────────────────────────────────────────────────
    # 即時副指標對照表（與環境部「即時 AQI」相同，2025 年版）
    # breakpoints[i] = (c_low, c_high, aqi_low, aqi_high)
    PM25_BP = [
        (0.0,  12.4,   0,  50),
        (12.5, 30.4,  51, 100),
        (30.5, 50.4, 101, 150),
        (50.5, 125.4, 151, 200),
        (125.5, 225.4, 201, 300),
        (225.5, 325.4, 301, 400),
        (325.5, 500.4, 401, 500),
    ]
    PM10_BP = [
        (0,   30,   0,  50),
        (31,  75,  51, 100),
        (76, 190, 101, 150),
        (191, 354, 151, 200),
        (355, 424, 201, 300),
        (425, 504, 301, 400),
        (505, 604, 401, 500),
    ]
    O3_8H_BP = [
        (0.000, 0.054,  0,  50),
        (0.055, 0.070, 51, 100),
        (0.071, 0.085, 101, 150),
        (0.086, 0.105, 151, 200),
        (0.106, 0.200, 201, 300),
        # AQI 301+ 改用 O3 1h，O3_8h 不計算
    ]
    O3_1H_BP = [
        # AQI 0-100 不用 O3 1h
        (0.101, 0.134, 101, 150),
        (0.135, 0.204, 151, 200),  # 注意：官網表為 0.165，但取較保守下界
        (0.205, 0.404, 201, 300),
        (0.405, 0.504, 301, 400),
        (0.505, 0.604, 401, 500),
    ]
    CO_8H_BP = [
        (0.0,  4.4,   0,  50),
        (4.5,  9.4,  51, 100),
        (9.5,  12.4, 101, 150),
        (12.5, 15.4, 151, 200),
        (15.5, 30.4, 201, 300),
        (30.5, 40.4, 301, 400),
        (40.5, 50.4, 401, 500),
    ]
    SO2_1H_BP = [
        (0,   8,   0,  50),
        (9,  65,  51, 100),
        (66,  160, 101, 150),
        (161, 304, 151, 200),
        (305, 604, 201, 300),
        (605, 804, 301, 400),
        (805, 1004, 401, 500),
    ]
    NO2_1H_BP = [
        (0,   21,   0,  50),
        (22,  100,  51, 100),
        (101, 360, 101, 150),
        (361, 649, 151, 200),
        (650, 1249, 201, 300),
        (1250, 1649, 301, 400),
        (1650, 2049, 401, 500),
    ]

    def _linear_interp(c: float, bp_list) -> Optional[int]:
        """線性內插，依濃度找副指標值。找不到分段則回傳 None。"""
        for c_lo, c_hi, aqi_lo, aqi_hi in bp_list:
            if c_lo <= c <= c_hi:
                return round(aqi_lo + (c - c_lo) / (c_hi - c_lo) * (aqi_hi - aqi_lo))
        # 超過最高段：回傳上限
        if bp_list and c > bp_list[-1][1]:
            return bp_list[-1][3]
        return None

    def _moving_avg(series: List[Tuple[Any, float]], n_hours: int, latest_time, min_valid: int) -> Optional[float]:
        """取 latest_time 往前 n_hours 小時的資料，回傳平均值；有效筆數不足 min_valid 則回傳 None。"""
        cutoff = latest_time - __import__('datetime').timedelta(hours=n_hours)
        vals = [v for t, v in series if t > cutoff]
        if len(vals) < min_valid:
            return None
        return sum(vals) / len(vals)

    def _nowcast_pm(series: List[Tuple[Any, float]], latest_time) -> Optional[float]:
        """NowCast PM2.5/PM10：0.5×前12h平均 + 0.5×前4h平均（前4h≥2筆，前12h≥6筆）"""
        import datetime as _dt
        h12 = _moving_avg(series, 12, latest_time, 6)
        h4  = _moving_avg(series, 4,  latest_time, 2)
        if h12 is None or h4 is None:
            return None
        return 0.5 * h12 + 0.5 * h4

    def _moving_avg_8h(series: List[Tuple[Any, float]], latest_time) -> Optional[float]:
        """最近連續 8h 移動平均（至少 6 筆有效）"""
        return _moving_avg(series, 8, latest_time, 6)

    def _calc_station_aqi(sid: str) -> Optional[int]:
        """計算單站即時 AQI；無足夠資料則回傳 None。"""
        import datetime as _dt
        h = air_history.get(sid, {})
        # 取最新觀測時間（O3/NOx/SO2 1h 即時值用這筆）
        latest_times = []
        for param_vals in h.values():
            if param_vals:
                latest_times.append(param_vals[0][0])  # series 已按時間 DESC
        if not latest_times:
            return None
        t_latest = max(latest_times)

        sub_indices: List[int] = []

        # PM2.5 NowCast（μg/m³）
        pm25_series = h.get("PM2.5", [])
        pm25_conc = _nowcast_pm(pm25_series, t_latest)
        if pm25_conc is not None:
            v = _linear_interp(round(pm25_conc, 1), PM25_BP)
            if v is not None:
                sub_indices.append(v)

        # PM10 NowCast（μg/m³）
        pm10_series = h.get("PM10", [])
        pm10_conc = _nowcast_pm(pm10_series, t_latest)
        if pm10_conc is not None:
            v = _linear_interp(round(pm10_conc), PM10_BP)
            if v is not None:
                sub_indices.append(v)

        # O3 8h 移動平均（ppb → ppm）；超過 300 改用 O3 1h
        o3_series = h.get("O3", [])
        o3_8h_ppb = _moving_avg_8h(o3_series, t_latest)
        o3_1h_ppb = o3_series[0][1] if o3_series else None  # 即時值

        if o3_8h_ppb is not None:
            o3_8h_ppm = round(o3_8h_ppb / 1000, 3)
            v8 = _linear_interp(o3_8h_ppm, O3_8H_BP)
            if v8 is not None and v8 <= 300:
                sub_indices.append(v8)
        # O3 1h（ppm）：只用於副指標 >= 101 的情形，與 8h 取大
        if o3_1h_ppb is not None:
            o3_1h_ppm = round(o3_1h_ppb / 1000, 3)
            v1 = _linear_interp(o3_1h_ppm, O3_1H_BP)
            if v1 is not None:
                sub_indices.append(v1)

        # CO 8h 移動平均（ppm）
        co_series = h.get("CO", [])
        co_8h = _moving_avg_8h(co_series, t_latest)
        if co_8h is not None:
            v = _linear_interp(round(co_8h, 1), CO_8H_BP)
            if v is not None:
                sub_indices.append(v)

        # SO2 即時值（ppb）
        so2_series = h.get("SO2", [])
        if so2_series:
            v = _linear_interp(so2_series[0][1], SO2_1H_BP)
            if v is not None:
                sub_indices.append(v)

        # NO2 即時值（ppb）
        no2_series = h.get("NO2", [])
        if no2_series:
            v = _linear_interp(no2_series[0][1], NO2_1H_BP)
            if v is not None:
                sub_indices.append(v)

        if not sub_indices:
            return None
        return max(sub_indices)
    # ── 建立回傳資料 ──────────────────────────────────────────────────────

    air_cards = []
    for sid, meta in air_station_meta.items():
        # 最新一筆各污染物值（series 已按時間 DESC）
        h = air_history[sid]
        pm25_val = h["PM2.5"][0][1] if h.get("PM2.5") else None
        pm10_val = h["PM10"][0][1]  if h.get("PM10")  else None
        o3_val   = h["O3"][0][1]   if h.get("O3")    else None
        no2_val  = h["NO2"][0][1]  if h.get("NO2")   else None
        so2_val  = h["SO2"][0][1]  if h.get("SO2")   else None
        co_val   = h["CO"][0][1]   if h.get("CO")    else None

        aqi_val = _calc_station_aqi(sid)

        air_cards.append({
            "id": f"tydep-air-{sid}",
            "station": meta["station"],
            "region": meta["district"],
            "source": "桃園市環保局",
            "time": format_time(meta["latest_time"]),
            "aqi": aqi_val,
            "pm25": pm25_val,
            "pm10": pm10_val,
            "o3":   o3_val,
            "no2":  no2_val,
            "so2":  so2_val,
            "co":   co_val,
        })

    weather_cards = []
    for sid, card in weather_station_map.items():
        weather_cards.append({
            "id": f"tydep-weather-{sid}",
            "stationId": sid,
            "station": card["station"],
            "region": card["district"],
            "source": card["source"],
            "time": card["time"],
            "temperature": card["temperature"],
            "windSpeed": card["windSpeed"],
            "windAngle": card["windAngle"],
            "humidity": card["humidity"],
            "weather": "—",  # TYDEP 沒有天氣描述欄位
        })

    # 查詢最新資料時間
    latest_at: Optional[str] = None
    lat_result = await db.execute(
        text("""
            SELECT MAX(monitor_date) 
            FROM tydep_hourly_data h
            JOIN tydep_stations s ON s.station_id = h.station_id
            WHERE s.station_type IN ('空品＋氣象', '氣象')
        """)
    )
    lat_val = lat_result.scalar()
    if lat_val:
        latest_at = lat_val.strftime("%Y-%m-%d %H:%M")

    return {
        "airData": air_cards, 
        "weatherData": weather_cards, 
        "airCount": len(air_cards),
        "weatherCount": len(weather_cards),
        "latestAt": latest_at
    }


@router.get("/history")
@limiter.limit("20/minute")
async def get_history(
    request: Request,
    days: int = Query(default=7, ge=1, le=90),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    records = []
    errors: Dict[str, str] = {}

    sources = [
        ("環境部", lambda: _fetch_air_history(db, "moe_hourly_data", "moe_stations", "環境部", days)),
        ("桃園市環保局", lambda: _fetch_air_history(db, "tydep_hourly_data", "tydep_stations", "桃園市環保局", days, "parameter_eng_name")),
        ("中大空品站", lambda: _fetch_air_history(db, "naqo_hourly_data", "naqo_stations", "中大空品站", days)),
        ("氣象署", lambda: _fetch_cwa_history(db, days)),
    ]
    for source, fetcher in sources:
        try:
            records.extend(await fetcher())
        except Exception as exc:
            errors[source] = str(exc)
            await db.rollback()

    latest_at: Dict[str, Optional[str]] = {}
    for table, source in [
        ("moe_hourly_data", "環境部"),
        ("tydep_hourly_data", "桃園市環保局"),
        ("naqo_hourly_data", "中大空品站"),
        ("cwa_hourly_data", "氣象署"),
    ]:
        try:
            if await _table_exists(db, table):
                latest_at[source] = await _get_latest(db, table)
        except Exception as exc:
            errors[f"{source} latestAt"] = str(exc)
            await db.rollback()

    return {"data": records, "count": len(records), "latestAt": latest_at, "errors": errors}
