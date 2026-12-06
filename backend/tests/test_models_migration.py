import os
import subprocess
import sys

import pytest
from sqlalchemy import inspect, select

from app.core.database import Base, make_engine
from app.modules.audit.models import AuditLog


def test_table_count_matches_doc():
    # 20 tablo (bölüm 10) + login_attempts (FR-47) + password_reset_tokens (parola sıfırlama)
    # + message_reports (M13.2, ADR-013) + email_outbox ve email_verification_tokens (ADR-016)
    # + revoked_sessions (tek cihazdan çıkış, D-025)
    assert len(Base.metadata.tables) == 26


def test_audit_log_is_append_only(db_session):
    db_session.add(AuditLog(action="x"))
    db_session.commit()
    row = db_session.scalar(select(AuditLog))
    row.action = "y"
    with pytest.raises(ValueError):
        db_session.commit()
    db_session.rollback()


def test_alembic_upgrade_and_seed(tmp_path):
    url = f"sqlite:///{tmp_path}/m.db"
    env = {**os.environ, "DATABASE_URL": url}
    r = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        env=env,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    eng = make_engine(url)
    assert set(inspect(eng).get_table_names()) >= set(Base.metadata.tables)
    with eng.connect() as c:
        assert c.exec_driver_sql("select count(*) from badges").scalar() == 5


def test_migration_0003_backfills_event_times(tmp_path):
    url = f"sqlite:///{tmp_path}/b.db"
    env = {**os.environ, "DATABASE_URL": url}

    def alembic(*args):
        r = subprocess.run(
            [sys.executable, "-m", "alembic", *args], env=env, capture_output=True, text=True
        )
        assert r.returncode == 0, r.stderr

    alembic("upgrade", "0002")
    eng = make_engine(url)
    with eng.begin() as c:
        c.exec_driver_sql(
            "INSERT INTO clubs (id, name, description, category, is_approved, "
            "is_active, is_recruiting, is_core_team_recruiting, created_at) "
            "VALUES (1, 'A', '', '', 1, 1, 0, 0, '2026-01-01 00:00:00')"
        )
        c.exec_driver_sql(
            "INSERT INTO events (club_id, title, description, location, event_date, event_time, "
            "duration_minutes, status, is_approved, max_participants, created_at) VALUES "
            "(1, 'E', '', '', '2026-05-01', '14:30:00.000000', 90, 'upcoming', 1, 10, "
            "'2026-01-01 00:00:00')"
        )
    eng.dispose()
    alembic("upgrade", "head")
    eng = make_engine(url)
    with eng.connect() as c:
        row = c.exec_driver_sql("select starts_at, ends_at from events").one()
    eng.dispose()
    assert str(row[0]).startswith("2026-05-01 14:30") and str(row[1]).startswith("2026-05-01 16:00")
