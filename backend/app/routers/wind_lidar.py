"""
Wind Lidar FastAPI 路由器
直接查詢資料庫 wind_lidar_data（已由 import_iop_wind_lidar.py 匯入）

時間說明：
  wind_lidar_data.measure_time 存的是 UTC（txt 的 Date/time 原樣匯入，不轉換；
  IOP1 第一筆 3/27 02:20 UTC = 台灣 10:20，與現場架設時間相符）。
  API 一律以台灣時間（UTC+8）對外：
    - /stations 回傳的日期是台灣日期
    - /plot-data 的 date 參數是台灣日期，時間軸輸出 'YYYY-MM-DD HH:MM'（台灣時間）
  與 mpl.py 的行為一致。
"""

import re
import time
from datetime import datetime, timedelta
from typing import Dict, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text

from ..database import get_db
from ..schemas.wind_lidar import PlotDataResponse, PanelData, StationResponse

router = APIRouter(prefix="/wind-lidar", tags=["wind-lidar"])

TW_OFFSET = timedelta(hours=8)


def _tw_day_to_utc_range(date_str: str) -> Tuple[datetime, datetime]:
    """台灣日期 YYYY-MM-DD → 對應的 UTC 範圍 [start, end)。"""
    tw_start = datetime.strptime(date_str, "%Y-%m-%d")  # asyncpg 需要 datetime 型別
    utc_start = tw_start - TW_OFFSET
    return utc_start, utc_start + timedelta(days=1)

# ── In-memory cache ───────────────────────────────────────────────────────────
# stations 清單變動少，TTL 設 10 分鐘；plot-data 是歷史資料不會改，TTL 設 24 小時
_STATIONS_TTL  = 10 * 60          # 10 分鐘（秒）
_PLOT_DATA_TTL = 24 * 60 * 60     # 24 小時（秒）

# (fetched_at, response_dict)
_stations_cache: Optional[Tuple[float, list]] = None

# key: (station, date, heightMax, panels_tuple) -> (fetched_at, response_dict)
_plot_data_cache: Dict[tuple, Tuple[float, dict]] = {}

# ── 面板設定（colorMin / colorMax / unit）────────────────────────────────────
PANEL_CONFIG: dict[str, dict] = {
    "wind_direction":  {"param_id": "wdir",     "unit": "°",   "colorMin": 0.0,   "colorMax": 360.0},
    "vertical_wind":   {"param_id": "vsp",      "unit": "m/s", "colorMin": -10.0, "colorMax": 10.0},
    "wind_speed":      {"param_id": "hsp",      "unit": "m/s", "colorMin": 0.0,   "colorMax": 30.0},
    "turbulence":      {"param_id": "turb",     "unit": "",    "colorMin": 0.0,   "colorMax": 1.0},
    "cnr":             {"param_id": "mean_int", "unit": "",    "colorMin": 0.0,   "colorMax": 10.0},
}

ALL_PANELS = list(PANEL_CONFIG.keys())

# 有效資料篩選：n_samples > 10 且 hsp > 0
# （與原始 TXT 有效資料篩選邏輯一致）
VALID_FILTER_SQL = """
    n.value > 10 AND h.value > 0
"""


# ── 輔助函數 ──────────────────────────────────────────────────────────────────

def _validate_date(date_str: str) -> None:
    """驗證日期格式為 YYYY-MM-DD，不符合則拋出 400。"""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_str):
        raise HTTPException(status_code=400, detail=f"無效日期格式：{date_str}，請使用 YYYY-MM-DD")


def _validate_station(station: str) -> None:
    """驗證 station ID 格式（英數字、底線、連字號），防止路徑穿越攻擊。"""
    if not re.fullmatch(r"[A-Za-z0-9_\-]{1,30}", station):
        raise HTTPException(status_code=400, detail=f"無效測站 ID：{station}")


def _build_2d_grid(
    rows: list[dict],
    heights: list[float],
    times: list[str],
    param_id: str,
) -> list[list[Optional[float]]]:
    """
    將查詢結果轉換為 2D 格線：grid[h_idx][t_idx]
    未出現的格點預設為 None（heatmap 顯示為透明）。
    """
    h_index = {h: i for i, h in enumerate(heights)}
    t_index = {t: i for i, t in enumerate(times)}

    grid: list[list[Optional[float]]] = [
        [None] * len(times) for _ in range(len(heights))
    ]

    for row in rows:
        h_idx = h_index.get(float(row["height_m"]))
        t_idx = t_index.get(row["time_str"])
        if h_idx is not None and t_idx is not None:
            v = row.get(param_id)
            if v is not None:
                grid[h_idx][t_idx] = float(v)

    return grid


