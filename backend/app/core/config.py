import contextlib
import logging
import os
import secrets
import tempfile
import time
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
# Geliştirmede SECRET_KEY yoksa/zayıfsa makineye özgü rastgele anahtar buraya yazılır (0600,
# .gitignore'da): depoda herkese açık bir varsayılanla imzalanmış jeton kabul edilmez.
DEV_SECRET_FILE = BACKEND_DIR / ".dev_secret_key"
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
    # yerine openai/gpt-oss-20b önerdi. 20b canlı denemede İngilizce soruya Türkçe yanıt verdiği
    # için aynı ücretsiz plandaki 120b seçildi (27.12.2026). Model değişirse yalnız bu ortam
    # değişkeni değişir.
    GROQ_MODEL: str = "openai/gpt-oss-120b"
    FRONTEND_URL: str = "http://localhost:5173"
    MEDIA_DIR: str = "media"
    ATTENDANCE_TOKEN_TTL: int = 120  # sn (ADR-006)
    # console (yalnız geliştirme) | smtp | memory (testler); yazım hatası açılışı durdurur
    EMAIL_BACKEND: Literal["console", "smtp", "memory"] = "console"
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = "UniClubs <no-reply@uniclubs.local>"
    # starttls (587) | ssl (465, SMTPS) | none (yalnız geliştirme: şifresiz). Sertifika doğrulanır.
    SMTP_SECURITY: Literal["starttls", "ssl", "none"] = "starttls"
    SMTP_TIMEOUT_SECONDS: float = 10.0
    # Kalıcı giden kutusu (ADR-016): en çok deneme, üstel geri çekilmenin tabanı (sn; 30, 60,
    # 120... en çok 1 sa), gönderici yoklama aralığı (sn; 0 = uygulama içinde gönderici yok,
    # cron ile `python -m cli.send_emails`), sahiplik süresi (çöken işçinin postası bu kadar
    # sonra yeniden alınır) ve gönderilmiş kayıtların saklama süresi (gün; gövde zaten boşaltılır).
    EMAIL_SEND_ATTEMPTS: int = 5
    EMAIL_RETRY_BASE_SECONDS: float = 30.0
    EMAIL_OUTBOX_POLL_SECONDS: float = 5.0
    EMAIL_OUTBOX_LEASE_SECONDS: int = 300
    EMAIL_OUTBOX_RETENTION_DAYS: int = 7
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
    # E-posta doğrulaması (D-023, ADR-016). Açıkken kayıt her durumda aynı 202 yanıtını verir,
    # doğrulanmamış hesap giriş yapamaz, profil e-posta değişimi yeni adres onaylanınca uygulanır.
    # Geliştirme/demo varsayılanı kapalı; üretimde açılması önerilir (kapalıysa açılışta uyarı).
    EMAIL_VERIFICATION_REQUIRED: bool = False
    EMAIL_VERIFICATION_MINUTES: int = 24 * 60
    # Bu kadar gün içinde doğrulanmayan kayıtlar (hiç giriş yapamamış) prune ile silinir.
    UNVERIFIED_ACCOUNT_DAYS: int = 7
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

    # İstek gövdesi (ASGI düzeyinde, uygulamaya girmeden) üst sınırı; aşılırsa 413.
    # Yükleme uçları (multipart görsel) için ayrı, daha yüksek sınır.
    MAX_REQUEST_BODY_BYTES: int = 1 * 1024 * 1024
    MAX_UPLOAD_BODY_BYTES: int = 6 * 1024 * 1024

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
    def _limits_are_sane(self) -> "Settings":
        positive = (
            "MAX_REQUEST_BODY_BYTES",
            "MAX_UPLOAD_BODY_BYTES",
            "SMTP_TIMEOUT_SECONDS",
            "EMAIL_SEND_ATTEMPTS",
            "EMAIL_RETRY_BASE_SECONDS",
            "EMAIL_OUTBOX_RETENTION_DAYS",
            "EMAIL_VERIFICATION_MINUTES",
            "UNVERIFIED_ACCOUNT_DAYS",
        )
        bad = [name for name in positive if getattr(self, name) <= 0]
        if bad:
            raise ValueError(f"Şu ayarlar pozitif olmalı: {', '.join(bad)}")
        if self.EMAIL_OUTBOX_POLL_SECONDS < 0:
            raise ValueError("EMAIL_OUTBOX_POLL_SECONDS negatif olamaz (0 = uygulama içi kapalı)")
        if self.EMAIL_OUTBOX_LEASE_SECONDS < 4 * self.SMTP_TIMEOUT_SECONDS:
            # Gönderim sürerken sahiplik dolarsa başka işçi aynı postayı yeniden gönderirdi
            raise ValueError("EMAIL_OUTBOX_LEASE_SECONDS en az 4 × SMTP_TIMEOUT_SECONDS olmalı")
        if self.MAX_UPLOAD_BODY_BYTES < self.MAX_REQUEST_BODY_BYTES:
            raise ValueError("MAX_UPLOAD_BODY_BYTES, MAX_REQUEST_BODY_BYTES'tan küçük olamaz")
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
        if self.EMAIL_BACKEND != "smtp":
            problems.append(
                f"EMAIL_BACKEND={self.EMAIL_BACKEND} üretimde kullanılamaz (smtp gerekir)"
            )
        else:
            if not self.SMTP_HOST.strip():
                problems.append("EMAIL_BACKEND=smtp için SMTP_HOST boş olamaz")
            if self.SMTP_SECURITY == "none":
                problems.append("SMTP_SECURITY=none üretimde kullanılamaz (starttls veya ssl)")
            if "uniclubs.local" in self.SMTP_FROM or "localhost" in self.SMTP_FROM:
                problems.append("SMTP_FROM yerel (uniclubs.local/localhost) olamaz")
        if self.BCRYPT_ROUNDS < 10:
            problems.append("BCRYPT_ROUNDS en az 10 olmalı")
        if not self.RATE_LIMIT_ENABLED:
            problems.append("RATE_LIMIT_ENABLED=false üretimde kullanılamaz")
        if problems:
            raise ValueError("Production yapılandırması güvensiz: " + "; ".join(problems))
        return self

    @property
    def is_production(self) -> bool:
        return self.ENV == "production"

    @property
    def origins(self) -> list[str]:
        return [o.strip() for o in self.ALLOWED_ORIGINS.split(",") if o.strip()]


