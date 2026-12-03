import re
from datetime import timedelta
from uuid import NAMESPACE_OID, uuid5

from app.core.clock import TR, utcnow
from app.modules.events.models import Event
from app.modules.events.service import start_of

_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_STAMP = "%Y%m%dT%H%M%SZ"


def _text(value: str) -> str:
    value = _CONTROL.sub("", value.replace("\r\n", "\n").replace("\r", "\n"))
    return value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold(line: str) -> bytes:
    """RFC 5545: UTF-8 karakterini bölmeden, en çok 75 baytlık satırlar üretir."""
    folded = bytearray()
    width = 0
    for char in line:
        encoded = char.encode("utf-8")
        if width + len(encoded) > 75:
            folded.extend(b"\r\n ")
            width = 1
        folded.extend(encoded)
        width += len(encoded)
    return bytes(folded)


def render(event: Event) -> bytes:
    start_utc = start_of(event) - TR
    end_utc = start_utc + timedelta(minutes=event.duration_minutes)
    uid = uuid5(NAMESPACE_OID, f"uniclubs-portal:event:{event.id}:{event.created_at.isoformat()}")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//UniClubs Portal//Etkinlik Takvimi//TR",
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{utcnow():{_STAMP}}",
        f"DTSTART:{start_utc:{_STAMP}}",
        f"DTEND:{end_utc:{_STAMP}}",
        f"SUMMARY:{_text(event.title)}",
        f"LOCATION:{_text(event.location)}",
        "END:VEVENT",
        "END:VCALENDAR",
    ]
    return b"\r\n".join(_fold(line) for line in lines) + b"\r\n"
