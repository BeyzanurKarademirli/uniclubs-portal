"""Saklama süreleri (NFR-15): okunmuş bildirimler 90 gün; --all ile mesajlar ve audit log 1 yıl.

python -m cli.prune_notifications [--all]
"""

import sys
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete

from app.core.database import SessionLocal
from app.modules.audit.models import RETENTION_FLAG, AuditLog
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
    if include_all:
        year = now - timedelta(days=365)
        out["messages"] = db.execute(delete(Message).where(Message.sent_at < year)).rowcount
        # audit log salt eklemelidir; saklama süresi dolanlar yalnızca bu komutla silinir
        db.info[RETENTION_FLAG] = True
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
