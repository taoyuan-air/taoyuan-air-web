"""
環境部 (MOE) / 氣象署 (CWA) API 每小時預先快取

為什麼：
  前端每次開頁面都即時呼叫政府 API，遇到限流或對方短暫故障就會整塊沒資料
  （即時空品、測站列表）。改成後端每小時主動抓一次存起來，前端一律讀快取。

運作方式：
  - 後端啟動時先讀硬碟上的快取（重啟也不會空白），再立刻抓一次
  - 背景每分鐘檢查：若快取的資料時間還不是「這個小時」，且距上次嘗試 ≥ 5 分鐘，就再抓
    （環境部約整點後 10–20 分鐘發布、氣象署約整點後 10 分鐘，所以會自動重試到拿到為止）
  - 抓失敗或缺站：保留上一次成功的資料，不會被空結果蓋掉
  - 環境部以測站為單位合併：某站這次沒拿到，沿用該站上一筆
  - 寫入 backend/api_cache/gov_api_cache.json（.gitignore 已排除）

前端拿到的回應會多兩個欄位：
  cachedAt  後端抓取時間（ISO，台灣時間）
  dataTime  資料本身的時間（環境部 publishtime / 氣象署 ObsTime 最新值）
"""

import asyncio
import json
import logging
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional
from zoneinfo import ZoneInfo

from ..config import settings

logger = logging.getLogger(__name__)

TZ = ZoneInfo("Asia/Taipei")
CACHE_FILE = Path(__file__).resolve().parents[2] / "api_cache" / "gov_api_cache.json"
CHECK_INTERVAL = 60          # 背景迴圈每 60 秒檢查一次
RETRY_INTERVAL = 5 * 60      # 這個小時還沒拿到新資料時，每 5 分鐘重試
FIRST_TRY_MINUTE = 10        # 每小時從第 10 分鐘開始抓（資料通常已發布）


def _now() -> datetime:
    return datetime.now(TZ)


def _parse_time(raw: Any) -> Optional[datetime]:
    if not raw:
        return None
    s = str(raw).strip().replace("/", "-").replace(" ", "T")
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    return dt.astimezone(TZ) if dt.tzinfo else dt.replace(tzinfo=TZ)


def _is_current_hour(raw: Any) -> bool:
    dt = _parse_time(raw)
    if not dt:
        return False
    now = _now()
    return dt.replace(minute=0, second=0, microsecond=0) >= now.replace(minute=0, second=0, microsecond=0)


