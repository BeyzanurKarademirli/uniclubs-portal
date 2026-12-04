from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.openapi_security import BEARER, SESSION, SESSION_CSRF, VISITOR_CSRF
from app.core.rate_limit import RATE_LIMIT_RESPONSES, chat_rate_user, check_chat_rate
from app.core.security import CSRF_HEADER
from app.modules.auth.models import User
from app.modules.chat import service
from app.modules.chat.csrf import issue_visitor_token, require_chat_origin, verify_chat_csrf
from app.modules.chat.schemas import ChatErrorResponse, ChatIn, ChatOut, VisitorCsrfOut

router = APIRouter(prefix="/chat", tags=["chat"], dependencies=[Depends(require_chat_origin)])
FORBIDDEN = {"model": ChatErrorResponse, "description": "Köken veya CSRF doğrulaması başarısız."}


@router.post("/csrf", response_model=VisitorCsrfOut, responses={403: FORBIDDEN})
def visitor_csrf(response: Response) -> VisitorCsrfOut:
    """İzinli Origin başlığıyla sohbet ziyaretçisi için CSRF çerezi üretir."""
    return issue_visitor_token(response)


@router.post(
    "",
    response_model=ChatOut,
    openapi_extra={
        "security": [{**BEARER, **SESSION_CSRF}, {**SESSION, **SESSION_CSRF}, VISITOR_CSRF]
    },
    responses={
        401: {"model": ChatErrorResponse, "description": "Sunulan oturum geçersiz."},
        403: FORBIDDEN,
        429: {**RATE_LIMIT_RESPONSES[429], "model": ChatErrorResponse},
        503: {"model": ChatErrorResponse, "description": "Sohbet veya kota geçici olarak kapalı."},
    },
)
async def chat(
    data: ChatIn,
    request: Request,
    response: Response,
    user: Annotated[User | None, Depends(chat_rate_user)],
    db: Annotated[Session, Depends(get_db)],
    provider: Annotated[service.ChatProvider | None, Depends(service.get_chat_provider)],
    csrf_token: Annotated[
        str | None, Header(alias=CSRF_HEADER, description="Tarayıcı isteğinde gereklidir.")
    ] = None,
) -> ChatOut:
    """İzinli Origin ve ilgili CSRF çerezi ile eşleşen başlığı ister."""
    verify_chat_csrf(request, user, csrf_token)
    check_chat_rate(request, user)
    answer = await service.reply(db, data.message, provider)
    response.headers["Cache-Control"] = "no-store"
    return ChatOut(reply=answer)
