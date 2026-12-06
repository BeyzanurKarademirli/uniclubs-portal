"""Kalıcı e-posta giden kutusu (ADR-016, D-027; ADR-011'in gönderim kısmının yerine geçer).

Akış:
1. `enqueue` postayı oturumun bekleyen listesine koyar (iş verisiyle aynı işlem).
2. `before_commit` kancası listeyi `email_outbox` satırlarına çevirir: satırlar iş verisiyle
   AYNI commit'te yazılır; işlem geri alınırsa posta da yoktur (ADR-011 korunur).
3. `after_commit` kancası arka plan göndericisini uyandırır (`wake`).
4. `OutboxWorker` (uygulama içinde) ya da `python -m cli.send_emails` (cron) zamanı gelen
   kayıtları sahiplenir (`claim_due`: PostgreSQL'de `FOR UPDATE SKIP LOCKED` + koşullu UPDATE),
   işlem DIŞINDA gönderir, sonucu yazar. Hata: üstel geri çekilmeyle yeniden deneme
   (`EMAIL_RETRY_BASE_SECONDS`, en çok `EMAIL_SEND_ATTEMPTS` deneme), sonra `failed` + günlük.
   Gönderim sırasında çöken işçinin kaydı `EMAIL_OUTBOX_LEASE_SECONDS` sonra yeniden alınır
   (en az bir kez teslim: nadir durumda posta iki kez gidebilir, kaybolmaz).

`EMAIL_BACKEND=memory` (yalnız testler) teslimi commit anında yapar: satır `sent` yazılır ve
posta commit sonrasında `mailer.outbox` listesine eklenir; testler deterministik kalır.
"""

import logging
import threading
import uuid
from datetime import datetime, timedelta

from sqlalchemy import event
from sqlalchemy.orm import Session, sessionmaker

from app.core import mailer
from app.core.clock import utcnow
from app.core.config import get_settings
from app.modules.notifications import repository as repo
from app.modules.notifications.models import EmailOutbox

log = logging.getLogger("uniclubs.mail")

PENDING_KEY = "pending_emails"  # işlem içindeki postalar: (alıcı, konu, gövde, tür)
_MEMORY_KEY = "outbox_memory_delivery"
_WRITTEN_KEY = "outbox_written"
BATCH_SIZE = 20
MAX_BACKOFF_SECONDS = 3600
_MAX_BATCHES_PER_DRAIN = 50

_wake = threading.Event()


def enqueue(db: Session, to: str, subject: str, body: str, kind: str = "notification") -> None:
    """Postayı bu işlemin giden kutusuna ekler; commit ile kalıcılaşır, rollback'te atılır."""
    if not db.in_transaction():
        db.begin()  # posta bir işleme bağlı olsun: hemen ardından gelen rollback de atar
    db.info.setdefault(PENDING_KEY, []).append((to, subject, body, kind))


def wake() -> None:
    """Bu süreçteki göndericiyi hemen çalıştırır (varsa)."""
    _wake.set()


@event.listens_for(Session, "before_commit")
def _write_outbox(session: Session) -> None:
    if session.in_nested_transaction():
        # SAVEPOINT bırakılırken de çağrılır; satırlar yalnız dış commit'te yazılır. Aksi halde
        # SAVEPOINT içindeki bir kısıt hatası (ör. eşzamanlı bildirim dedupe'u) önceki
        # bildirimlerin postalarını da geri alırdı.
        return
    pending = session.info.pop(PENDING_KEY, None)
    if not pending:
        return
    memory = get_settings().EMAIL_BACKEND == "memory"
    now = utcnow()
    for to, subject, body, kind in pending:
        row = EmailOutbox(
            kind=kind,
            to_addr=to.lower(),
            subject=mailer.clean_subject(subject)[:300],
            body=body,
            next_attempt_at=now,
        )
        if memory:
            row.status, row.attempts, row.finished_at, row.body = "sent", 1, now, ""
            session.info.setdefault(_MEMORY_KEY, []).append((to, subject, body))
        session.add(row)
    session.info[_WRITTEN_KEY] = True


@event.listens_for(Session, "after_commit")
def _after_commit(session: Session) -> None:
    for to, subject, body in session.info.pop(_MEMORY_KEY, []):
        try:
            mailer.deliver(to, subject, body)
        except Exception:  # noqa: BLE001 — commit edilmiş işlem posta hatasıyla bozulmaz (NFR-16)
            log.exception("E-posta teslim edilemedi (memory)")
    if session.info.pop(_WRITTEN_KEY, False):
        wake()


