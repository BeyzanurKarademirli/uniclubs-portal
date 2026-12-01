"""Saklama süreleri (NFR-15): okunmuş bildirimler 90 gün; --all ile mesajlar ve audit log 1 yıl.
Her çalışmada ayrıca 24 saatten eski giriş denemeleri ile süresi dolmuş sıfırlama jetonları silinir.

python -m cli.prune_notifications [--all]
"""

import sys
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, text

from app.core.database import SessionLocal
from app.modules.audit.models import PG_RETENTION_SETTING, RETENTION_FLAG, AuditLog
from app.modules.auth import repository as auth_repo
from app.modules.certificates.service import purge_stale_tmp
from app.modules.messages.models import Message
from app.modules.notifications.models import Notification


def run(db, include_all: bool = False, now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC).replace(tzinfo=None)
    out = {}
    r = db.execute(
        delete(Notification).where(
            Notification.is_read.is_(True), Notification.created_at < now - timedelta(days=90)
        )
    )
    out["notifications"] = r.rowcount
    out["login_attempts"] = auth_repo.prune_login_attempts(db, now - timedelta(hours=24))
    out["certificate_tmp"] = purge_stale_tmp()  # çöken indirmelerden kalan geçici dosyalar
    out["reset_tokens"] = auth_repo.purge_reset_tokens(db, now - timedelta(days=1))
    if include_all:
        year = now - timedelta(days=365)
        out["messages"] = db.execute(delete(Message).where(Message.sent_at < year)).rowcount
        # audit log salt eklemelidir; saklama süresi dolanlar yalnızca bu komutla silinir
        db.info[RETENTION_FLAG] = True
        if db.get_bind().dialect.name == "postgresql":  # tetikleyici bu işlemde silmeye izin verir
            db.execute(text(f"SELECT set_config('{PG_RETENTION_SETTING}', 'on', true)"))
        try:
            out["audit_logs"] = db.execute(
                delete(AuditLog).where(AuditLog.created_at < year)
            ).rowcount
        finally:
            db.info.pop(RETENTION_FLAG, None)
    db.commit()
    return out


if __name__ == "__main__":
    with SessionLocal() as session:
        print(run(session, "--all" in sys.argv))
