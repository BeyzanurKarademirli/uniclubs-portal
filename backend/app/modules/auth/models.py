from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.clock import utcnow
from app.core.database import Base, utc_now

ROLES = ("student", "club_manager", "admin")


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    hashed_password: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), default="student")
    is_active: Mapped[bool] = mapped_column(default=True)
    # Jeton iptali: çıkış, parola değişimi/sıfırlama, hesap kapatmada artar; JWT `tv` ile eşleşir
    token_version: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, server_default=utc_now())
    # E-posta doğrulaması (D-023): kayıt dışındaki yollar (admin, seed, CLI, kulüp yöneticisi,
    # ham SQL; R4-X-012: veritabanı varsayılanı, migration 0012) hesabı doğrulanmış açar.
    # `EMAIL_VERIFICATION_REQUIRED` açıkken kayıt NULL yazar; doğrulanmamış hesap giriş yapamaz.
    email_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime, default=utcnow, server_default=utc_now()
    )
    # Doğrulama açıkken profilde istenen yeni adres; bağlantı onaylanana kadar `email` değişmez.
    pending_email: Mapped[str | None] = mapped_column(String(255))

    student: Mapped["Student | None"] = relationship(back_populates="user", uselist=False)


class Student(Base):
    __tablename__ = "students"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    full_name: Mapped[str] = mapped_column(String(150))
    student_id: Mapped[str | None] = mapped_column(String(30), unique=True)
    department: Mapped[str] = mapped_column(String(100), default="General")
    faculty: Mapped[str] = mapped_column(String(100), default="")
    grade: Mapped[int | None] = mapped_column(Integer)
    email: Mapped[str] = mapped_column(String(255), unique=True)
    year: Mapped[int | None] = mapped_column(Integer)

    user: Mapped[User] = relationship(back_populates="student")


class LoginAttempt(Base):
    """Brute-force koruması (FR-47): başarısız girişler. Kilit e-posta + IP çiftine bağlıdır;
    24 saatten eski kayıtlar `cli.prune_notifications` ile silinir."""

    __tablename__ = "login_attempts"
    __table_args__ = (Index("ix_login_email_ip", "email", "ip_address"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), index=True)
    attempted_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, server_default=utc_now(), index=True
    )
    success: Mapped[bool] = mapped_column(default=False)
    ip_address: Mapped[str | None] = mapped_column(String(64))


class PasswordResetToken(Base):
    """Tek kullanımlık, süreli parola sıfırlama jetonu; yalnızca SHA-256 özeti saklanır."""

    __tablename__ = "password_reset_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, server_default=utc_now())


class EmailVerificationToken(Base):
    """E-posta doğrulama jetonu (D-023): parola sıfırlama jetonuyla aynı özellikler (secrets,
    yalnız SHA-256 özeti, tek kullanım, süre). `email`, jetonun doğruladığı adrestir (kayıtta
    hesabın adresi, profil değişiminde `pending_email`)."""

    __tablename__ = "email_verification_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    email: Mapped[str] = mapped_column(String(255))
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, server_default=utc_now())


class RevokedSession(Base):
    """Tek cihazdan çıkış (D-025): iptal edilen oturum kimlikleri (JWT `sid`). Oturumun en uzun
    ömrü (`expires_at` = ilk giriş + SESSION_MAX_HOURS) dolana kadar tutulur, sonra prune siler.
    Tüm cihazlardan çıkış ayrıca `users.token_version` ile yapılır."""

    __tablename__ = "revoked_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    sid: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    revoked_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, server_default=utc_now())
