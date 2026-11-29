"""Zamana bağlı bakım işi (tek yer). GET istekleri hiçbir şey yazmaz (§4); zamanla değişen
durumlar burada, idempotent olarak veritabanına işlenir.

1. Saklanan `events.status` sütunu güncellenir (raporlar/dışa aktarma için; API yanıtları
   durumu her okumada saatten hesaplar).
2. Başlamış etkinliklerin bekleme listesi kapanır (§11.3/4).
3. Yoklama penceresi kendiliğinden dolmuş etkinliklerde sertifikalar üretilir (FR-21, §11.2):
   yönetici "yoklamayı kapat"a basmayı unutsa bile katılanlar sertifikasını alır.

Uygulama içinde `MAINTENANCE_INTERVAL_SECONDS` aralıkla çalışır; ayrıca cron ile
`python -m cli.maintenance` olarak da çalıştırılabilir. Birden çok kez çalışması zararsızdır.
"""

import logging
import threading
from datetime import datetime

from sqlalchemy.orm import Session, sessionmaker

from app.core.clock import now_tr
from app.modules.audit import service as audit
from app.modules.events import repository as event_repo
from app.modules.events.service import compute_status

log = logging.getLogger("uniclubs.jobs")


def run_maintenance(db: Session, now: datetime | None = None) -> dict[str, int]:
    from app.modules.certificates.service import issue_for_event

    now = now or now_tr()
    out = {"status_updated": 0, "waitlists_closed": 0, "attendance_finalized": 0, "certificates": 0}
    for e in event_repo.stale_status(db, now):
        new = compute_status(e, now)
        if new != e.status:
            e.status = new
            out["status_updated"] += 1
        if new != "upcoming":
            out["waitlists_closed"] += event_repo.close_waitlist(db, e.id)
    for e in event_repo.expired_attendance(db, now):
        e.attendance_open_until = None
        db.flush()
        n = issue_for_event(db, e)
        audit.log(
            db, None, "attendance.auto_close", "event", e.id, e.title, None, {"certificates": n}
        )
        out["attendance_finalized"] += 1
        out["certificates"] += n
    db.commit()
    return out


class MaintenanceLoop:
    """Uygulama yaşadığı sürece bakım işini arka planda periyodik çalıştırır."""

    def __init__(self, session_factory: sessionmaker[Session], interval: float) -> None:
        self._factory = session_factory
        self._interval = interval
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="maintenance", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=5)

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            try:
                with self._factory() as db:
                    run_maintenance(db)
            except Exception:  # noqa: BLE001 — iş durmasın, hata loglansın
                log.exception("Bakım işi başarısız")
