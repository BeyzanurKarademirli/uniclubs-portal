"""Kalıcı e-posta giden kutusundaki sırası gelen postaları gönderir (ADR-016).

Uygulama içi gönderici kapalıysa (`EMAIL_OUTBOX_POLL_SECONDS=0`) cron ile dakikada bir
çalıştırın. Uygulama çalışırken de güvenle çalışır: her posta yalnız bir gönderici tarafından
sahiplenilir.

Hesap işleri (kayıt, doğrulama yeniden gönder, parola sıfırlama isteği; R4-X-006) de aynı
kuyruktadır: istek yalnız iş satırı yazar, hesap araması/jeton/posta burada yapılır.

python -m cli.send_emails
"""

import app.models  # noqa: F401  (tüm tablolar)
import app.modules.auth.service  # noqa: F401  (hesap işlerinin işleyicileri kaydolur)
from app.core.database import SessionLocal
from app.modules.notifications.outbox import drain

if __name__ == "__main__":
    with SessionLocal() as session:
        print(drain(session))
