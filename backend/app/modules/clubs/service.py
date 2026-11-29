from fastapi import Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError, conflict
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
    manager = User(
        email=data.manager_email.lower(),
        hashed_password=hash_password(data.manager_password),
        role="club_manager",
    )
    # Yönetici de öğrenci yeteneklerine sahip (yetki matrisi): Student profili otomatik açılır
    manager.student = Student(full_name=f"{data.name} Yöneticisi", email=data.manager_email.lower())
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
    audit.log(db, admin, "manager.assign", "user", manager.id, manager.email, request)
    db.commit()
    return club


def update(db: Session, user: User, club_id: int, data: ClubUpdate) -> Club:
    club = repo.get(db, club_id)
    if not club:
        raise AppError(404, "not_found", "Kulüp bulunamadı")
    if user.role != "admin" and club.manager_id != user.id:
        raise AppError(403, "forbidden", "Başka kulübün verisine erişemezsiniz")
    changes = data.model_dump(exclude_unset=True)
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
    audit.log(db, admin, "club.delete", "club", club.id, club.name, request)
    db.delete(club)
    db.commit()


def get_manageable(db: Session, user: User, club_id: int) -> Club:
    club = repo.get(db, club_id)
    if not club:
        raise AppError(404, "not_found", "Kulüp bulunamadı")
    if user.role != "admin" and club.manager_id != user.id:
        raise AppError(403, "forbidden", "Başka kulübün verisine erişemezsiniz")
    return club
