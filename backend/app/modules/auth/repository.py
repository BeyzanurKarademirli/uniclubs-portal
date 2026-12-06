from datetime import datetime, timedelta

from sqlalchemy import ColumnElement, delete, func, select, update
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.database import count, rows_affected
from app.modules.auth.models import (
    EmailVerificationToken,
    LoginAttempt,
    PasswordResetToken,
    RevokedSession,
    Student,
    User,
)


def get_user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email.lower()))


def lock_user(db: Session, user_id: int, *, exclusive: bool = False) -> User | None:
    """Kullanıcı satırını kilitler (PostgreSQL: FOR UPDATE / FOR SHARE; SQLite'ta yazıcı kilidi
    zaten tektir). Kilit sırası HER YERDE: kullanıcı -> etkinlik (artan kimlik). Hesap kapatma
    `exclusive`, kayıt/bekleme `FOR SHARE` alır; böylece kapanan hesaba kayıt sızmaz."""
    stmt = (
        select(User)
        .where(User.id == user_id)
        .with_for_update(read=not exclusive)
        .execution_options(populate_existing=True)
    )
    return db.scalar(stmt)


def get_student_by_user(db: Session, user_id: int) -> Student | None:
    return db.scalar(select(Student).where(Student.user_id == user_id))


def email_taken(db: Session, email: str, exclude_user_id: int) -> bool:
    return bool(
        db.scalar(select(User.id).where(User.email == email.lower(), User.id != exclude_user_id))
        or db.scalar(
            select(Student.id).where(
                Student.email == email.lower(), Student.user_id != exclude_user_id
            )
        )
    )


def student_number_taken(db: Session, number: str, exclude_student_id: int) -> bool:
    return bool(
        db.scalar(
            select(Student.id).where(Student.student_id == number, Student.id != exclude_student_id)
        )
    )


def has_managed_club(db: Session, user_id: int) -> bool:
    from app.modules.clubs.models import Club

    return bool(db.scalar(select(Club.id).where(Club.manager_id == user_id)))


DELETED_SENDER_NAME = "Silinmiş Kullanıcı"
DELETED_MESSAGE_TEXT = "[Silinmiş kullanıcı mesajı]"


def _open_report_exists() -> ColumnElement[bool]:
    from app.modules.messages.models import Message, MessageReport

    return (
        select(MessageReport.id)
        .where(MessageReport.message_id == Message.id, MessageReport.status == "open")
        .exists()
    )


def anonymize_messages(db: Session, user_id: int) -> int:
    """Hesap kapanınca (D-022, KVKK) kullanıcının gönderdiği mesajlarda ad anonimleşir ve
    İÇERİK maskelenir, gönderen bağı kalkar.

    İstisna (ADR-013 / M13.2): AÇIK şikâyeti olan mesajın içeriği inceleme için korunur ve
    gönderen bağı (kapalı, adsız hesap) kalır; şikâyet sonuçlanınca bir sonraki saklama
    temizliği (`erase_closed_sender_messages`, günlük) içeriği maskeler."""
    from app.modules.messages.models import Message

    touched = rows_affected(
        db.execute(
            update(Message)
            .where(Message.sender_id == user_id)
            .values(sender_name=DELETED_SENDER_NAME)
            .execution_options(synchronize_session="fetch")
        )
    )
    db.execute(
        update(Message)
        .where(Message.sender_id == user_id, ~_open_report_exists())
        .values(content=DELETED_MESSAGE_TEXT, sender_id=None)
        .execution_options(synchronize_session="fetch")
    )
    return touched


def erase_closed_sender_messages(db: Session) -> int:
    """İnceleme için bekletilen (kapalı hesabın, açık şikâyeti kalmamış) mesajları maskeler."""
    from app.modules.messages.models import Message

    closed = select(User.id).where(User.is_active.is_(False))
    return rows_affected(
        db.execute(
            update(Message)
            .where(Message.sender_id.in_(closed), ~_open_report_exists())
            .values(content=DELETED_MESSAGE_TEXT, sender_name=DELETED_SENDER_NAME, sender_id=None)
            .execution_options(synchronize_session=False)
        )
    )


def clear_rating_comments(db: Session, student_id: int) -> None:
    from app.modules.events.models import EventRating

    db.query(EventRating).filter(EventRating.student_id == student_id).update({"comment": ""})


def delete_notifications(db: Session, user_id: int) -> None:
    from app.modules.notifications.models import Notification

    db.query(Notification).filter(Notification.user_id == user_id).delete()


