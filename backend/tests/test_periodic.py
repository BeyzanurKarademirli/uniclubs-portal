"""Uygulama içi hatırlatma ve saklama zamanlaması (FR-40, NFR-15, KVKK envanteri)."""

from datetime import UTC, datetime, timedelta

from app.modules.notifications.models import Notification
from app.periodic import (
    FAILURE_RETRY_SECONDS,
    REMINDER_INTERVAL_SECONDS,
    RETENTION_INTERVAL_SECONDS,
    PeriodicTasks,
)
from tests.conftest import mk_student


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def _patch(monkeypatch, calls, fail=None):
    from app import periodic

    def make(name):
        def task(_db):
            calls.append(name)
            if name == fail:
                raise RuntimeError("boom")

        return task

    monkeypatch.setattr(periodic, "_send_reminders", make("reminders"))
    monkeypatch.setattr(periodic, "_prune", make("retention"))


def test_tasks_run_first_turn_then_on_their_own_interval(db_session, monkeypatch):
    calls: list[str] = []
    _patch(monkeypatch, calls)
    clock = Clock()
    tasks = PeriodicTasks(clock)

    assert tasks.run_due(db_session) == ["reminders", "retention"]
    clock.t += 60
    assert tasks.run_due(db_session) == []
    clock.t += REMINDER_INTERVAL_SECONDS
    assert tasks.run_due(db_session) == ["reminders"]
    clock.t += RETENTION_INTERVAL_SECONDS
    assert tasks.run_due(db_session) == ["reminders", "retention"]
    assert calls.count("retention") == 2


def test_failing_task_does_not_stop_others_and_waits_its_interval(db_session, monkeypatch, caplog):
    calls: list[str] = []
    _patch(monkeypatch, calls, fail="reminders")
    clock = Clock()
    tasks = PeriodicTasks(clock)

    assert tasks.run_due(db_session) == ["retention"]
    assert "Zamanlanmış görev başarısız: reminders" in caplog.text
    clock.t += 60
    tasks.run_due(db_session)
    assert calls == ["reminders", "retention"]  # hata her turda tekrarlanmaz


def test_failed_retention_retries_within_an_hour_not_a_day(db_session, monkeypatch):
    calls: list[str] = []
    _patch(monkeypatch, calls, fail="retention")
    clock = Clock()
    tasks = PeriodicTasks(clock)

    assert tasks.run_due(db_session) == ["reminders"]
    clock.t += FAILURE_RETRY_SECONDS - 1
    tasks.run_due(db_session)
    assert calls.count("retention") == 1
    clock.t += 1
    tasks.run_due(db_session)
    assert calls.count("retention") == 2  # 24 saat değil, 1 saat sonra yeniden


def test_real_retention_task_prunes_old_notifications(db_session):
    u = mk_student(db_session, "s@x.edu")
    old = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=91)
    db_session.add_all(
        [
            Notification(user_id=u.id, type="x", title="eski", created_at=old),
            Notification(user_id=u.id, type="x", title="yeni"),
        ]
    )
    db_session.commit()

    assert "retention" in PeriodicTasks().run_due(db_session)
    assert [n.title for n in db_session.query(Notification)] == ["yeni"]
