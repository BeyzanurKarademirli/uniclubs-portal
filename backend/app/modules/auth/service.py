from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError, conflict
from app.core.security import create_access_token, hash_password, verify_password
from app.modules.auth import repository as repo
from app.modules.auth.models import Student, User
from app.modules.auth.schemas import ProfileUpdate, RegisterIn
from app.modules.notifications.models import NotificationPreference

BAD_LOGIN = AppError(401, "invalid_credentials", "E-posta veya parola hatalı")


def register(db: Session, data: RegisterIn) -> User:
    email = data.email.lower()
    user = User(email=email, hashed_password=hash_password(data.password), role="student")
    user.student = Student(
        full_name=data.full_name,
        student_id=data.student_id,
        department=data.department or "General",
        faculty=data.faculty,
        email=email,
    )
    db.add(user)
    try:
        db.flush()
        db.add(NotificationPreference(user_id=user.id))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise conflict("Bu e-posta veya öğrenci numarası zaten kayıtlı", "duplicate_user") from None
    return user


def authenticate(db: Session, email: str, password: str) -> tuple[User, str]:
    s = get_settings()
    if repo.recent_failures(db, email, s.LOGIN_LOCK_MINUTES) >= s.LOGIN_MAX_ATTEMPTS:
        raise AppError(429, "login_locked", "Çok fazla deneme. Daha sonra tekrar deneyin")
    user = repo.get_user_by_email(db, email)
    if not user or not user.is_active or not verify_password(password, user.hashed_password):
        repo.record_attempt(db, email, False)
        db.commit()
        raise BAD_LOGIN
    repo.clear_failures(db, email)
    db.commit()
    return user, create_access_token(user.email, user.role)


def update_profile(db: Session, user: User, data: ProfileUpdate) -> User:
    student = repo.get_student_by_user(db, user.id)
    if student:
        for k, v in data.model_dump(exclude_unset=True).items():
            if v is not None:
                setattr(student, k, v)
        db.commit()
    return user


def delete_account(db: Session, user: User) -> None:
    """KVKK/NFR-15: kişisel veriler anonimleşir; sertifika doğrulama kaydı adsız kalır."""
    import secrets

    from app.modules.clubs.models import Club
    from app.modules.messages.models import Message
    from app.modules.notifications.models import Notification

    if user.role == "admin":
        raise AppError(409, "admin_delete", "Sistem yöneticisi hesabı buradan silinemez")
    if db.scalar(select(Club.id).where(Club.manager_id == user.id)):
        raise AppError(409, "manager_delete", "Önce kulüp yöneticiliği devredilmeli")
    anon = f"deleted-{user.id}@anon.invalid"
    st = repo.get_student_by_user(db, user.id)
    if st:
        st.full_name, st.student_id, st.email = "Silinmiş Kullanıcı", None, anon
        st.department, st.faculty, st.grade, st.year = "", "", None, None
    db.query(Message).filter(Message.sender_id == user.id).update(
        {"sender_name": "Silinmiş Kullanıcı", "sender_id": None}
    )
    db.query(Notification).filter(Notification.user_id == user.id).delete()
    user.email, user.is_active = anon, False
    user.hashed_password = hash_password(secrets.token_urlsafe(32))
    db.commit()
