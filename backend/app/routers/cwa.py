"""
中央氣象署 (CWA) 天氣資料 API

由前端 shared/src/api/cwa.ts + frontend-web/src/app/api/cwa/route.ts 移植而來。
GET /api/cwa?district=中壢區
回傳格式與原本前端 API 相同：{ "data": CwaWeatherBundle, "isFallback": bool }
"""

import asyncio
import logging
import math
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import httpx
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from ..config import settings
from ..core.limiter import limiter
from ..core.ssl_utils import make_gov_ssl_context

router = APIRouter(tags=["cwa"])
logger = logging.getLogger(__name__)

TZ = ZoneInfo("Asia/Taipei")
TTL_SECONDS = 60 * 60  # 快取 1 小時
CWA_BASE = "https://opendata.cwa.gov.tw/api/v1/rest/datastore"
HTTP_TIMEOUT = 15.0

# district -> (response, fetched_at)
_cache: Dict[str, Tuple[dict, float]] = {}

# CWA 現況資料以測站為單位，每個行政區對應一個代表測站
CWA_DISTRICT_STATION_MAP: Dict[str, str] = {
    "新屋區": "467050",
    "楊梅區": "C0C660",
    "復興區": "C0C460",
    "觀音區": "C0C740",
    "大園區": "C0C720",
    "大溪區": "C0C630",
    "中壢區": "C0C700",
    "龜山區": "C0C680",
    "龍潭區": "C0C670",
    "平鎮區": "C0C650",
    "蘆竹區": "C0C620",
    "八德區": "C0C490",
}

CWA_STATION_META: Dict[str, Dict[str, str]] = {
    "467050": {"name": "新屋", "type": "署屬有人站"},
    "C1C510": {"name": "水尾", "type": "署屬自動站"},
    "C0C800": {"name": "四稜", "type": "署屬自動站"},
    "C0C790": {"name": "東眼山", "type": "署屬自動站"},
    "C0C750": {"name": "新興坑尾", "type": "署屬自動站"},
    "C0C740": {"name": "觀音工業區", "type": "署屬自動站"},
    "C0C730": {"name": "中大臨海站", "type": "署屬自動站"},
    "C0C720": {"name": "竹圍", "type": "署屬自動站"},
    "C0C710": {"name": "大溪永福", "type": "署屬自動站"},
    "C0C700": {"name": "中壢", "type": "署屬自動站"},
    "C0C680": {"name": "龜山", "type": "署屬自動站"},
    "C0C670": {"name": "龍潭", "type": "署屬自動站"},
    "C0C660": {"name": "楊梅", "type": "署屬自動站"},
    "C0C650": {"name": "平鎮", "type": "署屬自動站"},
    "C0C630": {"name": "大溪", "type": "署屬自動站"},
    "C0C620": {"name": "蘆竹", "type": "署屬自動站"},
    "C0C490": {"name": "八德", "type": "署屬自動站"},
    "C0C460": {"name": "復興", "type": "署屬自動站"},
    "72C440": {"name": "桃園農改場", "type": "農業站"},
    "82C160": {"name": "茶改場", "type": "農業站"},
    "A2C560": {"name": "農工中心", "type": "農業站"},
    "C2C410": {"name": "中央大學", "type": "農業站"},
    "C2C590": {"name": "觀音", "type": "農業站"},
}

DAY_CHARS = ["日", "一", "二", "三", "四", "五", "六"]

# 假資料（API 失敗或未設定金鑰時的 fallback）
MOCK_CURRENT_WEATHER: Dict[str, str] = {
    "temperature": "24",
    "weather": "晴時多雲",
    "humidity": "68",
    "windSpeed": "2.5",
    "dailyHigh": "28",
    "dailyLow": "19",
}

# 多時段取最嚴重天氣描述
WEATHER_SEVERITY: List[Tuple[str, int]] = [
    ("雷雨", 6), ("豪雨", 5), ("大雨", 4),
    ("短暫陣雨或雷雨", 4), ("短暫陣雨", 3), ("陣雨", 3), ("有雨", 3),
    ("陰", 2), ("多雲", 1), ("晴", 0),
]


# ─── 小工具：讓輸出格式與 JavaScript 一致 ─────────────────────────────

def _to_float(val: Any) -> Optional[float]:
    try:
        n = float(val)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(n) else n


def _js_str(n: float) -> str:
    """模仿 JS 的 String(n)：24.0 -> '24'，24.5 -> '24.5'"""
    return str(int(n)) if float(n).is_integer() else str(n)


def _js_round(n: float) -> int:
    """模仿 JS 的 Math.round（.5 一律進位）"""
    return int(math.floor(n + 0.5))


