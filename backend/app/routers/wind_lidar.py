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

import gzip
import json
import os
import re
import time
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text

from ..core.deps import require_admin
from ..core.limiter import limiter
from ..database import get_db
from ..schemas.wind_lidar import PlotDataResponse, PanelData, StationResponse

router = APIRouter(
    prefix="/wind-lidar",
    tags=["wind-lidar"],
    dependencies=[Depends(require_admin)],  # IOP 觀測資料只給管理員
)

TW_OFFSET = timedelta(hours=8)


def _tw_day_to_utc_range(date_str: str) -> Tuple[datetime, datetime]:
    """台灣日期 YYYY-MM-DD → 對應的 UTC 範圍 [start, end)。"""
    tw_start = datetime.strptime(date_str, "%Y-%m-%d")  # asyncpg 需要 datetime 型別
    utc_start = tw_start - TW_OFFSET
    return utc_start, utc_start + timedelta(days=1)


# ── 磁碟 cache 路徑 ───────────────────────────────────────────────────────────
# 預設放在 backend/ 旁的 plot_cache/ 資料夾；可用環境變數 WIND_LIDAR_CACHE_DIR 覆蓋
_CACHE_DIR = Path(os.environ.get(
    "WIND_LIDAR_CACHE_DIR",
    Path(__file__).parent.parent.parent / "plot_cache" / "wind_lidar",
))
_CACHE_DIR.mkdir(parents=True, exist_ok=True)


def _disk_cache_path(station: str, date: str, panels_key: str) -> Path:
    """回傳 plot_data 磁碟 cache 檔案路徑（.json.gz）。"""
    return _CACHE_DIR / f"{station}__{date}__{panels_key}.json.gz"

_STATIONS_CACHE_PATH = _CACHE_DIR / "__stations__.json.gz"


