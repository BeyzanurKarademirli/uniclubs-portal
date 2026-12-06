"""Saklama süreleri (NFR-15, KVKK envanteri): bildirimler okunma durumundan bağımsız 90 gün
(ADR-015); --all ile mesajlar ve audit log 1 yıl.
Her çalışmada ayrıca 24 saatten eski giriş denemeleri, süresi dolmuş sıfırlama/doğrulama
jetonları, ömrü dolmuş oturum iptalleri ve `UNVERIFIED_ACCOUNT_DAYS` içinde doğrulanmamış
kayıtlar silinir; kapalı hesapların şikâyeti sonuçlanmış mesaj içerikleri maskelenir;
gönderilmiş/kalıcı başarısız e-posta giden kutusu kayıtları `EMAIL_OUTBOX_RETENTION_DAYS`
sonra silinir.

python -m cli.prune_notifications [--all]
"""

import sys
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, text

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.modules.audit.models import PG_RETENTION_SETTING, RETENTION_FLAG, AuditLog
from app.modules.auth import repository as auth_repo
from app.modules.auth import service as auth_service
from app.modules.certificates.service import purge_stale_tmp
from app.modules.messages.models import Message
from app.modules.notifications import repository as notif_repo
from app.modules.notifications.models import Notification


def run(db, include_all: bool = False, now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC).replace(tzinfo=None)
    out = {}
    r = db.execute(delete(Notification).where(Notification.created_at <= now - timedelta(days=90)))
    out["notifications"] = r.rowcount
    out["login_attempts"] = auth_repo.prune_login_attempts(db, now - timedelta(hours=24))
    out["certificate_tmp"] = purge_stale_tmp()  # çöken indirmelerden kalan geçici dosyalar
    out["reset_tokens"] = auth_repo.purge_reset_tokens(db, now - timedelta(days=1))
    out["revoked_sessions"] = auth_repo.purge_revoked_sessions(db, now)
    out["stale_pending_emails"] = auth_repo.clear_stale_pending_emails(db, now)
    out["verification_tokens"] = auth_repo.purge_verification_tokens(db, now - timedelta(days=1))
    out["unverified_accounts"] = auth_service.purge_unverified_accounts(db, now)
    # KVKK (D-022): kapalı hesabın şikâyeti sonuçlanmış mesaj içerikleri maskelenir
    out["closed_account_messages"] = auth_repo.erase_closed_sender_messages(db)
    retention = timedelta(days=get_settings().EMAIL_OUTBOX_RETENTION_DAYS)
    out["email_outbox"] = notif_repo.prune_outbox(db, now - retention)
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
