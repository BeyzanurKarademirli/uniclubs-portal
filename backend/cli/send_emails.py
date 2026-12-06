"""Kalıcı e-posta giden kutusundaki sırası gelen postaları gönderir (ADR-016).

Uygulama içi gönderici kapalıysa (`EMAIL_OUTBOX_POLL_SECONDS=0`) cron ile dakikada bir
çalıştırın. Uygulama çalışırken de güvenle çalışır: her posta yalnız bir gönderici tarafından
sahiplenilir.

python -m cli.send_emails
"""

from app.core.database import SessionLocal
from app.modules.notifications.outbox import drain

if __name__ == "__main__":
    with SessionLocal() as session:
        print(drain(session))
