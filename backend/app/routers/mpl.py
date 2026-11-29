"""
miniMPL FastAPI 路由器
查詢資料庫 mpl_profiles / mpl_stations（已由 scripts/import_iop_mpl.py 匯入）

時間說明：
  mpl_profiles.measure_time 儲存的是 UTC 時間。
  API 回應中統一加 +8 小時後以 'YYYY-MM-DD HH:MM' 字串輸出（台灣時間），
  與 wind_lidar.py 的行為一致。

資料說明：
  - nrb_co：同極化 Normalized Relative Backscatter（MHz km² μJ⁻¹）
  - nrb_cr：交叉極化 NRB
  - depol：退極化比 = nrb_cr / nrb_co，範圍 0～1（球形液滴接近 0，非球形粒子偏高）
  - 前端顯示均取 log10，有效範圍約 1e-4 ～ 1e1，對應 -4 ～ 1
  - NaN / Inf / 負值 → None（heatmap 透明）
"""

import math
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text

from ..database import get_db

router = APIRouter(prefix="/mpl", tags=["mpl"])

# ── 快取 ──────────────────────────────────────────────────────────────────────
_STATIONS_TTL  = 10 * 60       # 10 分鐘
_PLOT_DATA_TTL = 24 * 60 * 60  # 24 小時（歷史資料不會改）

_stations_cache: Optional[Tuple[float, list]] = None
_plot_data_cache: Dict[tuple, Tuple[float, dict]] = {}

# ── 面板設定 ──────────────────────────────────────────────────────────────────
# log10 後顯示，zmin/zmax 為 log10 值
PANEL_CONFIG = {
    "nrb_co": {
        "title": "Co-polar NRB (log₁₀)",
        "unit":  "log₁₀(MHz km² μJ⁻¹)",
        "colorMin": -4.0,
        "colorMax":  1.0,
        "colorscale": "Viridis",
    },
    "depol": {
        "title": "Depolarization Ratio (log₁₀)",
        "unit":  "log₁₀(ratio)",
        "colorMin": -3.0,
        "colorMax":  0.0,
        "colorscale": "Plasma",
    },
}

TW_OFFSET = timezone(timedelta(hours=8))

# ── 輸入驗證 ──────────────────────────────────────────────────────────────────

def _validate_station(station_id: str) -> None:
    if not re.fullmatch(r"[A-Za-z0-9_\-]{1,40}", station_id):
        raise HTTPException(status_code=400, detail=f"無效測站 ID：{station_id}")


def _validate_date(date_str: str) -> None:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_str):
        raise HTTPException(status_code=400, detail=f"無效日期格式：{date_str}，請使用 YYYY-MM-DD")


def _safe_log10(v: float) -> Optional[float]:
    """取 log10，負值 / 0 / NaN / Inf 回傳 None。"""
    if v is None or math.isnan(v) or math.isinf(v) or v <= 0:
        return None
    return math.log10(v)


# ── /stations ─────────────────────────────────────────────────────────────────

@router.get("/stations")
async def list_mpl_stations(db: AsyncSession = Depends(get_db)):
    """
    回傳所有 MPL 測站及其有資料的台灣本地日期清單（降冪排序，最新在前）。
    結果快取 10 分鐘。
    """
    global _stations_cache
    now = time.time()

    if _stations_cache and now - _stations_cache[0] < _STATIONS_TTL:
        return JSONResponse(_stations_cache[1], headers={"X-Cache": "HIT"})

    # 取所有測站
    stations_result = await db.execute(
        text("SELECT station_id, site, latitude, longitude, elevation_m FROM mpl_stations ORDER BY station_id")
    )
    station_rows = stations_result.mappings().all()

    if not station_rows:
        _stations_cache = (now, [])
        return JSONResponse([], headers={"X-Cache": "MISS"})

    # 對每個測站取有資料的台灣本地日期（按 UTC 時間 +8h 換算）
    response_list = []
    for srow in station_rows:
        sid = srow["station_id"]
        # 取該測站所有有資料的 UTC 日期，換算為台灣時間後去重
        dates_result = await db.execute(
            text("""
                SELECT DISTINCT
                    DATE(measure_time + INTERVAL '8 hours') AS tw_date
                FROM mpl_profiles
                WHERE station_id = :sid
                ORDER BY tw_date DESC
            """),
            {"sid": sid},
        )
        dates = [str(r["tw_date"]) for r in dates_result.mappings().all()]

        response_list.append({
            "station":     sid,
            "site":        srow["site"],
            "latitude":    float(srow["latitude"])   if srow["latitude"]   is not None else None,
            "longitude":   float(srow["longitude"])  if srow["longitude"]  is not None else None,
            "elevation_m": float(srow["elevation_m"]) if srow["elevation_m"] is not None else None,
            "dates":       dates,  # 降冪，最新在前
        })

    _stations_cache = (now, response_list)
    return JSONResponse(response_list, headers={"X-Cache": "MISS"})


# ── /plot-data ────────────────────────────────────────────────────────────────

