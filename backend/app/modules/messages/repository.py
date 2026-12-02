from typing import Protocol

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.core.pagination import PageParams, total_of
from app.modules.auth.models import User
from app.modules.clubs.models import Club
from app.modules.messages.models import Message


class ConversationEvidence(Protocol):
    """Sunucu, ana mesaj ve yanıt bağını korunmuş bir kaynaktan doğrular."""

    def root_ids(self, *, manager_id: int | None = None) -> Select[int]: ...

    def reply_ids(self, root_id: int) -> Select[int]: ...

    def record(self, db: Session, message: Message, *, manager_id: int | None = None) -> None: ...


def open_club(db: Session, club_id: int) -> Club | None:
    return db.scalar(
        select(Club)
        .where(Club.id == club_id, Club.is_active.is_(True), Club.is_approved.is_(True))
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def _roots(evidence: ConversationEvidence, *, manager_id: int | None = None) -> Select[Message]:
    # SET NULL sonrası parent_id tek başına ana mesajı doğrulayamaz.
    return select(Message).where(
        Message.parent_id.is_(None), Message.id.in_(evidence.root_ids(manager_id=manager_id))
    )


def sent(evidence: ConversationEvidence, user_id: int) -> Select[Message]:
    return _roots(evidence).where(Message.sender_id == user_id)


def inbox(evidence: ConversationEvidence, manager_id: int) -> Select[Message]:
    return (
        _roots(evidence, manager_id=manager_id)
        .join(Club, Club.id == Message.receiver_club_id)
        .where(Club.manager_id == manager_id)
    )


def locked_inbox_root(
    db: Session,
    evidence: ConversationEvidence,
    manager_id: int,
    message_id: int,
    *,
    require_open_club: bool = False,
) -> Message | None:
    statement = inbox(evidence, manager_id).where(Message.id == message_id)
    if require_open_club:
        statement = statement.where(Club.is_active.is_(True), Club.is_approved.is_(True))
    return db.scalar(
        statement.with_for_update(of=(Club, Message)).execution_options(populate_existing=True)
    )


def replies(evidence: ConversationEvidence, root: Message) -> Select[Message]:
    return select(Message).where(
        Message.id.in_(evidence.reply_ids(root.id)),
        Message.parent_id == root.id,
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


def lock_active_recipient(db: Session, sender_id: int | None) -> int | None:
    if sender_id is None:
        return None
    return db.scalar(
        select(User.id).where(User.id == sender_id, User.is_active.is_(True)).with_for_update()
    )


def add(
    db: Session,
    evidence: ConversationEvidence,
    *,
    sender_id: int,
    sender_name: str,
    club_id: int,
    content: str,
    parent_id: int | None = None,
    manager_id: int | None = None,
) -> Message:
    message = Message(
        sender_id=sender_id,
        receiver_club_id=club_id,
        parent_id=parent_id,
        sender_name=sender_name,
        content=content,
    )
    db.add(message)
    db.flush()
    evidence.record(db, message, manager_id=manager_id)
    return message