class GovCache:
    def __init__(self) -> None:
        # entry: {"data": ..., "cachedAt": iso, "dataTime": str}
        self._moe: Dict[str, Any] = {}
        self._cwa: Dict[str, Any] = {}
        self._last_try: Dict[str, float] = {"moe": 0.0, "cwa": 0.0}
        self._locks = {"moe": asyncio.Lock(), "cwa": asyncio.Lock()}
        self._task: Optional[asyncio.Task] = None

    # ─── 硬碟 ────────────────────────────────────────────────────────
    def load(self) -> None:
        try:
            raw = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
            self._moe = raw.get("moe") or {}
            self._cwa = raw.get("cwa") or {}
            logger.info("[gov_cache] 已載入硬碟快取 moe=%s cwa=%s",
                        self._moe.get("dataTime"), self._cwa.get("dataTime"))
        except FileNotFoundError:
            pass
        except Exception as err:  # noqa: BLE001
            logger.warning("[gov_cache] 讀取硬碟快取失敗：%s", type(err).__name__)

    def _save(self) -> None:
        try:
            CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = CACHE_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps({"moe": self._moe, "cwa": self._cwa}, ensure_ascii=False), encoding="utf-8")
            tmp.replace(CACHE_FILE)
        except Exception as err:  # noqa: BLE001
            logger.warning("[gov_cache] 寫入硬碟快取失敗：%s", type(err).__name__)

    # ─── 更新 ────────────────────────────────────────────────────────
    async def refresh_moe(self) -> None:
        from ..routers.moe import MOE_TARGET_STATIONS, fetch_moe_stations

        async with self._locks["moe"]:
            self._last_try["moe"] = time.time()
            try:
                fresh = await fetch_moe_stations(settings.MOE_API_KEY)
            except Exception as err:  # noqa: BLE001
                logger.warning("[gov_cache] 環境部更新失敗：%s", type(err).__name__)
                return
            if not fresh:
                logger.warning("[gov_cache] 環境部沒有回傳資料，沿用上一次快取")
                return

            # 以測站合併，各站保留較新的一筆；只保留桃園測站，
            # 順便清掉舊快取裡誤存的外縣市測站（環境部 API 曾未套用縣市條件）
            allowed = set(MOE_TARGET_STATIONS) | {s["sitename"] for s in fresh}
            merged = {
                s["sitename"]: s for s in (self._moe.get("data") or []) if s.get("sitename") in allowed
            }
            for s in fresh:
                old = merged.get(s["sitename"])
                if old is None or (s.get("datacreationdate") or "") >= (old.get("datacreationdate") or ""):
                    merged[s["sitename"]] = s
            data = sorted(merged.values(), key=lambda s: s["sitename"])
            times = [s.get("datacreationdate") for s in data if s.get("datacreationdate")]
            self._moe = {
                "data": data,
                "cachedAt": _now().isoformat(timespec="seconds"),
                "dataTime": max(times) if times else None,
            }
            self._save()
            logger.info("[gov_cache] 環境部已更新 %d 站，資料時間 %s", len(data), self._moe["dataTime"])

    async def refresh_cwa(self) -> None:
        from ..routers.cwa import fetch_cwa_all, latest_obs_time

        async with self._locks["cwa"]:
            self._last_try["cwa"] = time.time()
            try:
                fresh = await fetch_cwa_all(settings.CWA_API_KEY)
            except Exception as err:  # noqa: BLE001
                logger.warning("[gov_cache] 氣象署更新失敗：%s", type(err).__name__)
                return
            if not fresh:
                logger.warning("[gov_cache] 氣象署沒有回傳資料，沿用上一次快取")
                return
            # 行政區層級合併：這次是假資料的行政區，沿用上一次的真資料
            merged = dict(self._cwa.get("data") or {})
            for district, entry in fresh.items():
                if not entry.get("isFallback") or district not in merged:
                    merged[district] = entry
            self._cwa = {
                "data": merged,
                "cachedAt": _now().isoformat(timespec="seconds"),
                "dataTime": latest_obs_time(merged),
            }
            self._save()
            logger.info("[gov_cache] 氣象署已更新 %d 區，資料時間 %s", len(merged), self._cwa["dataTime"])

    # ─── 讀取 ────────────────────────────────────────────────────────
    def _entry(self, entry: Dict[str, Any]) -> Dict[str, Any]:
        status = "HIT" if _is_current_hour(entry.get("dataTime")) else "STALE"
        return {**entry, "status": status}

    async def get_moe(self) -> Dict[str, Any]:
        if not self._moe.get("data"):
            await self.refresh_moe()  # 啟動後第一次、硬碟也沒快取
        return self._entry(self._moe)

    async def get_cwa_all(self) -> Dict[str, Any]:
        if not self._cwa.get("data"):
            await self.refresh_cwa()
        return self._entry(self._cwa)

    # ─── 背景排程 ────────────────────────────────────────────────────
    def _due(self, name: str, entry: Dict[str, Any]) -> bool:
        if not entry.get("data"):
            return time.time() - self._last_try[name] >= RETRY_INTERVAL / 5
        if _is_current_hour(entry.get("dataTime")):
            return False
        if _now().minute < FIRST_TRY_MINUTE:
            return False
        return time.time() - self._last_try[name] >= RETRY_INTERVAL

    async def _loop(self) -> None:
        await asyncio.gather(self.refresh_moe(), self.refresh_cwa(), return_exceptions=True)
        while True:
            await asyncio.sleep(CHECK_INTERVAL)
            try:
                jobs = []
                if self._due("moe", self._moe):
                    jobs.append(self.refresh_moe())
                if self._due("cwa", self._cwa):
                    jobs.append(self.refresh_cwa())
                if jobs:
                    await asyncio.gather(*jobs, return_exceptions=True)
            except Exception as err:  # noqa: BLE001
                logger.warning("[gov_cache] 背景更新例外：%s", type(err).__name__)

    def start(self) -> None:
        self.load()
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass


gov_cache = GovCache()
