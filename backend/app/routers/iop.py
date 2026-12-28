import csv
import io
import re
import time
from collections import defaultdict
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.deps import require_admin
from ..core.limiter import limiter
from ..database import get_db
from ..schemas.iop import (
    AerosolSample, AerosolTable, HgSample, HgTable, IOPSummary, IOPVariable, LCSRow, LCSSite, LCSTable,
    VOCsSample, VOCsTable, VOCsVariable,
)
from . import wind_lidar as _wl_module

# ── 空間推估圖根目錄（相對於 backend/ 目錄往上兩層到 repo root）─────────────────
_REPO_ROOT = Path(__file__).resolve().parents[3]
SPATIAL_ROOT = _REPO_ROOT / "data" / "raw" / "IOP" / "spatial-pictures"

# IOP ID → 資料夾名稱的對應（全小寫）
_IOP_DIR: dict[str, str] = {
    "IOP1": "iop1",
    "IOP2": "iop2",
}

# 整個 /api/iop/*（含表格 JSON 與 CSV 下載）都要求登入：
# 這些端點每次請求都會跑全量 DB 查詢，是最容易被直接打的重端點。
# IOP 觀測資料只給管理員
router = APIRouter(prefix="/iop", tags=["iop"], dependencies=[Depends(require_admin)])

# ── IOP 清單 in-memory cache ──────────────────────────────────────────────────
_IOP_LIST_TTL   = 10 * 60   # 10 分鐘
_iop_list_cache: Optional[tuple[float, list]] = None

def _calc_wind_lidar_days(iop_start: str, iop_end: str) -> int:
    """
    從 wind_lidar 的 stations cache 直接算，不打 DB。
    cache 冷（None）時回傳 -1，呼叫端改用輕量查詢。
    """
    cache = _wl_module._stations_cache
    if cache is None:
        return -1
    _, station_list = cache
    days: set[str] = set()
    for station in station_list:
        for d in station.get("dates", []):
            if iop_start <= d <= iop_end:
                days.add(d)
    return len(days)


async def _warm_stations_cache(db: AsyncSession) -> None:
    """
    stations cache 冷啟動時呼叫：用 GROUP BY 查詢取日期清單，
    結果回填 _wl_module._stations_cache（後續 iop 請求直接命中）。
    同時寫磁碟 cache。
    """
    from collections import defaultdict as _dd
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
    station_dates: dict = _dd(list)
    for sid, d in result.fetchall():
        station_dates[sid].append(d)
    response_list = [
        {"station": sid, "dates": dates}
        for sid, dates in sorted(station_dates.items())
    ]
    now = time.time()
    _wl_module._stations_cache = (now, response_list)
    _wl_module._write_disk_cache(_wl_module._STATIONS_CACHE_PATH, response_list)

SAMPLING_TYPE_LABELS = {"trigger": "觸發採樣", "uav": "無人機採樣"}

_DATE_IN_NAME_RE = re.compile(r'(\d{4}-\d{2}-\d{2})')


def _calc_spatial_days(iop_id: str) -> int:
    """PM2.5 空間推估圖有幾天（依 hourly 圖檔名中的日期去重；沒有 hourly 就看日均圖）。"""
    iop_dir_name = _IOP_DIR.get(iop_id)
    if not iop_dir_name:
        return 0
    base = SPATIAL_ROOT / iop_dir_name
    for img_type in ("hourly", "daily_xgboost", "daily_rf"):
        folder = base / img_type
        if folder.is_dir():
            dates = {m.group(1) for f in folder.iterdir()
                     if f.suffix.lower() == ".jpg" and (m := _DATE_IN_NAME_RE.search(f.name))}
            if dates:
                return len(dates)
    return 0

# 允許的圖片類型（對應 spatial-pictures 子目錄）
_ALLOWED_IMAGE_TYPES = {"hourly", "daily_rf", "daily_xgboost", "hourly_wind"}
# 安全性：只允許合法檔名格式
_SAFE_FILENAME_RE = re.compile(r'^[\w\-\.]+\.jpg$')