def _date_str(d: datetime) -> str:
    return d.strftime("%Y-%m-%d")


def _weekday_char(d: datetime) -> str:
    # Python: 週一=0 … 週日=6；JS getDay(): 週日=0
    return DAY_CHARS[(d.weekday() + 1) % 7]


# ─── 測站挑選 ─────────────────────────────────────────────────────────

def _get_station_id(station: dict) -> Optional[str]:
    st = station.get("Station") or {}
    return (
        station.get("StationId")
        or station.get("StationID")
        or st.get("StationId")
        or st.get("StationID")
    )


def _get_town_name(station: dict) -> Optional[str]:
    return (station.get("GeoInfo") or {}).get("TownName") or (
        station.get("StationPosition") or {}
    ).get("TownName")


def _pick_station(stations: List[dict], district: str) -> Optional[dict]:
    station_id = CWA_DISTRICT_STATION_MAP.get(district)
    if station_id:
        for s in stations:
            if _get_station_id(s) == station_id:
                return s

    keyword = district.replace("區", "")
    for s in stations:
        town = _get_town_name(s)
        if town and keyword in town:
            return s
    return stations[0] if stations else None


def _generate_mock_forecast() -> List[dict]:
    now = datetime.now(TZ)
    days = []
    for i in (1, 2, 3):
        d = now + timedelta(days=i)
        days.append({
            "label": f"{d.month}/{d.day}",
            "dateLabel": f"週{_weekday_char(d)}",
            "maxTemp": str(28 - i),
            "minTemp": str(19 + i),
            "weather": "短暫陣雨" if i == 2 else "晴",
            "precipProb": "60" if i == 2 else "10",
        })
    return days


# ─── API 請求（只負責拿原始資料） ────────────────────────────────────

async def _get_records(client: httpx.AsyncClient, dataset: str, params: Dict[str, str], key: str) -> dict:
    """回傳 records；HTTP 錯誤時丟出例外（不把含授權碼的網址寫進 log）"""
    res = await client.get(f"{CWA_BASE}/{dataset}", params={"Authorization": key, "format": "JSON", **params})
    if res.status_code != 200:
        raise RuntimeError(f"{dataset} HTTP {res.status_code}")
    return res.json().get("records") or {}


async def _fetch_obs_stations(client: httpx.AsyncClient, key: str) -> List[dict]:
    """O-A0001-001 桃園市全部測站的現在天氣"""
    stations = (await _get_records(client, "O-A0001-001", {"CountyName": "桃園市"}, key)).get("Station") or []
    # 氣象署有時不套用 CountyName 條件、回傳全台測站，這裡自己再篩一次，避免行政區比對選到外縣市測站
    return [s for s in stations if (s.get("GeoInfo") or {}).get("CountyName", "桃園市") == "桃園市"]


async def _fetch_rain_stations(client: httpx.AsyncClient, key: str) -> List[dict]:
    """O-A0002-001 全部雨量站的過去 1 小時雨量"""
    return (await _get_records(client, "O-A0002-001", {"RainfallElement": "Past1hr"}, key)).get("Station") or []


async def _fetch_forecast_locations(
    client: httpx.AsyncClient, key: str, district: Optional[str] = None
) -> List[dict]:
    """F-D0047-005 桃園市鄉鎮預報；district 為 None 時一次拿全部行政區"""
    params = {"LocationsName": "桃園市"}
    if district:
        params["LocationName"] = district
    records = await _get_records(client, "F-D0047-005", params, key)
    return (records.get("Locations") or [{}])[0].get("Location") or []


# ─── 解析：現在天氣觀測 (O-A0001-001) ────────────────────────────────

def _parse_current(stations: List[dict], district: str) -> Tuple[dict, bool]:
    st = _pick_station(stations, district) if stations else None
    if not st:
        return dict(MOCK_CURRENT_WEATHER), True
    obs = st.get("WeatherElement") or {}

    def parse_num(val: Any, fallback: str, round_: bool = False) -> str:
        n = _to_float(val)
        if n is None or n <= -90:  # -99 代表該測站無有效資料
            return fallback
        return str(_js_round(n)) if round_ else _js_str(n)

    daily = obs.get("DailyExtreme") or {}
    high = ((daily.get("DailyHigh") or {}).get("TemperatureInfo") or {}).get("AirTemperature")
    low = ((daily.get("DailyLow") or {}).get("TemperatureInfo") or {}).get("AirTemperature")

    station_id = _get_station_id(st)
    obs_time = (st.get("ObsTime") or {}).get("DateTime")
    meta = CWA_STATION_META.get(station_id or "") or {}
    weather = obs.get("Weather")

    data = {
        "stationId": station_id,
        "stationName": meta.get("name") or st.get("StationName"),
        "stationType": meta.get("type"),
        "district": district,
        "temperature": parse_num(obs.get("AirTemperature"), MOCK_CURRENT_WEATHER["temperature"], True),
        "weather": weather if weather and weather != "-99" else MOCK_CURRENT_WEATHER["weather"],
        "humidity": parse_num(obs.get("RelativeHumidity"), MOCK_CURRENT_WEATHER["humidity"]),
        "windSpeed": parse_num(obs.get("WindSpeed"), MOCK_CURRENT_WEATHER["windSpeed"]),
        "dailyHigh": parse_num(high, MOCK_CURRENT_WEATHER["dailyHigh"], True),
        "dailyLow": parse_num(low, MOCK_CURRENT_WEATHER["dailyLow"], True),
        "obsTime": obs_time,
    }
    return data, False


