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


def check_email_verification() -> bool:
    """Üretimde e-posta doğrulaması kapalıysa operatörü uyarır (D-023)."""
    from app.core.config import get_settings

    s = get_settings()
    if s.is_production and not s.EMAIL_VERIFICATION_REQUIRED:
        log.warning(
            "EMAIL_VERIFICATION_REQUIRED=false: kayıt e-posta sahipliğini doğrulamıyor ve kayıtlı "
            "adresi 409 ile açığa vuruyor. Üretimde true önerilir."
        )
        return False
    return True


def run_startup_checks(session_factory) -> None:
    check_email_verification()
    try:
        with session_factory() as db:
            check_active_admin(db)
    except Exception:  # noqa: BLE001 - açılış denetimi asla uygulamayı düşürmez
        log.warning("Açılış denetimi çalıştırılamadı", exc_info=True)
