"""E-posta doğrulaması (D-023): users.email_verified_at, users.pending_email ve
email_verification_tokens.

Mevcut tüm kullanıcılar doğrulanmış sayılır (`email_verified_at = created_at`): yükseltme kimseyi
dışarıda bırakmaz, veri değişmez. Geri alma, doğrulama durumunu kaybettireceği için şu durumlarda
REDDEDİLİR: etkin ve doğrulanmamış hesap, bekleyen e-posta değişimi ya da kullanılmamış ve süresi
dolmamış doğrulama jetonu varsa (yeniden yükseltmede bu hesaplar sessizce "doğrulanmış" olurdu).
Kullanılmış/süresi dolmuş jetonlar tabloyla birlikte düşer.

Revision ID: 0010
Revises: 0009
"""

import sqlalchemy as sa
from alembic import op

from app.core.clock import utcnow
from app.core.database import utc_now

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("email_verified_at", sa.DateTime(), nullable=True))
    op.add_column("users", sa.Column("pending_email", sa.String(255), nullable=True))
    op.execute("UPDATE users SET email_verified_at = created_at WHERE email_verified_at IS NULL")
    op.create_table(
        "email_verification_tokens",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("used_at", sa.DateTime()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=utc_now()),
    )
    op.create_index(
        "ix_email_verification_tokens_user_id", "email_verification_tokens", ["user_id"]
    )


def downgrade_blockers(bind) -> list[str]:
    """Geri almanın kaybettireceği doğrulama durumu (env.py bunu HİÇBİR DDL'den önce de çağırır)."""
    checks = {
        "doğrulanmamış etkin hesap": (
            "SELECT COUNT(*) FROM users WHERE email_verified_at IS NULL AND is_active"
        ),
        "bekleyen e-posta değişimi": "SELECT COUNT(*) FROM users WHERE pending_email IS NOT NULL",
    }
    out = [f"{n} {label}" for label, sql in checks.items() if (n := bind.scalar(sa.text(sql)))]
    live = bind.scalar(
        sa.text(
            "SELECT COUNT(*) FROM email_verification_tokens "
            "WHERE used_at IS NULL AND expires_at > :now"
        ),
        {"now": utcnow()},
    )
    if live:
        out.append(f"{live} kullanılmamış doğrulama jetonu")
    return out


def downgrade() -> None:
    bind = op.get_bind()
    blockers = downgrade_blockers(bind)
    if blockers:
        raise RuntimeError(
            "0010 geri alınamaz, doğrulama durumu kaybolur: " + ", ".join(blockers) + ". "
            "Hesapların doğrulanmasını/jetonların dolmasını bekleyin ya da bu hesapları kapatın."
        )
    op.drop_index("ix_email_verification_tokens_user_id", "email_verification_tokens")
    op.drop_table("email_verification_tokens")
    if bind.dialect.name == "sqlite":
        # Tabloyu yeniden kurmak (batch) FK'leri bozabilir; SQLite 3.35+ sütunu doğrudan düşürür.
        op.execute("ALTER TABLE users DROP COLUMN pending_email")
        op.execute("ALTER TABLE users DROP COLUMN email_verified_at")
    else:
        op.drop_column("users", "pending_email")
        op.drop_column("users", "email_verified_at")
