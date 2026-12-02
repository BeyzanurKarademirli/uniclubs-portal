import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.core.config import get_settings
from app.core.errors import register_handlers
from app.core.images import images_root
from app.core.openapi import ErrorContractFastAPI
from app.core.rate_limit import register_rate_limits
from app.core.security import set_access_cookie
from app.modules.admin.router import router as admin_router
from app.modules.announcements.router import router as announcements_router
from app.modules.attendance.router import router as attendance_router
from app.modules.auth.router import router as auth_router
from app.modules.certificates.router import router as certificates_router
from app.modules.clubs.router import router as clubs_router
from app.modules.events.router import router as events_router
from app.modules.meetings.router import router as meetings_router
from app.modules.memberships.router import router as memberships_router
from app.modules.notifications.router import router as notifications_router
from app.modules.ratings.router import router as ratings_router
from app.modules.registrations.router import router as registrations_router
from app.modules.stats.router import router as stats_router
from app.modules.teams.router import router as teams_router


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    from app.core.database import SessionLocal
    from app.jobs import MaintenanceLoop

    interval = get_settings().MAINTENANCE_INTERVAL_SECONDS
    loop = MaintenanceLoop(SessionLocal, interval) if interval > 0 else None
    if loop:
        loop.start()
    try:
        yield
    finally:
        if loop:
            loop.stop()


def _configure_logging() -> None:
    """NFR-13: uygulama günlükleri (uniclubs.*) zaman, düzey ve kaynakla yazılır."""
    log = logging.getLogger("uniclubs")
    if not log.handlers:
        h = logging.StreamHandler()
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        log.addHandler(h)
        log.setLevel(logging.INFO)
        log.propagate = False


SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}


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
    app.add_middleware(
        CORSMiddleware,
        allow_origins=s.origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "X-CSRF-Token"],
    )
    register_handlers(app)
    register_rate_limits(app)

    @app.middleware("http")
    async def sliding_session(request: Request, call_next):
        """Kayan oturum (B3): `current_user` yenilenecek jetonu işaretlediyse çerezi yeniler."""
        response = await call_next(request)
        token = getattr(request.state, "renew_token", None)
        if token and response.status_code < 400:
            set_access_cookie(response, token)
        # §13 üretim kontrol listesi: temel güvenlik başlıkları (CSP yalnızca üretimde;
        # geliştirmedeki Swagger arayüzü dış betik yükler)
        for k, v in SECURITY_HEADERS.items():
            response.headers.setdefault(k, v)
        if s.is_production:
            response.headers.setdefault(
                "Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'"
            )
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return response

    api = APIRouter(prefix="/api/v1")
    api.include_router(auth_router)
    api.include_router(clubs_router)
    api.include_router(memberships_router)
    api.include_router(events_router)
    api.include_router(registrations_router)
    api.include_router(attendance_router)
    api.include_router(certificates_router)
    api.include_router(ratings_router)
    api.include_router(notifications_router)
    api.include_router(announcements_router)
    api.include_router(stats_router)
    api.include_router(admin_router)
    api.include_router(meetings_router)
    api.include_router(teams_router)
    app.include_router(api)
    # yalnızca görseller sunulur; media/certificates dışarı açılmaz
    app.mount("/media/images", StaticFiles(directory=images_root()), name="images")

    @app.get("/api/health", tags=["system"])
    @app.get("/healthz", tags=["system"], include_in_schema=False)
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
