"""D-027 / ADR-016: kalıcı e-posta giden kutusu."""

import logging
import threading
import time
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.core import mailer
from app.core.clock import utcnow
from app.core.config import get_settings
from app.modules.notifications import outbox
from app.modules.notifications import repository as repo
from app.modules.notifications.models import EmailOutbox
from app.modules.notifications.service import notify, queue_email
from cli import prune_notifications
from tests.conftest import mk_student


@pytest.fixture()
def queued_backend(monkeypatch):
    """Gerçek gönderici yolu: postalar `pending` yazılır, teslim `deliver` ile yapılır."""
    monkeypatch.setattr(get_settings(), "EMAIL_BACKEND", "console")
    sent: list[tuple[str, str, str]] = []
    monkeypatch.setattr(
        mailer, "deliver", lambda to, subject, body: sent.append((to, subject, body))
    )
    return sent


def _rows(db):
    db.expire_all()
    return list(db.scalars(select(EmailOutbox).order_by(EmailOutbox.id)))


def test_commit_writes_outbox_row_and_memory_backend_delivers(db_session):
    queue_email(db_session, "A@x.edu", "Konu", "Gövde https://link?token=gizli", kind="security")
    assert mailer.outbox == [] and _rows(db_session) == []  # commit'ten önce yok
    db_session.commit()
    assert [m["to"] for m in mailer.outbox] == ["A@x.edu"]
    (row,) = _rows(db_session)
    assert (row.status, row.kind, row.to_addr, row.body) == ("sent", "security", "a@x.edu", "")
    assert row.finished_at is not None


def test_rollback_drops_mail_and_row(db_session, queued_backend):
    queue_email(db_session, "a@x.edu", "Konu", "Gövde")
    db_session.rollback()
    db_session.commit()
    assert _rows(db_session) == [] and queued_backend == []


def test_pending_row_survives_until_dispatched(db_session, queued_backend):
    """Sunucu yeniden başlasa da posta kaybolmaz: satır veritabanındadır, gönderici sonra alır."""
    queue_email(db_session, "a@x.edu", "Sıfırlama", "bağlantı-jetonu")
    db_session.commit()
    (row,) = _rows(db_session)
    assert (row.status, row.body, row.attempts) == ("pending", "bağlantı-jetonu", 0)
    assert queued_backend == []  # süreç içi kuyruk yok: yalnız gönderici gönderir
    out = outbox.dispatch_due(db_session)
    assert out == {"claimed": 1, "sent": 1, "retry": 0, "failed": 0, "lost": 0}
    assert queued_backend == [("a@x.edu", "Sıfırlama", "bağlantı-jetonu")]
    (row,) = _rows(db_session)
    assert (row.status, row.body, row.attempts, row.claimed_by) == ("sent", "", 1, None)
    assert outbox.dispatch_due(db_session)["claimed"] == 0  # ikinci kez gönderilmez


def test_notification_mail_goes_through_outbox(db_session, queued_backend):
    u = mk_student(db_session, "s@x.edu")
    notify(db_session, u.id, "event_reminder", "Hatırlatma", "Yarın")
    db_session.commit()
    (row,) = _rows(db_session)
    assert (row.kind, row.status) == ("notification", "pending")
    outbox.drain(db_session)
    assert queued_backend == [("s@x.edu", "Hatırlatma", "Yarın")]


def test_retry_with_exponential_backoff_then_permanent_failure(db_session, monkeypatch, caplog):
    monkeypatch.setattr(get_settings(), "EMAIL_BACKEND", "console")
    monkeypatch.setattr(get_settings(), "EMAIL_SEND_ATTEMPTS", 3)
    monkeypatch.setattr(get_settings(), "EMAIL_RETRY_BASE_SECONDS", 30.0)
    calls = []

    def boom(to, subject, body):
        calls.append(to)
        raise OSError("bağlantı reddedildi a@x.edu")

    monkeypatch.setattr(mailer, "deliver", boom)
    queue_email(db_session, "a@x.edu", "Konu", "gizli-jeton")
    db_session.commit()
    t0 = utcnow()
    assert outbox.dispatch_due(db_session, now=t0)["retry"] == 1
    (row,) = _rows(db_session)
    assert row.status == "pending" and row.attempts == 1 and row.last_error == "OSError"
    assert 29 <= (row.next_attempt_at - t0).total_seconds() <= 31  # 30 sn
    assert "a@x.edu" not in (row.last_error or "")  # hata kaydında kişisel veri yok
    assert outbox.dispatch_due(db_session, now=t0 + timedelta(seconds=10))["claimed"] == 0
    t1 = row.next_attempt_at + timedelta(seconds=1)
    assert outbox.dispatch_due(db_session, now=t1)["retry"] == 1
    (row,) = _rows(db_session)
    assert 59 <= (row.next_attempt_at - t1).total_seconds() <= 61  # 60 sn (üstel)
    with caplog.at_level(logging.ERROR, logger="uniclubs.mail"):
        out = outbox.dispatch_due(db_session, now=row.next_attempt_at + timedelta(seconds=1))
    assert out["failed"] == 1 and len(calls) == 3
    (row,) = _rows(db_session)
    assert (row.status, row.body) == ("failed", "") and row.finished_at is not None
    assert any("kalıcı olarak gönderilemedi" in r.message for r in caplog.records)
    assert outbox.dispatch_due(db_session, now=utcnow() + timedelta(days=1))["claimed"] == 0