# ── 端點：取得可用測站與日期清單 ─────────────────────────────────────────────

@router.get("/stations")
async def list_stations(db: AsyncSession = Depends(get_db)):
    """
    回傳所有測站及其有資料的日期清單。

    流程：
    1. 查 pg_class 取子分區名稱（UTC 日期），換算出「可能有資料的台灣日期」
       （一個 UTC 日 = 台灣的當天 08:00 ～ 隔天 08:00，所以候選為當天與隔天）
    2. 查 wind_lidar_stations 取所有測站
    3. 對每個測站 × 每個台灣日期做一次 primary key 點查（LIMIT 1），
       確認該測站在該日期確實有資料，過濾掉空分區或測站未覆蓋的日期

    結果快取 10 分鐘（X-Cache: HIT/MISS）。
    """
    global _stations_cache
    now = time.time()

    if _stations_cache and now - _stations_cache[0] < _STATIONS_TTL:
        return JSONResponse(_stations_cache[1], headers={"X-Cache": "HIT"})

    # 步驟 1：從 pg_class 取候選日期清單
    result = await db.execute(
        text("""
            SELECT c.relname
            FROM pg_class c
            JOIN pg_inherits i ON i.inhrelid = c.oid
            JOIN pg_class p    ON p.oid      = i.inhparent
            WHERE p.relname = 'wind_lidar_data'
              AND c.relkind = 'r'
            ORDER BY c.relname
        """)
    )
    partition_re = re.compile(r'^wind_lidar_data_(\d{4})_(\d{2})_(\d{2})$')
    candidate_set: set[str] = set()
    for (name,) in result.fetchall():
        m = partition_re.match(name)
        if m:
            utc_day = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            candidate_set.add(f"{utc_day:%Y-%m-%d}")
            candidate_set.add(f"{utc_day + timedelta(days=1):%Y-%m-%d}")
    candidate_dates = sorted(candidate_set)  # 台灣日期，升冪，之後 reverse 給前端

    # 步驟 2：取所有測站
    station_result = await db.execute(
        text("SELECT station_id FROM wind_lidar_stations ORDER BY station_id")
    )
    station_ids = [row[0] for row in station_result.fetchall()]

    # 步驟 3：每個測站 × 每個候選日期，用 primary key 點查確認有無資料
    # 最多 ~10 站 × ~20 天 = 200 次，每次只走 primary key index，非常快
    response_list = []
    for sid in station_ids:
        confirmed: list[str] = []
        for date_str in candidate_dates:
            day_start, day_end = _tw_day_to_utc_range(date_str)
            exists = await db.execute(
                text("""
                    SELECT 1 FROM wind_lidar_data
                    WHERE station_id   = :sid
                      AND measure_time >= :day_start
                      AND measure_time <  :day_end
                    LIMIT 1
                """),
                {"sid": sid, "day_start": day_start, "day_end": day_end},
            )
            if exists.scalar_one_or_none() is not None:
                confirmed.append(date_str)
        if not confirmed:
            continue  # 沒有任何資料的測站不回傳（與舊版行為一致）
        confirmed.sort(reverse=True)  # 最新在前
        response_list.append({"station": sid, "dates": confirmed})

    _stations_cache = (now, response_list)
    return JSONResponse(response_list, headers={"X-Cache": "MISS"})


# ── 端點：取得指定測站/日期的 plot data ──────────────────────────────────────