def _parse_variable_ids(variables: Optional[str]) -> Optional[list[int]]:
    if not variables:
        return None
    try:
        ids = sorted({int(v) for v in variables.split(",") if v.strip()})
    except ValueError:
        raise HTTPException(status_code=400, detail="variables 需為以逗號分隔的數字，例如 1,2,25")
    return ids or None


async def _ensure_iop(db: AsyncSession, iop_id: str) -> None:
    result = await db.execute(text("SELECT 1 FROM iop_events WHERE iop_id = :iop"), {"iop": iop_id})
    if not result.scalar_one_or_none():
        raise HTTPException(status_code=404, detail=f"找不到 IOP：{iop_id}")


async def _load_variables(
    db: AsyncSession, ids: Optional[list[int]], table: str = "iop_vocs_variables"
) -> list[VOCsVariable]:
    sql = f"SELECT variables_id, variables_name, unit FROM {table}"
    params = {}
    if ids:
        sql += " WHERE variables_id IN :ids"
        params["ids"] = ids
    stmt = text(sql + " ORDER BY variables_id")
    if ids:
        stmt = stmt.bindparams(bindparam("ids", expanding=True))
    result = await db.execute(stmt, params)
    return [VOCsVariable(**dict(r)) for r in result.mappings().all()]


async def _load_table(
    db: AsyncSession,
    iop_id: str,
    sampling_type: Optional[str],
    site: Optional[str],
    variables: Optional[str],
) -> VOCsTable:
    await _ensure_iop(db, iop_id)
    var_list = await _load_variables(db, _parse_variable_ids(variables))
    var_ids = [v.variables_id for v in var_list]

    where = ["iop_id = :iop"]
    params: dict = {"iop": iop_id}
    if sampling_type:
        where.append("sampling_type = :stype")
        params["stype"] = sampling_type
    if site:
        where.append("site = :site")
        params["site"] = site

    samples_result = await db.execute(
        text(
            "SELECT sample_id, site, sampling_type, "
            "TO_CHAR(sample_time, 'YYYY-MM-DD HH24:MI') AS sample_time, "
            "batch, height_m, canister_no "
            f"FROM iop_vocs_samples WHERE {' AND '.join(where)} "
            "ORDER BY sampling_type, site, DATE(sample_time), batch NULLS FIRST, height_m NULLS FIRST, sample_time, canister_no"
        ),
        params,
    )
    sample_rows = samples_result.mappings().all()
    if not sample_rows or not var_ids:
        return VOCsTable(iop_id=iop_id, variables=var_list, samples=[])

    data_result = await db.execute(
        text(
            "SELECT sample_id, variables_id, value, flag FROM iop_vocs_data "
            "WHERE sample_id IN :sids AND variables_id IN :vids"
        ).bindparams(bindparam("sids", expanding=True), bindparam("vids", expanding=True)),
        {"sids": [r["sample_id"] for r in sample_rows], "vids": var_ids},
    )
    values: dict[int, dict[str, object]] = defaultdict(dict)
    for r in data_result.mappings().all():
        values[r["sample_id"]][str(r["variables_id"])] = (
            float(r["value"]) if r["value"] is not None else r["flag"]
        )

    samples = []
    for r in sample_rows:
        row_values = values.get(r["sample_id"], {})
        samples.append(VOCsSample(
            sample_id=r["sample_id"],
            site=r["site"],
            sampling_type=r["sampling_type"],
            sample_time=r["sample_time"],
            batch=r["batch"],
            height_m=float(r["height_m"]) if r["height_m"] is not None else None,
            canister_no=r["canister_no"],
            values={str(v): row_values.get(str(v)) for v in var_ids},
        ))
    return VOCsTable(iop_id=iop_id, variables=var_list, samples=samples)


