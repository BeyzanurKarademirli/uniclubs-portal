import logging
from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import Request
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.errors import AppError
from app.core.pagination import PageParams, paginate_scalars, total_of
from app.modules.audit import service as audit
from app.modules.auth.models import User
from app.modules.auth.repository import get_student_by_user
from app.modules.messages import repository as repo
from app.modules.messages.models import Message, MessageReport
from app.modules.messages.schemas import (
    MessageOut,
    MessagePage,
    MessageReportOut,
    MessageReportPage,
    MessageReportReviewOut,
    MessageScope,
    ReportedMessageOut,
    ReportStatus,
)
from app.modules.notifications.service import notify

log = logging.getLogger("uniclubs.messages")


@contextmanager
def _write_transaction(db: Session) -> Iterator[None]:
    try:
        repo.reserve_sqlite_writer(db)
        yield
        db.commit()
    except SQLAlchemyError as error:
        db.rollback()
        # SQL hata metni INSERT parametrelerindeki özel mesajı içerebilir.
        log.error("Mesaj işlemi tamamlanamadı (%s)", type(error).__name__)
        raise AppError(500, "internal_error", "Beklenmeyen hata") from None
    except Exception:
        db.rollback()
        raise


def _sender_name(db: Session, user: User) -> str:
    profile = get_student_by_user(db, user.id)
    return (profile.full_name.strip() if profile else "") or "Kullanıcı"


def _missing_message() -> AppError:
    return AppError(404, "not_found", "Mesaj bulunamadı")


def _lock_participants(db: Session, user: User, recipient_id: int | None = None) -> dict[int, User]:
    token_version = user.token_version
    # Hesap kapatma önce kullanıcıyı, sonra mesajları kilitler.
    active = repo.lock_active_users(db, user.id, recipient_id)
    if user.id not in active or active[user.id].token_version != token_version:
        raise AppError(401, "unauthenticated", "Giriş gerekli")
    return active


def send(db: Session, user: User, club_id: int, content: str) -> MessageOut:
    with _write_transaction(db):
        _lock_participants(db, user)
        club = repo.open_club(db, club_id)
        if club is None:
            raise AppError(404, "not_found", "Kulüp bulunamadı")
        message = repo.add(
            db,
            sender_id=user.id,
            sender_name=_sender_name(db, user),
            club_id=club.id,
            content=content,
        )
        return MessageOut.model_validate(message)


def list_messages(
    db: Session,
    user: User,
    scope: MessageScope,
    paging: PageParams,
    thread_id: int | None,
) -> MessagePage:
    if scope == "inbox" and user.role != "club_manager":
        if thread_id is not None:
            raise _missing_message()
        return MessagePage(
            items=[], total=0, page=paging.page, size=paging.size, unread=0, thread=None
        )
    roots = repo.inbox(user.id) if scope == "inbox" else repo.sent(user.id)
    root = None
    statement = roots
    if thread_id is not None:
        root = db.scalar(roots.where(Message.id == thread_id))
        if root is None:
            raise _missing_message()
        statement = repo.replies(roots, root)
    items, total = repo.page(db, statement, paging, oldest_first=root is not None)
    unread = total_of(db, roots.where(Message.is_read.is_(False))) if scope == "inbox" else 0
    return MessagePage(
        items=[MessageOut.model_validate(item) for item in items],
        total=total,
        page=paging.page,
        size=paging.size,
        unread=unread,
        thread=MessageOut.model_validate(root) if root is not None else None,
    )


def _managed_root(
    db: Session,
    user: User,
    message_id: int,
    *,
    require_open_club: bool = False,
) -> Message:
    if user.role != "club_manager":
        raise _missing_message()
    root = repo.locked_inbox_root(db, user.id, message_id, require_open_club=require_open_club)
    if root is None:
        raise _missing_message()
    return root


def reply(db: Session, user: User, message_id: int, content: str) -> MessageOut:
    with _write_transaction(db):
        recipient_id = repo.reply_recipient_hint(db, user.id, message_id)
        active = _lock_participants(db, user, recipient_id)
        root = _managed_root(db, user, message_id, require_open_club=True)
        message = repo.add(
            db,
            sender_id=user.id,
            sender_name=_sender_name(db, user),
            club_id=root.receiver_club_id,
            content=content,
            parent_id=root.id,
        )
        if recipient_id is not None and recipient_id == root.sender_id and recipient_id in active:
            notify(
                db,
                recipient_id,
                "message_reply",
                "Kulübünüzden yeni yanıt",
                "Kulübe gönderdiğiniz mesaja bir yanıt var.",
                url=f"/messages?t={root.id}",
            )
        return MessageOut.model_validate(message)


