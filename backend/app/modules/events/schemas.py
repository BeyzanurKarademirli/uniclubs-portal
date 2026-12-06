import unicodedata
from datetime import date, time

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator

from app.core.errors import ErrorResponse
from app.core.validation import DESCRIPTION_MAX, InputModel, naive_time, url_len


def _drive_only(v):
    if v is None:
        return v
    s = str(v)
    if not s.startswith(("http://", "https://")) or HttpUrl(s).host != "drive.google.com":
        raise ValueError("Yalnızca drive.google.com bağlantısı")
    return v


# makul tarih aralığı: başlangıç + süre hesabı ve yıl sınırı taşmaları (OverflowError) 500 vermesin
MIN_DATE, MAX_DATE = date(2000, 1, 1), date(2100, 12, 31)


class CalendarErrorResponse(ErrorResponse):
    """Takvim indirme ucunun açık hata sözleşmesi."""


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    club_id: int
    title: str
    description: str
    location: str
    event_date: date
    event_time: time
    duration_minutes: int
    status: str
    is_approved: bool
    max_participants: int
    image: str | None
    gallery_url: str | None
    average_rating: float | None = None  # bir ondalık (FR-24)
    rating_count: int = 0
    club_name: str | None = None
    registered_count: int = 0  # dolu koltuk; kalan = max_participants - registered_count
    my_status: str | None = None  # giriş yapmış öğrenci: registered | waiting | null
    my_position: int | None = None  # my_status=waiting iken sıradaki yeri
    my_attended: bool | None = None  # my_status=registered iken yoklaması işaretli mi


class EventCreate(InputModel):
    club_id: int | None = None  # kulüp yöneticisi için yok sayılır
    title: str = Field(min_length=2, max_length=200)
    description: str = Field(default="", max_length=DESCRIPTION_MAX)
    location: str = Field(default="", max_length=200)
    event_date: date = Field(ge=MIN_DATE, le=MAX_DATE)
    event_time: time
    duration_minutes: int = Field(default=120, ge=15, le=1440)
    max_participants: int = Field(default=50, ge=1, le=100000)
    gallery_url: HttpUrl | None = None
    confirm_conflict: bool = False  # M28: uyarıyı onaylayıp kaydet

    _chk = field_validator("gallery_url")(_drive_only)
    _len = field_validator("gallery_url")(url_len(500))
    _tz = field_validator("event_time")(naive_time)


MIN_REASON_ALNUM = 6
# Görünmez/denetim karakterleri: Cc (kontrol), Cf (biçim: sıfır genişlikli boşluk/birleştirici,
# RTL/LTR işaretleri ve geçersiz kılmaları, BOM), Cs/Co/Cn (vekil, özel kullanım, atanmamış)
_DROPPED_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Co", "Cn"})


def normalize_reason(v: str) -> str:
    """R4-X-010: audit'e yazılan gerekçe okunur olmalı. NFKC (tam genişlikli/uyumluluk biçimleri
    sade karaktere), görünmez ve yön değiştiren karakterler atılır, her tür boşluk (NBSP, satır
    sonu, sekme) tek boşluğa iner, baş/son boşluk kırpılır."""
    v = unicodedata.normalize("NFKC", v)
    kept = []
    for ch in v:
        cat = unicodedata.category(ch)
        if ch in "\t\n\r\v\f" or cat.startswith("Z"):
            kept.append(" ")
        elif cat not in _DROPPED_CATEGORIES:
            kept.append(ch)
    return " ".join("".join(kept).split())


class EventUpdate(InputModel):
    title: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=DESCRIPTION_MAX)
    location: str | None = Field(default=None, max_length=200)
    event_date: date | None = Field(default=None, ge=MIN_DATE, le=MAX_DATE)
    event_time: time | None = None
    duration_minutes: int | None = Field(default=None, ge=15, le=1440)
    max_participants: int | None = Field(default=None, ge=1, le=100000)
    gallery_url: HttpUrl | None = None
    confirm_conflict: bool = False
    # D-025: yalnız sistem yöneticisi, yoklaması/sertifikası olan etkinliğin başlık/tarih/saat/
    # süresini bu açık gerekçeyle düzeltebilir (audit'e eski→yeni değerlerle yazılır).
    override_reason: str | None = Field(default=None, min_length=10, max_length=500)

    _chk = field_validator("gallery_url")(_drive_only)
    _len = field_validator("gallery_url")(url_len(500))
    _tz = field_validator("event_time")(naive_time)

    @field_validator("override_reason", mode="before")
    @classmethod
    def _strip_reason(cls, v):
        return normalize_reason(v) if isinstance(v, str) else v

    @field_validator("override_reason")
    @classmethod
    def _meaningful_reason(cls, v):
        if v is not None and sum(ch.isalnum() for ch in v) < MIN_REASON_ALNUM:
            raise ValueError(
                f"Gerekçe en az {MIN_REASON_ALNUM} harf veya rakam içermeli; yalnız noktalama, "
                "boşluk ya da görünmez karakterden oluşan gerekçe kabul edilmez"
            )
        return v


class EventPage(BaseModel):
    items: list[EventOut]
    total: int
    page: int
    size: int