def lock_login_attempts(db: Session, email: str) -> None:
    """E-posta başına sayma+yazma sırasını serileştirir (D-021). PostgreSQL: işlem düzeyinde
    advisory kilit; SQLite'ta yazıcı kilidi zaten tektir."""
    if db.get_bind().dialect.name == "postgresql":
        db.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"login:{email.lower()}"))))


def record_attempt(db: Session, email: str, success: bool, ip: str | None = None) -> None:
    db.add(LoginAttempt(email=email.lower(), success=success, ip_address=ip))


def recent_failures(
    db: Session, email: str, minutes: int, ip: str | None = None, any_ip: bool = False
) -> int:
    """Son `minutes` dakikadaki başarısız deneme sayısı: e-posta + IP çifti (varsayılan) ya da
    IP'ye bakmadan e-posta başına (`any_ip=True`, dağıtık deneme eşiği)."""
    since = utcnow() - timedelta(minutes=minutes)
    stmt = (
        select(func.count())
        .select_from(LoginAttempt)
        .where(
            LoginAttempt.email == email.lower(),
            LoginAttempt.success.is_(False),
            LoginAttempt.attempted_at >= since,
        )
    )
    if not any_ip:
        stmt = stmt.where(LoginAttempt.ip_address == ip)  # ip None → IS NULL
    return count(db, stmt)


def clear_failures(db: Session, email: str) -> None:
    db.query(LoginAttempt).filter(LoginAttempt.email == email.lower()).delete()


def prune_login_attempts(db: Session, older_than: datetime) -> int:
    return rows_affected(
        db.execute(delete(LoginAttempt).where(LoginAttempt.attempted_at < older_than))
    )


# ---------- parola sıfırlama ----------
def reset_requested_since(db: Session, user_id: int, since: datetime) -> bool:
    return bool(
        db.scalar(
            select(PasswordResetToken.id).where(
                PasswordResetToken.user_id == user_id, PasswordResetToken.created_at >= since
            )
        )
    )


def add_reset_token(db: Session, user_id: int, token_hash: str, expires_at: datetime) -> None:
    db.add(PasswordResetToken(user_id=user_id, token_hash=token_hash, expires_at=expires_at))


def get_reset_token(db: Session, token_hash: str) -> PasswordResetToken | None:
    return db.scalar(select(PasswordResetToken).where(PasswordResetToken.token_hash == token_hash))


def consume_reset_token(db: Session, token_id: int, now: datetime) -> bool:
    """Tek kullanım: yalnızca henüz kullanılmamış jeton tüketilir (eşzamanlı çift kullanım yok)."""
    r = db.execute(
        update(PasswordResetToken)
        .where(PasswordResetToken.id == token_id, PasswordResetToken.used_at.is_(None))
        .values(used_at=now)
    )
    return rows_affected(r) == 1


def invalidate_reset_tokens(db: Session, user_id: int, now: datetime) -> None:
    db.execute(
        update(PasswordResetToken)
        .where(PasswordResetToken.user_id == user_id, PasswordResetToken.used_at.is_(None))
        .values(used_at=now)
    )


def purge_reset_tokens(db: Session, older_than: datetime) -> int:
    return rows_affected(
        db.execute(delete(PasswordResetToken).where(PasswordResetToken.expires_at < older_than))
    )


# ---------- oturum iptali (D-025) ----------
def revoke_session_id(db: Session, user_id: int, sid: str, expires_at: datetime) -> None:
    """Oturumu iptal listesine ekler; aynı oturumun eşzamanlı ikinci çıkışı sessizce geçer."""
    values = {"sid": sid, "user_id": user_id, "expires_at": expires_at, "revoked_at": utcnow()}
    if db.get_bind().dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert as pg_insert

        db.execute(pg_insert(RevokedSession).values(**values).on_conflict_do_nothing())
    else:
        from sqlalchemy.dialects.sqlite import insert as sqlite_insert

        db.execute(sqlite_insert(RevokedSession).values(**values).on_conflict_do_nothing())


def purge_revoked_sessions(db: Session, now: datetime) -> int:
    return rows_affected(db.execute(delete(RevokedSession).where(RevokedSession.expires_at < now)))


# ---------- e-posta doğrulama (D-023) ----------
def verification_requested_since(db: Session, user_id: int, since: datetime) -> bool:
    return bool(
        db.scalar(
            select(EmailVerificationToken.id).where(
                EmailVerificationToken.user_id == user_id,
                EmailVerificationToken.created_at >= since,
            )
        )
    )


def add_verification_token(
    db: Session, user_id: int, token_hash: str, email: str, expires_at: datetime
) -> None:
    db.add(
        EmailVerificationToken(
            user_id=user_id, token_hash=token_hash, email=email, expires_at=expires_at
        )
    )