def _read_disk_cache(path: Path) -> dict | None:
    """讀取磁碟 cache，失敗（檔案損毀等）時回傳 None。"""
    try:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _write_disk_cache(path: Path, data: dict) -> None:
    """寫入磁碟 cache，失敗時靜默忽略（不影響正常回應）。"""
    try:
        tmp = path.with_suffix(".tmp")
        with gzip.open(tmp, "wt", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        tmp.replace(path)   # atomic rename
    except Exception:
        pass


# ── In-memory cache ───────────────────────────────────────────────────────────
# stations 清單變動少，TTL 設 10 分鐘；plot-data 是歷史資料不會改，TTL 設 24 小時
_STATIONS_TTL  = 10 * 60          # 10 分鐘（秒）
_PLOT_DATA_TTL = 24 * 60 * 60     # 24 小時（秒）

# (fetched_at, response_dict)
_stations_cache: Optional[Tuple[float, list]] = None

# key: (station, date, panels_tuple) -> (fetched_at, response_dict)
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
@limiter.limit("30/minute")
async def list_stations(request: Request, db: AsyncSession = Depends(get_db)):
    """
    回傳所有測站及其有資料的台灣日期清單。

    單一 GROUP BY 查詢取代原本的 N×M 次 round-trip：
    measure_time 為 UTC，加 8 小時後 GROUP BY 取得台灣日期，
    利用分區 pruning + primary key index 快速聚合。

    結果快取 10 分鐘（X-Cache: HIT/MISS）。
    """
    global _stations_cache
    now = time.time()

    if _stations_cache and now - _stations_cache[0] < _STATIONS_TTL:
        return JSONResponse(_stations_cache[1], headers={"X-Cache": "HIT"})

    # 2. 磁碟（Server 重啟後仍有效；超過 TTL 視為過期）
    if _STATIONS_CACHE_PATH.exists():
        age = now - _STATIONS_CACHE_PATH.stat().st_mtime
        if age < _STATIONS_TTL:
            data = _read_disk_cache(_STATIONS_CACHE_PATH)
            if data is not None:
                _stations_cache = (now, data)
                return JSONResponse(data, headers={"X-Cache": "DISK"})

    result = await db.execute(
        text("""
            SELECT station_id,
                   TO_CHAR(measure_time + INTERVAL '8 hours', 'YYYY-MM-DD') AS date_str
            FROM wind_lidar_data
            GROUP BY station_id,
                     TO_CHAR(measure_time + INTERVAL '8 hours', 'YYYY-MM-DD')
            ORDER BY station_id ASC, date_str DESC
        """)
    )
    rows = result.fetchall()

    # 組裝成 {station_id: [date, ...]}，ORDER BY 已確保每站降冪
    station_dates: dict[str, list[str]] = defaultdict(list)
    for station_id, date_str in rows:
        station_dates[station_id].append(date_str)

    response_list = [
        {"station": sid, "dates": dates}
        for sid, dates in sorted(station_dates.items())
    ]

    _stations_cache = (now, response_list)
    _write_disk_cache(_STATIONS_CACHE_PATH, response_list)
    return JSONResponse(response_list, headers={"X-Cache": "MISS"})


# ── 端點：取得指定測站/日期的 plot data ──────────────────────────────────────

@router.get("/plot-data")
@limiter.limit("20/minute")
async def get_plot_data(
    request: Request,
    station:   str   = Query(..., description="測站 ID，例如 TMA_328"),
    date:      str   = Query(..., description="日期 YYYY-MM-DD（台灣時間）"),
    panels:    str   = Query(default="wind_direction,vertical_wind,wind_speed,turbulence,cnr",
                             description="要回傳的面板，逗號分隔"),
    db: AsyncSession = Depends(get_db),
):
    """
    回傳指定測站與日期的風光達 heatmap 資料（永遠回傳完整高度，heightMax 由前端過濾）。
    - 有效篩選條件：n_samples > 10 AND hsp > 0
    - 面板 z 矩陣格式：z[height_idx][time_idx]，None = 無資料（透明）
    - 歷史資料不會改變，結果快取 24 小時（X-Cache: HIT/MISS）
    """
    _validate_station(station)
    _validate_date(date)

    requested_panels = [p.strip() for p in panels.split(",") if p.strip() in PANEL_CONFIG]
    if not requested_panels:
        requested_panels = ALL_PANELS

    # ── 快取命中檢查（key 不含 heightMax，完整高度資料共用同一份快取）────────
    cache_key  = (station, date, tuple(sorted(requested_panels)))
    panels_key = "-".join(sorted(requested_panels))
    disk_path  = _disk_cache_path(station, date, panels_key)
    now = time.time()

    # 1. in-memory
    cached = _plot_data_cache.get(cache_key)
    if cached and now - cached[0] < _PLOT_DATA_TTL:
        return JSONResponse(cached[1], headers={"X-Cache": "HIT"})

    # 2. 磁碟（Server 重啟後仍有效；歷史資料不會改，不需要檢查 mtime）
    if disk_path.exists():
        data = _read_disk_cache(disk_path)
        if data is not None:
            _plot_data_cache[cache_key] = (now, data)   # 回填 in-memory
            return JSONResponse(data, headers={"X-Cache": "DISK"})

    # date 是台灣日期，換算成 UTC 範圍查詢（measure_time 存 UTC）
    day_start, day_end = _tw_day_to_utc_range(date)

    # 確認測站存在
    station_check = await db.execute(
        text("SELECT 1 FROM wind_lidar_stations WHERE station_id = :sid"),
        {"sid": station},
    )
    if not station_check.scalar_one_or_none():
        raise HTTPException(status_code=404, detail=f"找不到測站：{station}")

    # ── 核心查詢：永遠取完整高度，不套用 heightMax 限制 ─────────────────────
    # heightMax 過濾交給前端處理，確保同一天資料共用快取
    # measure_time 為 UTC，輸出時加 8 小時轉為台灣時間
    query = text("""
        SELECT
            TO_CHAR(measure_time + INTERVAL '8 hours', 'YYYY-MM-DD HH24:MI') AS time_str,
            height_m, hsp, vsp, wdir, turb, min_int, mean_int, n_samples
        FROM wind_lidar_data
        WHERE station_id   = :station
          AND measure_time >= :day_start
          AND measure_time <  :day_end
        ORDER BY measure_time ASC, height_m ASC
    """)

    result = await db.execute(query, {
        "station":   station,
        "day_start": day_start,
        "day_end":   day_end,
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
    _write_disk_cache(disk_path, response_dict)   # 持久化，重啟不需重跑 DB
    return JSONResponse(response_dict, headers={"X-Cache": "MISS"})
