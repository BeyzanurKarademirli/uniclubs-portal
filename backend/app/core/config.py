from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Göreli yollar (MEDIA_DIR, SQLite dosyası, .env) çalışma klasörüne değil backend klasörüne
# göre çözülür: uvicorn, alembic ve cli komutları nereden çalıştırılırsa çalıştırılsın aynı
# veritabanını ve medya klasörünü kullanır.
BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    ENV: str = "development"
    SECRET_KEY: str = "dev-insecure-secret-change-me-32bytes!!"
    DATABASE_URL: str = "sqlite:///./uniclubs.db"
    ALLOWED_ORIGINS: str = "http://localhost:5173"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    GROQ_API_KEY: str = ""
    FRONTEND_URL: str = "http://localhost:5173"
    MEDIA_DIR: str = "media"
    ATTENDANCE_TOKEN_TTL: int = 120  # sn (ADR-006)
    EMAIL_BACKEND: str = "console"  # console | smtp | memory
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = "UniClubs <no-reply@uniclubs.local>"
    STATS_CACHE_SECONDS: int = 300
    # bakım işi (durum sütunu, bekleme listesi kapanışı, süresi dolan yoklamanın sertifikaları)
    # uygulama içinde bu aralıkla çalışır; 0 = kapalı (cron ile `python -m cli.maintenance`)
    MAINTENANCE_INTERVAL_SECONDS: int = 60
    LOGIN_MAX_ATTEMPTS: int = 5
    LOGIN_LOCK_MINUTES: int = 15

    @field_validator("MEDIA_DIR")
    @classmethod
    def _media_abs(cls, v: str) -> str:
        p = Path(v)
        return str(p if p.is_absolute() else (BACKEND_DIR / p).resolve())

    @field_validator("DATABASE_URL")
    @classmethod
    def _sqlite_abs(cls, v: str) -> str:
        prefix = "sqlite:///"
        if v.startswith(prefix) and not v.startswith("sqlite:////"):
            rest = v[len(prefix) :]
            if rest and rest != ":memory:" and not Path(rest).is_absolute():
                return prefix + str((BACKEND_DIR / rest).resolve())
        return v

    @property
    def is_production(self) -> bool:
        return self.ENV == "production"

    @property
    def origins(self) -> list[str]:
        return [o.strip() for o in self.ALLOWED_ORIGINS.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if s.is_production and (
        s.SECRET_KEY.startswith(("dev-insecure", "degistir")) or len(s.SECRET_KEY) < 32
    ):
        raise RuntimeError(
            "Production'da varsayılan veya 32 karakterden kısa SECRET_KEY kullanılamaz"
        )
    return s
