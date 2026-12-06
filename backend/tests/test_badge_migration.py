import os
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema, DropSchema

from app.core.clock import now_tr
from app.core.database import make_engine
from app.modules.auth.models import Student
from app.modules.badges.models import Badge, StudentBadge
from app.modules.events.models import EventRating, EventRegistration
from app.modules.teams.models import ProjectTeam, TeamJoinRequest
from tests.conftest import all_on_postgres, mk_club
from tests.test_attendance_certs_ratings import mk_event
from tests.test_badges import closed_event


@pytest.fixture
def migration_db(tmp_path):
    if not all_on_postgres():
        url = f"sqlite:///{tmp_path}/badges.db"
        engine = make_engine(url)
        yield url, engine
        engine.dispose()
        return
    # A disposable schema protects the other tests' shared PostgreSQL database.
    base_url = make_url(os.environ["TEST_POSTGRES_URL"])
    base_engine = make_engine(base_url.render_as_string(hide_password=False))
    schema = f"m22_{uuid4().hex}"
    with base_engine.begin() as connection:
        connection.execute(CreateSchema(schema))
    url = base_url.update_query_dict({"options": f"-csearch_path={schema}"}).render_as_string(
        hide_password=False
    )
    engine = make_engine(url)
    try:
        yield url, engine
    finally:
        engine.dispose()
        with base_engine.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))
        base_engine.dispose()


def legacy_student(db: Session, email: str) -> Student:
    """Eski şemada (0005) kullanıcı: ORM `User` sonraki sürümlerin sütunlarını (0010
    `email_verified_at` vb.) da yazmaya çalışır; satır ham SQL ile eklenir."""
    uid = db.execute(
        text(
            "INSERT INTO users (email, hashed_password, role, is_active, token_version) "
            "VALUES (:e, 'x', 'student', :t, 0) RETURNING id"
        ),
        {"e": email, "t": True},
    ).scalar_one()
    student = Student(user_id=uid, full_name="Öğrenci", email=email)
    db.add(student)
    db.commit()
    return student


def test_0006_backfills_eligible_history_and_preserves_award_dates(migration_db):
    url, engine = migration_db
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(config, "0005")
    previous_award = datetime(2026, 1, 2, 3, 4, 5)
    with Session(engine, expire_on_commit=False) as db:
        owner = legacy_student(db, "owner@x.edu")
        learner = legacy_student(db, "student@x.edu")
        club = mk_club(db, manager=None)
        for _ in range(4):
            completed = closed_event(db, club, learner.id)
        closed_event(db, club, learner.id, open_until=now_tr() + timedelta(hours=1))
        cancelled = mk_event(db, club)
        db.add(
            EventRegistration(
                student_id=learner.id, event_id=cancelled.id, status="cancelled", attended=True
            )
        )
        db.add(EventRating(student_id=learner.id, event_id=completed.id, score=4))
        team = ProjectTeam(owner_id=owner.id, title="Test")
        db.add(team)
        db.flush()
        db.add_all(
            [
                TeamJoinRequest(team_id=team.id, student_id=learner.id, status="approved"),
                TeamJoinRequest(team_id=team.id, student_id=owner.id, status="rejected"),
            ]
        )
        first_step = db.scalar(select(Badge.id).where(Badge.code == "first_step"))
        db.add(StudentBadge(student_id=learner.id, badge_id=first_step, awarded_at=previous_award))
        db.commit()
        learner_id = learner.id

    def awards():
        with Session(engine) as db:
            return db.execute(
                select(StudentBadge.student_id, Badge.code, StudentBadge.awarded_at)
                .join(Badge)
                .order_by(Badge.code)
            ).all()

    command.upgrade(config, "head")
    snapshot = awards()
    assert {(student_id, code) for student_id, code, _ in snapshot} == {
        (learner_id, "first_step"),
        (learner_id, "critic"),
        (learner_id, "team_spirit"),
    }
    assert snapshot[1].awarded_at == previous_award
    assert "ix_reg_student_attended" in {
        index["name"] for index in inspect(engine).get_indexes("event_registrations")
    }
    command.downgrade(config, "0005")
    command.upgrade(config, "head")
    assert awards() == snapshot
