from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.core.pagination import PageParams, total_of
from app.modules.auth.models import User
from app.modules.clubs.models import Club
from app.modules.messages.models import Message, MessageReport


def reserve_sqlite_writer(db: Session) -> None:
    connection = db.connection()
    if connection.dialect.name == "sqlite" and not getattr(
        connection.connection.driver_connection, "in_transaction", False
    ):
        # SQLite FOR UPDATE uygulamaz. Yetki sorgularından önce yazıcı kilidini al.
        connection.exec_driver_sql("BEGIN IMMEDIATE")


def lock_active_users(db: Session, *user_ids: int | None) -> dict[int, User]:
    ids = {user_id for user_id in user_ids if user_id is not None}
    return {
        user.id: user
        for user in db.scalars(
            select(User)
            .where(User.id.in_(ids), User.is_active.is_(True))
            .order_by(User.id)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
    }


def open_club(db: Session, club_id: int) -> Club | None:
    return db.scalar(
        select(Club)
        .where(Club.id == club_id, Club.is_active.is_(True), Club.is_approved.is_(True))
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def _roots() -> Select[Message]:
    # SET NULL sonrası parent_id tek başına ana mesajı doğrulayamaz.
    return select(Message).where(Message.message_kind == "root", Message.parent_id.is_(None))


def sent(user_id: int) -> Select[Message]:
    return _roots().where(Message.sender_id == user_id)


def inbox(manager_id: int) -> Select[Message]:
    return (
        _roots()
        .join(Club, Club.id == Message.receiver_club_id)
        .join(User, User.id == Club.manager_id)
        .where(Club.manager_id == manager_id, User.role == "club_manager", User.is_active.is_(True))
    )


def reply_recipient_hint(db: Session, manager_id: int, message_id: int) -> int | None:
    return db.scalar(
        inbox(manager_id).with_only_columns(Message.sender_id).where(Message.id == message_id)
    )


def locked_inbox_root(
    db: Session,
    manager_id: int,
    message_id: int,
    *,
    require_open_club: bool = False,
) -> Message | None:
    statement = inbox(manager_id).where(Message.id == message_id)
    if require_open_club:
        statement = statement.where(Club.is_active.is_(True), Club.is_approved.is_(True))
    return db.scalar(
        statement.with_for_update(of=(Club, Message)).execution_options(populate_existing=True)
    )


def replies(eligible_roots: Select[Message], root: Message) -> Select[Message]:
    root_ids = eligible_roots.with_only_columns(Message.id).where(Message.id == root.id)
    return select(Message).where(
        Message.message_kind == "reply",
        Message.parent_id.in_(root_ids),
        Message.receiver_club_id == root.receiver_club_id,
    )


def page(
    db: Session,
    statement: Select[Message],
    paging: PageParams,
    *,
    oldest_first: bool = False,
) -> tuple[list[Message], int]:
    total = total_of(db, statement)
    if paging.offset >= total:
        return [], total
    order = (
        (Message.sent_at.asc(), Message.id.asc())
        if oldest_first
        else (Message.sent_at.desc(), Message.id.desc())
    )
    return (
        list(db.scalars(statement.order_by(*order).offset(paging.offset).limit(paging.size))),
        total,
    )


def add(
    db: Session,
    *,
    sender_id: int,
    sender_name: str,
    club_id: int,
    content: str,
    parent_id: int | None = None,
) -> Message:
    message = Message(
        sender_id=sender_id,
        receiver_club_id=club_id,
        parent_id=parent_id,
        message_kind="root" if parent_id is None else "reply",
        sender_name=sender_name,
        content=content,
    )
    db.add(message)
    db.flush()
    return message


def visible_message(db: Session, user: User, message_id: int) -> Message | None:
    """Kullanıcının konuşma tarafı olarak görebildiği mesaj (M13.2 şikâyeti için), kilitli."""
    message = db.scalar(
        select(Message)
        .where(Message.id == message_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if message is None:
        return None
    if message.message_kind == "root" and message.parent_id is None:
        root_id = message.id
    elif message.message_kind == "reply" and message.parent_id is not None:
        root_id = message.parent_id
    else:
        return None  # kökeni doğrulanamayan kayıt normal erişime girmez (ADR-013)
    scopes = [sent(user.id)]
    if user.role == "club_manager":
        scopes.append(inbox(user.id))
    for roots in scopes:
        root = db.scalar(roots.where(Message.id == root_id))
        if root is None:
            continue
        if message.id == root.id:
            return message
        if db.scalar(replies(roots, root).where(Message.id == message.id)) is not None:
            return message
    return None


def has_report(db: Session, message_id: int, reporter_id: int) -> bool:
    return (
        db.scalar(
            select(MessageReport.id).where(
                MessageReport.message_id == message_id, MessageReport.reporter_id == reporter_id
            )
        )
        is not None
    )


def reports(status: str | None) -> Select[MessageReport]:
    statement = select(MessageReport)
    if status is not None:
        statement = statement.where(MessageReport.status == status)
    return statement.order_by(MessageReport.created_at.desc(), MessageReport.id.desc())


def report_message_id(db: Session, report_id: int) -> int | None:
    """Şikâyetin mesajı, kilitsiz: kilit sırası mesaj → şikâyetler olsun diye önce okunur."""
    return db.scalar(select(MessageReport.message_id).where(MessageReport.id == report_id))


def locked_message(db: Session, message_id: int) -> Message | None:
    return db.scalar(
        select(Message)
        .where(Message.id == message_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def locked_report(db: Session, report_id: int) -> MessageReport | None:
    return db.scalar(
        select(MessageReport)
        .where(MessageReport.id == report_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def open_reports_of(db: Session, message_id: int) -> list[MessageReport]:
    return list(
        db.scalars(
            select(MessageReport)
            .where(MessageReport.message_id == message_id, MessageReport.status == "open")
            .order_by(MessageReport.id)
            .with_for_update()
        )
    )
