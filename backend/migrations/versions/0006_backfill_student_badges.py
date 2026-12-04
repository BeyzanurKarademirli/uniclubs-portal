"""Backfill existing badge milestones and index per-student attendance.

Revision ID: 0006
Revises: 0005
"""

from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_reg_student_attended", "event_registrations", ["student_id", "attended"])
    badges = sa.table("badges", sa.column("id", sa.Integer), sa.column("code", sa.String))
    earned = sa.table(
        "student_badges",
        sa.column("student_id", sa.Integer),
        sa.column("badge_id", sa.Integer),
        sa.column("awarded_at", sa.DateTime),
    )
    events = sa.table(
        "events",
        sa.column("id", sa.Integer),
        sa.column("attendance_open_until", sa.DateTime),
    )
    registrations = sa.table(
        "event_registrations",
        sa.column("student_id", sa.Integer),
        sa.column("event_id", sa.Integer),
        sa.column("status", sa.String),
        sa.column("attended", sa.Boolean),
    )
    ratings = sa.table("event_ratings", sa.column("student_id", sa.Integer))
    requests = sa.table(
        "team_join_requests", sa.column("student_id", sa.Integer), sa.column("status", sa.String)
    )
    connection = op.get_bind()
    insert = pg_insert if connection.dialect.name == "postgresql" else sqlite_insert
    awarded_at = datetime.now(UTC).replace(tzinfo=None)
    now_tr = awarded_at + timedelta(hours=3)
    attendance = (
        sa.select(registrations.c.student_id, sa.func.count().label("total"))
        .join(events, events.c.id == registrations.c.event_id)
        .where(
            registrations.c.status == "registered",
            registrations.c.attended.is_(True),
            sa.or_(
                events.c.attendance_open_until.is_(None), events.c.attendance_open_until < now_tr
            ),
        )
        .group_by(registrations.c.student_id)
        .subquery()
    )
    recipients = {
        "first_step": sa.select(attendance.c.student_id).where(attendance.c.total >= 1),
        "regular": sa.select(attendance.c.student_id).where(attendance.c.total >= 5),
        "campus_star": sa.select(attendance.c.student_id).where(attendance.c.total >= 10),
        "critic": sa.select(ratings.c.student_id).distinct(),
        "team_spirit": (
            sa.select(requests.c.student_id).where(requests.c.status == "approved").distinct()
        ),
    }
    for code, eligible in recipients.items():
        source = eligible.subquery()
        candidates = (
            sa.select(source.c.student_id, badges.c.id, sa.literal(awarded_at))
            .join(badges, sa.true())
            .where(badges.c.code == code)
        )
        connection.execute(
            insert(earned)
            .from_select(["student_id", "badge_id", "awarded_at"], candidates)
            .on_conflict_do_nothing(index_elements=["student_id", "badge_id"])
        )


def downgrade() -> None:
    # Awards remain valid after rollback, and may predate the backfill.
    op.drop_index("ix_reg_student_attended", table_name="event_registrations")
