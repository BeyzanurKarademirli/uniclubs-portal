from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import current_user
from app.core.errors import ErrorResponse
from app.core.pagination import Paging
from app.core.rate_limit import RATE_LIMIT_RESPONSES, check_message_rate
from app.modules.auth.models import User
from app.modules.messages import service
from app.modules.messages.repository import ConversationEvidence
from app.modules.messages.schemas import MessageOut, MessagePage, MessageScope, MessageWrite

Viewer = Annotated[User, Depends(current_user)]
Database = Annotated[Session, Depends(get_db)]
ObjectId = Annotated[int, Path(ge=1, le=2_147_483_647)]
ThreadId = Annotated[int | None, Query(ge=1, le=2_147_483_647)]

NOT_FOUND = {"model": ErrorResponse, "description": "Yetkili kapsamda kayıt bulunamadı."}
WRITE_ERRORS: dict[int | str, dict[str, Any]] = {404: NOT_FOUND}
WRITE_ERRORS.update(RATE_LIMIT_RESPONSES.items())


def create_router(evidence: ConversationEvidence) -> APIRouter:
    """Ana mesaj ve yanıt kanıtı sağlanan bir uygulama için uçları kurar."""
    router = APIRouter(tags=["messages"])

    @router.post(
        "/clubs/{club_id}/messages",
        status_code=201,
        response_model=MessageOut,
        responses=WRITE_ERRORS,
    )
    def send_message(
        request: Request, club_id: ObjectId, data: MessageWrite, user: Viewer, db: Database
    ) -> MessageOut:
        check_message_rate(request, user)
        return service.send(db, evidence, user, club_id, data.content)

    @router.get(
        "/messages",
        response_model=MessagePage,
        responses={401: RATE_LIMIT_RESPONSES[401], 404: NOT_FOUND},
    )
    def list_messages(
        paging: Paging,
        user: Viewer,
        db: Database,
        scope: MessageScope = "sent",
        thread_id: ThreadId = None,
    ) -> MessagePage:
        return service.list_messages(db, evidence, user, scope, paging, thread_id)

    @router.post(
        "/messages/{message_id}/reply",
        status_code=201,
        response_model=MessageOut,
        responses=WRITE_ERRORS,
    )
    def reply_to_message(
        request: Request, message_id: ObjectId, data: MessageWrite, user: Viewer, db: Database
    ) -> MessageOut:
        check_message_rate(request, user)
        return service.reply(db, evidence, user, message_id, data.content)

    @router.patch(
        "/messages/{message_id}/read",
        response_model=MessageOut,
        responses={401: RATE_LIMIT_RESPONSES[401], 403: RATE_LIMIT_RESPONSES[403], 404: NOT_FOUND},
    )
    def mark_message_read(message_id: ObjectId, user: Viewer, db: Database) -> MessageOut:
        return service.mark_read(db, evidence, user, message_id)

    return router
