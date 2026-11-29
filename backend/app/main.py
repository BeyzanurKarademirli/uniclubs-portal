"""UniClubs Portal FastAPI uygulaması."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings

settings = get_settings()

app = FastAPI(title="UniClubs Portal API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health", tags=["system"])
def health() -> dict[str, str]:
    return {"status": "ok"}


# Modül router'ları burada eklenecek, ör.:
# from app.modules.clubs.router import router as clubs_router
# app.include_router(clubs_router, prefix="/api")
