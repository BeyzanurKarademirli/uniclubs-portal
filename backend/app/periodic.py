"""Uygulama içi zamanlanmış komutlar: hatırlatma (FR-40) ve saklama temizliği (NFR-15, KVKK).

`MaintenanceLoop` her turda `PeriodicTasks.run_due` çağırır. Hatırlatma saatte bir, saklama
temizliği (`prune_notifications --all`) günde bir çalışır. İkisi de tekrar çalıştırılmaya
dayanıklıdır (hatırlatmada `dedupe_key`, temizlikte tarih eşiği); bu yüzden süreç yeniden
başladığında ya da birden çok işçide aynı anda çalışmaları veri bozmaz. Uygulama içi bakım
kapalıysa (`MAINTENANCE_INTERVAL_SECONDS=0`) aynı iki komut cron ile çalıştırılmalıdır.
"""

import logging
import time
from collections.abc import Callable

from sqlalchemy.orm import Session

log = logging.getLogger("uniclubs.periodic")

REMINDER_INTERVAL_SECONDS = 60 * 60
RETENTION_INTERVAL_SECONDS = 24 * 60 * 60
# Başarısız görev kendi aralığını (saklamada 24 saat) beklemez;
# KVKK temizliği en çok bu kadar gecikir.
FAILURE_RETRY_SECONDS = 60 * 60


def _send_reminders(db: Session) -> None:
    from cli import send_reminders

    send_reminders.run(db)


def _prune(db: Session) -> None:
    from cli import prune_notifications

    prune_notifications.run(db, include_all=True)


class PeriodicTasks:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._tasks: list[tuple[str, float, Callable[[Session], None]]] = [
            ("reminders", REMINDER_INTERVAL_SECONDS, _send_reminders),
            ("retention", RETENTION_INTERVAL_SECONDS, _prune),
        ]
        self._last: dict[str, float] = {}

    def run_due(self, db: Session) -> list[str]:
        """Süresi gelen görevleri çalıştırır (ilk turda hepsi) ve çalışanların adlarını döner."""
        ran = []
        now = self._clock()
        for name, interval, task in self._tasks:
            last = self._last.get(name)
            if last is not None and now - last < interval:
                continue
            try:
                task(db)
                ran.append(name)
                self._last[name] = now
            except Exception:  # noqa: BLE001 — bir görev diğerini ve bakım döngüsünü durdurmasın
                db.rollback()
                log.exception("Zamanlanmış görev başarısız: %s", name)
                # Her turda denemek günlüğü doldurur; aralığın tamamını beklemek de temizliği
                # geciktirir. Başarısız görev FAILURE_RETRY_SECONDS sonra yeniden denenir.
                self._last[name] = now - interval + min(interval, FAILURE_RETRY_SECONDS)
        return ran
