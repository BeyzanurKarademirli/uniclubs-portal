"""E-posta gönderimi (isteğe bağlı kanal, FR-39). Hata asla işlemi bozmaz (NFR-16)."""

import logging
import smtplib
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage

from app.core.config import get_settings

log = logging.getLogger("uniclubs.mail")
outbox: list[dict] = []  # EMAIL_BACKEND=memory (testler)
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="mail")


def _send(to: str, subject: str, body: str) -> None:
    s = get_settings()
    try:
        if s.EMAIL_BACKEND == "memory":
            outbox.append({"to": to, "subject": subject, "body": body})
        elif s.EMAIL_BACKEND == "smtp" and s.SMTP_HOST:
            msg = EmailMessage()
            msg["From"], msg["To"], msg["Subject"] = s.SMTP_FROM, to, subject
            msg.set_content(body)
            with smtplib.SMTP(s.SMTP_HOST, s.SMTP_PORT, timeout=10) as c:
                c.starttls()
                if s.SMTP_USER:
                    c.login(s.SMTP_USER, s.SMTP_PASSWORD)
                c.send_message(msg)
        else:
            # console (yalnızca geliştirme; üretimde config reddeder): gövde de yazılır ki parola
            # sıfırlama bağlantısı gibi içerikler SMTP olmadan denenebilsin.
            log.info("E-POSTA to=%s subject=%s\n%s", to, subject, body)
    except Exception:  # noqa: BLE001 — işlem bozulmaz, hata günlüğe yazılır
        log.exception("E-posta gönderilemedi: %s", to)


def clean_subject(subject: str) -> str:
    """Konu satırında CR/LF olamaz (başlık enjeksiyonu; EmailMessage de ValueError verirdi)."""
    return " ".join(subject.replace("\r", " ").replace("\n", " ").split())


def send_async(to: str, subject: str, body: str) -> None:
    subject = clean_subject(subject)
    if get_settings().EMAIL_BACKEND == "memory":
        _send(to, subject, body)  # testlerde deterministik
    else:
        _pool.submit(_send, to, subject, body)