def get_verification_token(db: Session, token_hash: str) -> EmailVerificationToken | None:
    return db.scalar(
        select(EmailVerificationToken).where(EmailVerificationToken.token_hash == token_hash)
    )


def consume_verification_token(db: Session, token_id: int, now: datetime) -> bool:
    """Tek kullanım: yalnızca henüz kullanılmamış jeton tüketilir (eşzamanlı çift kullanım yok)."""
    r = db.execute(
        update(EmailVerificationToken)
        .where(EmailVerificationToken.id == token_id, EmailVerificationToken.used_at.is_(None))
        .values(used_at=now)
    )
    return rows_affected(r) == 1


def invalidate_verification_tokens(db: Session, user_id: int, now: datetime) -> None:
    db.execute(
        update(EmailVerificationToken)
        .where(EmailVerificationToken.user_id == user_id, EmailVerificationToken.used_at.is_(None))
        .values(used_at=now)
    )


def purge_verification_tokens(db: Session, older_than: datetime) -> int:
    return rows_affected(
        db.execute(
            delete(EmailVerificationToken).where(EmailVerificationToken.expires_at < older_than)
        )
    )


def clear_stale_pending_emails(db: Session, now: datetime) -> int:
    """Onay bağlantısı kalmamış (kullanılmış/süresi dolmuş) bekleyen e-posta değişimleri düşer."""
    live = (
        select(EmailVerificationToken.id)
        .where(
            EmailVerificationToken.user_id == User.id,
            EmailVerificationToken.email == User.pending_email,
            EmailVerificationToken.used_at.is_(None),
            EmailVerificationToken.expires_at > now,
        )
        .exists()
    )
    return rows_affected(
        db.execute(
            update(User)
            .where(User.pending_email.is_not(None), ~live)
            .values(pending_email=None)
            .execution_options(synchronize_session=False)
        )
    )


def stale_unverified_user_ids(db: Session, created_before: datetime) -> list[int]:
    """Temizlik ADAYLARI: süresinde doğrulanmamış etkin öğrenci hesapları. Kesin karar burada
    değil, silme ifadesinin kendisindedir (`delete_unused_unverified_user`): aday listesi alındıktan
    sonra doğrulanan ya da veri üreten hesap silinmez (R4-X-002)."""
    return list(
        db.scalars(
            select(User.id)
            .where(
                User.email_verified_at.is_(None),
                User.is_active.is_(True),
                User.role == "student",
                User.created_at < created_before,
            )
            .order_by(User.id)
        )
    )


# Doğrulanmamış hesap silinirken CASCADE ile gitmesine izin verilen tablolar: hesabın kendisi
# (profil, tercih, bildirim) ve süresi dolmuş jetonlar. Başka HER tablo (kayıt, bekleme, yoklama,
# sertifika, puan, rozet, üyelik, başvuru, ekip, mesaj, şikâyet, audit, oturum iptali, toplantı
# notu, kulüp yöneticiliği; ileride eklenecekler dahil) silmeyi ENGELLER (R4-X-001).
PURGE_CASCADE_TABLES = frozenset(
    {
        "students",
        "notification_preferences",
        "notifications",
        "email_verification_tokens",
        "password_reset_tokens",
    }
)


def _unused_account_conditions(now: datetime) -> list[ColumnElement[bool]]:
    """Hiç kullanılmamış doğrulanmamış hesap: kullanıcıya ya da öğrenci profiline bağlı hiçbir
    iş verisi yok, canlı doğrulama/sıfırlama bağlantısı yok, audit'te hedef değil.

    Bağlı tablolar meta veriden (yabancı anahtarlardan) bulunur: yeni bir tablo eklendiğinde
    varsayılan davranış "silme" değil "koru"dur."""
    from app.core.database import Base
    from app.modules.audit.models import AuditLog

    students = Student.__table__
    conds: list[ColumnElement[bool]] = [
        User.email_verified_at.is_(None),
        User.is_active.is_(True),
        User.role == "student",
        User.pending_email.is_(None),
    ]
    for table in Base.metadata.sorted_tables:
        if table.name in PURGE_CASCADE_TABLES:
            continue
        for fk in table.foreign_keys:
            parent = fk.column.table.name
            if parent == "users":
                conds.append(~select(fk.parent).where(fk.parent == User.id).exists())
            elif parent == "students":
                conds.append(
                    ~select(fk.parent)
                    .where(fk.parent == students.c.id, students.c.user_id == User.id)
                    .exists()
                )
    for token in (EmailVerificationToken, PasswordResetToken):
        conds.append(
            ~select(token.id)
            .where(token.user_id == User.id, token.used_at.is_(None), token.expires_at > now)
            .exists()
        )
    conds.append(
        ~select(AuditLog.id)
        .where(AuditLog.target_type == "user", AuditLog.target_id == User.id)
        .exists()
    )
    conds.append(
        ~select(AuditLog.id)
        .where(
            AuditLog.target_type == "student",
            AuditLog.target_id == students.c.id,
            students.c.user_id == User.id,
        )
        .exists()
    )
    return conds


