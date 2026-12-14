import time
from datetime import date
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.deps import get_current_user
from ..core.limiter import limiter
from ..database import get_db

router = APIRouter(
    prefix="/pollution-events",
    tags=["pollution-events"],
    dependencies=[Depends(get_current_user)],
)

Pollutant = Literal["O3", "PM2.5"]
Season = Literal["春季", "夏季", "秋季", "冬季"]

# 事件列表很少變動（只有重匯時才會變），快取 10 分鐘
_CACHE_TTL = 600
_cache: dict[str, tuple[float, object]] = {}


class PollutionEvent(BaseModel):
    id: int
    pollutant: Pollutant
    eventNo: int
    startDate: date
    endDate: date
    totalDays: int
    stationCount: int
    season: Season
    stations: list[str]


class StationCountStat(BaseModel):
    stationCount: int
    events: int


class PollutionEventsResponse(BaseModel):
    events: list[PollutionEvent]
    total: int
    totalDays: int
    byStationCount: list[StationCountStat]


def _cached(key: str):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < _CACHE_TTL:
        return hit[1]
    return None


@router.get("", response_model=PollutionEventsResponse)
@limiter.limit("30/minute")
async def list_pollution_events(
    request: Request,
    pollutant: Optional[Pollutant] = Query(None, description="O3 或 PM2.5；不填 = 全部"),
    year: Optional[int] = Query(None, ge=2000, le=2100, description="依開始日期的年份"),
    season: Optional[Season] = Query(None, description="春季 / 夏季 / 秋季 / 冬季"),
    db: AsyncSession = Depends(get_db),
):
    key = f"list:{pollutant}:{year}:{season}"
    hit = _cached(key)
    if hit is not None:
        return hit

    where, params = [], {}
    if pollutant:
        where.append("pollutant = :pollutant")
        params["pollutant"] = pollutant
    if year:
        where.append("year = :year")
        params["year"] = year
    if season:
        where.append("season = :season")
        params["season"] = season
    where_sql = ("WHERE " + " AND ".join(where)) if where else ""

    result = await db.execute(
        text(f"""
            SELECT event_id, pollutant, event_no, start_date, end_date,
                   total_days, station_count, season, stations
            FROM pollution_events_list
            {where_sql}
            ORDER BY start_date DESC, pollutant
        """),
        params,
    )
    events = [
        {
            "id": r["event_id"],
            "pollutant": r["pollutant"],
            "eventNo": r["event_no"],
            "startDate": r["start_date"],
            "endDate": r["end_date"],
            "totalDays": r["total_days"],
            "stationCount": r["station_count"],
            "season": r["season"],
            "stations": list(r["stations"] or []),
        }
        for r in result.mappings().all()
    ]

    counts: dict[int, int] = {}
    for e in events:
        counts[e["stationCount"]] = counts.get(e["stationCount"], 0) + 1

    response = {
        "events": events,
        "total": len(events),
        "totalDays": sum(e["totalDays"] for e in events),
        "byStationCount": [
            {"stationCount": n, "events": counts[n]} for n in sorted(counts)
        ],
    }
    _cache[key] = (time.time(), response)
    return response


@router.get("/years", response_model=list[int])
@limiter.limit("30/minute")
async def list_event_years(request: Request, db: AsyncSession = Depends(get_db)):
    hit = _cached("years")
    if hit is not None:
        return hit
    result = await db.execute(
        text("SELECT DISTINCT EXTRACT(YEAR FROM start_date)::INT AS y FROM pollution_events ORDER BY y DESC")
    )
    years = [r[0] for r in result.fetchall()]
    _cache["years"] = (time.time(), years)
    return years
