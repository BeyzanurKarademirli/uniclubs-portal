"""Kalıcı e-posta giden kutusu (ADR-016, D-027; ADR-011'in gönderim kısmının yerine geçer).

Akış:
1. `enqueue` postayı `email_outbox` satırı olarak ORM ile OTURUMA ekler (iş verisiyle aynı
   işlem). İşlem geri alınırsa satır da yoktur (ADR-011); SAVEPOINT geri alınırsa o SAVEPOINT
   içinde eklenen satırlar da oturumdan atılır (R4-X-008), bırakılan SAVEPOINT'inkiler kalır.
2. `after_commit` kancası arka plan göndericisini uyandırır (`wake`).
3. `OutboxWorker` (uygulama içinde) ya da `python -m cli.send_emails` (cron) zamanı gelen
   kayıtları sahiplenir (`claim_due`: PostgreSQL'de `FOR UPDATE SKIP LOCKED` + koşullu UPDATE).
   Sahiplik süresi POSTA BAŞINA yenilenir (R4-X-005): her gönderimden hemen önce koşullu
   `renew_lease` (yalnız hâlâ bu göndericinin ise; değilse posta atlanır) ve gönderim sonrası
   sonuç yine koşullu yazılır. Böylece yavaş SMTP'de partinin sonundaki postalar başka
   göndericiye geçse bile iki kez gönderilmez.
   Hata: üstel geri çekilmeyle yeniden deneme (`EMAIL_RETRY_BASE_SECONDS`, en çok
   `EMAIL_SEND_ATTEMPTS` deneme), sonra `failed` + günlük.
4. Teslim sınırı (en az bir kez): SMTP sunucusu postayı kabul ettikten SONRA ama sonuç
   yazılmadan ÖNCE çöken (ya da tek gönderimi `EMAIL_OUTBOX_LEASE_SECONDS`'ı aşan) gönderici
   varsa posta süre dolunca yeniden gönderilir. Her posta sabit bir `Message-ID` taşır
   (`<outbox-<id>.<özet>@alan>`, her denemede aynı); alıcı sunucular/istemciler yinelenen
   iletiyi bununla ayırt edebilir.

İşler (R4-X-006): `submit_job` aynı tabloya `job:<ad>` türünde bir İŞ satırı yazar. İstek
yalnız bu sabit işi yapar (hesap var/yok fark etmez); hesap araması, jeton üretimi ve postalar
göndericide, işin kendi işleminde yapılır. İş sonucu sahiplik koşuluyla AYNI işlemde yazılır:
bir iş en çok bir kez etkili olur.

`EMAIL_BACKEND=memory` (yalnız testler) teslimi commit anında yapar (satır `sent` yazılır,
posta commit sonrasında `mailer.outbox` listesine eklenir) ve işleri `kick` ile hemen işler;
testler deterministik kalır.
"""

import hashlib
import json
import logging
import threading
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import event, inspect
from sqlalchemy.orm import Session, sessionmaker

from app.core import mailer
from app.core.clock import utcnow
from app.core.config import get_settings
from app.modules.notifications import repository as repo
from app.modules.notifications.models import EmailOutbox

log = logging.getLogger("uniclubs.mail")

# işlem içindeki satırlar: (alıcı, konu, gövde, tür, satır); testler ilk alanı okur
PENDING_KEY = "pending_emails"
_MEMORY_KEY = "outbox_memory_delivery"
_WRITTEN_KEY = "outbox_written"
JOB_PREFIX = "job:"
BATCH_SIZE = 20
MAX_BACKOFF_SECONDS = 3600
_MAX_BATCHES_PER_DRAIN = 50

_wake = threading.Event()
JobHandler = Callable[[Session, dict[str, Any]], None]
_JOB_HANDLERS: dict[str, JobHandler] = {}


def _ensure_transaction(db: Session) -> None:
    if not db.in_transaction():
        db.begin()  # satır bir işleme bağlı olsun: hemen ardından gelen rollback de atar


def enqueue(db: Session, to: str, subject: str, body: str, kind: str = "notification") -> None:
    """Postayı bu işlemin giden kutusuna ekler; commit ile kalıcılaşır, rollback'te atılır."""
    _ensure_transaction(db)
    row = EmailOutbox(
        kind=kind,
        to_addr=to.lower(),
        subject=mailer.clean_subject(subject)[:300],
        body=body,
        status="pending",
        attempts=0,
        next_attempt_at=utcnow(),
    )
    db.add(row)
    db.info.setdefault(PENDING_KEY, []).append((to, subject, body, kind, row))


