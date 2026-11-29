"""seed badges

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

BADGES = [
    ("first_step", "İlk Adım", "İlk etkinliğe katılım"),
    ("regular", "Düzenli", "5 etkinliğe katılım"),
    ("campus_star", "Kampüs Yıldızı", "10 etkinliğe katılım"),
    ("critic", "Eleştirmen", "İlk puanlama"),
    ("team_spirit", "Takım Ruhu", "Proje ekibine kabul"),
]


def upgrade() -> None:
    badges = sa.table(
        "badges",
        sa.column("code", sa.String),
        sa.column("name", sa.String),
        sa.column("description", sa.String),
        sa.column("icon", sa.String),
    )
    op.bulk_insert(
        badges, [{"code": c, "name": n, "description": d, "icon": c} for c, n, d in BADGES]
    )


def downgrade() -> None:
    op.execute("DELETE FROM badges")
