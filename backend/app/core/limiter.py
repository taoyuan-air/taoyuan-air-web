"""
全站限流設定（slowapi）

限流策略：
  - 識別來源：優先從 X-Forwarded-For 取第一個真實 IP（NCU reverse proxy 後面的情境），
    沒有時降回 request.client.host。
  - 預設：60 次/分鐘（適用未特別標注的端點）
  - 重端點（CSV 下載、history、timeseries）：10 次/分鐘
  - 輕端點（快取型即時資料 moe/cwa/naqo）：120 次/分鐘

超過限額回 429 Too Many Requests。
這些上限對正常一次性頁面載入不會觸發，只會擋異常的腳本式重複請求。

使用方式（在端點加裝飾器）：
  from ..core.limiter import limiter
  @router.get("/some-endpoint")
  @limiter.limit("10/minute")
  async def some_endpoint(request: Request, ...):
      ...

注意：slowapi 要求端點函式簽名第一個參數（或任意位置）必須有 `request: Request`，
limiter 才能取得 IP。
"""

from fastapi import Request
from slowapi import Limiter
from slowapi.util import get_remote_address


def _real_ip(request: Request) -> str:
    """
    從 X-Forwarded-For 取第一個 IP（NCU proxy 後面的真實 client IP）。
    沒有該 header 時降回 slowapi 的預設行為（request.client.host）。
    """
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return get_remote_address(request)


# 全站共用的 limiter 實例，掛到 main.py 的 app
limiter = Limiter(key_func=_real_ip, default_limits=["60/minute"])