@router.get("/plot-data")
async def get_plot_data(
    station:   str   = Query(..., description="測站 ID，例如 TMA_328"),
    date:      str   = Query(..., description="日期 YYYY-MM-DD（台灣時間）"),
    heightMax: float = Query(default=1.0, description="高度上限（km）"),
    panels:    str   = Query(default="wind_direction,vertical_wind,wind_speed,turbulence,cnr",
                             description="要回傳的面板，逗號分隔"),
    db: AsyncSession = Depends(get_db),
):
    """
    回傳指定測站與日期的風光達 heatmap 資料。
    - 有效篩選條件：n_samples > 10 AND hsp > 0
    - heightMax 過濾：只回傳 height_m <= heightMax * 1000 的高度層
    - 面板 z 矩陣格式：z[height_idx][time_idx]，None = 無資料（透明）
    - 歷史資料不會改變，結果快取 24 小時（X-Cache: HIT/MISS）
    """
    _validate_station(station)
    _validate_date(date)

    requested_panels = [p.strip() for p in panels.split(",") if p.strip() in PANEL_CONFIG]
    if not requested_panels:
        requested_panels = ALL_PANELS

    # ── 快取命中檢查 ──────────────────────────────────────────────────────────
    cache_key = (station, date, heightMax, tuple(sorted(requested_panels)))
    now = time.time()
    cached = _plot_data_cache.get(cache_key)
    if cached and now - cached[0] < _PLOT_DATA_TTL:
        return JSONResponse(cached[1], headers={"X-Cache": "HIT"})

    # date 是台灣日期，換算成 UTC 範圍查詢（measure_time 存 UTC）
    day_start, day_end = _tw_day_to_utc_range(date)

    height_max_m = heightMax * 1000.0  # 公里 → 公尺

    # 確認測站存在
    station_check = await db.execute(
        text("SELECT 1 FROM wind_lidar_stations WHERE station_id = :sid"),
        {"sid": station},
    )
    if not station_check.scalar_one_or_none():
        raise HTTPException(status_code=404, detail=f"找不到測站：{station}")

    # ── 核心查詢：寬表一列即一個時間 × 高度，7 個參數各一欄 ────────────────
    # 用時間範圍（而非 DATE()）篩選，才能只掃當天的分區
    query = text("""
        SELECT
            TO_CHAR(measure_time + INTERVAL '8 hours', 'YYYY-MM-DD HH24:MI') AS time_str,
            height_m, hsp, vsp, wdir, turb, min_int, mean_int, n_samples
        FROM wind_lidar_data
        WHERE station_id   = :station
          AND measure_time >= :day_start
          AND measure_time <  :day_end
          AND height_m     <= :height_max_m
        ORDER BY measure_time ASC, height_m ASC
    """)

    result = await db.execute(query, {
        "station":      station,
        "day_start":    day_start,
        "day_end":      day_end,
        "height_max_m": height_max_m,
    })
    raw_rows = result.mappings().all()

    if not raw_rows:
        raise HTTPException(
            status_code=404,
            detail=f"找不到 {station} 在 {date} 的資料",
        )

    # ── 有效性篩選：n_samples > 10 AND hsp > 0 ───────────────────────────
    # 篩選後的有效格點才填入值，其他格點保持 None（heatmap 透明）
    valid_rows = []
    for row in raw_rows:
        n = row["n_samples"]
        h = row["hsp"]
        is_valid = (n is not None and float(n) > 10) and (h is not None and float(h) > 0)
        valid_rows.append(dict(row) | {"_is_valid": is_valid})

    # 取出所有唯一時間點和高度層（包含無效格點，以保持完整格線）
    seen_times: dict[str, None] = {}
    seen_heights: dict[float, None] = {}
    for row in valid_rows:
        seen_times[row["time_str"]] = None
        seen_heights[float(row["height_m"])] = None

    times_list   = list(seen_times.keys())    # 已按 measure_time ASC 排序
    heights_list = sorted(seen_heights.keys())

    # 轉換高度為公里
    heights_km = [round(h / 1000.0, 4) for h in heights_list]

    # ── 建立各面板的 2D 格線 ─────────────────────────────────────────────
    h_index = {h: i for i, h in enumerate(heights_list)}
    t_index = {t: i for i, t in enumerate(times_list)}

    panels_data: dict[str, dict] = {}

    for panel_key in requested_panels:
        cfg      = PANEL_CONFIG[panel_key]
        param_id = cfg["param_id"]

        grid: list[list[Optional[float]]] = [
            [None] * len(times_list) for _ in range(len(heights_list))
        ]

        for row in valid_rows:
            if not row["_is_valid"]:
                continue   # 無效格點保持 None
            h_idx = h_index.get(float(row["height_m"]))
            t_idx = t_index.get(row["time_str"])
            if h_idx is None or t_idx is None:
                continue
            v = row.get(param_id)
            if v is not None:
                grid[h_idx][t_idx] = float(v)

        panels_data[panel_key] = {
            "z":        grid,
            "unit":     cfg["unit"],
            "colorMin": cfg["colorMin"],
            "colorMax": cfg["colorMax"],
        }

    response_dict = {
        "station":   station,
        "timezone":  "Asia/Taipei",
        "heightsKm": heights_km,
        "times":     times_list,
        "panels":    panels_data,
        "warnings":  [],
    }

    _plot_data_cache[cache_key] = (now, response_dict)
    return JSONResponse(response_dict, headers={"X-Cache": "MISS"})