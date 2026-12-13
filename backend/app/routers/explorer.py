from decimal import Decimal
import re
from typing import Any, Dict, List, Optional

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
    - airData: 空氣品質資料 (PM2.5, PM10, O3, NO2, SO2, CO)
    - weatherData: 氣象資料 (溫度, 風速, 風向, 相對濕度)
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

    # 判斷是否有 realtime 資料（最近 hours 小時內）
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    realtime_stations = {sid for sid, info in max_dates.items()
                         if (now - info["max_date"]).total_seconds() <= hours * 3600}

    # 若有 realtime 資料，只看 realtime 範圍；否則 fallback 到各站最新一小時
    if realtime_stations:
        where_clause = "AND h.monitor_date >= NOW() - (:hours * INTERVAL '1 hour')"
        params: Dict = {"hours": hours}
    else:
        # fallback：取各站最新那個小時的資料
        where_clause = """AND h.monitor_date IN (
            SELECT MAX(h2.monitor_date)
            FROM tydep_hourly_data h2
            JOIN tydep_stations s2 ON s2.station_id = h2.station_id
            WHERE s2.station_type IN ('空品＋氣象', '氣象')
              AND h2.data_quality = 'good'
              AND h2.concentration_numeric IS NOT NULL
            GROUP BY h2.station_id
        )"""
        params = {}

    # 查詢所有資料（空品 + 氣象）
    query = text(
        f"""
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
        WHERE s.station_type IN ('空品＋氣象', '氣象')
          {where_clause}
          AND h.data_quality = 'good'
          AND h.concentration_numeric IS NOT NULL
          AND h.parameter_eng_name IN ('PM2.5', 'PM10', 'O3', 'NO2', 'SO2', 'CO', 'AMB_TEMP', 'WIND_SPEED', 'WIND_ANGLE', 'RH')
        ORDER BY h.monitor_date DESC
        LIMIT 500
        """
    )
    result = await db.execute(query, params)
    rows = result.mappings().all()

    # 分別處理空品和氣象資料
    air_station_map: Dict[str, Dict] = {}
    weather_station_map: Dict[str, Dict] = {}
    
    def format_time(dt) -> str:
        """格式化時間：如果資料超過 30 天，顯示年份 'YYYY/MM/DD HH:MM'；否則只顯示 'MM/DD HH:MM'"""
        time_diff = abs((now - dt).days)
        if time_diff > 30:
            return dt.strftime("%Y/%m/%d %H:%M")
        return dt.strftime("%m/%d %H:%M")
    
    for row in rows:
        sid = row["station_id"]
        param = row["parameter"]
        val = _as_float(row["value"])
        station_type = row["station_type"]
        obs_time = row["observed_at"]
        
        # 空氣品質參數（只有「空品＋氣象」測站才會有）
        if param in ("PM2.5", "PM10", "O3", "NO2", "SO2", "CO"):
            if sid not in air_station_map:
                air_station_map[sid] = {
                    "station": row["station_name"],
                    "district": row["district"] or "觀音區",
                    "time": format_time(obs_time),
                    "source": "桃園市環保局",
                    "station_type": station_type,
                    "pm25": None, "pm10": None, "o3": None,
                    "no2": None, "so2": None, "co": None,
                }
            card = air_station_map[sid]
            if param == "PM2.5" and card["pm25"] is None:
                card["pm25"] = val
            elif param == "PM10" and card["pm10"] is None:
                card["pm10"] = val
            elif param == "O3" and card["o3"] is None:
                card["o3"] = val
            elif param == "NO2" and card["no2"] is None:
                card["no2"] = val
            elif param == "SO2" and card["so2"] is None:
                card["so2"] = val
            elif param == "CO" and card["co"] is None:
                card["co"] = val
        
        # 氣象參數（「空品＋氣象」和「氣象」測站都會有）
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

    # 建立回傳資料
    air_cards = []
    for sid, card in air_station_map.items():
        air_cards.append({
            "id": f"tydep-air-{sid}",
            "station": card["station"],
            "region": card["district"],
            "source": card["source"],
            "time": card["time"],
            "pm25": card["pm25"],
            "pm10": card["pm10"],
            "o3": card["o3"],
            "no2": card["no2"],
            "so2": card["so2"],
            "co": card["co"],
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
