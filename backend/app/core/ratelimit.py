"""Basit süreç-içi IP bazlı hız sınırlayıcı (giriş, kayıt, parola sıfırlama).

M13/M15 kotaları ayrıdır: `app/core/rate_limit.py` (SlowAPI). İkisi de aynı hata kodunu
(`429 rate_limit_exceeded`) döner; ön yüz tek çeviri kullanır.

Kayan pencere, bellekte, tek süreç içindir: çok işçili/çok sunuculu kurulumda her süreç kendi
sayacını tutar; paylaşımlı sınırlayıcı (M25, slowapi + Redis) ayrı iştir. `RATE_LIMIT_ENABLED=false`
ile kapatılır (testlerde kapalı). Ters vekil arkasında istemci IP'si için uvicorn'u
`--proxy-headers --forwarded-allow-ips=<vekil>` ile çalıştırın; aksi halde tüm istemciler vekilin
IP'sini paylaşır ve IP bazlı sınır/giriş kilidi herkesi birlikte etkiler.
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
MAX_KEYS = 10000  # sert üst sınır: saldırgan çok sayıda IP/kova üretse bile bellek sınırlıdır
_last_sweep = 0.0


def reset() -> None:
    global _last_sweep
    with _lock:
        _hits.clear()
        _last_sweep = 0.0


def _evict(now: float) -> None:
    """Temizlik (kilit altında). Süresi dolan kovalar pencere başına EN FAZLA BİR kez taranır;
    anahtar sayısı yine de MAX_KEYS'i aşarsa en eski %10 pay bırakılarak en eskiler atılır, böylece
    her istekte tüm sözlüğü taramak (CPU amplifikasyonu) gerekmez."""
    global _last_sweep
    if now - _last_sweep >= WINDOW:
        _last_sweep = now
        for k in [k for k, v in _hits.items() if not v or v[-1] <= now - WINDOW]:
            del _hits[k]
    if len(_hits) > MAX_KEYS:
        keep = MAX_KEYS - MAX_KEYS // 10
        for k, _ in sorted(_hits.items(), key=lambda kv: kv[1][-1] if kv[1] else 0.0)[
            : len(_hits) - keep
        ]:
            del _hits[k]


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
        if len(_hits) > MAX_KEYS or now - _last_sweep >= WINDOW:
            _evict(now)
        return True


def limiter(bucket: str):
    """FastAPI bağımlılığı: `Depends(limiter("login"))`."""

    def dep(request: Request) -> None:
        s = get_settings()
        if not s.RATE_LIMIT_ENABLED:
            return
        ip = request.client.host if request.client else "unknown"
        if not hit(bucket, ip, s.RATE_LIMIT_PER_MINUTE):
            raise AppError(
                429, "rate_limit_exceeded", "Çok fazla istek. Biraz sonra tekrar deneyin"
            )

    return dep
