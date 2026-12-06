"""PostgreSQL zaman damgası varsayılanları UTC-naive olur (D-033).

`DEFAULT now()` oturum saat dilimindeydi: ham SQL ile eklenen satır UTC dışı yazılırdı. Yalnız
varsayılan değişir (mevcut veri ve uygulama davranışı aynı: ORM değeri zaten `utcnow` ile verir).
SQLite'ta `CURRENT_TIMESTAMP` zaten UTC'dir; bir şey yapılmaz. Geri alma `now()`'a döner.

Revision ID: 0008
Revises: 0007
"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

COLUMNS = [
    ("login_attempts", "attempted_at"),
    ("users", "created_at"),
    ("audit_logs", "created_at"),
    ("clubs", "created_at"),
    ("notifications", "created_at"),
    ("password_reset_tokens", "created_at"),
    ("announcements", "published_at"),
    ("core_team_applications", "applied_at"),
    ("events", "created_at"),
    ("meeting_summaries", "created_at"),
    ("memberships", "applied_at"),
    ("messages", "sent_at"),
    ("project_teams", "created_at"),
    ("student_badges", "awarded_at"),
    ("certificates", "issued_at"),
    ("event_ratings", "rated_at"),
    ("event_registrations", "registered_at"),
    ("event_waitlist", "joined_at"),
    ("message_reports", "created_at"),
    ("team_join_requests", "applied_at"),
]


def _set_default(expression: str) -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    for table, column in COLUMNS:
        op.execute(f"ALTER TABLE {table} ALTER COLUMN {column} SET DEFAULT {expression}")


def upgrade() -> None:
    _set_default("(now() AT TIME ZONE 'utc')")


def downgrade() -> None:
    _set_default("now()")
