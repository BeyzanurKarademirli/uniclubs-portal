"""E-posta gönderimi (isteğe bağlı kanal, FR-39). Hata asla işlemi bozmaz (NFR-16).

SMTP bağlantısı sertifika ve ana makine adı doğrulamalıdır (`ssl.create_default_context`);
`SMTP_SECURITY` starttls (587), ssl (465) veya none (yalnız geliştirme) olabilir. Kuyruk sınırlıdır
(`EMAIL_QUEUE_MAX`), geçici SMTP hatasında `EMAIL_SEND_ATTEMPTS` kez denenir. Kuyruk bellektedir:
süreç kapanırsa bekleyen postalar kaybolur (kalıcı kuyruk kapsam dışı, NOTES.md).
"""

import logging
import smtplib
import ssl
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage

from app.core.config import Settings, get_settings

log = logging.getLogger("uniclubs.mail")
outbox: list[dict] = []  # EMAIL_BACKEND=memory (testler)
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="mail")
_RETRY_DELAYS = (2.0, 10.0)  # denemeler arası bekleme (sn); son denemeden sonra bekleme yok
_pending = 0
_pending_lock = threading.Lock()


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


def _send(to: str, subject: str, body: str) -> None:
    s = get_settings()
    try:
        if s.EMAIL_BACKEND == "memory":
            outbox.append({"to": to, "subject": subject, "body": body})
        elif s.EMAIL_BACKEND == "smtp" and s.SMTP_HOST:
            msg = EmailMessage()
            msg["From"], msg["To"], msg["Subject"] = s.SMTP_FROM, to, subject
            msg.set_content(body)
            for attempt in range(1, s.EMAIL_SEND_ATTEMPTS + 1):
                try:
                    _deliver_smtp(s, msg)
                    break
                except (OSError, smtplib.SMTPException):
                    if attempt >= s.EMAIL_SEND_ATTEMPTS:
                        raise
                    log.warning("E-posta gönderilemedi (deneme %d), yeniden denenecek", attempt)
                    time.sleep(_RETRY_DELAYS[min(attempt, len(_RETRY_DELAYS)) - 1])
        else:
            # console (yalnızca geliştirme; üretimde config reddeder): gövde de yazılır ki parola
            # sıfırlama bağlantısı gibi içerikler SMTP olmadan denenebilsin.
            log.info("E-POSTA to=%s subject=%s\n%s", to, subject, body)
    except Exception:  # noqa: BLE001 — işlem bozulmaz, hata günlüğe yazılır
        log.exception("E-posta gönderilemedi: %s", to)


def _run(to: str, subject: str, body: str) -> None:
    global _pending
    try:
        _send(to, subject, body)
    finally:
        with _pending_lock:
            _pending -= 1


def clean_subject(subject: str) -> str:
    """Konu satırında CR/LF olamaz (başlık enjeksiyonu; EmailMessage de ValueError verirdi)."""
    return " ".join(subject.replace("\r", " ").replace("\n", " ").split())


def send_async(to: str, subject: str, body: str) -> None:
    global _pending
    subject = clean_subject(subject)
    s = get_settings()
    if s.EMAIL_BACKEND == "memory":
        _send(to, subject, body)  # testlerde deterministik
        return
    with _pending_lock:
        if _pending >= s.EMAIL_QUEUE_MAX:
            log.error("E-posta kuyruğu dolu (%d): posta atıldı: %s", _pending, to)
            return
        _pending += 1
    try:
        _pool.submit(_run, to, subject, body)
    except RuntimeError:  # havuz kapanmış (süreç sonlanıyor)
        with _pending_lock:
            _pending -= 1
        log.error("E-posta havuzu kapalı: posta atıldı: %s", to)
