import os
import subprocess
import sys

import pytest
from sqlalchemy import inspect, select

from app.core.database import Base, make_engine
from app.modules.audit.models import AuditLog


def test_table_count_matches_doc():
    # 20 tablo (bölüm 10) + login_attempts (FR-47)
    assert len(Base.metadata.tables) == 21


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
