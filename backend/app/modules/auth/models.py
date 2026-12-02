from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.clock import utcnow
from app.core.database import Base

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
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, server_default=func.now()
    )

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
        DateTime, default=utcnow, server_default=func.now(), index=True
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
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, server_default=func.now()
    )
