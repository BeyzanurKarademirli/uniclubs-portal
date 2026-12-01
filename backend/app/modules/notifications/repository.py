"""Bildirim veri erişimi (ADR-005)."""

from typing import Any

from sqlalchemy import Select, func, select, update
from sqlalchemy.orm import Session

from app.core.database import count
from app.modules.auth.models import User
from app.modules.notifications.models import Notification, NotificationPreference


def dedupe_exists(db: Session, user_id: int, key: str) -> bool:
    return bool(
        db.scalar(
            select(Notification.id).where(
                Notification.user_id == user_id, Notification.dedupe_key == key
            )
        )
    )


def email_enabled(db: Session, user_id: int) -> bool | None:
    return db.scalar(
        select(NotificationPreference.email_enabled).where(
            NotificationPreference.user_id == user_id
        )
    )


def email_of(db: Session, user_id: int) -> str | None:
    """Kapatılmış (anonim) hesaplara e-posta gönderilmez."""
    return db.scalar(select(User.email).where(User.id == user_id, User.is_active.is_(True)))


def unread_count(db: Session, user_id: int) -> int:
    return count(
        db,
        select(func.count())
        .select_from(Notification)
        .where(Notification.user_id == user_id, Notification.is_read.is_(False)),
    )


def list_stmt(user_id: int, unread_only: bool) -> Select[Any]:
    stmt = select(Notification).where(Notification.user_id == user_id)  # yalnızca kendi
    if unread_only:
        stmt = stmt.where(Notification.is_read.is_(False))
    return stmt.order_by(Notification.created_at.desc(), Notification.id.desc())


def get(db: Session, notif_id: int) -> Notification | None:
    return db.get(Notification, notif_id)


def mark_all_read(db: Session, user_id: int) -> None:
    db.execute(
        update(Notification)
        .where(Notification.user_id == user_id, Notification.is_read.is_(False))
        .values(is_read=True)
    )


def get_prefs(db: Session, user_id: int) -> NotificationPreference | None:
    return db.scalar(
        select(NotificationPreference).where(NotificationPreference.user_id == user_id)
    )
