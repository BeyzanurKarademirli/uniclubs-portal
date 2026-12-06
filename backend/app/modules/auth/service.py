import hashlib
import secrets
from datetime import timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.config import get_settings
from app.core.deps import user_id_of
from app.core.errors import AppError, conflict
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_dummy,
    verify_password,
)
from app.modules.auth import repository as repo
from app.modules.auth.models import Student, User
from app.modules.auth.schemas import ProfileUpdate, RegisterIn
from app.modules.notifications.models import NotificationPreference
from app.modules.notifications.service import queue_email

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


def _ensure_not_locked(db: Session, email: str, ip: str | None, own: int = 0) -> None:
    """Kilit e-posta + IP çiftine bağlıdır: başkası kurbanın hesabını kendi IP'sinden
    kilitleyemez. Aynı e-postaya tüm IP'lerden gelen toplam deneme de eşikle sınırlıdır."""
    s = get_settings()
    if (
        repo.recent_failures(db, email, s.LOGIN_LOCK_MINUTES, ip) - own >= s.LOGIN_MAX_ATTEMPTS
        or repo.recent_failures(db, email, s.LOGIN_LOCK_MINUTES, any_ip=True) - own
        >= s.LOGIN_MAX_ATTEMPTS_PER_EMAIL
    ):
        db.rollback()  # kilitliyken yazılan geçici deneme kaydı kalmaz (tablo şişmez)
        raise AppError(429, "login_locked", "Çok fazla deneme. Daha sonra tekrar deneyin")


def issue_token(user: User, orig_iat: float | None = None) -> str:
    return create_access_token(
        user.id, user.role, token_version=user.token_version, orig_iat=orig_iat
    )


def authenticate(db: Session, email: str, password: str, ip: str | None = None) -> tuple[User, str]:
    # Denemeyi bcrypt'ten ÖNCE ve kilit altında say+yaz (D-021): eşzamanlı patlama sınırı aşamaz.
    # Başarıda `clear_failures` bu geçici kaydı da siler.
    # Yazma önce gelir: SQLite'ta yazıcı kilidini, PostgreSQL'de advisory kilidi alır; sayım sonra.
    repo.lock_login_attempts(db, email)
    repo.record_attempt(db, email, False, ip)
    db.flush()
    _ensure_not_locked(db, email, ip, own=1)
    db.commit()
    user = repo.get_user_by_email(db, email)
    if user and user.is_active:
        ok = verify_password(password, user.hashed_password)
    else:
        verify_dummy(password)  # var olmayan hesapta da aynı bcrypt maliyeti
        ok = False
    if not user or not ok:
        # Kayıt yukarıda yazıldı (hesap var olsun olmasın: 429 hesabın varlığını sızdırmasın).
        # Eski kayıtlar prune_notifications ile silinir.
        raise BAD_LOGIN
    repo.clear_failures(db, email)
    db.commit()
    return user, issue_token(user)


def revoke_session(db: Session, token: str | None) -> None:
    """Çıkış: jetonun sahibinin `token_version` değeri artar; bu kullanıcının TÜM açık
    oturumları (başka cihazlar dahil) düşer. Geçersiz/süresi dolmuş jetonda sessizce geçilir."""
    payload = decode_access_token(token) if token else None
    uid = user_id_of(payload) if payload else None
    user = db.get(User, uid) if uid else None
    if user and payload and payload.get("tv", 0) == user.token_version:
        bump_token_version(user)
        db.commit()


def bump_token_version(user: User) -> None:
    user.token_version = User.token_version + 1  # type: ignore[assignment]


def _check_current_password(db: Session, user: User, password: str, ip: str | None) -> None:
    _ensure_not_locked(db, user.email, ip)
    if not verify_password(password, user.hashed_password):
        repo.record_attempt(db, user.email, False, ip)
        db.commit()
        raise AppError(403, "invalid_current_password", "Mevcut parola hatalı")


def change_password(db: Session, user: User, current: str, new: str, ip: str | None) -> None:
    """Mevcut parolayı ister; başarıda `token_version` artar (diğer oturumlar düşer)."""
    _check_current_password(db, user, current, ip)
    if verify_password(new, user.hashed_password):
        raise AppError(422, "same_password", "Yeni parola mevcut parolayla aynı olamaz")
    user.hashed_password = hash_password(new)
    bump_token_version(user)
    repo.invalidate_reset_tokens(db, user.id, utcnow())  # eski sıfırlama bağlantıları ölür (B5)
    repo.clear_failures(db, user.email)
    queue_email(
        db,
        user.email,
        "UniClubs: parolanız değiştirildi",
        "Hesabınızın parolası değiştirildi. Bunu siz yapmadıysanız parola sıfırlama "
        "bağlantısıyla hemen yeni parola belirleyin.",
    )
    db.commit()
    db.refresh(user)


RESET_COOLDOWN_SECONDS = 60


