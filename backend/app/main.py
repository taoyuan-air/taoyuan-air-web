from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from .config import settings
from .core.limiter import limiter
from .routers import auth, exam_point, explorer, naqo, teds_point, user, uav, wind_lidar, moe, cwa, iop, mpl, pollution_events, station_timeseries, articles
from .routers import ml_history, ml_history_snapshots

from .services.gov_cache import gov_cache


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # 環境部 / 氣象署 API 每小時預先快取（背景執行）
    gov_cache.start()
    yield
    await gov_cache.stop()


app = FastAPI(title="Taoyuan Air Auth API", version="1.0.0", lifespan=lifespan)

# slowapi：掛 limiter state 與錯誤處理
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)

app.add_middleware(GZipMiddleware, minimum_size=1000)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.FRONTEND_URL],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router, prefix="/api")
app.include_router(user.router, prefix="/api")
app.include_router(uav.router,  prefix="/api")
app.include_router(teds_point.router, prefix="/api")
app.include_router(exam_point.router, prefix="/api")
app.include_router(explorer.router, prefix="/api")
app.include_router(wind_lidar.router, prefix="/api")
app.include_router(naqo.router, prefix="/api")
app.include_router(cwa.router, prefix="/api")
app.include_router(moe.router, prefix="/api")
app.include_router(iop.router, prefix="/api")
app.include_router(mpl.router, prefix="/api")
app.include_router(pollution_events.router, prefix="/api")
app.include_router(station_timeseries.router, prefix="/api")
app.include_router(ml_history.router, prefix="/api")
app.include_router(ml_history_snapshots.router, prefix="/api")
app.include_router(articles.router, prefix="/api")


@app.get("/health")
async def health():
    return {"status": "ok"}
