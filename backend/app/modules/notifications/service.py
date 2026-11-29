from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.core import mailer
from app.core.config import get_settings
from app.core.database import count
from app.modules.auth.models import User
from app.modules.notifications.models import Notification, NotificationPreference

TYPES = {
    "core_team_result",
    "event_approved",
    "event_rejected",
    "waitlist_promoted",
    "team_request",
    "team_request_result",
    "message_reply",
    "event_reminder",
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
    """Tek giriş noktası (ADR-007). Uygulama içi her zaman; e-posta commit SONRASI."""
    assert type in TYPES, type
    n = Notification(
        user_id=user_id, type=type, title=title, body=body, url=url, dedupe_key=dedupe_key
    )
    if dedupe_key:
        exists = db.scalar(
            select(Notification.id).where(
                Notification.user_id == user_id, Notification.dedupe_key == dedupe_key
            )
        )
        if exists:
            return None  # aynı olay iki kez bildirim üretmez (FR-40)
    # SAVEPOINT kullanılmaz: pysqlite'ta işlem başlamadan açılan savepoint dış işlemden
    # bağımsız commit olur. Yarış için benzersiz kısıt (user, dedupe_key) son güvencedir.
    db.add(n)
    pref = db.scalar(
        select(NotificationPreference.email_enabled).where(
            NotificationPreference.user_id == user_id
        )
    )
    if pref is not False:
        email = db.scalar(select(User.email).where(User.id == user_id))
        if email:
            db.info.setdefault("pending_emails", []).append((email, title, body))
    return n


@event.listens_for(Session, "after_commit")
def _flush_emails(session: Session) -> None:
    pending = session.info.pop("pending_emails", [])
    for to, subject, body in pending:
        mailer.send_async(to, subject, body)


@event.listens_for(Session, "after_rollback")
def _drop_emails(session: Session) -> None:
    session.info.pop("pending_emails", None)


def unread_count(db: Session, user_id: int) -> int:
    from sqlalchemy import func

    return count(
        db,
        select(func.count())
        .select_from(Notification)
        .where(Notification.user_id == user_id, Notification.is_read.is_(False)),
    )


def get_prefs(db: Session, user_id: int) -> NotificationPreference:
    p = db.scalar(select(NotificationPreference).where(NotificationPreference.user_id == user_id))
    if not p:
        p = NotificationPreference(user_id=user_id)
        db.add(p)
        db.commit()
    return p


__all__ = ["notify", "unread_count", "get_prefs", "get_settings"]
