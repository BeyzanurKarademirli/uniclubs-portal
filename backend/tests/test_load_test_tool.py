"""Yük testi aracının (tools/load_test.py) saf parçaları: hedef hesabı ve veri hazırlığı."""

import pytest
from sqlalchemy import func, select

from app.core.config import get_settings
from app.modules.auth.models import User
from app.modules.events.models import Event, EventRegistration
from tools.load_test import prepare, summarize


def test_summarize_p95_and_error_rate():
    records = [(200, 0.1)] * 99 + [(500, 4.0)]
    result = summarize(records, {200})
    assert result["requests"] == 100
    assert result["p95_ms"] == 100.0  # 95. sıradaki süre; tek yavaş istek p95'i bozmaz
    assert result["max_ms"] == 4000.0
    assert result["errors_percent"] == 1.0
    assert result["statuses"] == {"200": 99, "500": 1}
    assert result["target_pass"] is False  # hata oranı %1'in altında olmalı


def test_summarize_passes_within_targets_and_counts_transport_errors():
    ok = summarize([(201, 0.5)] * 60 + [(202, 2.9)] * 40, {201, 202})
    assert ok["target_pass"] is True and ok["p95_ms"] == 2900.0
    broken = summarize([(201, 0.1), ("ReadTimeout", 30.0)], {201})
    assert broken["errors_percent"] == 50.0 and broken["target_pass"] is False


def test_prepare_creates_isolated_fixture(db_session):
    fixture = prepare(db_session, users=5, tag="t1")
    db_session.commit()
    assert len(fixture.students) == 5
    assert all({"access_token", "csrf_token"} <= s.keys() for s in fixture.students)
    emails = db_session.scalars(select(User.email).where(User.email.like("load-t1-%"))).all()
    assert len(emails) == 6  # 5 öğrenci + 1 kulüp yöneticisi
    register = db_session.get(Event, fixture.register_event)
    assert register is not None and register.max_participants == 5 and register.is_approved
    registered = db_session.scalar(
        select(func.count()).where(EventRegistration.event_id == fixture.attendance_event)
    )
    assert registered == 5


def test_prepare_refuses_production(db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "ENV", "production")
    with pytest.raises(SystemExit):
        prepare(db_session, users=1, tag="t2")
    assert db_session.scalar(select(func.count()).select_from(User)) == 0
