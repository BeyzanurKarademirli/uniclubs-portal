import logging
from asyncio import wait_for
from collections.abc import Awaitable, Callable

from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.config import get_settings
from app.core.errors import AppError
from app.modules.chat.groq import groq_reply
from app.modules.chat.repository import PublicContext, public_context

log = logging.getLogger("uniclubs.chat")
ChatProvider = Callable[[str, PublicContext], Awaitable[str]]
PROVIDER_TIMEOUT_SECONDS = 8
MAX_REPLY_CHARS = 1000


def get_chat_provider() -> ChatProvider | None:
    """`GROQ_API_KEY` varsa Groq, yoksa kapalı (503). Testler dependency override kullanır."""
    return groq_reply if get_settings().GROQ_API_KEY.strip() else None


def _unavailable() -> AppError:
    return AppError(503, "internal_error", "Sohbet asistanı şu anda kullanılamıyor.")


def _read_context(db: Session) -> PublicContext:
    """Bağlamı okur ve salt okunur işlemi bitirip bağlantıyı havuza hemen geri verir: dış
    sağlayıcı beklenirken (en çok PROVIDER_TIMEOUT_SECONDS) DB bağlantısı tutulmaz. Sohbet
    hiçbir şey yazmaz; geri alma, istek sonundaki `get_db` kapanışıyla aynı etkidedir."""
    try:
        return public_context(db)
    finally:
        db.rollback()


async def reply(db: Session, message: str, provider: ChatProvider | None) -> str:
    if provider is None:
        raise _unavailable()
    context = await run_in_threadpool(_read_context, db)
    try:
        answer = await wait_for(provider(message, context), timeout=PROVIDER_TIMEOUT_SECONDS)
    except Exception:
        # Sağlayıcı hataları kullanıcı metni veya gizli sağlayıcı ayrıntısı içerebilir.
        log.warning("Sohbet sağlayıcısı yanıt üretemedi")
        raise _unavailable() from None
    if not isinstance(answer, str) or not (text := answer.strip()):
        raise _unavailable()
    return text[:MAX_REPLY_CHARS]
