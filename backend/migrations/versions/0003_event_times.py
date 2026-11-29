"""events.starts_at / ends_at: durum filtreleri yazmadan SQL'de hesaplanır

Revision ID: 0003
Revises: 0002
"""

from datetime import datetime, timedelta

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("events") as b:
        b.add_column(sa.Column("starts_at", sa.DateTime(), nullable=True))
        b.add_column(sa.Column("ends_at", sa.DateTime(), nullable=True))
        b.create_index("ix_events_starts_at", ["starts_at"])
        b.create_index("ix_events_ends_at", ["ends_at"])
    conn = op.get_bind()
    events = sa.table(
        "events",
        sa.column("id", sa.Integer),
        sa.column("event_date", sa.Date),
        sa.column("event_time", sa.Time),
        sa.column("duration_minutes", sa.Integer),
        sa.column("starts_at", sa.DateTime),
        sa.column("ends_at", sa.DateTime),
    )
    rows = conn.execute(
        sa.select(events.c.id, events.c.event_date, events.c.event_time, events.c.duration_minutes)
    ).all()
    for i, d, t, m in rows:
        start = datetime.combine(d, t)
        conn.execute(
            events.update()
            .where(events.c.id == i)
            .values(starts_at=start, ends_at=start + timedelta(minutes=m or 120))
        )


def downgrade() -> None:
    with op.batch_alter_table("events") as b:
        b.drop_index("ix_events_ends_at")
        b.drop_index("ix_events_starts_at")
        b.drop_column("ends_at")
        b.drop_column("starts_at")