def register_job(name: str, handler: JobHandler) -> None:
    """`job:<name>` işlerinin işleyicisi. İşleyici commit/rollback YAPMAZ; hata fırlatırsa iş
    yeniden denenir (üstel geri çekilme), etkileri geri alınır."""
    _JOB_HANDLERS[JOB_PREFIX + name] = handler


def submit_job(db: Session, name: str, key: str, payload: dict[str, Any]) -> None:
    """İşi kuyruğa yazar (tek INSERT; içerikten bağımsız sabit iş). Commit sonrası gönderici
    uyanır; çağıran commit'ten sonra `kick` çağırır."""
    _ensure_transaction(db)
    row = EmailOutbox(
        kind=JOB_PREFIX + name,
        to_addr=key.lower()[:255],
        subject=JOB_PREFIX + name,
        body=json.dumps(payload, ensure_ascii=False),
        status="pending",
        attempts=0,
        next_attempt_at=utcnow(),
    )
    db.add(row)
    db.info.setdefault(PENDING_KEY, []).append((key, row.subject, "", row.kind, row))


def kick(db: Session) -> None:
    """Commit edilmiş işler için: gönderici uyandırılır. `memory` (testler) işleri hemen işler."""
    if get_settings().EMAIL_BACKEND == "memory":
        drain(db)
    else:
        wake()


def wake() -> None:
    """Bu süreçteki göndericiyi hemen çalıştırır (varsa)."""
    _wake.set()


def _live(session: Session, row: EmailOutbox) -> bool:
    """Satır hâlâ bu oturumda mı (geri alınan SAVEPOINT içinde eklenen satır atılmıştır)."""
    state = inspect(row)
    return state.session_id == session.hash_key and (state.pending or state.persistent)


@event.listens_for(Session, "before_commit")
def _before_commit(session: Session) -> None:
    if session.in_nested_transaction():
        return  # SAVEPOINT bırakılırken de çağrılır; satırlar dış işlemle kalıcılaşır
    pending = session.info.pop(PENDING_KEY, None)
    if not pending:
        return
    live = [p for p in pending if _live(session, p[4])]
    if not live:
        return
    if get_settings().EMAIL_BACKEND == "memory":
        now = utcnow()
        for to, subject, body, kind, row in live:
            if kind.startswith(JOB_PREFIX):
                continue  # işler `kick` ile işlenir
            row.status, row.attempts, row.finished_at, row.body = "sent", 1, now, ""
            session.info.setdefault(_MEMORY_KEY, []).append((to, subject, body))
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
    """Dış işlem geri alınınca bekleyen satırlar atılır. SAVEPOINT geri alınınca SQLAlchemy o
    SAVEPOINT'te eklenen satırları oturumdan çıkarır; `_live` bunları commit'te eler."""
    if previous_transaction.parent is None:
        for key in (PENDING_KEY, _MEMORY_KEY, _WRITTEN_KEY):
            session.info.pop(key, None)


def _error_text(exc: BaseException) -> str:
    """Kayda yalnız hata türü ve SMTP kodu yazılır (alıcı adresi gibi kişisel veri yazılmaz)."""
    code = getattr(exc, "smtp_code", None)
    return f"{type(exc).__name__}{f' {code}' if code else ''}"


def _message_id(outbox_id: int, created_at: datetime | None, to: str) -> str:
    """Aynı posta her denemede AYNI Message-ID'yi taşır (yinelenen teslim ayırt edilebilir);
    kimlik + oluşturma anı + alıcı özeti, veritabanı yeniden kurulsa da çakışmaz."""
    domain = get_settings().SMTP_FROM.rsplit("@", 1)[-1].strip(" >") or "uniclubs.local"
    digest = hashlib.sha256(f"{outbox_id}|{created_at}|{to}".encode()).hexdigest()[:16]
    return f"<outbox-{outbox_id}.{digest}@{domain}>"


