"""Açılışta yalnızca uyarı üreten denetimler. Hiçbiri açılışı engellemez."""

import logging

from sqlalchemy import select

from app.modules.auth.models import User

log = logging.getLogger("uniclubs.startup")


def check_active_admin(db) -> bool:
    """Etkin yönetici yoksa kulüp/etkinlik onayları takılır: operatörü uyarır."""
    found = db.scalar(select(User.id).where(User.role == "admin", User.is_active.is_(True)))
    if found is None:
        log.warning(
            "Etkin sistem yöneticisi yok: onaylar bekler. `python -m cli.create_admin` ile ekleyin."
        )
        return False
    return True


def run_startup_checks(session_factory) -> None:
    try:
        with session_factory() as db:
            check_active_admin(db)
    except Exception:  # noqa: BLE001 - açılış denetimi asla uygulamayı düşürmez
        log.warning("Açılış denetimi çalıştırılamadı", exc_info=True)