@event.listens_for(Session, "after_soft_rollback")
def _after_rollback(session: Session, previous_transaction) -> None:
    """Dış işlem geri alınınca (veritabanında işlem başlamamış olsa da) bekleyen postalar atılır.
    SAVEPOINT geri alması dış işlemin postalarına dokunmaz."""
    if previous_transaction.parent is None:
        for key in (PENDING_KEY, _MEMORY_KEY, _WRITTEN_KEY):
            session.info.pop(key, None)


def _error_text(exc: BaseException) -> str:
    """Kayda yalnız hata türü ve SMTP kodu yazılır (alıcı adresi gibi kişisel veri yazılmaz)."""
    code = getattr(exc, "smtp_code", None)
    return f"{type(exc).__name__}{f' {code}' if code else ''}"


def dispatch_due(db: Session, *, limit: int = BATCH_SIZE, now: datetime | None = None) -> dict:
    """Zamanı gelen en çok `limit` postayı sahiplenip gönderir. Sayaçları döner."""
    s = get_settings()
    out = {"claimed": 0, "sent": 0, "retry": 0, "failed": 0}
    token = uuid.uuid4().hex
    fixed = now

    def clock() -> datetime:  # testler zamanı sabitleyebilir
        return fixed if fixed is not None else utcnow()

    start = clock()
    rows = repo.claim_due(
        db, start, start + timedelta(seconds=s.EMAIL_OUTBOX_LEASE_SECONDS), token, limit
    )
    jobs = [(r.id, r.to_addr, r.subject, r.body, r.attempts, r.kind) for r in rows]
    db.commit()  # sahiplik kalıcı; SMTP beklenirken işlem/kilit tutulmaz
    out["claimed"] = len(jobs)
    for outbox_id, to, subject, body, attempts, kind in jobs:
        try:
            mailer.deliver(to, subject, body)
        except Exception as exc:  # noqa: BLE001 — her hata yeniden denemeye/kalıcı hataya döner
            t = clock()
            if attempts >= s.EMAIL_SEND_ATTEMPTS:
                repo.finish_outbox(
                    db, outbox_id, token, status="failed", now=t, error=_error_text(exc)
                )
                out["failed"] += 1
                log.error(
                    "E-posta kalıcı olarak gönderilemedi (outbox #%s, tür=%s, %d deneme): %s",
                    outbox_id,
                    kind,
                    attempts,
                    _error_text(exc),
                )
            else:
                delay = min(s.EMAIL_RETRY_BASE_SECONDS * 2 ** (attempts - 1), MAX_BACKOFF_SECONDS)
                repo.finish_outbox(
                    db,
                    outbox_id,
                    token,
                    status="pending",
                    now=t,
                    next_attempt_at=t + timedelta(seconds=delay),
                    error=_error_text(exc),
                )
                out["retry"] += 1
                log.warning(
                    "E-posta gönderilemedi (outbox #%s, deneme %d), %d sn sonra yeniden denenecek",
                    outbox_id,
                    attempts,
                    int(delay),
                )
        else:
            repo.finish_outbox(db, outbox_id, token, status="sent", now=clock())
            out["sent"] += 1
        db.commit()  # her posta ayrı: çökme anında gönderilmişler yeniden gönderilmez
    return out


def drain(db: Session) -> dict:
    """Sırası gelen tüm postaları gönderir (en çok `_MAX_BATCHES_PER_DRAIN` parti)."""
    total = {"claimed": 0, "sent": 0, "retry": 0, "failed": 0}
    for _ in range(_MAX_BATCHES_PER_DRAIN):
        r = dispatch_due(db)
        for k in total:
            total[k] += r[k]
        if r["claimed"] < BATCH_SIZE:
            break
    return total


class OutboxWorker:
    """Uygulama süreci boyunca giden kutusunu boşaltır. Commit sonrası `wake` ile hemen,
    aksi halde `EMAIL_OUTBOX_POLL_SECONDS` aralıkla (yeniden denemeler, başka süreçlerin
    yazdıkları) çalışır. Birden çok işçi/süreç güvenle aynı anda çalışabilir."""

    def __init__(self, session_factory: sessionmaker[Session], poll_seconds: float) -> None:
        self._factory = session_factory
        self._poll = poll_seconds
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="email-outbox", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        _wake.set()
        self._thread.join(timeout=10)

    def _run(self) -> None:
        while not self._stop.is_set():
            _wake.clear()
            try:
                with self._factory() as db:
                    drain(db)
            except Exception:  # noqa: BLE001 — gönderici durmasın, hata günlüğe yazılsın
                log.exception("E-posta giden kutusu işlenemedi")
            _wake.wait(self._poll)
