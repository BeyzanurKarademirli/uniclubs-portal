import logging
from asyncio import wait_for
from collections.abc import Awaitable, Callable

from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.errors import AppError
from app.modules.chat.repository import PublicContext, public_context

log = logging.getLogger("uniclubs.chat")
ChatProvider = Callable[[str, PublicContext], Awaitable[str]]
PROVIDER_TIMEOUT_SECONDS = 3
MAX_REPLY_CHARS = 1000


def get_chat_provider() -> ChatProvider | None:
    """Sahte sağlayıcı test ve entegrasyon uygulamasında dependency override ile verilir."""
    return None


def _unavailable() -> AppError:
    return AppError(503, "internal_error", "Sohbet asistanı şu anda kullanılamıyor.")


async def reply(db: Session, message: str, provider: ChatProvider | None) -> str:
    if provider is None:
        raise _unavailable()
    context = await run_in_threadpool(public_context, db)
    try:
        answer = await wait_for(provider(message, context), timeout=PROVIDER_TIMEOUT_SECONDS)
    except Exception:
        # Sağlayıcı hataları kullanıcı metni veya gizli sağlayıcı ayrıntısı içerebilir.
        log.warning("Sohbet sağlayıcısı yanıt üretemedi")
        raise _unavailable() from None
    if not isinstance(answer, str) or not (text := answer.strip()):
        raise _unavailable()
    return text[:MAX_REPLY_CHARS]
