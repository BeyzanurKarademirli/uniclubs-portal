"""Kulüp yönetim yetkisi (tek yer, #26).

- admin her kulübe erişir.
- kulüp yöneticisi yalnızca kendi kulübüne erişir; YAZMA için kulüp ayrıca aktif olmalıdır
  (`require_active=True`): pasifleştirilmiş kulübün yöneticisi etkinlik, duyuru, toplantı, üye
  kararı, yoklama gibi yazma işlemleri yapamaz. Okuma (kendi taslaklarını/üyelerini görme)
  `require_active=False` ile açık kalır.
"""

from app.core.errors import AppError
from app.modules.auth.models import User
from app.modules.clubs.models import Club


def can_manage_club(user: User | None, club: Club | None, require_active: bool = True) -> bool:
    if not user or not club:
        return False
    if user.role == "admin":
        return True
    if club.manager_id != user.id:
        return False
    return club.is_active or not require_active


def authorize_club_manager(user: User, club: Club | None, require_active: bool = True) -> Club:
    """Yetkisizse 403 (`forbidden`; pasif kulüpte `club_inactive`) fırlatır, kulübü döner."""
    if club is None:
        raise AppError(404, "not_found", "Kulüp bulunamadı")
    if can_manage_club(user, club, require_active=False):
        if require_active and not club.is_active and user.role != "admin":
            raise AppError(
                403, "club_inactive", "Kulüp pasif; bu işlemi yalnızca sistem yöneticisi yapabilir"
            )
        return club
    raise AppError(403, "forbidden", "Başka kulübün verisine erişemezsiniz")
