"""
環境部 (MOE) 空氣品質測站 API

由前端 shared/src/api/moe.ts + frontend-web/src/app/api/moe/route.ts 移植而來。
GET /api/moe
回傳格式與原本前端 API 相同：{ "data": MoeStationData[], "isFallback": bool }
"""

import logging
import math
from typing import Any, List, Optional
from urllib.parse import quote, urlencode

import httpx
from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

from ..config import settings
from ..core.limiter import limiter
from ..core.ssl_utils import make_gov_ssl_context

router = APIRouter(tags=["moe"])
logger = logging.getLogger(__name__)

MOE_URL = "https://data.moenv.gov.tw/api/v2/aqx_p_432"
MOE_COUNTY = "桃園市"
# 桃園市環境部一般測站（用於 fallback 與判斷「是否拿齊」）
MOE_TARGET_STATIONS = ["中壢", "桃園", "大園", "觀音", "平鎮", "龍潭"]
HTTP_TIMEOUT = 15.0

def _num(val: Any) -> float:
    """模仿 JS 的 Number(x) || 0；整數就回傳 int，輸出跟原本一樣是 12 而不是 12.0"""
    try:
        n = float(val)
    except (TypeError, ValueError):
        return 0
    if math.isnan(n):
        return 0
    return int(n) if n.is_integer() else n


def parse_moe_records(records: List[dict]) -> List[dict]:
    # 同一測站可能回傳多筆（不同時段），以 sitename 為 key 保留 publishtime 最新的一筆
    latest: dict[str, dict] = {}
    for r in records:
        name = r.get("sitename") or ""
        if not name:
            continue
        existing = latest.get(name)
        if existing is None or (r.get("publishtime") or "") > (existing.get("publishtime") or ""):
            latest[name] = r

    return [
        {
            "sitename": r.get("sitename") or "",
            "aqi": _num(r.get("aqi")),
            "pm25": _num(r.get("pm2.5")),
            "pm10": _num(r.get("pm10")),
            "o3": _num(r.get("o3")),
            "nox": _num(r.get("nox")),
            "so2": _num(r.get("so2")),
            "co": _num(r.get("co")),
            "no2": _num(r.get("no2")),
            "datacreationdate": r.get("publishtime"),
        }
        for r in latest.values()
    ]


def _build_url(field: str, value: str, key: str, limit: int = 10) -> str:
    params = urlencode({"format": "json", "offset": "0", "limit": str(limit), "api_key": key})
    # filters 的逗號要保持原樣，MOE API 不接受 %2C
    return f"{MOE_URL}?{params}&filters={field},EQ,{quote(value)}"


def _err_label(err: Exception) -> str:
    """log 用的錯誤說明：自己丟的 RuntimeError 帶狀態碼（訊息不含網址），
    其他例外只記類型，避免 httpx 錯誤訊息裡的網址把金鑰寫進 log"""
    if type(err) is RuntimeError and err.args:
        return f"RuntimeError（{err.args[0]}）"
    return type(err).__name__


async def _fetch(client: httpx.AsyncClient, url: str) -> List[dict]:
    res = await client.get(url)
    if res.status_code != 200:
        raise RuntimeError(f"MOE API 錯誤 {res.status_code}")
    try:
        body = res.json()
    except ValueError:
        return []
    if isinstance(body, list):
        return body
    if isinstance(body, dict):
        return body.get("records") or []
    return []


async def fetch_moe_stations(key: Optional[str]) -> List[dict]:
    if not key:
        logger.warning("[MOE] API key 未設定，跳過請求")
        return []

    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT, verify=make_gov_ssl_context()) as client:
        # 1) 一次用縣市撈全部桃園測站（原本 6 站同時打，容易被限流導致只回部分測站）
        records: List[dict] = []
        try:
            records = await _fetch(client, _build_url("County", MOE_COUNTY, key, limit=100))
        except Exception as err:  # noqa: BLE001
            # 只記錄錯誤類型，避免把含金鑰的網址寫進 log
            logger.warning("[MOE] 縣市查詢失敗: %s", _err_label(err))

        # 2) 縣市查詢缺站時，逐站「依序」補抓（不併發，避免再被限流）
        got = {r.get("sitename") for r in records}
        for station in MOE_TARGET_STATIONS:
            if station in got:
                continue
            try:
                records.extend(await _fetch(client, _build_url("SiteName", station, key)))
            except Exception as err:  # noqa: BLE001
                logger.warning("[MOE] 站點 %s 失敗: %s", station, _err_label(err))

    # 環境部 API 有時不套用 filters、直接回傳全台測站（曾出現 84 站），這裡一律只留桃園
    records = [r for r in records if is_taoyuan_record(r)]
    return parse_moe_records(records)


def is_taoyuan_record(r: dict) -> bool:
    county = r.get("county") or ""
    if county:
        return county == MOE_COUNTY
    return (r.get("sitename") or "") in MOE_TARGET_STATIONS


@router.get("/moe/history")
@limiter.limit("60/minute")
async def get_moe_history(
    request: Request,
    station: str = Query(..., min_length=1, max_length=20),
    hours: int = Query(default=24, ge=1, le=48),
):
    """
    回傳指定環境部測站過去 N 小時逐時 PM2.5（及其他空品指標）。

    station: 測站名稱，如「中壢」「桃園」（桃園市六站之一）。
    hours: 往回幾小時，預設 24。
    資料來自環境部歷史 API (aqx_p_488)，10 分鐘 TTL 快取。
    回傳 { past: [{t, pm25, aqi, ...}] }，結構與 /api/explorer/timeseries 一致。
    """
    from .station_timeseries import _moe_past_cached

    if station not in MOE_TARGET_STATIONS:
        return JSONResponse({"error": f"不支援的測站：{station}"}, status_code=400)

    rows = await _moe_past_cached(station, hours)
    return JSONResponse({"station": station, "past": rows})


@router.get("/moe")
@limiter.limit("120/minute")
async def get_moe(request: Request):
    """資料來自每小時預先抓好的快取（services/gov_cache.py），抓不到時沿用上一次成功的資料"""
    from ..services.gov_cache import gov_cache

    entry = await gov_cache.get_moe()
    data = entry.get("data") or []
    response = {
        "data": data,
        "isFallback": not settings.MOE_API_KEY or len(data) == 0,
        "cachedAt": entry.get("cachedAt"),
        "dataTime": entry.get("dataTime"),
    }
    return JSONResponse(response, headers={"X-Cache": entry.get("status", "MISS")})