# ─── 解析：未來 3 天預報 (F-D0047-005) ───────────────────────────────

def _pick_day_weather(wx_times: List[dict]) -> str:
    def hour(t: dict) -> int:
        try:
            return int((t.get("StartTime") or "")[11:13])
        except ValueError:
            return -1

    daytime = [t for t in wx_times if 6 <= hour(t) < 21]
    pool = daytime or wx_times

    def wx(t: dict) -> str:
        vals = t.get("ElementValue") or [{}]
        return (vals[0] or {}).get("Weather") or ""

    best = wx(pool[0]) if pool else "晴"
    best = best or "晴"
    best_score = -1
    for t in pool:
        w = wx(t)
        for key, score in WEATHER_SEVERITY:
            if key in w and score > best_score:
                best_score = score
                best = w
    return best


def _parse_forecast(locations: List[dict], district: str) -> Tuple[List[dict], str]:
    mock = (_generate_mock_forecast(), "10")
    loc = next((l for l in locations if l.get("LocationName") == district), None)
    loc = loc or (locations[0] if locations else None)
    if not loc:
        return mock

    elem_map: Dict[str, List[dict]] = {
        el.get("ElementName"): el.get("Time") or [] for el in (loc.get("WeatherElement") or [])
    }
    temp_times = elem_map.get("溫度", [])
    wx_times = elem_map.get("天氣現象", [])
    pop_times = elem_map.get("3小時降雨機率", [])

    def first_value(t: dict, field: str) -> Any:
        vals = t.get("ElementValue") or [{}]
        return (vals[0] or {}).get(field)

    def day_max_pop(date_str: str) -> Optional[int]:
        vals = []
        for t in pop_times:
            if (t.get("StartTime") or "").startswith(date_str):
                try:
                    vals.append(int(first_value(t, "ProbabilityOfPrecipitation") or "0"))
                except ValueError:
                    pass
        return max(vals) if vals else None

    now = datetime.now(TZ)
    today_pop = day_max_pop(_date_str(now))
    today_precip_prob = str(today_pop if today_pop is not None else 10)

    days = []
    for i in (1, 2, 3):
        d = now + timedelta(days=i)
        ds = _date_str(d)

        temps = [
            n for n in (
                _to_float(first_value(t, "Temperature"))
                for t in temp_times
                if (t.get("DataTime") or "").startswith(ds)
            ) if n is not None
        ]
        max_temp = _js_str(max(temps)) if temps else str(28 - i)
        min_temp = _js_str(min(temps)) if temps else str(19 + i)

        pop = day_max_pop(ds)
        precip_prob = str(pop if pop is not None else (60 if i == 2 else 10))

        day_wx = [t for t in wx_times if (t.get("StartTime") or "").startswith(ds)]

        days.append({
            "label": f"{d.month}/{d.day}",
            "dateLabel": f"週{_weekday_char(d)}",
            "maxTemp": max_temp,
            "minTemp": min_temp,
            "weather": _pick_day_weather(day_wx),
            "precipProb": precip_prob,
        })

    return days, today_precip_prob


# ─── 解析：過去 1 小時雨量 (O-A0002-001) ─────────────────────────────

def _parse_rain(stations: List[dict], district: str) -> str:
    st = _pick_station(stations, district) if stations else None
    if not st:
        return "0.0"
    value = ((st.get("RainfallElement") or {}).get("Past1hr") or {}).get("Precipitation")
    return str(value) if value is not None else "0.0"


def _bundle(current: Tuple[dict, bool], forecast: Tuple[List[dict], str], rain: str) -> dict:
    (cur, used_fallback), (days, today_pop) = current, forecast
    return {
        "current": cur,
        "forecast": days,
        "todayPrecipProb": today_pop,
        "past1hrRain": rain,
        "usedFallback": used_fallback,
    }


