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

import gzip
import json
import math
import os
import re
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text

from ..core.deps import require_admin
from ..core.limiter import limiter
from ..database import get_db

router = APIRouter(
    prefix="/mpl",
    tags=["mpl"],
    dependencies=[Depends(require_admin)],  # IOP 觀測資料只給管理員
)

# ── 磁碟 cache 路徑 ───────────────────────────────────────────────────────────
# 預設放在 backend/ 旁的 plot_cache/ 資料夾；可用環境變數 MPL_CACHE_DIR 覆蓋
_CACHE_DIR = Path(os.environ.get(
    "MPL_CACHE_DIR",
    Path(__file__).parent.parent.parent / "plot_cache" / "mpl",
))
_CACHE_DIR.mkdir(parents=True, exist_ok=True)


def _disk_cache_path(station: str, date: str) -> Path:
    return _CACHE_DIR / f"{station}__{date}.json.gz"


def _read_disk_cache(path: Path) -> dict | None:
    try:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _write_disk_cache(path: Path, data: dict) -> None:
    try:
        tmp = path.with_suffix(".tmp")
        with gzip.open(tmp, "wt", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        tmp.replace(path)   # atomic rename
    except Exception:
        pass


# ── 快取 ──────────────────────────────────────────────────────────────────────
_STATIONS_TTL  = 10 * 60       # 10 分鐘
_PLOT_DATA_TTL = 24 * 60 * 60  # 24 小時（歷史資料不會改）

_stations_cache: Optional[Tuple[float, list]] = None
# key: (station, date) -> (fetched_at, response_dict)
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
@limiter.limit("30/minute")
async def list_mpl_stations(request: Request, db: AsyncSession = Depends(get_db)):
    """
    回傳所有 MPL 測站及其有資料的台灣本地日期清單（降冪排序，最新在前）。

    單一 JOIN + GROUP BY 查詢取代原本的 N 站各跑一次 SQL：
    measure_time 為 UTC，加 8 小時後 GROUP BY 取得台灣日期。

    結果快取 10 分鐘。
    """
    global _stations_cache
    now = time.time()

    if _stations_cache and now - _stations_cache[0] < _STATIONS_TTL:
        return JSONResponse(_stations_cache[1], headers={"X-Cache": "HIT"})

    # 取所有測站資訊
    stations_result = await db.execute(
        text("SELECT station_id, site, latitude, longitude, elevation_m FROM mpl_stations ORDER BY station_id")
    )
    station_rows = stations_result.mappings().all()

    if not station_rows:
        _stations_cache = (now, [])
        return JSONResponse([], headers={"X-Cache": "MISS"})

    # 單一 GROUP BY 取得所有測站的台灣日期（取代 N 次個別查詢）
    dates_result = await db.execute(
        text("""
            SELECT station_id,
                   TO_CHAR(measure_time + INTERVAL '8 hours', 'YYYY-MM-DD') AS tw_date
            FROM mpl_profiles
            GROUP BY station_id,
                     TO_CHAR(measure_time + INTERVAL '8 hours', 'YYYY-MM-DD')
            ORDER BY station_id ASC, tw_date DESC
        """)
    )
    # 組裝成 {station_id: [date, ...]}，ORDER BY 已確保每站降冪
    station_dates: dict[str, list[str]] = defaultdict(list)
    for row in dates_result.fetchall():
        station_dates[row[0]].append(row[1])

    response_list = []
    for srow in station_rows:
        sid = srow["station_id"]
        response_list.append({
            "station":     sid,
            "site":        srow["site"],
            "latitude":    float(srow["latitude"])    if srow["latitude"]    is not None else None,
            "longitude":   float(srow["longitude"])   if srow["longitude"]   is not None else None,
            "elevation_m": float(srow["elevation_m"]) if srow["elevation_m"] is not None else None,
            "dates":       station_dates.get(sid, []),
        })

    _stations_cache = (now, response_list)
    return JSONResponse(response_list, headers={"X-Cache": "MISS"})


# ── /plot-data ────────────────────────────────────────────────────────────────

@router.get("/plot-data")
@limiter.limit("20/minute")
async def get_mpl_plot_data(
    request: Request,
    station: str = Query(...,         description="測站 ID，例如 MMPL5009_Guanyin"),
    date:    str = Query(...,         description="日期 YYYY-MM-DD（台灣時間）"),
    db: AsyncSession = Depends(get_db),
):
    """
    回傳指定 MPL 測站與日期的 nrb_co（log10）與 depol（log10）2D heatmap 資料。
    永遠回傳完整高度，heightMax 由前端過濾。

    - 時間軸為台灣本地時間（UTC+8），格式 'YYYY-MM-DD HH:MM'
    - 高度軸為公里（km），取自 mpl_stations.range_km（完整高度陣列）
    - z 矩陣格式：z[height_idx][time_idx]，None = 無資料（heatmap 透明）
    - 兩個 panel 均取 log10，非正值回傳 None
    - 歷史資料不變，結果快取 24 小時（X-Cache: HIT / DISK / MISS）
    """
    _validate_station(station)
    _validate_date(date)

    cache_key = (station, date)
    disk_path = _disk_cache_path(station, date)
    now = time.time()

    # 1. in-memory
    cached = _plot_data_cache.get(cache_key)
    if cached and now - cached[0] < _PLOT_DATA_TTL:
        return JSONResponse(cached[1], headers={"X-Cache": "HIT"})

    # 2. 磁碟（Server 重啟後仍有效）
    if disk_path.exists():
        data = _read_disk_cache(disk_path)
        if data is not None:
            _plot_data_cache[cache_key] = (now, data)
            return JSONResponse(data, headers={"X-Cache": "DISK"})

    # 確認測站存在並取得完整高度陣列
    station_row = (await db.execute(
        text("SELECT range_km FROM mpl_stations WHERE station_id = :sid"),
        {"sid": station},
    )).mappings().one_or_none()

    if station_row is None:
        raise HTTPException(status_code=404, detail=f"找不到測站：{station}")

    range_km: List[float] = station_row["range_km"]
    # 限制到 8 km（前端選單最大值），避免傳輸 30 km 完整陣列
    MPL_HEIGHT_MAX_KM = 8.0
    heights_km = [h for h in range_km if h <= MPL_HEIGHT_MAX_KM]

    # 台灣時間的「當天」對應 UTC 範圍
    tw_date   = datetime.strptime(date, "%Y-%m-%d")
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

        for h_idx in range(n_h):
            co_val = co_arr[h_idx] if h_idx < len(co_arr) else None
            cr_val = cr_arr[h_idx] if (cr_arr is not None and h_idx < len(cr_arr)) else None

            # nrb_co log10
            nrb_co_grid[h_idx][t_idx] = _safe_log10(co_val)

            # depol = nrb_cr / nrb_co，再取 log10
            if co_val and co_val > 0 and cr_val and cr_val > 0:
                depol_grid[h_idx][t_idx] = _safe_log10(cr_val / co_val)
            else:
                depol_grid[h_idx][t_idx] = None

    response_dict = {
        "station":   station,
        "timezone":  "Asia/Taipei",
        "heightsKm": heights_km,
        "times":     times_list,
        "panels": {
            "nrb_co": {
                "z":          nrb_co_grid,
                "unit":       PANEL_CONFIG["nrb_co"]["unit"],
                "colorMin":   PANEL_CONFIG["nrb_co"]["colorMin"],
                "colorMax":   PANEL_CONFIG["nrb_co"]["colorMax"],
                "colorscale": PANEL_CONFIG["nrb_co"]["colorscale"],
            },
            "depol": {
                "z":          depol_grid,
                "unit":       PANEL_CONFIG["depol"]["unit"],
                "colorMin":   PANEL_CONFIG["depol"]["colorMin"],
                "colorMax":   PANEL_CONFIG["depol"]["colorMax"],
                "colorscale": PANEL_CONFIG["depol"]["colorscale"],
            },
        },
    }

    _plot_data_cache[cache_key] = (now, response_dict)
    _write_disk_cache(disk_path, response_dict)   # 持久化，重啟不需重跑 DB
    return JSONResponse(response_dict, headers={"X-Cache": "MISS"})