def _fail_or_retry(
    db: Session, out: dict, outbox_id: int, token: str, attempts: int, kind: str, exc, t
) -> None:
    s = get_settings()
    if attempts >= s.EMAIL_SEND_ATTEMPTS:
        ok = repo.finish_outbox(
            db, outbox_id, token, status="failed", now=t, error=_error_text(exc)
        )
        out["failed" if ok else "lost"] += 1
        log.error(
            "E-posta kalıcı olarak gönderilemedi (outbox #%s, tür=%s, %d deneme): %s",
            outbox_id,
            kind,
            attempts,
            _error_text(exc),
        )
        return
    delay = min(s.EMAIL_RETRY_BASE_SECONDS * 2 ** (attempts - 1), MAX_BACKOFF_SECONDS)
    ok = repo.finish_outbox(
        db,
        outbox_id,
        token,
        status="pending",
        now=t,
        next_attempt_at=t + timedelta(seconds=delay),
        error=_error_text(exc),
    )
    out["retry" if ok else "lost"] += 1
    log.warning(
        "E-posta gönderilemedi (outbox #%s, tür=%s, deneme %d), %d sn sonra yeniden denenecek",
        outbox_id,
        kind,
        attempts,
        int(delay),
    )


def _run_job(db: Session, out: dict, outbox_id: int, token: str, kind: str, body: str, t) -> None:
    """İşi ve sonucunu TEK işlemde yazar; sahiplik bu arada başka göndericiye geçtiyse işin
    etkileri geri alınır (iş en çok bir kez etkili olur)."""
    handler = _JOB_HANDLERS.get(kind)
    try:
        if handler is None:
            raise LookupError(f"işleyici yok: {kind}")
        handler(db, json.loads(body or "{}"))
    except Exception:
        db.rollback()
        raise
    if repo.finish_outbox(db, outbox_id, token, status="sent", now=t):
        db.commit()
        out["sent"] += 1
    else:
        db.rollback()
        out["lost"] += 1


def dispatch_due(db: Session, *, limit: int = BATCH_SIZE, now: datetime | None = None) -> dict:
    """Zamanı gelen en çok `limit` postayı/işi sahiplenip işler. Sayaçları döner
    (`lost`: sahiplik süresi dolup başka göndericiye geçtiği için bu çağrının atladıkları)."""
    s = get_settings()
    out = {"claimed": 0, "sent": 0, "retry": 0, "failed": 0, "lost": 0}
    token = uuid.uuid4().hex
    fixed = now
    lease = timedelta(seconds=s.EMAIL_OUTBOX_LEASE_SECONDS)

    def clock() -> datetime:  # testler zamanı sabitleyebilir
        return fixed if fixed is not None else utcnow()

    start = clock()
    rows = repo.claim_due(db, start, start + lease, token, limit)
    jobs = [(r.id, r.to_addr, r.subject, r.body, r.attempts, r.kind, r.created_at) for r in rows]
    db.commit()  # sahiplik kalıcı; SMTP beklenirken işlem/kilit tutulmaz
    out["claimed"] = len(jobs)
    for outbox_id, to, subject, body, attempts, kind, created_at in jobs:
        # Posta başına sahiplik: yalnız hâlâ bizimse süre yenilenir ve deneme sayılır.
        if not repo.renew_lease(db, outbox_id, token, clock() + lease):
            db.rollback()
            out["lost"] += 1
            continue
        db.commit()
        attempts += 1
        try:
            if kind.startswith(JOB_PREFIX):
                _run_job(db, out, outbox_id, token, kind, body, clock())
                continue
            with mailer.message_id(_message_id(outbox_id, created_at, to)):
                mailer.deliver(to, subject, body)
        except Exception as exc:  # noqa: BLE001 — her hata yeniden denemeye/kalıcı hataya döner
            _fail_or_retry(db, out, outbox_id, token, attempts, kind, exc, clock())
        else:
            if repo.finish_outbox(db, outbox_id, token, status="sent", now=clock()):
                out["sent"] += 1
            else:  # sahiplik başkasına geçti: sonucu o yazacak (posta en az bir kez gitti)
                out["lost"] += 1
        db.commit()  # her posta ayrı: çökme anında gönderilmişler yeniden gönderilmez
    return out


def drain(db: Session) -> dict:
    """Sırası gelen tüm postaları/işleri işler (en çok `_MAX_BATCHES_PER_DRAIN` parti)."""
    total = {"claimed": 0, "sent": 0, "retry": 0, "failed": 0, "lost": 0}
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
