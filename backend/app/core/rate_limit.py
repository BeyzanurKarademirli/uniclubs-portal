"""M13 yazma ve M15 sohbet kotaları. Uç noktalar denetimi açıkça çağırır."""

import logging
from collections import OrderedDict, deque
from dataclasses import dataclass
from ipaddress import IPv6Address, ip_address
from math import ceil
from threading import Lock
from time import monotonic, time
from typing import Annotated, cast

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from limits import RateLimitItemPerMinute
from limits.storage import MovingWindowSupport, Storage
from slowapi import Limiter
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import current_user, oauth2
from app.core.errors import AppError, ErrorResponse
from app.core.security import ACCESS_COOKIE
from app.modules.auth.models import User

log = logging.getLogger("uniclubs.rate_limit")


@dataclass(frozen=True)
class Policy:
    scope: str
    limit: RateLimitItemPerMinute


MESSAGE_WRITE = Policy("m13:message-write", RateLimitItemPerMinute(5))
CHAT_USER = Policy("m15:chat-user", RateLimitItemPerMinute(10))
CHAT_VISITOR = Policy("m15:chat-visitor", RateLimitItemPerMinute(10))

RATE_LIMIT_RESPONSES = {
    401: {"model": ErrorResponse, "description": "Geçerli bir oturum gerekli."},
    403: {"model": ErrorResponse, "description": "CSRF doğrulaması başarısız."},
    429: {
        "model": ErrorResponse,
        "description": "İstek kotası aşıldı.",
        "headers": {
            "Retry-After": {
                "description": "Bir sonraki denemeye kadar beklenmesi gereken saniye.",
                "schema": {"type": "integer", "minimum": 1},
            }
        },
    },
    503: {"model": ErrorResponse, "description": "İstek kotası geçici olarak denetlenemiyor."},
}


class _QuotaExceeded(AppError):
    def __init__(self, retry_after: int) -> None:
        super().__init__(
            429,
            "rate_limit_exceeded",
            "Çok fazla istek gönderdiniz. Lütfen daha sonra tekrar deneyin.",
        )
        self.retry_after = retry_after


def _unavailable() -> AppError:
    return AppError(503, "rate_limiter_unavailable", "İstek kotası şu anda denetlenemiyor.")


def _ip_key(request: Request) -> str:
    # ASGI sunucusu client alanından sorumludur. Forwarded başlıkları burada okunmaz.
    if request.client is None:
        return "ip:unknown"
    try:
        address = ip_address(request.client.host)
    except ValueError:
        return "ip:unknown"

    if isinstance(address, IPv6Address):
        return f"ip:{address.ipv4_mapped or IPv6Address(address.packed)}"
    return f"ip:{address}"


class _CapacityReached(Exception):
    pass


class _WindowMemory(Storage, MovingWindowSupport):
    """Tek politikanın kayan penceresi için kapasitesi sınırlı bellek deposu."""

    STORAGE_SCHEME = ["uniclubs-memory"]

    def __init__(self, uri: str, max_active_keys: str) -> None:
        super().__init__(uri)
        self._max_active_keys = int(max_active_keys)
        self._events: OrderedDict[str, deque[float]] = OrderedDict()
        self._lock = Lock()

    @property
    def base_exceptions(self) -> tuple[type[Exception], ...]:
        return (_CapacityReached,)

    def _expire(self, cutoff: float) -> None:
        # Anahtarlar son kabul sırasındadır. Etkin bir sayaç kapasite için silinmez.
        while self._events and next(iter(self._events.values()))[-1] <= cutoff:
            self._events.popitem(last=False)

    def acquire_entry(self, key: str, limit: int, expiry: int, amount: int = 1) -> bool:
        if not 1 <= amount <= limit:
            return False
        with self._lock:
            now = monotonic()
            cutoff = now - expiry
            self._expire(cutoff)
            events = self._events.get(key)
            if events is None:
                if len(self._events) >= self._max_active_keys:
                    raise _CapacityReached
                events = self._events[key] = deque()
            while events and events[0] <= cutoff:
                events.popleft()
            if len(events) + amount > limit:
                return False
            events.extend([now] * amount)
            self._events.move_to_end(key)
            return True

    def _window(self, key: str, expiry: int) -> tuple[float, int]:
        with self._lock:
            now = monotonic()
            cutoff = now - expiry
            self._expire(cutoff)
            if events := self._events.get(key):
                while events and events[0] <= cutoff:
                    events.popleft()
                return now - events[0], len(events)
            return 0.0, 0

    def get_moving_window(self, key: str, limit: int, expiry: int) -> tuple[float, int]:
        age, count = self._window(key, expiry)
        # limits bu arayüzde pencere başlangıcını Unix zamanı olarak bekler.
        return time() - age, count

    def retry_after(self, key: str, limit: int, expiry: int) -> int:
        age, count = self._window(key, expiry)
        # Aşım kararı sonrası bir hak dolmuş olabilir. En küçük tam saniyeyi dön.
        return max(1, ceil(expiry - age)) if count >= limit else 1

    def check(self) -> bool:
        return True

    def clear(self, key: str) -> None:
        with self._lock:
            self._events.pop(key, None)

    def reset(self) -> int:
        with self._lock:
            count = len(self._events)
            self._events.clear()
            return count

    def incr(self, key: str, expiry: float, amount: int = 1) -> int:
        raise NotImplementedError("Bu depo kayan pencere politikasını destekler")

    def get(self, key: str) -> int:
        raise NotImplementedError("Bu depo kayan pencere politikasını destekler")

    def get_expiry(self, key: str) -> float:
        raise NotImplementedError("Bu depo kayan pencere politikasını destekler")


