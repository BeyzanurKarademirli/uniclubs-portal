"""Tek cihazdan çıkış: iptal edilen oturum kimlikleri (D-025).

Yeni tablo; mevcut veri değişmez. Geri almada süresi dolmamış iptaller KAYBEDİLMEZ, eski şemanın
karşılığına çevrilir: o kullanıcıların `token_version` değeri artırılır (iptal edilen oturum
yeniden açılmaz; bedeli, o kullanıcıların diğer cihazlarının da kapanmasıdır). Sonra tablo düşer.

Revision ID: 0011
Revises: 0010
"""

import sqlalchemy as sa
from alembic import op

from app.core.clock import utcnow
from app.core.database import utc_now

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "revoked_sessions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("sid", sa.String(64), nullable=False, unique=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(), nullable=False, server_default=utc_now()),
    )
    op.create_index("ix_revoked_sessions_user_id", "revoked_sessions", ["user_id"])
    op.create_index("ix_revoked_sessions_expires_at", "revoked_sessions", ["expires_at"])


def downgrade() -> None:
    op.get_bind().execute(
        sa.text(
            "UPDATE users SET token_version = token_version + 1 WHERE id IN "
            "(SELECT user_id FROM revoked_sessions WHERE expires_at > :now)"
        ),
        {"now": utcnow()},
    )
    op.drop_index("ix_revoked_sessions_expires_at", "revoked_sessions")
    op.drop_index("ix_revoked_sessions_user_id", "revoked_sessions")
    op.drop_table("revoked_sessions")
