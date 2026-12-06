"""Kalıcı e-posta giden kutusu (D-027, ADR-016).

Yeni tablo; mevcut veri değişmez. Geri alma, henüz gönderilmemiş (pending/sending) posta varsa
REDDEDİLİR (posta kaybolmasın): önce `python -m cli.send_emails` ile gönderin. Gönderilmiş ve
kalıcı başarısız kayıtların gövdesi zaten boştur; geri almada bunlar tabloyla birlikte düşer.

Revision ID: 0009
Revises: 0008
"""

import sqlalchemy as sa
from alembic import op

from app.core.database import utc_now

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "email_outbox",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("to_addr", sa.String(255), nullable=False),
        sa.Column("subject", sa.String(300), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "pending",
                "sending",
                "sent",
                "failed",
                native_enum=False,
                name="email_outbox_status",
            ),
            nullable=False,
            server_default="pending",
        ),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("next_attempt_at", sa.DateTime(), nullable=False, server_default=utc_now()),
        sa.Column("claimed_by", sa.String(32)),
        sa.Column("lease_until", sa.DateTime()),
        sa.Column("last_error", sa.String(300)),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=utc_now()),
        sa.Column("finished_at", sa.DateTime()),
    )
    op.create_index("ix_email_outbox_due", "email_outbox", ["status", "next_attempt_at"])
    op.create_index("ix_email_outbox_to_addr", "email_outbox", ["to_addr"])
    op.create_index("ix_email_outbox_finished_at", "email_outbox", ["finished_at"])


def downgrade_blockers(bind) -> list[str]:
    """Geri almanın kaybettireceği veri (env.py bunu HİÇBİR DDL'den önce de çağırır)."""
    unsent = bind.scalar(
        sa.text("SELECT COUNT(*) FROM email_outbox WHERE status IN ('pending', 'sending')")
    )
    if not unsent:
        return []
    return [
        f"email_outbox içinde gönderilmemiş {unsent} posta/iş var; geri alma bunları "
        "kaybettirir. Önce `python -m cli.send_emails` çalıştırın"
    ]


def downgrade() -> None:
    blockers = downgrade_blockers(op.get_bind())
    if blockers:
        raise RuntimeError("0009 geri alınamaz: " + "; ".join(blockers) + ".")
    op.drop_index("ix_email_outbox_finished_at", "email_outbox")
    op.drop_index("ix_email_outbox_to_addr", "email_outbox")
    op.drop_index("ix_email_outbox_due", "email_outbox")
    op.drop_table("email_outbox")