def test_expired_lease_is_reclaimed_after_worker_crash(db_session, queued_backend):
    queue_email(db_session, "a@x.edu", "Konu", "Gövde")
    db_session.commit()
    now = utcnow()
    claimed = repo.claim_due(db_session, now, now + timedelta(seconds=300), "olu-isci", 10)
    db_session.commit()  # işçi sahiplendi ve göndermeden çöktü
    assert len(claimed) == 1
    assert outbox.dispatch_due(db_session, now=now + timedelta(seconds=60))["claimed"] == 0
    out = outbox.dispatch_due(db_session, now=now + timedelta(seconds=301))
    assert out["sent"] == 1 and len(queued_backend) == 1
    (row,) = _rows(db_session)
    # R4-X-005: deneme gerçek gönderimden hemen önce sayılır; sahiplenip GÖNDERMEDEN çöken
    # işçinin sahiplenmesi deneme harcamaz (gönderim sırasında çökme sayılır, ayrı test).
    assert row.attempts == 1


def test_prune_removes_finished_rows_after_retention_but_keeps_pending(db_session, queued_backend):
    for i in range(3):
        queue_email(db_session, f"u{i}@x.edu", "K", "G")
    db_session.commit()
    outbox.dispatch_due(db_session, limit=2)  # 2 gönderildi, 1 bekliyor
    days = get_settings().EMAIL_OUTBOX_RETENTION_DAYS
    assert prune_notifications.run(db_session)["email_outbox"] == 0  # süre dolmadı
    later = utcnow() + timedelta(days=days, minutes=1)
    assert prune_notifications.run(db_session, now=later)["email_outbox"] == 2
    assert [r.status for r in _rows(db_session)] == ["pending"]


def test_worker_thread_sends_after_commit_wakeup(concurrent_db, monkeypatch):
    monkeypatch.setattr(get_settings(), "EMAIL_BACKEND", "console")
    sent: list[str] = []
    monkeypatch.setattr(mailer, "deliver", lambda to, s, b: sent.append(to))
    worker = outbox.OutboxWorker(concurrent_db, poll_seconds=30)
    worker.start()
    try:
        with concurrent_db() as db:
            queue_email(db, "w@x.edu", "K", "G")
            db.commit()  # after_commit → wake: 30 sn beklemeden gönderilir
        deadline = time.monotonic() + 5
        while not sent and time.monotonic() < deadline:
            time.sleep(0.02)
    finally:
        worker.stop()
    assert sent == ["w@x.edu"]


@pytest.mark.concurrency
def test_many_concurrent_senders_deliver_each_mail_exactly_once(concurrent_db, monkeypatch):
    """Çok işçi/süreç aynı giden kutusunu boşaltırken her posta TEK kez gönderilir
    (PostgreSQL: FOR UPDATE SKIP LOCKED + koşullu UPDATE; SQLite: koşullu UPDATE)."""
    monkeypatch.setattr(get_settings(), "EMAIL_BACKEND", "console")
    total = 60
    with concurrent_db() as db:
        for i in range(total):
            queue_email(db, f"u{i}@x.edu", "K", f"G{i}")
        db.commit()
    sent: list[str] = []
    lock = threading.Lock()

    def deliver(to, subject, body):
        time.sleep(0.002)
        with lock:
            sent.append(body)

    monkeypatch.setattr(mailer, "deliver", deliver)
    errors: list[BaseException] = []
    start = threading.Barrier(8)

    def worker():
        try:
            with concurrent_db() as db:
                start.wait()
                for _ in range(20):
                    if outbox.dispatch_due(db, limit=5)["claimed"] == 0:
                        break
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    with concurrent_db() as db:
        outbox.drain(db)  # SQLite'ta meşgul kalan işçinin bıraktıkları
        statuses = db.execute(
            select(EmailOutbox.status, func.count()).group_by(EmailOutbox.status)
        ).all()
    assert not errors, errors
    assert sorted(sent) == sorted(f"G{i}" for i in range(total))  # kayıp yok, çift yok
    assert dict(statuses) == {"sent": total}


def test_savepoint_failure_does_not_drop_mail_of_outer_transaction(db_session):
    """PostgreSQL'de eşzamanlı dedupe çakışması SAVEPOINT içinde yakalanır; dış işlemin daha önce
    sıraya aldığı posta kaybolmamalı (SAVEPOINT bırakılırken giden kutusu yazılmaz)."""
    from sqlalchemy.exc import IntegrityError

    from app.modules.notifications.models import Notification

    a = mk_student(db_session, "a@x.edu")
    b = mk_student(db_session, "b@x.edu")
    db_session.add(Notification(user_id=b.id, type="event_reminder", title="X", dedupe_key="k"))
    db_session.commit()
    notify(db_session, a.id, "event_reminder", "A için")
    db_session.flush()
    with pytest.raises(IntegrityError):
        with db_session.begin_nested():
            db_session.add(
                Notification(user_id=b.id, type="event_reminder", title="Y", dedupe_key="k")
            )
    db_session.commit()
    assert [m["to"] for m in mailer.outbox] == ["a@x.edu"]
    assert [r.to_addr for r in _rows(db_session)] == ["a@x.edu"]
