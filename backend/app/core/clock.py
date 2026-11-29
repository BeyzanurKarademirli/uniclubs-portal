"""Zaman kuralı (tek yer).

- Kayıt zaman damgaları (created_at, registered_at, attended_at, published_at ...) veritabanında
  **UTC, saat dilimi bilgisi olmadan** tutulur: ``utcnow()``. Ön yüz gösterirken +3 ekler.
- Etkinliğin ``event_date``/``event_time`` alanları ve bunlardan türeyen ``attendance_open_until``
  **Türkiye yerel saatidir** (sabit UTC+3, doküman 11.10); karşılaştırma ``now_tr()`` ile.
"""

from datetime import UTC, datetime, timedelta

TR = timedelta(hours=3)


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def now_tr() -> datetime:
    return utcnow() + TR
