import hashlib
import logging
import secrets
from datetime import UTC, datetime, timedelta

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
    new_session_id,
    session_end,
    verify_dummy,
    verify_password,
)
from app.modules.auth import repository as repo
from app.modules.auth.models import Student, User
from app.modules.auth.schemas import ProfileUpdate, RegisterIn
from app.modules.notifications.models import NotificationPreference
from app.modules.notifications.service import queue_email, recently_mailed

log = logging.getLogger("uniclubs.auth")

BAD_LOGIN = AppError(401, "invalid_credentials", "E-posta veya parola hatalı")
# Doğrulama açıkken kayıt yanıtı her durumda bu metindir (hesap varlığı sızmaz, D-023)
REGISTER_ACCEPTED = (
    "Kayıt isteğiniz alındı. Bu adres için yeni bir hesap açıldıysa doğrulama bağlantısı "
    "e-postayla gönderildi; bağlantıyı açarak hesabınızı etkinleştirin."
)
VERIFY_COOLDOWN_SECONDS = 60
ACCOUNT_NOTICE_COOLDOWN = timedelta(minutes=15)


def verification_required() -> bool:
    return get_settings().EMAIL_VERIFICATION_REQUIRED


def _frontend(path: str) -> str:
    return f"{get_settings().FRONTEND_URL.rstrip('/')}{path}"


def mask_email(email: str) -> str:
    """Bilgilendirme postalarında adresin tamamı yazılmaz: a***@alan.edu."""
    local, _, domain = email.partition("@")
    return f"{local[:1]}***@{domain}"


def _new_user(data: RegisterIn, email: str, hashed: str) -> User:
    """Sütun varsayılanı hesabı doğrulanmış açar; doğrulama gerekiyorsa çağıran flush sonrası
    `email_verified_at = None` yazar (ORM, varsayılanlı sütunda None'ı "değer yok" sayar)."""
    user = User(email=email, hashed_password=hashed, role="student")
    user.student = Student(
        full_name=data.full_name,
        student_id=data.student_id,
        department=data.department or "General",
        faculty=data.faculty,
        email=email,
    )
    return user


def register(db: Session, data: RegisterIn) -> User | None:
    """Kayıt (M01). Doğrulama kapalıysa hesap hemen açılır (201, çakışmada 409 `duplicate_user`;
    ön yüz sözleşmesi aynı). Açıksa `None` döner: router her durumda aynı 202 yanıtını verir."""
    if verification_required():
        _register_with_verification(db, data)
        return None
    email = data.email.lower()
    user = _new_user(data, email, hash_password(data.password))
    db.add(user)
    try:
        db.flush()
        db.add(NotificationPreference(user_id=user.id))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise conflict("Bu e-posta veya öğrenci numarası zaten kayıtlı", "duplicate_user") from None
    return user


def _notice_once(db: Session, to: str, subject: str, body: str) -> None:
    """Hesap bilgilendirme postası; aynı adrese 15 dk'da bir (kayıt formuyla posta bombası yok)."""
    if not recently_mailed(db, to, "account_notice", ACCOUNT_NOTICE_COOLDOWN):
        queue_email(db, to, subject, body, kind="account_notice")


def _notify_existing_account(db: Session, email: str) -> None:
    _notice_once(
        db,
        email,
        "UniClubs: bu adresle kayıt denemesi",
        "Bu e-posta adresiyle UniClubs'a yeni bir kayıt denemesi yapıldı, ancak bu adresle "
        "kayıtlı bir hesap zaten var; hesabınızda hiçbir değişiklik yapılmadı.\n\n"
        f"Giriş yapmak için: {_frontend('/login')}\n"
        f"Parolanızı unuttuysanız: {_frontend('/forgot-password')}\n\n"
        "Bu denemeyi siz yapmadıysanız bu iletiyi yok sayabilirsiniz.",
    )


def _register_with_verification(db: Session, data: RegisterIn) -> None:
    """Her dal aynı bcrypt maliyetini öder ve aynı yanıtla biter; hesap varsa sahibine
    bilgilendirme, yeni hesaba tek kullanımlık doğrulama bağlantısı gider (commit sonrası)."""
    email = data.email.lower()
    hashed = hash_password(data.password)  # var olan adreste de aynı süre
    if repo.email_taken(db, email, exclude_user_id=0):
        _notify_existing_account(db, email)
        db.commit()
        return
    if data.student_id and repo.student_number_taken(db, data.student_id, exclude_student_id=0):
        _notice_once(
            db,
            email,
            "UniClubs: kayıt tamamlanamadı",
            "Kayıt formunda yazdığınız öğrenci numarası başka bir hesapta kayıtlı olduğu için "
            "hesap açılmadı. Öğrenci numarasını boş bırakarak yeniden kayıt olabilir, numarayı "
            "sonra profilinizden ekleyebilir ya da sistem yöneticisine başvurabilirsiniz.",
        )
        db.commit()
        return
    user = _new_user(data, email, hashed)
    db.add(user)
    try:
        db.flush()
        user.email_verified_at = None
        db.add(NotificationPreference(user_id=user.id))
        _issue_verification(db, user, email)
        db.commit()
    except IntegrityError:  # eşzamanlı aynı adres/numara: var olan hesap gibi davran
        db.rollback()
        _notify_existing_account(db, email)
        db.commit()