def delete_unused_unverified_user(
    db: Session, user_id: int, created_before: datetime, now: datetime
) -> bool:
    """Hiç kullanılmamış doğrulanmamış hesabı siler; koşullar SİLME ANINDA yeniden denetlenir
    (R4-X-002, TOCTOU yok). Commit etmez; False dönerse çağıran geri almalıdır.

    PostgreSQL: satır koşullarla birlikte `FOR UPDATE SKIP LOCKED` ile kilitlenir; kayıt, mesaj,
    doğrulama ve kapanış yolları kullanıcı satırını kilitlediği için eşzamanlı işlem ya beklenir
    ya da hesap atlanır. DELETE koşulları yeni anlık görüntüyle bir kez daha denetler.
    SQLite: ilk yazma veritabanı yazıcı kilidini alır; koşullu DELETE tek ifadedir.

    Savunma (R4-X-003): koşullar mesajı olan hesabı zaten dışarıda bırakır; yine de silmeden önce
    hesap kapatmadaki anonimleştirme yolu çalıştırılır ve bir mesaja bile dokunursa silme YAPILMAZ
    (False; çağıranın geri alması anonimleştirmeyi de geri alır). Böylece adı/içeriği açık mesaj
    bırakan bir silme hiçbir koşulda olmaz."""
    conds = [
        User.id == user_id,
        User.created_at < created_before,
        *_unused_account_conditions(now),
    ]
    if db.get_bind().dialect.name == "postgresql":
        locked = db.scalar(select(User.id).where(*conds).with_for_update(skip_locked=True))
        if locked is None:
            return False
    if anonymize_messages(db, user_id):
        return False
    r = db.execute(delete(User).where(*conds).execution_options(synchronize_session=False))
    return rows_affected(r) == 1


def lock_account_scope(db: Session, email: str) -> None:
    """Bir e-posta adresine ait hesap işlemlerini (doğrulama/sıfırlama jetonu, hesap
    bilgilendirmesi, kayıt) serileştirir; hesap henüz yoksa da çalışır (R4-X-007).

    PostgreSQL: işlem düzeyinde advisory kilit. SQLite: işlemin İLK ifadesi bir yazma olmalı
    (yazıcı kilidi işlem sonuna kadar tutulur); bu yüzden çağıran bunu ilk iş olarak yapar."""
    key = email.lower()
    if db.get_bind().dialect.name == "postgresql":
        db.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"account:{key}"))))
    else:
        db.execute(
            update(User)
            .where(User.email == key)
            .values(token_version=User.token_version)
            .execution_options(synchronize_session=False)
        )


def lock_user_for_write(db: Session, user_id: int) -> None:
    """Kullanıcı satırına yazma kilidi (PostgreSQL FOR UPDATE; SQLite'ta yazıcı kilidi)."""
    if db.get_bind().dialect.name == "postgresql":
        db.execute(select(User.id).where(User.id == user_id).with_for_update())
    else:
        db.execute(
            update(User)
            .where(User.id == user_id)
            .values(token_version=User.token_version)
            .execution_options(synchronize_session=False)
        )


def drop_club_ties(db: Session, student_id: int) -> None:
    """Hesap kapanınca kulüp üyelikleri, çekirdek ekip başvuruları ve ekip istekleri silinir;
    sahibi olduğu açık ekip ilanları kapanır."""
    from app.modules.clubs.models import CoreTeamApplication, MembershipRequest
    from app.modules.teams.models import ProjectTeam, TeamJoinRequest

    db.execute(delete(MembershipRequest).where(MembershipRequest.student_id == student_id))
    db.execute(delete(CoreTeamApplication).where(CoreTeamApplication.student_id == student_id))
    db.execute(
        delete(TeamJoinRequest).where(
            TeamJoinRequest.student_id == student_id, TeamJoinRequest.status == "pending"
        )
    )
    db.execute(
        update(ProjectTeam)
        .where(ProjectTeam.owner_id == student_id, ProjectTeam.status == "open")
        .values(status="closed")
    )
