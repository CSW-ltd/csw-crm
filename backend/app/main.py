import asyncio
import logging
from contextlib import asynccontextmanager

import socketio
from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1 import accounting, admin, auth, callcenter, contract_templates, contracts, customers, dispatch, driver, gps, gps_geozones, integrations, orders, registry, situation, stats_topics, tariffs, notifications, sites, head, business_types
from app.core.config import get_settings
from app.core.errors import AppError, app_error_handler, validation_error_handler
from app.db.session import get_session
from app.middleware import CsrfHeaderMiddleware, RequestContextMiddleware
from app.realtime import sio
from app.services.storage import MemoryStorage, MinioStorage

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("csw")


async def _purge_situation_daily(storage) -> None:
    """Sutkada bir marta: Vaziyat jurnalidan 90 kundan eski hodisalarni o'chiradi."""
    from app.db.session import SessionLocal
    from app.services.situation import purge_old
    while True:
        try:
            async with SessionLocal() as db:
                n = await purge_old(db)
            if n:
                log.info("situation: %s ta eski hodisa o'chirildi", n)
        except Exception:  # noqa: BLE001 — tozalash xatosi ilovani to'xtatmasin
            log.exception("situation purge failed")
        await asyncio.sleep(24 * 3600)


async def _overdue_watch() -> None:
    """Har 10 daqiqada: 72 soatlik muddati o'tgan arizalar — admin Vaziyat paneliga."""
    from app.db.session import SessionLocal
    from app.services.callcenter import check_overdue
    while True:
        try:
            async with SessionLocal() as db:
                n = await check_overdue(db)
            if n:
                log.info("overdue: %s ta ariza muddati o'tdi", n)
        except Exception:  # noqa: BLE001
            log.exception("overdue watch failed")
        await asyncio.sleep(600)


async def _live_feed() -> None:
    """Har 15 soniyada: gps-worker (yoki haydovchi plansheti) yozgan yangi mashina pozitsiyalari → socket.io `vehicle:positions`.
    Worker'da socket.io yo'q (Redis ishlatilmaydi) — shu sabab API bazadan o'qib, o'z mijozlariga tarqatadi."""
    from app.db.session import SessionLocal
    from app.realtime import emit_gps_alerts, emit_stats_changed, emit_vehicle_positions
    from app.services.gps.alerts_view import Feed as AlertFeed
    from app.services.gps.live_view import Feed
    from app.services.stats_live import Feed as StatsFeed
    feed, alert_feed, stats_feed = Feed(), AlertFeed(), StatsFeed()
    while True:
        try:
            async with SessionLocal() as db:
                changed = await feed.changes(db)
                alerts_changed = await alert_feed.changes(db)
                stats_changed = await stats_feed.changes(db)
            for district_id, items in changed.items():
                await emit_vehicle_positions(district_id, items)
            for district_id, n in alerts_changed.items():  # PR-G1: ogohlantirishlar o'zgardi
                await emit_gps_alerts(district_id, n)
            if stats_changed:  # B3: shartnoma statistikasi jonli
                await emit_stats_changed(sorted(stats_changed))
        except Exception:  # noqa: BLE001
            log.exception("live feed failed")
        await asyncio.sleep(15)


async def _didox_poll() -> None:
    """B2: har DIDOX_POLL_MIN daqiqada «Kontragentga yuborildi» shartnomalar holati Didox'dan (faqat o'qish)."""
    from app.db.session import SessionLocal
    from app.services.didox import poll
    await asyncio.sleep(30)
    while True:
        try:
            async with SessionLocal() as db:
                n = await poll(db)
            if n:
                log.info("didox: %s ta shartnoma holati o'zgardi", n)
        except Exception:  # noqa: BLE001
            log.exception("didox poll failed")
        await asyncio.sleep(max(1, get_settings().didox_poll_min) * 60)


def create_app(storage=None) -> FastAPI:
    s = get_settings()
    s.check_production()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.storage = storage or (MemoryStorage() if s.storage_backend == "memory" else MinioStorage(s))
        purge = asyncio.create_task(_purge_situation_daily(app.state.storage))
        overdue = asyncio.create_task(_overdue_watch())
        feed = asyncio.create_task(_live_feed())
        didox = asyncio.create_task(_didox_poll()) if s.didox_effective_mode != "off" and s.app_env != "test" else None
        yield
        if didox:
            didox.cancel()
        purge.cancel()
        overdue.cancel()
        feed.cancel()

    app = FastAPI(title="CSW Chiqindi CRM API", version="0.1.0", lifespan=lifespan)
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)  # E2
    app.add_middleware(CsrfHeaderMiddleware)
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(CORSMiddleware, allow_origins=s.cors_list, allow_credentials=True,
                       allow_methods=["*"], allow_headers=["*"], expose_headers=["X-Request-ID"])
    for r in (auth.router, driver.router, gps.router, gps_geozones.router, gps_geozones.maps, admin.router, customers.router, situation.router, callcenter.router, stats_topics.router,
              orders.router, integrations.router, accounting.router, accounting.public_router, contracts.router, contract_templates.router, contract_templates.didox_router, tariffs.router, notifications.router, dispatch.router, registry.router, sites.router, head.router, business_types.router):
        app.include_router(r, prefix="/api/v1")

    @app.get("/api/v1/health", tags=["system"])
    async def health_v1(db: AsyncSession = Depends(get_session)):
        """Deploy va monitoring uchun: ilova + baza. Baza javob bermasa 503."""
        try:
            await db.execute(text("SELECT 1"))
        except Exception:  # noqa: BLE001
            log.exception("health: database unavailable")
            return JSONResponse({"status": "error", "db": "down", "version": s.app_version}, status_code=503)
        return {"status": "ok", "db": "ok", "version": s.app_version}
    return app


app = create_app()
# uvicorn app.main:asgi_app — Socket.IO /socket.io yo'lida, qolgani FastAPI
asgi_app = socketio.ASGIApp(sio, other_asgi_app=app)