def _hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def request_password_reset(db: Session, email: str) -> None:
    """Hesap varlığını sızdırmaz: var olsun olmasın aynı sonuçla biter (router sabit yanıt döner).

    Tek kullanımlık, süreli jeton üretilir; yalnızca SHA-256 özeti saklanır. E-posta commit
    sonrası mailer ile gider (ADR-011). Aynı hesap için 60 sn içinde ikinci jeton üretilmez.
    """
    user = repo.get_user_by_email(db, email)
    if user and user.is_active:
        now = utcnow()
        if not repo.reset_requested_since(
            db, user.id, now - timedelta(seconds=RESET_COOLDOWN_SECONDS)
        ):
            s = get_settings()
            raw = secrets.token_urlsafe(32)
            repo.add_reset_token(
                db, user.id, _hash_token(raw), now + timedelta(minutes=s.PASSWORD_RESET_MINUTES)
            )
            link = f"{s.FRONTEND_URL.rstrip('/')}/reset-password?token={raw}"
            queue_email(
                db,
                user.email,
                "UniClubs: parola sıfırlama",
                f"Parolanızı sıfırlamak için bağlantıya tıklayın (geçerlilik: "
                f"{s.PASSWORD_RESET_MINUTES} dakika, tek kullanımlık):\n{link}\n\n"
                "Bu isteği siz yapmadıysanız bu iletiyi yok sayın.",
            )
    db.commit()


def confirm_password_reset(db: Session, raw_token: str, new_password: str) -> None:
    bad = AppError(400, "invalid_reset_token", "Bağlantı geçersiz veya süresi dolmuş")
    now = utcnow()
    row = repo.get_reset_token(db, _hash_token(raw_token))
    if not row or row.used_at is not None or row.expires_at < now:
        raise bad
    user = db.get(User, row.user_id)
    if not user or not user.is_active:
        raise bad
    if not repo.consume_reset_token(db, row.id, now):  # eşzamanlı ikinci kullanım
        db.rollback()
        raise bad
    user.hashed_password = hash_password(new_password)
    bump_token_version(user)
    repo.invalidate_reset_tokens(db, user.id, now)
    repo.clear_failures(db, user.email)
    queue_email(
        db,
        user.email,
        "UniClubs: parolanız sıfırlandı",
        "Parolanız sıfırlandı; açık oturumlarınız kapatıldı. Bunu siz yapmadıysanız yöneticiyle "
        "iletişime geçin.",
    )
    db.commit()


def update_profile(db: Session, user: User, data: ProfileUpdate, ip: str | None = None) -> bool:
    """M01: ad soyad, bölüm, fakülte, sınıf, e-posta ve öğrenci numarası düzenlenir.

    E-posta ve öğrenci numarası benzersizdir (FR-02); çakışmada 409 döner. E-posta DEĞİŞİMİ
    mevcut parolayı ister. Dönüş: e-posta değiştiyse True (diğer oturumlar düşer; çağıran yeni
    çerez yazar).
    """
    changes = {k: v for k, v in data.model_dump(exclude_unset=True).items() if v is not None}
    password = changes.pop("current_password", None)
    student = repo.get_student_by_user(db, user.id)
    email_changed = False
    if "email" in changes:
        email = changes.pop("email").lower()
        if email != user.email:
            if not password:
                raise AppError(
                    422, "current_password_required", "E-posta değişimi için mevcut parola gerekli"
                )
            _check_current_password(db, user, password, ip)
            if repo.email_taken(db, email, exclude_user_id=user.id):
                raise conflict("Bu e-posta zaten kayıtlı", "duplicate_email")
            user.email = email
            if student:
                student.email = email
            bump_token_version(user)
            repo.invalidate_reset_tokens(db, user.id, utcnow())  # eski adrese giden bağlantı (B5)
            email_changed = True
    if "student_id" in changes:
        sid = changes.pop("student_id").strip() or None
        if not student:
            raise AppError(409, "no_student_profile", "Bu hesapta öğrenci profili yok")
        if sid and repo.student_number_taken(db, sid, exclude_student_id=student.id):
            raise conflict("Bu öğrenci numarası zaten kayıtlı", "duplicate_student_id")
        student.student_id = sid
    name_changed = bool(
        student and "full_name" in changes and changes["full_name"] != student.full_name
    )
    if student:
        for k, v in changes.items():
            setattr(student, k, v)
    try:
        db.commit()
    except IntegrityError:  # eşzamanlı aynı değer: benzersizlik kısıtı son sözü söyler
        db.rollback()
        raise conflict("Bu e-posta veya öğrenci numarası zaten kayıtlı", "duplicate_user") from None
    if name_changed and student:  # eski adı taşıyan PDF'ler diskte beklemez (KVKK, D-020)
        from app.modules.certificates.service import purge_student_pdfs

        purge_student_pdfs(db, student.id)
    if email_changed:
        db.refresh(user)
    return email_changed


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
    from app.modules.registrations.service import release_all

    if user.role == "admin":  # son savunma: hiçbir yol yöneticiyi kapatıp sistemi kilitlemesin
        raise AppError(409, "admin_delete", "Sistem yöneticisi hesabı kapatılamaz")
    repo.lock_user(db, user.id, exclusive=True)  # eşzamanlı kayıt/yükseltme kapanan hesabı bulamaz
    anon = f"deleted-{user.id}@anon.invalid"
    st = repo.get_student_by_user(db, user.id)
    if st:
        from app.modules.certificates.service import purge_student_pdfs

        release_all(db, st)
        repo.drop_club_ties(db, st.id)
        purge_student_pdfs(db, st.id)
        st.full_name, st.student_id, st.email = "Silinmiş Kullanıcı", None, anon
        st.department, st.faculty, st.grade, st.year = "", "", None, None
        repo.clear_rating_comments(db, st.id)  # serbest metin kişisel veri içerebilir; puan kalır
    repo.anonymize_messages(db, user.id)
    repo.delete_notifications(db, user.id)
    user.email, user.is_active = anon, False
    user.hashed_password = hash_password(secrets.token_urlsafe(32))
    bump_token_version(user)
    repo.invalidate_reset_tokens(db, user.id, utcnow())