def mark_read(db: Session, user: User, message_id: int) -> MessageOut:
    with _write_transaction(db):
        _lock_participants(db, user)
        root = _managed_root(db, user, message_id)
        root.is_read = True
        return MessageOut.model_validate(root)


# --- M13.2 şikâyet ve moderasyon (ADR-013) -------------------------------------------------
# Audit kayıtları mesaj veya şikâyet metnini kopyalamaz; yalnız işlem ve kimlikler yazılır.


def _missing_report() -> AppError:
    return AppError(404, "not_found", "Şikâyet bulunamadı")


def report(
    db: Session, user: User, message_id: int, reason: str, request: Request | None = None
) -> MessageReportOut:
    with _write_transaction(db):
        _lock_participants(db, user)
        message = repo.visible_message(db, user, message_id)
        if message is None:
            raise _missing_message()
        if message.sender_id == user.id:
            raise AppError(403, "forbidden", "Kendi mesajınızı şikâyet edemezsiniz")
        if repo.has_report(db, message.id, user.id):
            raise AppError(409, "duplicate_request", "Bu mesajı zaten şikâyet ettiniz")
        row = MessageReport(message_id=message.id, reporter_id=user.id, reason=reason)
        db.add(row)
        try:
            db.flush()
        except IntegrityError:
            # Eşzamanlı ikinci istek benzersizlik kısıtına takılır.
            raise AppError(409, "duplicate_request", "Bu mesajı zaten şikâyet ettiniz") from None
        audit.log(db, user, "message.report", "message", message.id, f"report #{row.id}", request)
        return MessageReportOut.model_validate(row)


def list_reports(db: Session, status: ReportStatus | None, paging: PageParams) -> MessageReportPage:
    items, total = paginate_scalars(db, repo.reports(status), paging)
    return MessageReportPage(
        items=[MessageReportOut.model_validate(item) for item in items],
        total=total,
        page=paging.page,
        size=paging.size,
    )


def review(
    db: Session, admin: User, report_id: int, request: Request | None = None
) -> MessageReportReviewOut:
    """Şikâyet edilen tek mesajın içeriğini açar ve bu erişimi audit log'a yazar."""
    with _write_transaction(db):
        _lock_participants(db, admin)
        row = repo.locked_report(db, report_id)
        if row is None:
            raise _missing_report()
        message = db.get(Message, row.message_id)
        if message is None:
            raise _missing_report()
        audit.log(
            db,
            admin,
            "message_report.review",
            "message_report",
            row.id,
            f"message #{message.id}",
            request,
        )
        return MessageReportReviewOut(
            **MessageReportOut.model_validate(row).model_dump(),
            message=ReportedMessageOut.model_validate(message),
        )


def resolve(
    db: Session, admin: User, report_id: int, action: str, request: Request | None = None
) -> MessageReportOut:
    with _write_transaction(db):
        _lock_participants(db, admin)
        # Kilit sırası her yazmada aynı: kullanıcılar → mesaj → şikâyetler (id sırasıyla).
        # Önce şikâyet kilitlenirse aynı mesajın iki şikâyetine eşzamanlı karar
        # PostgreSQL'de kilitlenmeye (deadlock) ve 500'e yol açar.
        message_id = repo.report_message_id(db, report_id)
        message = None if message_id is None else repo.locked_message(db, message_id)
        if message is None:
            raise _missing_report()
        row = repo.locked_report(db, report_id)
        if row is None:
            raise _missing_report()
        if row.status != "open":
            raise AppError(409, "already_decided", "Şikâyet zaten sonuçlandırıldı")
        now = utcnow()
        if action == "hide":
            message.is_hidden = True
            closed = repo.open_reports_of(db, message.id)
        else:
            closed = [row]
        status = "hidden" if action == "hide" else "dismissed"
        for item in closed:
            item.status, item.resolved_at, item.resolved_by = status, now, admin.id
        audit.log(
            db,
            admin,
            f"message_report.{action}",
            "message_report",
            row.id,
            f"message #{row.message_id}",
            request,
            {"closed_reports": len(closed)},
        )
        db.flush()
        return MessageReportOut.model_validate(row)
