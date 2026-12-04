"""Zamana bağlı bakım işi (tek yer). GET istekleri hiçbir şey yazmaz (§4); zamanla değişen
durumlar burada, idempotent olarak veritabanına işlenir.

1. Saklanan `events.status` sütunu güncellenir (raporlar/dışa aktarma için; API yanıtları
   durumu her okumada saatten hesaplar).
2. Başlamış etkinliklerin bekleme listesi kapanır (§11.3/4).
3. Yoklama penceresi kendiliğinden dolmuş etkinliklerde sertifikalar üretilir (FR-21, §11.2):
   yönetici "yoklamayı kapat"a basmayı unutsa bile katılanlar sertifikasını alır.
4. Hesabı kapalı kullanıcıların başlamamış etkinlikteki kayıt/bekleme artıkları temizlenir ve
   koltuklar sıradakine verilir (kapanış ile kayıt yarışının artığı).

5. Boş kontenjanı olan başlamamış etkinliklerde bekleyenler sırayla yükseltilir (B3): anlık
   yükseltme, kullanıcı satırı başka işlemde kilitliyse o bekleyeni atlar; koltuk burada dolar.

Uygulama içinde `MAINTENANCE_INTERVAL_SECONDS` aralıkla çalışır; ayrıca cron ile
`python -m cli.maintenance` olarak da çalıştırılabilir. Birden çok kez çalışması zararsızdır.
Uygulama içi döngü ayrıca saatlik hatırlatma ve günlük saklama temizliğini çalıştırır
(`app/periodic.py`); döngü kapalıysa bunlar için de cron gerekir.
"""

import logging
import threading
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.clock import now_tr
from app.modules.audit import service as audit
from app.modules.badges import service as badges
from app.modules.certificates.repository import attended_student_ids
from app.modules.events import repository as event_repo
from app.modules.events.service import compute_status
from app.modules.registrations.service import promote_open_seats, release_inactive
from app.periodic import PeriodicTasks

log = logging.getLogger("uniclubs.jobs")


ADVISORY_LOCK_KEY = 0x75636D61  # "ucma": çok işçili kurulumda bakım işini tek çalıştırıcıya indirir


def run_maintenance(db: Session, now: datetime | None = None) -> dict[str, int]:
    """Bakım adımları.

    - PostgreSQL'de işlem düzeyinde advisory lock alınır: aynı anda yalnızca bir işçi/süreç
      çalışır, diğerleri `skipped=1` ile hemen döner (SQLite'ta tek yazıcı kilidi zaten var).
    - Her etkinlik kendi SAVEPOINT'inde (begin_nested) işlenir; bir etkinlikteki hata diğerlerini
      düşürmez, günlüğe yazılır ve `errors` sayacına eklenir.
    """
    from app.modules.certificates.service import issue_for_event

    now = now or now_tr()
    out = {
        "status_updated": 0,
        "waitlists_closed": 0,
        "attendance_finalized": 0,
        "certificates": 0,
        "inactive_released": 0,
        "waiting_promoted": 0,
        "errors": 0,
        "skipped": 0,
    }
    if db.get_bind().dialect.name == "postgresql" and not db.scalar(
        select(func.pg_try_advisory_xact_lock(ADVISORY_LOCK_KEY))
    ):
        db.rollback()
        out["skipped"] = 1
        return out
    for e in event_repo.stale_status(db, now):
        try:
            with db.begin_nested():
                new = compute_status(e, now)
                if new != e.status:
                    e.status = new
                    out["status_updated"] += 1
                if new != "upcoming":
                    out["waitlists_closed"] += event_repo.close_waitlist(db, e.id)
        except Exception:  # noqa: BLE001 — bir etkinlik diğerlerini düşürmesin
            log.exception("Bakım: durum güncellenemedi (event_id=%s)", e.id)
            out["errors"] += 1
    badge_candidates: set[int] = set()
    for candidate in event_repo.expired_attendance(db, now):
        try:
            with db.begin_nested():
                expired = event_repo.lock(db, candidate.id)
                if (
                    expired is None
                    or expired.attendance_open_until is None
                    or expired.attendance_open_until >= now
                ):
                    continue
                expired.attendance_open_until = None
                db.flush()
                n = issue_for_event(db, expired)
                participants = attended_student_ids(db, expired.id)
                audit.log(
                    db,
                    None,
                    "attendance.auto_close",
                    "event",
                    expired.id,
                    expired.title,
                    None,
                    {"certificates": n},
                )
            badge_candidates.update(participants)
            out["attendance_finalized"] += 1
            out["certificates"] += n
        except Exception:  # noqa: BLE001
            log.exception("Bakım: yoklama kapatılamadı (event_id=%s)", candidate.id)
            out["errors"] += 1
    try:
        with db.begin_nested():
            out["inactive_released"] = release_inactive(db, now)
    except Exception:  # noqa: BLE001
        log.exception("Bakım: kapalı hesapların kayıtları temizlenemedi")
        out["errors"] += 1
    badges.award_attendance(db, badge_candidates, now)
    db.commit()  # önceki adımların kilitlerini bırak: sıradaki adım olay başına kendi işleminde
    try:
        out["waiting_promoted"] = promote_open_seats(db, now)
    except Exception:  # noqa: BLE001
        db.rollback()
        log.exception("Bakım: boş koltuk taraması başarısız")
        out["errors"] += 1
    db.commit()  # son okuma işlemi açık kalmasın (kilit/bağlantı tutmaz)
    return out


class MaintenanceLoop:
    """Uygulama yaşadığı sürece bakım işini arka planda periyodik çalıştırır."""

    def __init__(self, session_factory: sessionmaker[Session], interval: float) -> None:
        self._factory = session_factory
        self._interval = interval
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="maintenance", daemon=True)
        self._periodic = PeriodicTasks()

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
            try:
                with self._factory() as db:
                    self._periodic.run_due(db)
            except Exception:  # noqa: BLE001
                log.exception("Zamanlanmış görevler başarısız")