async def _safe(coro, label: str):
    try:
        return await coro
    except Exception as err:  # noqa: BLE001
        logger.error("[CWA] %s 請求失敗：%s", label, type(err).__name__)
        return None


# ─── 整合：單一行政區（快取沒有資料時才會用到） ─────────────────────

async def fetch_cwa_weather(district: str, key: Optional[str]) -> dict:
    if not key:
        logger.warning("[CWA] API key 未設定，使用假資料")
        return _bundle((dict(MOCK_CURRENT_WEATHER), True), (_generate_mock_forecast(), "10"), "0.0")

    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT, verify=make_gov_ssl_context()) as client:
        stations, locations, rain_stations = await asyncio.gather(
            _safe(_fetch_obs_stations(client, key), "現況"),
            _safe(_fetch_forecast_locations(client, key, district), "預報"),
            _safe(_fetch_rain_stations(client, key), "雨量"),
        )
    return _bundle(
        _parse_current(stations or [], district),
        _parse_forecast(locations or [], district),
        _parse_rain(rain_stations or [], district),
    )


# ─── 整合：一次拿齊所有行政區（每小時快取用，3 個請求） ────────────

async def fetch_cwa_all(key: Optional[str]) -> Dict[str, dict]:
    """
    回傳 {行政區: {"data": bundle, "isFallback": bool}}。
    現況拿不到時回傳空 dict，讓快取保留上一次成功的資料。
    """
    if not key:
        return {}
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT, verify=make_gov_ssl_context()) as client:
        stations, locations, rain_stations = await asyncio.gather(
            _safe(_fetch_obs_stations(client, key), "現況(全區)"),
            _safe(_fetch_forecast_locations(client, key), "預報(全區)"),
            _safe(_fetch_rain_stations(client, key), "雨量(全區)"),
        )
    if not stations:
        return {}

    out: Dict[str, dict] = {}
    for district in CWA_DISTRICT_STATION_MAP:
        bundle = _bundle(
            _parse_current(stations, district),
            _parse_forecast(locations or [], district),
            _parse_rain(rain_stations or [], district),
        )
        out[district] = {"data": bundle, "isFallback": bundle["usedFallback"]}
    return out


def latest_obs_time(all_bundles: Dict[str, dict]) -> Optional[str]:
    times = [
        (b.get("data") or {}).get("current", {}).get("obsTime")
        for b in all_bundles.values()
    ]
    times = [t for t in times if t]
    return max(times) if times else None


# ─── Endpoints ───────────────────────────────────────────────────────

@router.get("/cwa/all")
@limiter.limit("120/minute")
async def get_cwa_all(request: Request):
    """所有行政區一次回傳（測站列表用），資料來自每小時預先抓好的快取"""
    from ..services.gov_cache import gov_cache

    entry = await gov_cache.get_cwa_all()
    data = entry.get("data") or {}
    return JSONResponse(
        {"data": data, "isFallback": not data, "cachedAt": entry.get("cachedAt"), "dataTime": entry.get("dataTime")},
        headers={"X-Cache": entry.get("status", "MISS")},
    )


@router.get("/cwa")
@limiter.limit("120/minute")
async def get_cwa(request: Request, district: str = Query("中壢區", max_length=10)):
    from ..services.gov_cache import gov_cache

    # 0) 只接受桃園市已知的行政區；其他一律 400，
    #    避免任意參數直接打到 CWA 上游、消耗 API 額度
    if district not in CWA_DISTRICT_STATION_MAP:
        raise HTTPException(status_code=400, detail="未知的桃園市行政區")

    # 1) 每小時預先抓好的快取
    entry = await gov_cache.get_cwa_all()
    hit = (entry.get("data") or {}).get(district)
    if hit:
        return JSONResponse(
            {**hit, "cachedAt": entry.get("cachedAt"), "dataTime": entry.get("dataTime")},
            headers={"X-Cache": entry.get("status", "HIT")},
        )

    # 2) 快取還沒有（啟動後尚未抓到）→ 即時請求
    now = time.time()
    cached = _cache.get(district)
    if cached and now - cached[1] < TTL_SECONDS:
        return JSONResponse(cached[0], headers={"X-Cache": "HIT"})

    key = settings.CWA_API_KEY
    data = await fetch_cwa_weather(district, key)
    response = {"data": data, "isFallback": data["usedFallback"] or not key}

    # 只快取桃園的已知行政區、且是真實資料，避免快取被灌爆或假資料被留住一小時
    if district in CWA_DISTRICT_STATION_MAP and not response["isFallback"]:
        _cache[district] = (response, now)

    return JSONResponse(response, headers={"X-Cache": "MISS"})
