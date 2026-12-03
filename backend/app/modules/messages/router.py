from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import current_user
from app.core.pagination import Paging
from app.core.rate_limit import RATE_LIMIT_RESPONSES, check_message_rate
from app.core.validation import IdPath, IdQuery
from app.modules.auth.models import User
from app.modules.messages import service
from app.modules.messages.schemas import (
    MessageErrorResponse,
    MessageOut,
    MessagePage,
    MessageScope,
    MessageWrite,
)

Viewer = Annotated[User, Depends(current_user)]
Database = Annotated[Session, Depends(get_db)]
router = APIRouter(tags=["messages"])

NOT_FOUND = {"model": MessageErrorResponse, "description": "Yetkili kapsamda kayıt bulunamadı."}
CONTRACT_ERRORS = {
    status: {**definition, "model": MessageErrorResponse}
    for status, definition in RATE_LIMIT_RESPONSES.items()
}
WRITE_ERRORS: dict[int | str, dict[str, Any]] = {404: NOT_FOUND}
WRITE_ERRORS.update(CONTRACT_ERRORS.items())


@router.post(
    "/clubs/{club_id}/messages",
    status_code=201,
    response_model=MessageOut,
    responses=WRITE_ERRORS,
)
def send_message(
    request: Request, club_id: IdPath, data: MessageWrite, user: Viewer, db: Database
) -> MessageOut:
    check_message_rate(request, user)
    return service.send(db, user, club_id, data.content)


@router.get(
    "/messages",
    response_model=MessagePage,
    responses={401: CONTRACT_ERRORS[401], 404: NOT_FOUND},
)
def list_messages(
    paging: Paging,
    user: Viewer,
    db: Database,
    scope: MessageScope = "sent",
    thread_id: IdQuery = None,
) -> MessagePage:
    return service.list_messages(db, user, scope, paging, thread_id)


@router.post(
    "/messages/{message_id}/reply",
    status_code=201,
    response_model=MessageOut,
    responses=WRITE_ERRORS,
)
def reply_to_message(
    request: Request, message_id: IdPath, data: MessageWrite, user: Viewer, db: Database
) -> MessageOut:
    check_message_rate(request, user)
    return service.reply(db, user, message_id, data.content)


@router.patch(
    "/messages/{message_id}/read",
    response_model=MessageOut,
    responses={401: CONTRACT_ERRORS[401], 403: CONTRACT_ERRORS[403], 404: NOT_FOUND},
)
def mark_message_read(message_id: IdPath, user: Viewer, db: Database) -> MessageOut:
    return service.mark_read(db, user, message_id)
