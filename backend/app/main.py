import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy.engine import make_url

from app.core.config import get_settings
from app.core.errors import register_handlers
from app.core.images import images_root
from app.core.middleware import ErrorGuard, PostgreSQLAdmission, RequestBodyLimit, SessionAndHeaders
from app.core.openapi import ErrorContractFastAPI
from app.core.rate_limit import register_rate_limits
from app.modules.admin.router import router as admin_router
from app.modules.analytics.router import router as analytics_router
from app.modules.announcements.router import router as announcements_router
from app.modules.attendance.router import router as attendance_router
from app.modules.auth.router import router as auth_router
from app.modules.badges.router import router as badges_router
from app.modules.certificates.router import router as certificates_router
from app.modules.chat.router import router as chat_router
from app.modules.clubs.router import router as clubs_router
from app.modules.events.router import router as events_router
from app.modules.exports.router import router as exports_router
from app.modules.meetings.router import router as meetings_router
from app.modules.memberships.router import router as memberships_router
from app.modules.messages.router import router as messages_router
from app.modules.notifications.router import router as notifications_router
from app.modules.ratings.router import router as ratings_router
from app.modules.registrations.router import router as registrations_router
from app.modules.stats.router import router as stats_router
from app.modules.teams.router import router as teams_router

API_PREFIX = "/api/v1"


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    from app.core.database import SessionLocal
    from app.core.startup import run_startup_checks
    from app.jobs import MaintenanceLoop
    from app.modules.notifications.outbox import OutboxWorker

    run_startup_checks(SessionLocal)
    s = get_settings()
    interval = s.MAINTENANCE_INTERVAL_SECONDS
    loop = MaintenanceLoop(SessionLocal, interval) if interval > 0 else None
    # memory (testler) commit anında teslim eder; diğerlerinde kalıcı giden kutusu göndericisi
    sender = (
        OutboxWorker(SessionLocal, s.EMAIL_OUTBOX_POLL_SECONDS)
        if s.EMAIL_OUTBOX_POLL_SECONDS > 0 and s.EMAIL_BACKEND != "memory"
        else None
    )
    for worker in (loop, sender):
        if worker:
            worker.start()
    try:
        yield
    finally:
        for worker in (sender, loop):
            if worker:
                worker.stop()


def _configure_logging() -> None:
    """NFR-13: uygulama günlükleri (uniclubs.*) zaman, düzey ve kaynakla yazılır."""
    log = logging.getLogger("uniclubs")
    if not log.handlers:
        h = logging.StreamHandler()
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        log.addHandler(h)
        log.setLevel(logging.INFO)
        log.propagate = False


def create_app() -> FastAPI:
    s = get_settings()
    _configure_logging()
    app = ErrorContractFastAPI(
        lifespan=lifespan,
        title="UniClubs Portal API",
        version="0.1.0",
        docs_url=None if s.is_production else "/docs",
        redoc_url=None,
        openapi_url=None if s.is_production else "/openapi.json",
    )
    # CORS ve güvenlik başlıkları hata yanıtlarını da kapsar.
    if make_url(s.DATABASE_URL).get_backend_name() == "postgresql":
        # Varsayılan havuzun 15 bağlantısından bakım işleri için pay bırak.
        app.add_middleware(PostgreSQLAdmission, prefix=API_PREFIX)
    app.add_middleware(
        RequestBodyLimit, prefix=API_PREFIX
    )  # gövde sınırı (admission dışında, ErrorGuard içinde)
    app.add_middleware(ErrorGuard)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=s.origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "X-CSRF-Token"],
    )
    app.add_middleware(SessionAndHeaders)
    register_handlers(app)
    register_rate_limits(app)

    api = APIRouter(
        prefix=API_PREFIX,
        responses={
            413: {"description": "İstek gövdesi çok büyük (`payload_too_large`)."},
            503: {
                "description": "PostgreSQL üzerinde istek kapasitesi geçici olarak dolu.",
                "headers": {
                    "Retry-After": {
                        "description": "Yeniden denemeden önce beklenecek saniye.",
                        "schema": {"type": "integer", "minimum": 1},
                    }
                },
            },
        },
    )
    api.include_router(auth_router)
    api.include_router(clubs_router)
    api.include_router(memberships_router)
    api.include_router(events_router)
    api.include_router(registrations_router)
    api.include_router(attendance_router)
    api.include_router(badges_router)
    api.include_router(certificates_router)
    api.include_router(ratings_router)
    api.include_router(notifications_router)
    api.include_router(announcements_router)
    api.include_router(stats_router)
    api.include_router(admin_router)
    api.include_router(meetings_router)
    api.include_router(teams_router)
    api.include_router(messages_router)
    api.include_router(analytics_router)
    api.include_router(exports_router)
    api.include_router(chat_router)
    app.include_router(api)
    # yalnızca görseller sunulur; media/certificates dışarı açılmaz
    app.mount("/media/images", StaticFiles(directory=images_root()), name="images")

    @app.get("/api/health", tags=["system"])
    @app.get("/healthz", tags=["system"], include_in_schema=False)
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
