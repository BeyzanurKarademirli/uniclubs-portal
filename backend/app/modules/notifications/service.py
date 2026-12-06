from datetime import timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.pagination import PageParams, paginate_scalars
from app.modules.notifications import repository as repo
from app.modules.notifications.models import Notification, NotificationPreference
from app.modules.notifications.outbox import enqueue

TYPES = {
    "core_team_result",
    "event_approved",
    "event_rejected",
    "waitlist_promoted",
    "team_request",
    "team_request_result",
    "message_reply",
    "event_reminder",
    "event_updated",  # kayıtlılara: ad/yer/zaman değişti
    "event_cancelled",  # kayıtlılara: etkinlik silindi/reddedildi
    "event_review",  # admin'e: onaylı etkinlik düzenlendi, yeniden onay bekliyor
}


def notify(
    db: Session,
    user_id: int,
    type: str,
    title: str,
    body: str = "",
    url: str = "",
    dedupe_key: str | None = None,
) -> Notification | None:
    """Tek giriş noktası (ADR-011/016). Uygulama içi her zaman; e-posta aynı işlemde kalıcı
    giden kutusuna yazılır ve commit SONRASI gönderilir."""
    assert type in TYPES, type
    # sütun sınırları (title 200, url 300, dedupe_key 120): uzun etkinlik başlığı + önek
    # PostgreSQL'de "value too long" ile 500 verirdi
    title, url = title[:200], url[:300]
    dedupe_key = dedupe_key[:120] if dedupe_key else dedupe_key
    n = Notification(
        user_id=user_id, type=type, title=title, body=body, url=url, dedupe_key=dedupe_key
    )
    if dedupe_key and repo.dedupe_exists(db, user_id, dedupe_key):
        return None  # aynı olay iki kez bildirim üretmez (FR-40)
    if dedupe_key and db.get_bind().dialect.name == "postgresql":
        # Eşzamanlı aynı olay: benzersiz kısıt (user, dedupe_key) ihlali SAVEPOINT içinde yakalanır,
        # dış işlem bozulmaz ve ikinci bildirim/e-posta üretilmez (#20). SQLite'ta SAVEPOINT
        # kullanılmaz: pysqlite'ta işlem başlamadan açılan savepoint dış işlemden bağımsız commit
        # olur; orada yazıcı kilidi yarışı zaten engeller.
        try:
            with db.begin_nested():
                db.add(n)
        except IntegrityError:
            return None
    else:
        db.add(n)
    if repo.email_enabled(db, user_id) is not False:
        email = repo.email_of(db, user_id)
        if email:
            enqueue(db, email, title, body, "notification")
    return n


def queue_email(db: Session, to: str, subject: str, body: str, kind: str = "security") -> None:
    """Uygulama içi bildirim olmadan e-posta (ör. parola sıfırlama, e-posta doğrulama); aynı
    işlemde giden kutusuna yazılır, rollback'te atılır (ADR-011/016). Bildirim tercihine bakmaz:
    güvenlik/hesap postasıdır."""
    enqueue(db, to, subject, body, kind)


def recently_mailed(db: Session, to: str, kind: str, within: timedelta) -> bool:
    """Aynı adrese aynı türde posta `within` içinde giden kutusuna yazıldı mı."""
    return repo.recent_mail_exists(db, to, kind, utcnow() - within)


def unread_count(db: Session, user_id: int) -> int:
    return repo.unread_count(db, user_id)


def list_(db: Session, user_id: int, unread_only: bool, p: PageParams):
    return paginate_scalars(db, repo.list_stmt(user_id, unread_only), p)


def mark_read(db: Session, user_id: int, notif_id: int) -> Notification:
    n = repo.get(db, notif_id)
    if not n or n.user_id != user_id:
        raise AppError(404, "not_found", "Bildirim bulunamadı")
    n.is_read = True
    db.commit()
    return n


def mark_all_read(db: Session, user_id: int) -> None:
    repo.mark_all_read(db, user_id)
    db.commit()


def get_prefs(db: Session, user_id: int) -> NotificationPreference:
    """Okuma yazmaz (§4): kayıt yoksa varsayılan (e-posta açık) döner, kaydedilmez."""
    return repo.get_prefs(db, user_id) or NotificationPreference(
        user_id=user_id, email_enabled=True
    )


def set_prefs(db: Session, user_id: int, email_enabled: bool) -> NotificationPreference:
    p = repo.get_prefs(db, user_id)
    if not p:
        p = NotificationPreference(user_id=user_id)
        db.add(p)
    p.email_enabled = email_enabled
    db.commit()
    return p


__all__ = ["notify", "unread_count", "get_prefs", "set_prefs", "get_settings"]