@router.get("", response_model=list[IOPSummary])
@limiter.limit("30/minute")
async def list_iops(request: Request, db: AsyncSession = Depends(get_db)):
    """IOP 清單，附各類 VOCs 採樣罐數、氣膠化學濾紙數、微型感測器測站數、大氣汞採樣天數、風光達資料天數。"""
    global _iop_list_cache
    now = time.time()

    if _iop_list_cache and now - _iop_list_cache[0] < _IOP_LIST_TTL:
        return _iop_list_cache[1]

    # 還沒執行 iop_lcs_schema.sql / iop_hg_schema.sql 的資料庫也要能列出 IOP
    exists = (await db.execute(text(
        "SELECT to_regclass('iop_lcs_samples') IS NOT NULL, to_regclass('iop_hg_samples') IS NOT NULL"
    ))).one()
    lcs_count = (
        "(SELECT COUNT(DISTINCT l.site) FROM iop_lcs_samples l WHERE l.iop_id = e.iop_id)"
        if exists[0] else "0"
    )
    hg_count = "(SELECT COUNT(*) FROM iop_hg_samples h WHERE h.iop_id = e.iop_id)" if exists[1] else "0"

    # wind_lidar_days：優先從 stations cache 讀（0ms），cache 冷時先暖機再算
    cache_hot = _calc_wind_lidar_days("0000-00-00", "9999-99-99") >= 0
    if not cache_hot:
        await _warm_stations_cache(db)   # 跑一次 GROUP BY，結果回填 cache

    result = await db.execute(text(f"""
        SELECT e.iop_id, e.iop_name, e.start_date, e.end_date, e.description,
            (SELECT COUNT(*) FROM iop_vocs_samples s
            WHERE s.iop_id = e.iop_id AND s.sampling_type = 'trigger') AS trigger_samples,
            (SELECT COUNT(*) FROM iop_vocs_samples s
            WHERE s.iop_id = e.iop_id AND s.sampling_type = 'uav')     AS uav_samples,
            (SELECT COUNT(*) FROM iop_aerosol_samples a
            WHERE a.iop_id = e.iop_id)                                 AS aerosol_samples,
            {lcs_count}                                                AS lcs_sites,
            {hg_count}                                                 AS hg_samples
        FROM iop_events e
        ORDER BY e.start_date
    """))
    rows = [dict(r) for r in result.mappings().all()]

    # wind_lidar_days 永遠從（現在已熱的）cache 算
    for row in rows:
        row["wind_lidar_days"] = _calc_wind_lidar_days(
            str(row["start_date"]), str(row["end_date"])
        )
        row["spatial_days"] = _calc_spatial_days(row["iop_id"])
    iop_list = [IOPSummary(**r) for r in rows]
    _iop_list_cache = (now, iop_list)
    return iop_list


@router.get("/vocs/variables", response_model=list[VOCsVariable])
async def list_iop_vocs_variables(db: AsyncSession = Depends(get_db)):
    """VOCs 變數（物種）清單，依原始檔欄位順序。"""
    return await _load_variables(db, None)


@router.get("/{iop_id}/vocs", response_model=VOCsTable)
async def get_vocs(
    iop_id: str,
    sampling_type: Optional[Literal["trigger", "uav"]] = Query(None, description="trigger 或 uav，不填為全部"),
    site: Optional[str] = Query(None, description="測站，如 Guanyin、Dayuan，不填為全部"),
    variables: Optional[str] = Query(None, description="variables_id，逗號分隔，不填為全部 59 種"),
    db: AsyncSession = Depends(get_db),
):
    """VOCs 採樣資料表：一罐一列，values 以 variables_id 為 key；未檢出為 'N.D.'。"""
    return await _load_table(db, iop_id, sampling_type, site, variables)


