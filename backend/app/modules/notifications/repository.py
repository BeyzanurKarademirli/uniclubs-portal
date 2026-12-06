"""Bildirim veri erişimi (ADR-005)."""

from datetime import datetime
from typing import Any

from sqlalchemy import ColumnElement, Select, and_, delete, func, or_, select, update
from sqlalchemy.orm import Session

from app.core.database import count, rows_affected
from app.modules.auth.models import User
from app.modules.notifications.models import EmailOutbox, Notification, NotificationPreference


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


# ---------- kalıcı e-posta giden kutusu (ADR-016) ----------
def _due(now: datetime) -> ColumnElement[bool]:
    """Gönderilebilir: zamanı gelmiş bekleyen ya da sahipliği dolmuş (işçisi çökmüş) kayıt."""
    return or_(
        and_(EmailOutbox.status == "pending", EmailOutbox.next_attempt_at <= now),
        and_(EmailOutbox.status == "sending", EmailOutbox.lease_until < now),
    )


def claim_due(
    db: Session, now: datetime, lease_until: datetime, token: str, limit: int
) -> list[EmailOutbox]:
    """Zamanı gelen kayıtları bu çağrıya (`token`) sahiplendirir. Commit etmez.

    PostgreSQL: adaylar `FOR UPDATE SKIP LOCKED` ile seçilir; başka işçinin kilitlediği satır
    atlanır (beklemez). Her iki veritabanında da UPDATE koşulu (`_due`) yeniden denetlenir:
    SQLite'ta (SKIP LOCKED yok) iki işçi aynı adayı seçse bile yalnız biri sahiplenir.
    Deneme sayısı burada değil, gerçek gönderimden hemen önce (`renew_lease`) artar: partide
    sırası gelmeden başka göndericiye geçen posta deneme harcamaz (R4-X-005).
    """
    candidates = (
        select(EmailOutbox.id)
        .where(_due(now))
        .order_by(EmailOutbox.next_attempt_at, EmailOutbox.id)
        .limit(limit)
    )
    if db.get_bind().dialect.name == "postgresql":
        candidates = candidates.with_for_update(skip_locked=True)
    ids = list(db.scalars(candidates))
    if not ids:
        return []
    db.execute(
        update(EmailOutbox)
        .where(EmailOutbox.id.in_(ids), _due(now))
        .values(status="sending", claimed_by=token, lease_until=lease_until)
        .execution_options(synchronize_session=False)
    )
    return list(
        db.scalars(
            select(EmailOutbox)
            .where(EmailOutbox.claimed_by == token, EmailOutbox.status == "sending")
            .order_by(EmailOutbox.id)
            .execution_options(populate_existing=True)
        )
    )


def renew_lease(db: Session, outbox_id: int, token: str, lease_until: datetime) -> bool:
    """Gönderimden hemen önce, posta BAŞINA: sahiplik hâlâ bu göndericideyse süre yenilenir ve
    deneme sayılır. Süresi dolup başka göndericiye geçmişse 0 satır: posta atlanır (çift
    gönderim yok). Commit etmez."""
    r = db.execute(
        update(EmailOutbox)
        .where(
            EmailOutbox.id == outbox_id,
            EmailOutbox.claimed_by == token,
            EmailOutbox.status == "sending",
        )
        .values(lease_until=lease_until, attempts=EmailOutbox.attempts + 1)
        .execution_options(synchronize_session=False)
    )
    return rows_affected(r) == 1


def finish_outbox(
    db: Session,
    outbox_id: int,
    token: str,
    *,
    status: str,
    now: datetime,
    next_attempt_at: datetime | None = None,
    error: str | None = None,
) -> bool:
    """Sahiplenen gönderici sonucu yazar. `sent`/`failed`: gövde boşaltılır (KVKK, jeton);
    `pending`: yeniden deneme zamanı. Sahiplik başka işçiye geçtiyse (süre doldu) 0 satır."""
    values: dict = {"status": status, "claimed_by": None, "lease_until": None}
    if error is not None:
        values["last_error"] = error[:300]
    if status == "pending":
        values["next_attempt_at"] = next_attempt_at or now
    else:
        values.update(body="", finished_at=now)
    r = db.execute(
        update(EmailOutbox)
        .where(
            EmailOutbox.id == outbox_id,
            EmailOutbox.claimed_by == token,
            EmailOutbox.status == "sending",
        )
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    return rows_affected(r) == 1


def recent_mail_exists(db: Session, to: str, kind: str, since: datetime) -> bool:
    """Aynı adrese aynı türde posta yakın zamanda yazıldı mı (posta bombası koruması)."""
    return bool(
        db.scalar(
            select(EmailOutbox.id)
            .where(
                EmailOutbox.to_addr == to.lower(),
                EmailOutbox.kind == kind,
                EmailOutbox.created_at >= since,
            )
            .limit(1)
        )
    )


def prune_outbox(db: Session, older_than: datetime) -> int:
    """Gönderilmiş/kalıcı başarısız kayıtlar saklama süresi sonunda silinir; bekleyenler
    (henüz gönderilmemiş posta) silinmez."""
    return rows_affected(
        db.execute(
            delete(EmailOutbox).where(
                EmailOutbox.status.in_(("sent", "failed")), EmailOutbox.finished_at < older_than
            )
        )
    )


def outbox_counts(db: Session) -> dict[str, int]:
    rows = db.execute(select(EmailOutbox.status, func.count()).group_by(EmailOutbox.status)).all()
    return {status: int(n) for status, n in rows}
