"""fix/meryem-guvenlik-r6: giden kutusu, posta başına sahiplik ve SAVEPOINT (R4-X-005, R4-X-008).

Her test, bulgunun üretildiği eski kodda kırmızı, düzeltilmiş kodda yeşildir (rapor 11).
"""

from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.core import mailer
from app.core.clock import utcnow
from app.core.config import get_settings
from app.modules.auth.models import (
    EmailVerificationToken,
    User,
)
from app.modules.notifications import outbox
from app.modules.notifications.models import EmailOutbox, Notification
from app.modules.notifications.service import notify, queue_email
from tests.conftest import mk_student
from tests.test_badge_migration import migration_db  # noqa: F401  (fixture)

REG = {"email": "a@x.edu", "password": "Passw0rd!x", "full_name": "Ayşe Yılmaz"}
VERIFY = "/api/v1/auth/verify-email"


@pytest.fixture()
def verify_on(monkeypatch):
    monkeypatch.setattr(get_settings(), "EMAIL_VERIFICATION_REQUIRED", True)


def _set_verification(monkeypatch, on: bool) -> None:
    monkeypatch.setattr(get_settings(), "EMAIL_VERIFICATION_REQUIRED", on)


def _user_by(db, email) -> User | None:
    db.expire_all()
    return db.scalar(select(User).where(User.email == email))


def _age_out(db, email) -> None:
    """Kayıt `UNVERIFIED_ACCOUNT_DAYS` öncesine çekilir, bağlantıları da süresi dolmuş olur."""
    u = _user_by(db, email)
    old = utcnow() - timedelta(days=get_settings().UNVERIFIED_ACCOUNT_DAYS, hours=1)
    db.execute(update(User).where(User.id == u.id).values(created_at=old))
    db.execute(
        update(EmailVerificationToken)
        .where(EmailVerificationToken.user_id == u.id)
        .values(expires_at=old)
    )
    db.commit()


def _register_unverified(client, db, email="a@x.edu") -> User:
    assert client.post("/api/v1/auth/register", json={**REG, "email": email}).status_code == 202
    u = _user_by(db, email)
    assert u is not None and u.email_verified_at is None
    return u


# ====================== R4-X-005: giden kutusu, posta başına sahiplik ======================
@pytest.mark.concurrency
def test_x005_slow_smtp_batch_lease_expiry_does_not_double_send(concurrent_db, monkeypatch):
    """kanit5/c1'in deterministik hâli: A partiyi aldı, her posta 5 sn sürüyor (sahiplik 8 sn).
    İkinci posta sürerken B devreye girer ve süresi dolmuş üçüncüyü alır. A artık onu
    göndermez (posta başına koşullu yenileme); her posta tam bir kez gider."""
    monkeypatch.setattr(get_settings(), "EMAIL_BACKEND", "console")
    monkeypatch.setattr(get_settings(), "EMAIL_OUTBOX_LEASE_SECONDS", 8)
    clock = {"t": utcnow()}
    monkeypatch.setattr(outbox, "utcnow", lambda: clock["t"])
    with concurrent_db() as db:
        for i in range(3):
            queue_email(db, f"u{i}@x.edu", f"K{i}", "G")
        db.commit()
    sent: list[str] = []
    state = {"calls": 0, "b": None}

    def slow_deliver(to, subject, body):
        sent.append(subject)
        clock["t"] += timedelta(seconds=5)
        state["calls"] += 1
        if state["calls"] == 2 and state["b"] is None:
            state["b"] = "running"
            with concurrent_db() as db2:
                state["b"] = outbox.dispatch_due(db2)

    monkeypatch.setattr(mailer, "deliver", slow_deliver)
    with concurrent_db() as db:
        a = outbox.dispatch_due(db)
        rows = db.execute(select(EmailOutbox.subject, EmailOutbox.status, EmailOutbox.attempts))
        final = sorted(rows.all())
    assert sorted(sent) == ["K0", "K1", "K2"], sent  # çift teslim yok
    assert a["sent"] == 2 and a["lost"] == 1 and state["b"]["sent"] == 1
    assert final == [("K0", "sent", 1), ("K1", "sent", 1), ("K2", "sent", 1)]


def test_x005_every_attempt_of_a_mail_carries_the_same_message_id(db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "EMAIL_BACKEND", "console")
    seen: list[str | None] = []

    def flaky(to, subject, body):
        seen.append(mailer._MESSAGE_ID.get())
        if len(seen) == 1:
            raise OSError("geçici")

    monkeypatch.setattr(mailer, "deliver", flaky)
    queue_email(db_session, "a@x.edu", "K", "G")
    db_session.commit()
    assert outbox.dispatch_due(db_session)["retry"] == 1
    assert outbox.dispatch_due(db_session, now=utcnow() + timedelta(hours=1))["sent"] == 1
    assert len(seen) == 2 and seen[0] == seen[1] and seen[0].startswith("<outbox-")


def test_x005_lost_lease_is_not_counted_as_sent(db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "EMAIL_BACKEND", "console")

    def stolen(to, subject, body):  # gönderim sürerken sahiplik başkasına geçti
        db_session.execute(update(EmailOutbox).values(claimed_by="baska-isci"))
        db_session.commit()

    monkeypatch.setattr(mailer, "deliver", stolen)
    queue_email(db_session, "a@x.edu", "K", "G")
    db_session.commit()
    out = outbox.dispatch_due(db_session)
    assert (out["sent"], out["lost"]) == (0, 1)


def test_x005_crash_during_send_counts_as_an_attempt(db_session, monkeypatch):
    monkeypatch.setattr(get_settings(), "EMAIL_BACKEND", "console")

    def crash(to, subject, body):
        raise SystemExit("süreç öldü")  # gönderim sırasında çöken işçi (BaseException)

    monkeypatch.setattr(mailer, "deliver", crash)
    queue_email(db_session, "a@x.edu", "K", "G")
    db_session.commit()
    with pytest.raises(SystemExit):
        outbox.dispatch_due(db_session)
    db_session.rollback()
    row = db_session.scalar(select(EmailOutbox))
    db_session.refresh(row)
    assert (row.status, row.attempts) == ("sending", 1)


# ====================== R4-X-008: SAVEPOINT geri alınınca postası da gider ======================
def test_x008_mail_queued_inside_rolled_back_savepoint_is_dropped(db_session):
    u = mk_student(db_session, "s@x.edu")
    queue_email(db_session, "dis@x.edu", "Dış işlem", "g")
    db_session.add(Notification(user_id=u.id, type="event_reminder", title="dış"))
    db_session.flush()  # dış işlem gerçekten açık
    with pytest.raises(RuntimeError):
        with db_session.begin_nested():
            notify(db_session, u.id, "waitlist_promoted", "SAVEPOINT içi", "geri alınacak")
            raise RuntimeError("savepoint içindeki sonraki adım başarısız")
    with db_session.begin_nested():  # bırakılan SAVEPOINT'in postası kalır
        queue_email(db_session, "ic@x.edu", "Bırakılan SAVEPOINT", "g")
    db_session.commit()
    subjects = sorted(db_session.scalars(select(EmailOutbox.subject)))
    assert subjects == ["Bırakılan SAVEPOINT", "Dış işlem"]
    assert sorted(m["subject"] for m in mailer.outbox) == subjects