@router.get("/{iop_id}/vocs.csv")
@limiter.limit("10/minute")
async def download_vocs_csv(
    request: Request,
    iop_id: str,
    sampling_type: Optional[Literal["trigger", "uav"]] = Query(None),
    site: Optional[str] = Query(None),
    variables: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """下載 CSV（UTF-8 含 BOM，Excel 可直接開啟）。"""
    table = await _load_table(db, iop_id, sampling_type, site, variables)

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["IOP", "測站", "採樣方式", "採樣時間", "批次", "高度(m)", "罐號"]
                    + [f"{v.variables_name} ({v.unit})" for v in table.variables])
    for s in table.samples:
        writer.writerow(
            [table.iop_id, s.site, SAMPLING_TYPE_LABELS.get(s.sampling_type, s.sampling_type),
             s.sample_time, s.batch if s.batch is not None else "",
             s.height_m if s.height_m is not None else "", s.canister_no]
            + ["" if s.values[str(v.variables_id)] is None else s.values[str(v.variables_id)]
               for v in table.variables]
        )

    parts = [iop_id, sampling_type or "all", site or "all"]
    filename = f"VOCs_{'_'.join(parts)}.csv"
    return Response(
        content="﻿" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ─── 氣膠化學 ────────────────────────────────────────────────────────────────

async def _load_aerosol_table(
    db: AsyncSession,
    iop_id: str,
    pm_size: Optional[str],
    site: Optional[str],
    variables: Optional[str],
) -> AerosolTable:
    await _ensure_iop(db, iop_id)
    var_list = await _load_variables(db, _parse_variable_ids(variables), "iop_aerosol_variables")
    var_ids = [v.variables_id for v in var_list]

    where = ["iop_id = :iop"]
    params: dict = {"iop": iop_id}
    if pm_size:
        where.append("pm_size = :pm")
        params["pm"] = pm_size
    if site:
        where.append("site = :site")
        params["site"] = site

    samples_result = await db.execute(
        text(
            "SELECT sample_id, site, pm_size, TO_CHAR(sample_date, 'YYYY-MM-DD') AS sample_date "
            f"FROM iop_aerosol_samples WHERE {' AND '.join(where)} "
            "ORDER BY pm_size DESC, site, sample_date"
        ),
        params,
    )
    sample_rows = samples_result.mappings().all()
    if not sample_rows or not var_ids:
        return AerosolTable(iop_id=iop_id, variables=var_list, samples=[])

    data_result = await db.execute(
        text(
            "SELECT sample_id, variables_id, value, flag FROM iop_aerosol_data "
            "WHERE sample_id IN :sids AND variables_id IN :vids"
        ).bindparams(bindparam("sids", expanding=True), bindparam("vids", expanding=True)),
        {"sids": [r["sample_id"] for r in sample_rows], "vids": var_ids},
    )
    values: dict[int, dict[str, object]] = defaultdict(dict)
    for r in data_result.mappings().all():
        values[r["sample_id"]][str(r["variables_id"])] = (
            float(r["value"]) if r["value"] is not None else r["flag"]
        )

    samples = [
        AerosolSample(
            **dict(r),
            values={str(v): values.get(r["sample_id"], {}).get(str(v)) for v in var_ids},
        )
        for r in sample_rows
    ]
    return AerosolTable(iop_id=iop_id, variables=var_list, samples=samples)


@router.get("/aerosol/variables", response_model=list[IOPVariable])
async def list_aerosol_variables(db: AsyncSession = Depends(get_db)):
    """氣膠化學變數清單，依原始檔欄位順序。"""
    return await _load_variables(db, None, "iop_aerosol_variables")


@router.get("/{iop_id}/aerosol", response_model=AerosolTable)
async def get_aerosol(
    iop_id: str,
    pm_size: Optional[Literal["PM2.5", "PM1"]] = Query(None, description="PM2.5 或 PM1，不填為全部"),
    site: Optional[str] = Query(None, description="測站，如 Guanyin、Xinwu、NCU，不填為全部"),
    variables: Optional[str] = Query(None, description="variables_id，逗號分隔，不填為全部"),
    db: AsyncSession = Depends(get_db),
):
    """氣膠化學資料表：一張濾紙一列，values 以 variables_id 為 key；標記為 'NA'、'ND'、'NQ'、'N/A'。"""
    return await _load_aerosol_table(db, iop_id, pm_size, site, variables)


@router.get("/{iop_id}/aerosol.csv")
@limiter.limit("10/minute")
async def download_aerosol_csv(
    request: Request,
    iop_id: str,
    pm_size: Optional[Literal["PM2.5", "PM1"]] = Query(None),
    site: Optional[str] = Query(None),
    variables: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """下載 CSV（UTF-8 含 BOM，Excel 可直接開啟）。"""
    table = await _load_aerosol_table(db, iop_id, pm_size, site, variables)

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["IOP", "測站", "粒徑", "採樣日期"]
                    + [f"{v.variables_name} ({v.unit})" for v in table.variables])
    for s in table.samples:
        writer.writerow(
            [table.iop_id, s.site, s.pm_size, s.sample_date]
            + ["" if s.values[str(v.variables_id)] is None else s.values[str(v.variables_id)]
               for v in table.variables]
        )

    parts = [iop_id, (pm_size or "all").replace(".", "p"), site or "all"]
    filename = f"Aerosol_{'_'.join(parts)}.csv"
    return Response(
        content="\ufeff" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ─── 微型感測器（LCS）────────────────────────────────────────────────────────

async def _load_lcs_table(
    db: AsyncSession,
    iop_id: str,
    site: Optional[str],
    variables: Optional[str],
) -> LCSTable:
    await _ensure_iop(db, iop_id)
    var_list = await _load_variables(db, _parse_variable_ids(variables), "iop_lcs_variables")
    var_ids = [v.variables_id for v in var_list]

    where = ["iop_id = :iop"]
    params: dict = {"iop": iop_id}
    if site:
        where.append("site = :site")
        params["site"] = site

    sample_rows = (await db.execute(
        text(
            "SELECT sample_id, site, TO_CHAR(sample_time, 'YYYY-MM-DD HH24:MI') AS sample_time, "
            "device_id, latitude, longitude "
            f"FROM iop_lcs_samples WHERE {' AND '.join(where)} ORDER BY site, sample_time"
        ),
        params,
    )).mappings().all()

    # 測站資訊取每站第一筆（同一 IOP 同一站的設備與位置相同）
    sites: dict[str, LCSSite] = {}
    for r in sample_rows:
        sites.setdefault(r["site"], LCSSite(
            site=r["site"],
            device_id=r["device_id"],
            latitude=float(r["latitude"]) if r["latitude"] is not None else None,
            longitude=float(r["longitude"]) if r["longitude"] is not None else None,
        ))
    if not sample_rows or not var_ids:
        return LCSTable(iop_id=iop_id, variables=var_list, sites=list(sites.values()), rows=[])

    data_result = await db.execute(
        text(
            "SELECT sample_id, variables_id, value, flag FROM iop_lcs_data "
            "WHERE sample_id IN :sids AND variables_id IN :vids"
        ).bindparams(bindparam("sids", expanding=True), bindparam("vids", expanding=True)),
        {"sids": [r["sample_id"] for r in sample_rows], "vids": var_ids},
    )
    values: dict[int, dict[str, object]] = defaultdict(dict)
    for r in data_result.mappings().all():
        values[r["sample_id"]][str(r["variables_id"])] = (
            float(r["value"]) if r["value"] is not None else r["flag"]
        )

    rows = [
        LCSRow(site=r["site"], obs_time=r["sample_time"],
               values={str(v): values.get(r["sample_id"], {}).get(str(v)) for v in var_ids})
        for r in sample_rows
    ]
    return LCSTable(iop_id=iop_id, variables=var_list, sites=list(sites.values()), rows=rows)


@router.get("/lcs/variables", response_model=list[IOPVariable])
async def list_lcs_variables(db: AsyncSession = Depends(get_db)):
    """微型感測器量測項目，依原始檔欄位順序。"""
    return await _load_variables(db, None, "iop_lcs_variables")


@router.get("/{iop_id}/lcs", response_model=LCSTable)
async def get_lcs(
    iop_id: str,
    site: Optional[str] = Query(None, description="測站，如 Guanyin、Xinwu、NCU，不填為全部"),
    variables: Optional[str] = Query(None, description="variables_id，逗號分隔，不填為全部"),
    db: AsyncSession = Depends(get_db),
):
    """微型感測器資料表：一站 × 一小時一列，values 以 variables_id 為 key；QC 剔除為 'QC'，缺值為 null。"""
    return await _load_lcs_table(db, iop_id, site, variables)


@router.get("/{iop_id}/lcs.csv")
@limiter.limit("10/minute")
async def download_lcs_csv(
    request: Request,
    iop_id: str,
    site: Optional[str] = Query(None),
    variables: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """下載 CSV（UTF-8 含 BOM，Excel 可直接開啟）。"""
    table = await _load_lcs_table(db, iop_id, site, variables)

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["IOP", "測站", "時間（台灣時間，該小時開始）"]
                    + [f"{v.variables_name} ({v.unit})" for v in table.variables])
    for r in table.rows:
        writer.writerow(
            [table.iop_id, r.site, r.obs_time]
            + ["" if r.values[str(v.variables_id)] is None else r.values[str(v.variables_id)]
               for v in table.variables]
        )

    filename = f"LCS_{iop_id}_{site or 'all'}.csv"
    return Response(
        content="\ufeff" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ─── 大氣汞（Hg）────────────────────────────────────────────────────────────

async def _load_hg_table(
    db: AsyncSession,
    iop_id: str,
    site: Optional[str],
    variables: Optional[str],
) -> HgTable:
    await _ensure_iop(db, iop_id)
    var_list = await _load_variables(db, _parse_variable_ids(variables), "iop_hg_variables")
    var_ids = [v.variables_id for v in var_list]

    where = ["iop_id = :iop"]
    params: dict = {"iop": iop_id}
    if site:
        where.append("site = :site")
        params["site"] = site

    sample_rows = (await db.execute(
        text(
            "SELECT sample_id, site, TO_CHAR(sample_date, 'YYYY-MM-DD') AS sample_date, "
            "TO_CHAR(start_time, 'YYYY-MM-DD HH24:MI') AS start_time, "
            "TO_CHAR(end_time, 'YYYY-MM-DD HH24:MI') AS end_time "
            f"FROM iop_hg_samples WHERE {' AND '.join(where)} ORDER BY site, sample_date"
        ),
        params,
    )).mappings().all()
    if not sample_rows or not var_ids:
        return HgTable(iop_id=iop_id, variables=var_list, samples=[])

    data_result = await db.execute(
        text(
            "SELECT sample_id, variables_id, value, flag FROM iop_hg_data "
            "WHERE sample_id IN :sids AND variables_id IN :vids"
        ).bindparams(bindparam("sids", expanding=True), bindparam("vids", expanding=True)),
        {"sids": [r["sample_id"] for r in sample_rows], "vids": var_ids},
    )
    values: dict[int, dict[str, object]] = defaultdict(dict)
    for r in data_result.mappings().all():
        values[r["sample_id"]][str(r["variables_id"])] = (
            float(r["value"]) if r["value"] is not None else r["flag"]
        )

    samples = [
        HgSample(
            **dict(r),
            values={str(v): values.get(r["sample_id"], {}).get(str(v)) for v in var_ids},
        )
        for r in sample_rows
    ]
    return HgTable(iop_id=iop_id, variables=var_list, samples=samples)


@router.get("/hg/variables", response_model=list[IOPVariable])
async def list_hg_variables(db: AsyncSession = Depends(get_db)):
    """大氣汞物種清單，依原始檔欄位順序。"""
    return await _load_variables(db, None, "iop_hg_variables")


@router.get("/{iop_id}/hg", response_model=HgTable)
async def get_hg(
    iop_id: str,
    site: Optional[str] = Query(None, description="測站，如 Guanyin，不填為全部"),
    variables: Optional[str] = Query(None, description="variables_id，逗號分隔，不填為全部"),
    db: AsyncSession = Depends(get_db),
):
    """大氣汞資料表：一天一列，values 以 variables_id 為 key；標記為 'NA'、'ND'、'NQ'、'N/A'。"""
    return await _load_hg_table(db, iop_id, site, variables)


@router.get("/{iop_id}/hg.csv")
@limiter.limit("10/minute")
async def download_hg_csv(
    request: Request,
    iop_id: str,
    site: Optional[str] = Query(None),
    variables: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """下載 CSV（UTF-8 含 BOM，Excel 可直接開啟）。"""
    table = await _load_hg_table(db, iop_id, site, variables)

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["IOP", "測站", "採樣日期", "開始時間", "結束時間"]
                    + [f"{v.variables_name} ({v.unit})" for v in table.variables])
    for s in table.samples:
        writer.writerow(
            [table.iop_id, s.site, s.sample_date, s.start_time or "", s.end_time or ""]
            + ["" if s.values[str(v.variables_id)] is None else s.values[str(v.variables_id)]
               for v in table.variables]
        )

    filename = f"Hg_{iop_id}_{site or 'all'}.csv"
    return Response(
        content="\ufeff" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ─── 空間推估圖 ──────────────────────────────────────────────────────────────

@router.get("/{iop_id}/spatial-images")
async def list_spatial_images(
    iop_id: str,
    db: AsyncSession = Depends(get_db),
):
    """
    回傳該 IOP 空間推估圖的可用日期與檔名清單。

    回應格式：
    {
      "iop_id": "IOP1",
      "hourly": ["PM25_XGB_2026-03-27_00.jpg", ...],   // 192 張，依字母順序
      "daily_rf": ["RF_2026-03-27.jpg", ...],           //   8 張
      "daily_xgboost": ["XGBoost_2026-03-27.jpg", ...]  //   8 張
    }
    """
    await _ensure_iop(db, iop_id)
    iop_dir_name = _IOP_DIR.get(iop_id)
    if not iop_dir_name:
        raise HTTPException(status_code=404, detail=f"找不到 IOP 空間圖目錄：{iop_id}")

    base = SPATIAL_ROOT / iop_dir_name
    result: dict[str, list[str]] = {}

    for img_type in ("hourly", "daily_rf", "daily_xgboost", "hourly_wind"):
        folder = base / img_type
        if folder.is_dir():
            files = sorted(f.name for f in folder.iterdir() if f.suffix.lower() == ".jpg")
        else:
            files = []
        result[img_type] = files

    return {"iop_id": iop_id, **result}


@router.get("/{iop_id}/spatial-images/{img_type}/{filename}")
async def get_spatial_image(
    iop_id: str,
    img_type: str,
    filename: str,
    db: AsyncSession = Depends(get_db),
):
    """
    Serve 單張空間推估圖 JPEG。

    - img_type：hourly | daily_rf | daily_xgboost
    - filename：例如 PM25_XGB_2026-03-27_12.jpg
    """
    # 安全性驗證
    if img_type not in _ALLOWED_IMAGE_TYPES:
        raise HTTPException(status_code=400, detail=f"不支援的圖片類型：{img_type}")
    if not _SAFE_FILENAME_RE.match(filename):
        raise HTTPException(status_code=400, detail="不合法的檔名")

    await _ensure_iop(db, iop_id)
    iop_dir_name = _IOP_DIR.get(iop_id)
    if not iop_dir_name:
        raise HTTPException(status_code=404, detail=f"找不到 IOP 空間圖目錄：{iop_id}")

    img_path = SPATIAL_ROOT / iop_dir_name / img_type / filename
    if not img_path.is_file():
        raise HTTPException(status_code=404, detail=f"找不到圖片：{filename}")

    return FileResponse(
        path=str(img_path),
        media_type="image/jpeg",
        headers={"Cache-Control": "public, max-age=86400"},  # 快取 1 天
    )
