"""Basit süreç-içi IP bazlı hız sınırlayıcı (giriş, kayıt, parola sıfırlama).

Kayan pencere, bellekte, tek süreç içindir: çok işçili/çok sunuculu kurulumda her süreç kendi
sayacını tutar; paylaşımlı sınırlayıcı (M25, slowapi + Redis) ayrı iştir. `RATE_LIMIT_ENABLED=false`
ile kapatılır (testlerde kapalı). Ters vekil arkasında istemci IP'si için uvicorn'u
`--proxy-headers --forwarded-allow-ips=<vekil>` ile çalıştırın.
"""

import threading
import time
from collections import defaultdict, deque

from fastapi import Request

from app.core.config import get_settings
from app.core.errors import AppError

_lock = threading.Lock()
_hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)
WINDOW = 60.0


def reset() -> None:
    with _lock:
        _hits.clear()


def hit(bucket: str, ip: str, limit: int, now: float | None = None) -> bool:
    """İsteği sayar; sınır aşıldıysa False."""
    now = time.monotonic() if now is None else now
    with _lock:
        q = _hits[(bucket, ip)]
        while q and q[0] <= now - WINDOW:
            q.popleft()
        if len(q) >= limit:
            return False
        q.append(now)
        if len(_hits) > 10000:  # bellek şişmesine karşı eski kovaları at
            for k in [k for k, v in _hits.items() if not v or v[-1] <= now - WINDOW]:
                del _hits[k]
        return True


def limiter(bucket: str):
    """FastAPI bağımlılığı: `Depends(limiter("login"))`."""

    def dep(request: Request) -> None:
        s = get_settings()
        if not s.RATE_LIMIT_ENABLED:
            return
        ip = request.client.host if request.client else "unknown"
        if not hit(bucket, ip, s.RATE_LIMIT_PER_MINUTE):
            raise AppError(429, "rate_limited", "Çok fazla istek. Biraz sonra tekrar deneyin")

    return dep