@router.get("/plot-data")
async def get_mpl_plot_data(
    station:   str   = Query(...,          description="測站 ID，例如 MMPL5009_Guanyin"),
    date:      str   = Query(...,          description="日期 YYYY-MM-DD（台灣時間）"),
    heightMax: float = Query(default=5.0,  description="高度上限（km），預設 5 km"),
    db: AsyncSession = Depends(get_db),
):
    """
    回傳指定 MPL 測站與日期的 nrb_co（log10）與 depol（log10）2D heatmap 資料。

    - 時間軸為台灣本地時間（UTC+8），格式 'YYYY-MM-DD HH:MM'
    - 高度軸為公里（km），取自 mpl_stations.range_km，限制在 heightMax 以下
    - z 矩陣格式：z[height_idx][time_idx]，None = 無資料（heatmap 透明）
    - 兩個 panel 均取 log10，非正值回傳 None
    - 歷史資料不變，結果快取 24 小時
    """
    _validate_station(station)
    _validate_date(date)

    cache_key = (station, date, heightMax)
    now = time.time()
    cached = _plot_data_cache.get(cache_key)
    if cached and now - cached[0] < _PLOT_DATA_TTL:
        return JSONResponse(cached[1], headers={"X-Cache": "HIT"})

    # 確認測站存在並取得高度陣列
    station_row = (await db.execute(
        text("SELECT range_km FROM mpl_stations WHERE station_id = :sid"),
        {"sid": station},
    )).mappings().one_or_none()

    if station_row is None:
        raise HTTPException(status_code=404, detail=f"找不到測站：{station}")

    range_km: List[float] = station_row["range_km"]  # 1000 層，0.015～29.985 km

    # 篩選高度層（≤ heightMax）
    height_indices = [i for i, h in enumerate(range_km) if h <= heightMax]
    if not height_indices:
        raise HTTPException(status_code=404, detail=f"heightMax={heightMax} km 低於最低高度層")
    heights_km = [range_km[i] for i in height_indices]

    # 台灣時間的「當天」對應 UTC 範圍
    tw_date = datetime.strptime(date, "%Y-%m-%d")
    utc_start = tw_date.replace(tzinfo=TW_OFFSET).astimezone(timezone.utc).replace(tzinfo=None)
    utc_end   = utc_start + timedelta(days=1)

    # 取當天所有剖面（nrb_co, nrb_cr 都是 REAL[]，長度 = len(range_km)）
    profiles_result = await db.execute(
        text("""
            SELECT
                TO_CHAR(measure_time + INTERVAL '8 hours', 'YYYY-MM-DD HH24:MI') AS time_tw,
                nrb_co,
                nrb_cr
            FROM mpl_profiles
            WHERE station_id  = :sid
              AND measure_time >= :utc_start
              AND measure_time <  :utc_end
            ORDER BY measure_time ASC
        """),
        {"sid": station, "utc_start": utc_start, "utc_end": utc_end},
    )
    profiles = profiles_result.mappings().all()

    if not profiles:
        raise HTTPException(
            status_code=404,
            detail=f"找不到 {station} 在 {date} 的資料",
        )

    # 建立時間軸（已按 ASC 排序，去重以防萬一）
    seen_times: dict[str, None] = {}
    for p in profiles:
        seen_times[p["time_tw"]] = None
    times_list = list(seen_times.keys())

    n_t = len(times_list)
    n_h = len(heights_km)
    t_index = {t: i for i, t in enumerate(times_list)}

    # 初始化 2D grid（None = 透明）
    nrb_co_grid: List[List[Optional[float]]] = [[None] * n_t for _ in range(n_h)]
    depol_grid:  List[List[Optional[float]]] = [[None] * n_t for _ in range(n_h)]

    for profile in profiles:
        t_idx = t_index.get(profile["time_tw"])
        if t_idx is None:
            continue
        co_arr = profile["nrb_co"]   # REAL[] 或 None
        cr_arr = profile["nrb_cr"]
        if co_arr is None:
            continue

        for arr_hi, grid_hi in enumerate(height_indices):
            co_val = co_arr[grid_hi] if grid_hi < len(co_arr) else None
            cr_val = cr_arr[grid_hi] if (cr_arr is not None and grid_hi < len(cr_arr)) else None

            # nrb_co log10
            nrb_co_grid[arr_hi][t_idx] = _safe_log10(co_val)

            # depol = nrb_cr / nrb_co，再取 log10
            if co_val and co_val > 0 and cr_val and cr_val > 0:
                depol_grid[arr_hi][t_idx] = _safe_log10(cr_val / co_val)
            else:
                depol_grid[arr_hi][t_idx] = None

    response_dict = {
        "station":   station,
        "timezone":  "Asia/Taipei",
        "heightsKm": heights_km,
        "times":     times_list,
        "panels": {
            "nrb_co": {
                "z":         nrb_co_grid,
                "unit":      PANEL_CONFIG["nrb_co"]["unit"],
                "colorMin":  PANEL_CONFIG["nrb_co"]["colorMin"],
                "colorMax":  PANEL_CONFIG["nrb_co"]["colorMax"],
                "colorscale": PANEL_CONFIG["nrb_co"]["colorscale"],
            },
            "depol": {
                "z":         depol_grid,
                "unit":      PANEL_CONFIG["depol"]["unit"],
                "colorMin":  PANEL_CONFIG["depol"]["colorMin"],
                "colorMax":  PANEL_CONFIG["depol"]["colorMax"],
                "colorscale": PANEL_CONFIG["depol"]["colorscale"],
            },
        },
    }

    _plot_data_cache[cache_key] = (now, response_dict)
    return JSONResponse(response_dict, headers={"X-Cache": "MISS"})
