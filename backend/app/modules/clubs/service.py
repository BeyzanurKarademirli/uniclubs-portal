from fastapi import Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError, conflict
from app.core.patch import changes_of
from app.core.security import hash_password
from app.modules.audit import service as audit
from app.modules.auth.models import Student, User
from app.modules.clubs import repository as repo
from app.modules.clubs.models import Club
from app.modules.clubs.schemas import ClubCreate, ClubUpdate


def get_visible(db: Session, club_id: int, user: User | None) -> Club:
    club = repo.get(db, club_id)
    if not club:
        raise AppError(404, "not_found", "Kulüp bulunamadı")
    if club.is_active and club.is_approved:
        return club
    if user and (user.role == "admin" or club.manager_id == user.id):
        return club
    raise AppError(404, "not_found", "Kulüp bulunamadı")  # onaysız kulüp ziyaretçiye görünmez


def create(db: Session, admin: User, data: ClubCreate, request: Request) -> Club:
    email = data.manager_email.lower()
    if data.manager_password is None:
        manager = _existing_manager_candidate(db, email)
    else:
        manager = User(email=email, hashed_password=hash_password(data.manager_password))
        # Yönetici de öğrenci yeteneklerine sahip (yetki matrisi): Student profili otomatik açılır
        manager.student = Student(full_name=f"{data.name} Yöneticisi"[:150], email=email)
    manager.role = "club_manager"
    club = Club(
        name=data.name,
        description=data.description,
        category=data.category,
        website_url=str(data.website_url) if data.website_url else None,
        is_approved=True,  # FR-06: admin eklerse doğrudan onaylı
        manager=manager,
    )
    db.add(club)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise conflict(
            "Kulüp adı veya yönetici e-postası zaten kullanılıyor", "duplicate_club"
        ) from None
    audit.log(db, admin, "club.create", "club", club.id, club.name, request)
    audit.log(db, admin, "manager.assign", "user", manager.id, f"user={manager.id}", request)
    db.commit()
    return club


def _existing_manager_candidate(db: Session, email: str) -> User:
    user = repo.user_by_email(db, email)
    if not user or not user.is_active:
        raise AppError(404, "user_not_found", "Bu e-postayla kayıtlı etkin bir hesap yok")
    if user.role == "admin":
        raise conflict("Sistem yöneticisi kulüp yöneticisi yapılamaz", "admin_as_manager")
    if repo.club_of_manager(db, user.id):
        raise conflict("Bu kullanıcı zaten başka bir kulübün yöneticisi", "already_manager")
    if not user.student:
        user.student = Student(full_name=email.split("@")[0], email=email)
    return user


def update(db: Session, user: User, club_id: int, data: ClubUpdate) -> Club:
    club = repo.get(db, club_id)
    if not club:
        raise AppError(404, "not_found", "Kulüp bulunamadı")
    if user.role != "admin" and club.manager_id != user.id:
        raise AppError(403, "forbidden", "Başka kulübün verisine erişemezsiniz")
    changes = changes_of(data, nullable=frozenset({"website_url"}))
    if user.role != "admin":
        changes.pop("is_active", None)  # yalnızca admin
    from app.modules.announcements.service import auto_announce

    if changes.get("is_recruiting") and not club.is_recruiting:
        auto_announce(db, club, core_team=False)
    if changes.get("is_core_team_recruiting") and not club.is_core_team_recruiting:
        auto_announce(db, club, core_team=True)
    for k, v in changes.items():
        setattr(club, k, str(v) if k == "website_url" and v else v)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise conflict("Kulüp adı zaten kullanılıyor", "duplicate_club") from None
    return club


def approve(db: Session, admin: User, club_id: int, request: Request) -> Club:
    club = repo.get(db, club_id)
    if not club:
        raise AppError(404, "not_found", "Kulüp bulunamadı")
    club.is_approved = True
    audit.log(db, admin, "club.approve", "club", club.id, club.name, request)
    db.commit()
    return club


def delete(db: Session, admin: User, club_id: int, request: Request) -> None:
    club = repo.get(db, club_id)
    if not club:
        raise AppError(404, "not_found", "Kulüp bulunamadı")
    from app.modules.events import repository as event_repo

    if event_repo.has_participation_records(db, club_id=club.id):
        raise AppError(
            409,
            "has_certificates",
            "Sertifikası olan etkinlikleri bulunan kulüp silinemez; pasifleştirin (is_active)",
        )
    audit.log(db, admin, "club.delete", "club", club.id, club.name, request)
    from app.core.images import schedule_delete

    schedule_delete(db, *repo.image_urls(db, club.id))  # dosyalar commit sonrası silinir
    if club.manager_id:  # B6: yönetici hesabı yetim kalmaz, öğrenci rolüne döner
        manager = db.get(User, club.manager_id)
        if manager and manager.role == "club_manager":
            manager.role = "student"
            audit.log(
                db, admin, "manager.unassign", "user", manager.id, f"user={manager.id}", request
            )
    db.delete(club)
    db.commit()


def get_manageable(db: Session, user: User, club_id: int) -> Club:
    club = repo.get(db, club_id)
    if not club:
        raise AppError(404, "not_found", "Kulüp bulunamadı")
    if user.role != "admin" and club.manager_id != user.id:
        raise AppError(403, "forbidden", "Başka kulübün verisine erişemezsiniz")
    return club


def assign_manager(db: Session, admin: User, club_id: int, email: str, request: Request) -> Club:
    """B6/FR-46: kulübe var olan bir hesabı yönetici atar; eski yönetici öğrenci rolüne döner."""
    club = repo.get(db, club_id)
    if not club:
        raise AppError(404, "not_found", "Kulüp bulunamadı")
    user = repo.user_by_email(db, email)
    if not user or not user.is_active:
        raise AppError(404, "user_not_found", "Bu e-postayla kayıtlı etkin bir hesap yok")
    if user.role == "admin":
        raise conflict("Sistem yöneticisi kulüp yöneticisi yapılamaz", "admin_as_manager")
    other = repo.club_of_manager(db, user.id)
    if other and other.id != club.id:
        raise conflict("Bu kullanıcı zaten başka bir kulübün yöneticisi", "already_manager")
    if club.manager_id and club.manager_id != user.id:
        old = db.get(User, club.manager_id)
        if old and old.role == "club_manager":
            old.role = "student"
            audit.log(db, admin, "manager.unassign", "user", old.id, f"user={old.id}", request)
    if not user.student:  # yetki matrisi: yönetici öğrenci yeteneklerine sahip
        user.student = Student(full_name=user.email.split("@")[0], email=user.email)
    user.role = "club_manager"
    club.manager_id = user.id
    audit.log(
        db,
        admin,
        "manager.assign",
        "user",
        user.id,
        f"user={user.id}",
        request,
        {"club_id": club.id},
    )
    db.commit()
    return club
