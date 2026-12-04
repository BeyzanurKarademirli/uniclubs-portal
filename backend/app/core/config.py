import logging
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Göreli yollar (MEDIA_DIR, SQLite dosyası, .env) çalışma klasörüne değil backend klasörüne
# göre çözülür: uvicorn, alembic ve cli komutları nereden çalıştırılırsa çalıştırılsın aynı
# veritabanını ve medya klasörünü kullanır.
BACKEND_DIR = Path(__file__).resolve().parents[2]


DEFAULT_SECRET_KEY = "dev-insecure-secret-change-me-32bytes!!"
_LOCAL_HOSTS = ("localhost", "127.0.0.1", "[::1]", "0.0.0.0")


def _insecure_secret(key: str) -> bool:
    return key.startswith(("dev-insecure", "degistir")) or len(key) < 32


def _public_https(url: str) -> bool:
    """Üretimde izin verilen kaynak: https ve yerel olmayan (joker `*` yok)."""
    if not url.startswith("https://"):
        return False
    host = url[len("https://") :].split("/", 1)[0].split(":", 1)[0].lower()
    return bool(host) and host != "*" and "*" not in host and host not in _LOCAL_HOSTS


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    # " Production " gibi yazımlar normalize edilir; bilinmeyen değerde uygulama başlamaz
    # (yanlış yazılan ENV sessizce "geliştirme" davranışına düşmesin).
    ENV: Literal["development", "production", "test"] = "development"
    SECRET_KEY: str = DEFAULT_SECRET_KEY
    DATABASE_URL: str = "sqlite:///./uniclubs.db"
    ALLOWED_ORIGINS: str = "http://localhost:5173"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    GROQ_API_KEY: str = ""
    # Doküman §11.12 llama-3.1-8b-instant diyor; Groq bu modeli 16.08.2026'da kapattı ve
    # yerine openai/gpt-oss-20b öneriyor. Model değişirse yalnız bu ortam değişkeni değişir.
    GROQ_MODEL: str = "openai/gpt-oss-20b"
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
    # Aynı e-postaya tüm IP'lerden gelen toplam başarısız deneme eşiği (dağıtık deneme koruması);
    # asıl kilit e-posta + IP çiftine bağlıdır, böylece başkası hesabı kolayca kilitleyemez.
    LOGIN_MAX_ATTEMPTS_PER_EMAIL: int = 50
    # Mutlak oturum ömrü: kayan yenileme bu süreyi aşamaz (saat)
    SESSION_MAX_HOURS: int = 12
    PASSWORD_RESET_MINUTES: int = 30
    BCRYPT_ROUNDS: int = 12  # testlerde 4
    # Süreç-içi IP bazlı sınırlayıcı (giriş, kayıt, parola sıfırlama); testlerde kapalı.
    # Çok işçili kurulumda paylaşımlı sınırlayıcı (ör. slowapi + Redis, M25) gerekir.
    RATE_LIMIT_ENABLED: bool = True
    # 60: kampüs ağında öğrenciler aynı NAT IP'sini paylaşır (QR yoklamada toplu giriş);
    # kaba kuvvete karşı asıl koruma e-posta + IP giriş kilididir.
    RATE_LIMIT_PER_MINUTE: int = 60
    # PostgreSQL bağlantı havuzu ve API eşzamanlılık kapısı (#42). Kural: kapı limiti +
    # DB_MAINTENANCE_RESERVE <= DB_POOL_SIZE + DB_MAX_OVERFLOW; dağıtımda ayrıca
    # işçi sayısı × (DB_POOL_SIZE + DB_MAX_OVERFLOW) + migration/bakım <= max_connections.
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 10
    # Bulut PostgreSQL boşta bekleyen bağlantıyı keser: bu süreden eski bağlantı yenilenir (sn).
    DB_POOL_RECYCLE_SECONDS: int = 1800
    DB_MAINTENANCE_RESERVE: int = 5
    API_DB_CONCURRENCY: int = 10
    API_DB_QUEUE: int = 128
    API_DB_WAIT_SECONDS: float = 5.0

    @field_validator("ENV", mode="before")
    @classmethod
    def _env_norm(cls, v):
        return v.strip().lower() if isinstance(v, str) else v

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

    @model_validator(mode="after")
    def _database_capacity(self) -> "Settings":
        if min(self.DB_POOL_SIZE, self.API_DB_CONCURRENCY, self.API_DB_QUEUE) < 1:
            raise ValueError("DB_POOL_SIZE, API_DB_CONCURRENCY ve API_DB_QUEUE en az 1 olmalı")
        if min(self.DB_MAX_OVERFLOW, self.DB_MAINTENANCE_RESERVE) < 0:
            raise ValueError("DB_MAX_OVERFLOW ve DB_MAINTENANCE_RESERVE negatif olamaz")
        if self.API_DB_WAIT_SECONDS <= 0 or self.DB_POOL_RECYCLE_SECONDS <= 0:
            raise ValueError("API_DB_WAIT_SECONDS ve DB_POOL_RECYCLE_SECONDS pozitif olmalı")
        pool = self.DB_POOL_SIZE + self.DB_MAX_OVERFLOW
        if self.API_DB_CONCURRENCY + self.DB_MAINTENANCE_RESERVE > pool:
            raise ValueError(
                f"API_DB_CONCURRENCY ({self.API_DB_CONCURRENCY}) + DB_MAINTENANCE_RESERVE "
                f"({self.DB_MAINTENANCE_RESERVE}) havuzu ({pool}) aşıyor"
            )
        return self

    @model_validator(mode="after")
    def _production_rules(self) -> "Settings":
        if self.ENV != "production":
            return self
        problems = []
        if _insecure_secret(self.SECRET_KEY):
            problems.append("SECRET_KEY varsayılan veya 32 karakterden kısa")
        if not _public_https(self.FRONTEND_URL):
            problems.append("FRONTEND_URL https ve yerel olmayan bir adres olmalı")
        if not self.origins or not all(_public_https(o) for o in self.origins):
            problems.append("ALLOWED_ORIGINS yalnızca https ve yerel olmayan adresler içermeli")
        if self.EMAIL_BACKEND == "console":
            problems.append("EMAIL_BACKEND=console üretimde kullanılamaz (smtp kullanın)")
        if problems:
            raise ValueError("Production yapılandırması güvensiz: " + "; ".join(problems))
        return self

    @property
    def is_production(self) -> bool:
        return self.ENV == "production"

    @property
    def origins(self) -> list[str]:
        return [o.strip() for o in self.ALLOWED_ORIGINS.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if s.SECRET_KEY == DEFAULT_SECRET_KEY:
        logging.getLogger("uniclubs.config").warning(
            "Varsayılan SECRET_KEY kullanılıyor: yalnızca yerel geliştirme için güvenlidir"
        )
    return s
