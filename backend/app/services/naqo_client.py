from datetime import datetime
from typing import Any, Optional
from zoneinfo import ZoneInfo

import httpx

from ..config import settings
from .naqo_quality import parse_concentration


PARAMETERS = {
    "PM25": {"name": "細懸浮微粒", "display": "PM2.5", "unit": "UGM"},
    "O3": {"name": "臭氧", "display": "O3", "unit": "PPB"},
    "CO": {"name": "一氧化碳", "display": "CO", "unit": "PPM"},
    "SO2": {"name": "二氧化硫", "display": "SO2", "unit": "PPB"},
    "NO2": {"name": "二氧化氮", "display": "NO2", "unit": "PPB"},
    "CO2": {"name": "二氧化碳", "display": "CO2", "unit": "PPM"},
}


class NaqoConfigError(RuntimeError):
    pass


def _api_base() -> str:
    """NAQO 團隊在同一台 VM 上的 API（naqo-v2-api 容器）。

    2026-12-01 起 NAQO 從 Supabase 搬到 VM，舊的 Supabase 網址已失效。
    """
    if not settings.NAQO_API_BASE:
        raise NaqoConfigError("NAQO_API_BASE 尚未設定")
    return settings.NAQO_API_BASE.rstrip("/")


def normalize_observed_at(raw: Any) -> Optional[datetime]:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None

    # NAQO API 回傳的時間帶 +08:00，直接換算即可。
    # NAQO_TZ_WORKAROUND 是舊 Supabase 把台灣時間標成 UTC 時用的，現在預設關閉。
    if settings.NAQO_TZ_WORKAROUND:
        return dt.replace(tzinfo=ZoneInfo("Asia/Taipei"))
    if dt.tzinfo is None:
        return dt.replace(tzinfo=ZoneInfo("Asia/Taipei"))
    return dt.astimezone(ZoneInfo("Asia/Taipei"))


def _format_time(dt: datetime) -> str:
    return dt.astimezone(ZoneInfo("Asia/Taipei")).strftime("%m/%d %H:%M")


def _aqi_placeholder(value: Optional[float], pollutant_id: str) -> int:
    if value is None:
        return 0
    if pollutant_id == "PM25":
        return min(200, max(0, round(value * 4)))
    if pollutant_id == "O3":
        return min(200, max(0, round(value * 1.2)))
    if pollutant_id == "CO":
        return min(200, max(0, round(value * 10)))
    return min(200, max(0, round(value)))

def _pollutant_raw_value(row: dict[str, Any], pollutant_id: str) -> Any:
    if pollutant_id == "NO2":
        no_value = row.get("NO")
        nox_value = row.get("NOX")
        if no_value is None or nox_value is None:
            return None
        try:
            no2 = float(nox_value) - float(no_value)
        except (TypeError, ValueError):
            return None
        return max(no2, 0)

    return row.get(pollutant_id)

def row_to_station_cards(row: dict[str, Any]) -> list[dict[str, Any]]:
    observed_at = normalize_observed_at(row.get("observed_at"))
    if not observed_at:
        return []

    data_type = row.get("data_type") or settings.NAQO_DEFAULT_DATA_TYPE
    cards: list[dict[str, Any]] = []
    for pollutant_id, meta in PARAMETERS.items():
        raw_value = _pollutant_raw_value(row, pollutant_id)
        value, quality = parse_concentration(raw_value, pollutant_id)
        if quality != "good" or value is None:
            continue
            
        cards.append({
            "id": f"naqo:{data_type}:{pollutant_id}:{observed_at.isoformat()}",
            "district": "中大空品站",
            "station": "NAQO 中大空品站",
            "time": _format_time(observed_at),
            "observedAt": observed_at.isoformat(),
            "passed": True,
            "parameter": meta["display"],
            "value": round(value, 4),
            "unit": meta["unit"],
            "source": "中大空品站",
            "version": f"NAQO {data_type}",
            "region": "中壢區",
            "trend": "穩定中",
            "aqi": _aqi_placeholder(value, pollutant_id),
        })
    return cards


def _api_row_to_raw(row: dict[str, Any]) -> dict[str, Any]:
    """NAQO API 每筆資料的 raw 欄位就是原本 Supabase min60 的一列（PM25、NO、NOX、observed_at…）。"""
    raw = row.get("raw")
    if isinstance(raw, dict) and raw.get("observed_at"):
        return raw
    # 沒有 raw 時用外層欄位補（外層是小寫、已換算）
    return {
        "observed_at": row.get("time"),
        "data_type": row.get("data_type"),
        "PM25": row.get("pm25"),
        "O3": row.get("o3"),
        "CO": row.get("co"),
        "SO2": row.get("so2"),
    }


async def fetch_naqo_rows(limit: int = 1000) -> list[dict[str, Any]]:
    """取最近 limit 筆 min60 資料，新到舊排序（第一筆是最新）。"""
    async with httpx.AsyncClient(timeout=15.0) as client:
        response = await client.get(
            f"{_api_base()}/history",
            params={"limit": str(max(1, min(limit, 1000)))},
        )
    response.raise_for_status()
    payload = response.json()
    rows = payload.get("rows") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return []
    raws = [_api_row_to_raw(r) for r in rows if isinstance(r, dict)]
    raws.sort(key=lambda r: str(r.get("observed_at") or ""), reverse=True)
    return raws


async def fetch_latest_cards(limit: int = 20) -> list[dict[str, Any]]:
    rows = await fetch_naqo_rows(max(1, min(limit, 100)))
    cards: list[dict[str, Any]] = []
    for row in rows:
        cards.extend(row_to_station_cards(row))
    return cards


async def fetch_cards_by_days(days: int = 7, limit: int = 1000) -> list[dict[str, Any]]:
    rows = await fetch_naqo_rows(limit)
    cards: list[dict[str, Any]] = []
    for row in rows:
        cards.extend(row_to_station_cards(row))
    return cards


async def fetch_data_types() -> list[str]:
    rows = await fetch_naqo_rows(100)
    values = {
        str(row["data_type"])
        for row in rows
        if row.get("data_type")
    }
    return sorted(values) or [settings.NAQO_DEFAULT_DATA_TYPE]
