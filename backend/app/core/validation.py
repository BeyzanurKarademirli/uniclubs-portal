"""Ortak giriş doğrulaması (500'lere yol açan veritabanı sınırları, NUL, taşan kimlikler).

- `InputModel`: tüm istek gövdesi şemalarının tabanı; hiçbir metin alanı NUL (\\x00) içeremez
  (PostgreSQL NUL'ü reddedip 500 verirdi).
- `Password`: bcrypt 72 BAYT sınırı (karakter değil); fazlası 422.
- `IdPath` / `IdQuery`: PostgreSQL INTEGER aralığı (taşarsa DataError → 500 olurdu).
- `SearchQ`: arama metni (uzunluk sınırlı, NUL yok).
- `http_url_len`: HttpUrl yeniden yazıldıktan sonra sütun uzunluğunu doğrular.
"""

from datetime import UTC, datetime, time
from typing import Annotated, Any

from fastapi import Path, Query
from pydantic import AfterValidator, BaseModel, model_validator

MAX_ID = 2**31 - 1
DESCRIPTION_MAX = 5000  # kulüp/etkinlik açıklaması: liste yanıtlarını şişirmesin (D-007)
IdPath = Annotated[int, Path(ge=1, le=MAX_ID)]
IdQuery = Annotated[int | None, Query(ge=1, le=MAX_ID)]


def has_nul(v: Any) -> bool:
    if isinstance(v, str):
        return "\x00" in v
    if isinstance(v, dict):
        return any(has_nul(k) or has_nul(x) for k, x in v.items())
    if isinstance(v, list | tuple):
        return any(has_nul(x) for x in v)
    return False


def _no_nul(v: str | None) -> str | None:
    if v is not None and "\x00" in v:
        raise ValueError("Metin NUL (\\x00) karakteri içeremez")
    return v


SearchQ = Annotated[str | None, Query(max_length=100), AfterValidator(_no_nul)]
ShortQ = Annotated[str | None, Query(max_length=60), AfterValidator(_no_nul)]


class InputModel(BaseModel):
    @model_validator(mode="before")
    @classmethod
    def _reject_nul(cls, data: Any) -> Any:
        if has_nul(data):
            raise ValueError("Metin NUL (\\x00) karakteri içeremez")
        return data


def _password_bytes(v: str) -> str:
    if len(v.encode()) > 72:
        raise ValueError("Parola en fazla 72 bayt olabilir (bazı karakterler 2-4 bayt tutar)")
    return v


Password = Annotated[str, AfterValidator(_password_bytes)]


def url_len(max_len: int):
    def check(v):
        if v is not None and len(str(v)) > max_len:
            raise ValueError(f"Bağlantı en fazla {max_len} karakter olabilir")
        return v

    return check


def to_utc_naive(t: datetime | None) -> datetime | None:
    """Saat dilimli zaman verilirse UTC'ye çevrilip saat dilimi atılır (kayıtlar UTC naive)."""
    if t is None or t.tzinfo is None:
        return t
    return t.astimezone(UTC).replace(tzinfo=None)


def naive_time(t: time | None) -> time | None:
    """event_time Türkiye yerel saatidir: saat dilimli değer belirsizdir, 422."""
    if t is not None and t.tzinfo is not None:
        raise ValueError("Saat, saat dilimi içermemeli (Türkiye yerel saati)")
    return t
