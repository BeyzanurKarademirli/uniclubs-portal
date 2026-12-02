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
    return user, create_access_token(user.id, user.role)


def update_profile(db: Session, user: User, data: ProfileUpdate) -> User:
    """M01: ad soyad, bölüm, fakülte, sınıf, e-posta ve öğrenci numarası düzenlenir.

    E-posta ve öğrenci numarası benzersizdir (FR-02); çakışmada 409 döner.
    """
    changes = {k: v for k, v in data.model_dump(exclude_unset=True).items() if v is not None}
    student = repo.get_student_by_user(db, user.id)
    if "email" in changes:
        email = changes.pop("email").lower()
        if email != user.email:
            if repo.email_taken(db, email, exclude_user_id=user.id):
                raise conflict("Bu e-posta zaten kayıtlı", "duplicate_email")
            user.email = email
            if student:
                student.email = email
    if "student_id" in changes:
        sid = changes.pop("student_id").strip() or None
        if not student:
            raise AppError(409, "no_student_profile", "Bu hesapta öğrenci profili yok")
        if sid and repo.student_number_taken(db, sid, exclude_student_id=student.id):
            raise conflict("Bu öğrenci numarası zaten kayıtlı", "duplicate_student_id")
        student.student_id = sid
    if student:
        for k, v in changes.items():
            setattr(student, k, v)
    try:
        db.commit()
    except IntegrityError:  # eşzamanlı aynı değer: benzersizlik kısıtı son sözü söyler
        db.rollback()
        raise conflict("Bu e-posta veya öğrenci numarası zaten kayıtlı", "duplicate_user") from None
    return user


def delete_account(db: Session, user: User) -> None:
    """KVKK/NFR-15: kişisel veriler anonimleşir; sertifika doğrulama kaydı adsız kalır.

    Başlamamış etkinliklerdeki kayıtlar bırakılır (koltuk sıradakine geçer), bekleme sıraları,
    kulüp üyelikleri ve başvurular silinir (B1). Geçmiş katılım ve sertifikalar adsız kalır.
    """
    if user.role == "admin":
        raise AppError(409, "admin_delete", "Sistem yöneticisi hesabı buradan silinemez")
    if repo.has_managed_club(db, user.id):
        raise AppError(
            409,
            "manager_delete",
            "Kulüp yöneticisi hesabı silinemez; sistem yöneticisi kulübe yeni yönetici atamalı",
        )
    close_account(db, user)
    db.commit()


def close_account(db: Session, user: User) -> None:
    """Hesabı kapatır (öz-silme ve admin silmesi aynı yolu kullanır; N1). Commit etmez."""
    import secrets

    from app.modules.registrations.service import release_all

    anon = f"deleted-{user.id}@anon.invalid"
    st = repo.get_student_by_user(db, user.id)
    if st:
        from app.modules.certificates.service import purge_student_pdfs

        release_all(db, st)
        repo.drop_club_ties(db, st.id)
        purge_student_pdfs(db, st.id)
        st.full_name, st.student_id, st.email = "Silinmiş Kullanıcı", None, anon
        st.department, st.faculty, st.grade, st.year = "", "", None, None
    repo.anonymize_messages(db, user.id)
    repo.delete_notifications(db, user.id)
    user.email, user.is_active = anon, False
    user.hashed_password = hash_password(secrets.token_urlsafe(32))
