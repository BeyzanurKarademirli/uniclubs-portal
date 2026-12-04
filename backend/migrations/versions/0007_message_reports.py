"""M13.2: mesaj şikâyetleri ve gizleme (ADR-013).

Revision ID: 0007
Revises: 0006
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # SQLite varsayılanlı NOT NULL sütunu doğrudan ekler; tablo yeniden kurulmaz.
    op.add_column(
        "messages",
        sa.Column("is_hidden", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_table(
        "message_reports",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "message_id",
            sa.Integer(),
            sa.ForeignKey("messages.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("reporter_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("reason", sa.String(300), nullable=False, server_default=""),
        sa.Column(
            "status",
            sa.Enum("open", "hidden", "dismissed", native_enum=False, name="message_report_status"),
            nullable=False,
            server_default="open",
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("resolved_at", sa.DateTime()),
        sa.Column("resolved_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.UniqueConstraint("message_id", "reporter_id", name="uq_message_reports_reporter"),
    )
    op.create_index("ix_message_reports_message_id", "message_reports", ["message_id"])
    op.create_index("ix_message_reports_status", "message_reports", ["status"])


def downgrade() -> None:
    op.drop_index("ix_message_reports_status", "message_reports")
    op.drop_index("ix_message_reports_message_id", "message_reports")
    op.drop_table("message_reports")
    if op.get_bind().dialect.name == "sqlite":
        # Tabloyu yeniden kurmak (batch) üst mesaj bağlarını boşaltabilir (bkz. 0005);
        # SQLite 3.35+ kısıtsız sütunu doğrudan düşürür.
        op.execute("ALTER TABLE messages DROP COLUMN is_hidden")
    else:
        op.drop_column("messages", "is_hidden")