# Başka işçi dosyayı yazarken (yalnız O_EXCL geri dönüşünde olabilir) okuyucunun bekleyeceği süre.
DEV_SECRET_WAIT_SECONDS = 2.0


def _read_dev_secret() -> str | None:
    """Dosyadaki anahtar; dosya yoksa ya da içerik geçersizse (boş/kısa) None."""
    try:
        key = DEV_SECRET_FILE.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    return key if len(key) >= 32 else None


def _place_dev_secret(key: str) -> bool:
    """Anahtarı hedef dosyaya atomik yerleştirir; hedef zaten varsa dokunmaz.

    Anahtar aynı dizinde benzersiz geçici dosyaya (0600) yazılıp fsync edilir, sonra `os.link`
    ile hedef YOKSA bağlanır: hedef ya hiç yoktur ya da tam içeriklidir (POSIX ve Windows NTFS).
    Dosya sistemi sabit bağlantıyı desteklemiyorsa (FAT, bazı ağ sürücüleri) O_EXCL ile doğrudan
    yazılır; o kısa pencerede boş dosyayı gören işçi `_persisted_dev_secret` içinde bekler.
    True: bizim anahtarımız yerleşti; False: hedef zaten vardı.
    Dizin yazılamıyorsa OSError yükselir.
    """
    fd, tmp = tempfile.mkstemp(prefix=".dev_secret_key.", suffix=".tmp", dir=DEV_SECRET_FILE.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(key)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.link(tmp, DEV_SECRET_FILE)
            return True
        except FileExistsError:
            return False
        except OSError:
            pass  # sabit bağlantı desteklenmiyor: aşağıdaki O_EXCL yoluna geç
    finally:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
    try:
        fd = os.open(DEV_SECRET_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(key)
        f.flush()
        os.fsync(f.fileno())
    return True


def _persisted_dev_secret() -> str:
    """Geliştirme anahtarı: tüm işçiler ve yeniden başlatmalar aynı anahtarı kullanır.

    Dosyada geçerli anahtar varsa o; yoksa rastgele üretilip atomik yerleştirilir
    (`_place_dev_secret`). Yarışı kaybeden işçi kazananın dosyasını okur. Dosya var ama boş ya da
    geçersizse kısa süre beklenip yeniden okunur; hâlâ geçersizse açılış durur (işçiler farklı
    anahtara düşmesin). Yalnız dizin hiç yazılamıyorsa süreç ömürlü rastgele anahtar döner
    (tek işçi için güvenli; çok işçide .env'e SECRET_KEY yazılmalı).
    """
    existing = _read_dev_secret()
    if existing:
        return existing
    if not DEV_SECRET_FILE.exists():
        key = secrets.token_urlsafe(48)
        try:
            if _place_dev_secret(key):
                return key
        except OSError:
            if not DEV_SECRET_FILE.exists():
                logging.getLogger("uniclubs.config").warning(
                    "%s yazılamadı: süreç ömürlü anahtar kullanılıyor", DEV_SECRET_FILE
                )
                return secrets.token_urlsafe(48)
    deadline = time.monotonic() + DEV_SECRET_WAIT_SECONDS
    while True:
        existing = _read_dev_secret()
        if existing:
            return existing
        if time.monotonic() >= deadline:
            raise RuntimeError(
                f"{DEV_SECRET_FILE} boş ya da geçersiz: dosyayı silin ya da .env'e güçlü bir "
                "SECRET_KEY yazın"
            )
        time.sleep(0.05)


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    log = logging.getLogger("uniclubs.config")
    if "ENV" not in s.model_fields_set:
        log.warning(
            "ENV ayarlanmamış: development varsayıldı (/docs ve /auth/token açık). "
            "Canlı ortamda ENV=production verin."
        )
    if _insecure_secret(s.SECRET_KEY) and not s.is_production:
        if s.ENV == "development":
            # Herkesin bildiği varsayılanla imzalanmış jeton kabul edilmesin
            s.SECRET_KEY = _persisted_dev_secret()
            log.warning(
                "SECRET_KEY varsayılan/zayıf: makineye özgü rastgele anahtar kullanılıyor "
                "(%s). Kalıcı ve çok işçili kurulum için .env'e güçlü bir SECRET_KEY yazın.",
                DEV_SECRET_FILE.name,
            )
        else:
            log.warning(
                "Varsayılan/zayıf SECRET_KEY kullanılıyor (ENV=%s): yalnız testler için", s.ENV
            )
    return s
