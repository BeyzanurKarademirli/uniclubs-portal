"""E-posta TESLİMİ (tek posta, tek deneme). Kuyruk, yeniden deneme ve kalıcılık burada DEĞİL,
kalıcı giden kutusundadır (`app/modules/notifications/outbox.py`, ADR-016).

SMTP bağlantısı sertifika ve ana makine adı doğrulamalıdır (`ssl.create_default_context`);
`SMTP_SECURITY` starttls (587), ssl (465) veya none (yalnız geliştirme) olabilir.
`deliver` başarısızlıkta istisna fırlatır; çağıran (giden kutusu) yeniden denemeyi planlar.
"""

import contextlib
import logging
import smtplib
import ssl
from collections.abc import Iterator
from contextvars import ContextVar
from email.message import EmailMessage

from app.core.config import Settings, get_settings

log = logging.getLogger("uniclubs.mail")
# EMAIL_BACKEND=memory (yalnız testler): teslim edilen postalar burada birikir.
outbox: list[dict] = []
# Giden kutusu her posta için sabit bir Message-ID verir (R4-X-005: en-az-bir-kez teslimde
# yinelenen ileti alıcı tarafında ayırt edilebilsin). `deliver` imzası değişmesin diye bağlamla.
_MESSAGE_ID: ContextVar[str | None] = ContextVar("uniclubs_message_id", default=None)


@contextlib.contextmanager
def message_id(value: str) -> Iterator[None]:
    reset = _MESSAGE_ID.set(value)
    try:
        yield
    finally:
        _MESSAGE_ID.reset(reset)


def _deliver_smtp(s: Settings, msg: EmailMessage) -> None:
    context = ssl.create_default_context()  # sertifika zinciri ve ana makine adı doğrulanır
    if s.SMTP_SECURITY == "ssl":
        client: smtplib.SMTP = smtplib.SMTP_SSL(
            s.SMTP_HOST, s.SMTP_PORT, timeout=s.SMTP_TIMEOUT_SECONDS, context=context
        )
    else:
        client = smtplib.SMTP(s.SMTP_HOST, s.SMTP_PORT, timeout=s.SMTP_TIMEOUT_SECONDS)
    with client as c:
        if s.SMTP_SECURITY == "starttls":
            c.starttls(context=context)
        if s.SMTP_USER:
            c.login(s.SMTP_USER, s.SMTP_PASSWORD)
        c.send_message(msg)


def clean_subject(subject: str) -> str:
    """Konu satırında CR/LF olamaz (başlık enjeksiyonu; EmailMessage de ValueError verirdi)."""
    return " ".join(subject.replace("\r", " ").replace("\n", " ").split())


def deliver(to: str, subject: str, body: str) -> None:
    """Postayı seçili arka uçla bir kez teslim eder; başarısızlıkta istisna fırlatır."""
    s = get_settings()
    subject = clean_subject(subject)
    mid = _MESSAGE_ID.get()
    if s.EMAIL_BACKEND == "memory":
        outbox.append(
            {"to": to, "subject": subject, "body": body, **({"message_id": mid} if mid else {})}
        )
    elif s.EMAIL_BACKEND == "smtp":
        if not s.SMTP_HOST:
            raise RuntimeError("SMTP_HOST tanımlı değil")
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = s.SMTP_FROM, to, subject
        if mid:
            msg["Message-ID"] = mid
        msg.set_content(body)
        _deliver_smtp(s, msg)
    else:
        # console (yalnızca geliştirme; üretimde config reddeder): gövde de yazılır ki parola
        # sıfırlama / e-posta doğrulama bağlantısı SMTP olmadan denenebilsin.
        log.info("E-POSTA to=%s subject=%s\n%s", to, subject, body)