class RateLimiter:
    """Her uygulama ve politika için sınırlı sayıda bellek içi sayaç tutar."""

    def __init__(self, *, max_active_keys: int = 4096) -> None:
        if max_active_keys < 1:
            raise ValueError("max_active_keys pozitif olmalı")
        self._strategies = {
            policy.scope: Limiter(
                key_func=_ip_key,
                storage_uri="uniclubs-memory://",
                storage_options={"max_active_keys": str(max_active_keys)},
                strategy="moving-window",
            ).limiter
            for policy in (MESSAGE_WRITE, CHAT_USER, CHAT_VISITOR)
        }

    def check(self, policy: Policy, key: str) -> None:
        strategy = self._strategies[policy.scope]
        try:
            if strategy.hit(policy.limit, key):
                return
            storage = cast(_WindowMemory, strategy.storage)
            delay = storage.retry_after(
                policy.limit.key_for(key), policy.limit.amount, policy.limit.get_expiry()
            )
        except _CapacityReached:
            raise _unavailable() from None
        except Exception:
            log.exception("Hız sınırı sayacı kullanılamıyor")
            raise _unavailable() from None
        raise _QuotaExceeded(delay)


def register_rate_limits(app: FastAPI) -> None:
    app.state.rate_limits = RateLimiter()

    @app.exception_handler(_QuotaExceeded)
    async def quota_exceeded(_: Request, error: _QuotaExceeded) -> JSONResponse:
        body = ErrorResponse(code=error.code, message=error.message, details=error.details)
        return JSONResponse(
            body.model_dump(), error.status_code, headers={"Retry-After": str(error.retry_after)}
        )


def _client_sent_credentials(request: Request) -> bool:
    return ACCESS_COOKIE in request.cookies or "authorization" in request.headers


def chat_rate_user(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    bearer: Annotated[str | None, Depends(oauth2)],
) -> User | None:
    """Kimlik bilgisi sunan isteklerde mevcut oturum ve CSRF denetimini uygular."""
    if not _client_sent_credentials(request):
        return None
    return current_user(request, db, bearer)


def check_message_rate(request: Request, user: User) -> None:
    """Doğrulanmış kullanıcının gönderim ve yanıt kotasını tüketir."""
    limiter: RateLimiter = request.app.state.rate_limits
    limiter.check(MESSAGE_WRITE, f"user:{user.id}")


def check_chat_rate(request: Request, user: User | None) -> None:
    """chat_rate_user sonucu ile sohbet kotasını tüketir."""
    limiter: RateLimiter = request.app.state.rate_limits
    if user is not None:
        limiter.check(CHAT_USER, f"user:{user.id}")
    elif _client_sent_credentials(request):
        raise AppError(401, "unauthenticated", "Giriş gerekli")
    else:
        limiter.check(CHAT_VISITOR, _ip_key(request))