def _issue_verification(db: Session, user: User, email: str) -> None:
    """Tek kullanımlık, süreli doğrulama jetonu (yalnız SHA-256 özeti saklanır). Kullanıcının
    önceki doğrulama bağlantıları geçersizleşir; posta commit sonrası gider (ADR-011/016)."""
    s = get_settings()
    now = utcnow()
    raw = secrets.token_urlsafe(32)
    repo.invalidate_verification_tokens(db, user.id, now)
    repo.add_verification_token(
        db, user.id, _hash_token(raw), email, now + timedelta(minutes=s.EMAIL_VERIFICATION_MINUTES)
    )
    hours = max(1, s.EMAIL_VERIFICATION_MINUTES // 60)
    queue_email(
        db,
        email,
        "UniClubs: e-posta adresinizi doğrulayın",
        "UniClubs hesabınız için bu e-posta adresini doğrulamak üzere bağlantıyı açın "
        f"(geçerlilik: {hours} saat, tek kullanımlık):\n{_frontend(f'/verify-email?token={raw}')}"
        "\n\nBu isteği siz yapmadıysanız bağlantıyı AÇMAYIN ve bu iletiyi yok sayın.",
        kind="verify_email",
    )


def request_verification_resend(db: Session, email: str) -> None:
    """Yeniden gönder: hesap varlığını sızdırmaz (router sabit 202 döner). Yalnız etkin ve
    doğrulanmamış hesaba, 60 sn'de en çok bir kez yeni bağlantı gider."""
    user = repo.get_user_by_email(db, email)
    if user and user.is_active and user.email_verified_at is None and verification_required():
        since = utcnow() - timedelta(seconds=VERIFY_COOLDOWN_SECONDS)
        if not repo.verification_requested_since(db, user.id, since):
            _issue_verification(db, user, user.email)
    db.commit()


def confirm_email_verification(db: Session, raw_token: str) -> None:
    """Bağlantıdaki jetonu tüketir. Jetonun adresi hesabın adresiyse hesap doğrulanır; bekleyen
    yeni adresse e-posta değişir (tüm oturumlar düşer, eski adrese bilgi gider)."""
    bad = AppError(
        400, "invalid_verification_token", "Doğrulama bağlantısı geçersiz veya süresi dolmuş"
    )
    now = utcnow()
    row = repo.get_verification_token(db, _hash_token(raw_token))
    if not row or row.used_at is not None or row.expires_at < now:
        raise bad
    user = repo.lock_user(db, row.user_id, exclusive=True)  # profil/kapanışla serileşir
    if not user or not user.is_active:
        db.rollback()
        raise bad
    if not repo.consume_verification_token(db, row.id, now):  # eşzamanlı ikinci kullanım
        db.rollback()
        raise bad
    if row.email == user.email:
        if user.email_verified_at is None:
            user.email_verified_at = now
        db.commit()
        return
    if row.email != user.pending_email:  # değişim iptal edildi ya da yenisi istendi
        db.rollback()
        raise bad
    if repo.email_taken(db, row.email, exclude_user_id=user.id):
        user.pending_email = None  # adres bu arada başka hesaba geçti: değişim düşer
        db.commit()
        raise conflict("Bu e-posta zaten kayıtlı", "duplicate_email")
    old = user.email
    _apply_email(db, user, row.email)
    user.email_verified_at = now
    queue_email(
        db,
        old,
        "UniClubs: e-posta adresiniz değiştirildi",
        f"Hesabınızın e-posta adresi {mask_email(row.email)} olarak değiştirildi ve açık "
        "oturumlarınız kapatıldı. Bunu siz yapmadıysanız hemen sistem yöneticisine başvurun.",
    )
    try:
        db.commit()
    except IntegrityError:  # eşzamanlı kayıt aynı adresi aldı
        db.rollback()
        raise conflict("Bu e-posta zaten kayıtlı", "duplicate_email") from None


def _apply_email(db: Session, user: User, email: str) -> None:
    """E-posta değişimini uygular: tüm oturumlar düşer, eski adrese giden bağlantılar ölür."""
    user.email = email
    user.pending_email = None
    student = repo.get_student_by_user(db, user.id)
    if student:
        student.email = email
    bump_token_version(user)
    now = utcnow()
    repo.invalidate_reset_tokens(db, user.id, now)  # eski adrese giden bağlantı (B5)
    repo.invalidate_verification_tokens(db, user.id, now)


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
    """Yeni oturum (cihaz) jetonu: her girişte yeni `sid`."""
    return create_access_token(
        user.id,
        user.role,
        token_version=user.token_version,
        orig_iat=orig_iat,
        sid=new_session_id(),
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
    if user.email_verified_at is None and verification_required():
        # Yalnız doğru parolayı bilen öğrenir (yanlış parolada yine 401): varlık sızmaz.
        raise AppError(
            403,
            "email_not_verified",
            "E-posta adresiniz doğrulanmadı. Gelen kutunuzdaki bağlantıyı açın ya da yeni "
            "bağlantı isteyin",
        )
    return user, issue_token(user)


def revoke_session(db: Session, token: str | None) -> None:
    """Bu cihazdan çıkış (D-025): jetonun oturum kimliği (`sid`) oturumun mutlak ömrü dolana
    kadar iptal listesine yazılır; kullanıcının diğer cihazları açık kalır.

    Geçiş: `sid` taşımayan eski jetonda tek oturumu ayırt etmek mümkün olmadığından eski
    davranış uygulanır (`token_version` artar, tüm oturumlar düşer). Geçersiz/süresi dolmuş
    ya da zaten iptal edilmiş jetonda sessizce geçilir."""
    payload = decode_access_token(token) if token else None
    uid = user_id_of(payload) if payload else None
    user = db.get(User, uid) if uid else None
    if not (user and payload and payload.get("tv", 0) == user.token_version):
        return
    sid = payload.get("sid")
    if sid is None:
        bump_token_version(user)
    elif isinstance(sid, str) and 0 < len(sid) <= 64:
        expires = datetime.fromtimestamp(session_end(payload), UTC).replace(tzinfo=None)
        repo.revoke_session_id(db, user.id, sid, expires)
    db.commit()


def logout_everywhere(db: Session, user: User) -> None:
    """Tüm cihazlardan çıkış: `token_version` artar, kullanıcının bütün jetonları düşer."""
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
                kind="password_reset",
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
    if user.email_verified_at is None:
        # Bağlantı bu adrese gitti: adres sahipliği kanıtlandı. Başkasının adresiyle açılmış
        # doğrulanmamış hesap da böylece gerçek sahibinin parolasına geçer (ön-ele geçirme).
        user.email_verified_at = now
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
    mevcut parolayı ister. Doğrulama açıkken yeni adres `pending_email` olur ve bağlantı
    onaylanınca uygulanır (o ana kadar eski adres ve oturumlar geçerli). Mevcut adres yeniden
    gönderilirse bekleyen değişim iptal edilir. Dönüş: e-posta ŞİMDİ değiştiyse True (diğer
    oturumlar düşer; çağıran yeni çerez yazar).
    """
    changes = {k: v for k, v in data.model_dump(exclude_unset=True).items() if v is not None}
    password = changes.pop("current_password", None)
    student = repo.get_student_by_user(db, user.id)
    email_changed = False
    if "email" in changes:
        email = changes.pop("email").lower()
        if email == user.email:
            if user.pending_email:  # bekleyen değişim iptal
                user.pending_email = None
                repo.invalidate_verification_tokens(db, user.id, utcnow())
        else:
            if not password:
                raise AppError(
                    422, "current_password_required", "E-posta değişimi için mevcut parola gerekli"
                )
            _check_current_password(db, user, password, ip)
            if repo.email_taken(db, email, exclude_user_id=user.id):
                raise conflict("Bu e-posta zaten kayıtlı", "duplicate_email")
            if verification_required():
                user.pending_email = email
                _issue_verification(db, user, email)
                queue_email(
                    db,
                    user.email,
                    "UniClubs: e-posta değişikliği istendi",
                    f"Hesabınızın e-posta adresini {mask_email(email)} olarak değiştirme isteği "
                    "alındı. Yeni adres onaylanana kadar mevcut adresiniz geçerli kalır. Bunu siz "
                    "yapmadıysanız parolanızı hemen değiştirin.",
                )
            else:
                _apply_email(db, user, email)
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
        st.full_name, st.student_id, st.email = repo.DELETED_SENDER_NAME, None, anon
        st.department, st.faculty, st.grade, st.year = "", "", None, None
        repo.clear_rating_comments(db, st.id)  # serbest metin kişisel veri içerebilir; puan kalır
    repo.anonymize_messages(db, user.id)  # içerik de maskelenir; açık şikâyetteki korunur
    repo.delete_notifications(db, user.id)
    user.email, user.is_active, user.pending_email = anon, False, None
    user.hashed_password = hash_password(secrets.token_urlsafe(32))
    bump_token_version(user)
    repo.invalidate_reset_tokens(db, user.id, utcnow())
    repo.invalidate_verification_tokens(db, user.id, utcnow())


def purge_unverified_accounts(db: Session, now: datetime) -> int:
    """`UNVERIFIED_ACCOUNT_DAYS` içinde doğrulanmamış kayıtlar kalıcı silinir (KVKK: hiç
    kullanılmamış kişisel veri tutulmaz; başkasının adresini işgal eden kayıt da düşer).
    Bu hesaplar giriş yapamadığı için iş verisi yoktur; beklenmeyen bir bağ varsa satır atlanır."""
    cutoff = now - timedelta(days=get_settings().UNVERIFIED_ACCOUNT_DAYS)
    removed = 0
    for uid in repo.stale_unverified_user_ids(db, cutoff):
        try:
            with db.begin_nested():
                repo.delete_user_row(db, uid)
            removed += 1
        except IntegrityError:
            log.warning("Doğrulanmamış hesap silinemedi (bağlı kayıt var): user=%s", uid)
    return removed
