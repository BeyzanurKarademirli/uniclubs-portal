"""fix/meryem-guvenlik-r6: geçmiş etkinlik geleceğe taşınamaz, gerekçe normalizasyonu, yorum sırası
(R4-X-004, R4-X-010, R4-X-013).

Her test, bulgunun üretildiği eski kodda kırmızı, düzeltilmiş kodda yeşildir (rapor 11).
"""

from datetime import timedelta

import pytest
from sqlalchemy import func, select, update

from app.core.clock import now_tr, utcnow
from app.core.config import get_settings
from app.modules.audit.models import AuditLog
from app.modules.auth.models import (
    EmailVerificationToken,
    User,
)
from app.modules.certificates.models import Certificate
from app.modules.events.models import Event, EventRating, EventRegistration
from tests.conftest import login, mk_club, mk_event, mk_student, student_of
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


# ====================== R4-X-004: geçmiş etkinlik geleceğe taşınamaz ======================
REASON = "Tarih yanlis girilmisti duzeltme"


def _past_event_with_attendance(db, *, start=None, minutes=60):
    mgr = mk_student(db, "m@x.edu", "club_manager")
    mk_student(db, "adm@x.edu", "admin")
    ev = mk_event(
        db, mk_club(db, "A", mgr), start=start or now_tr() - timedelta(days=3), minutes=minutes
    )
    s = mk_student(db, "s@x.edu")
    db.add(EventRegistration(event_id=ev.id, student_id=student_of(db, s).id, attended=True))
    db.add(Certificate(event_id=ev.id, student_id=student_of(db, s).id))
    db.commit()
    return ev


def test_x004_override_cannot_move_attended_event_into_future(client, db_session):
    ev = _past_event_with_attendance(db_session)
    before = (ev.event_date, ev.event_time)
    h = login(client, "adm@x.edu")
    future = (now_tr() + timedelta(days=5)).date().isoformat()
    r = client.patch(
        f"/api/v1/events/{ev.id}",
        json={"event_date": future, "override_reason": REASON},
        headers=h,
    )
    assert r.status_code == 422 and r.json()["code"] == "override_future_date"
    db_session.expire_all()
    e = db_session.get(Event, ev.id)
    assert (e.event_date, e.event_time) == before
    assert db_session.scalar(select(func.count()).select_from(AuditLog)) == 0


def test_x004_override_cannot_reopen_an_ended_event(client, db_session):
    ev = _past_event_with_attendance(db_session, start=now_tr() - timedelta(minutes=90), minutes=60)
    h = login(client, "adm@x.edu")
    r = client.patch(
        f"/api/v1/events/{ev.id}",
        json={"duration_minutes": 180, "override_reason": REASON},
        headers=h,
    )
    assert r.status_code == 422 and r.json()["code"] == "override_future_date"


def test_x004_override_within_the_past_is_still_allowed(client, db_session):
    ev = _past_event_with_attendance(db_session)
    h = login(client, "adm@x.edu")
    earlier = (now_tr() - timedelta(days=10)).date().isoformat()
    r = client.patch(
        f"/api/v1/events/{ev.id}",
        json={"event_date": earlier, "override_reason": REASON},
        headers=h,
    )
    assert r.status_code == 200 and r.json()["status"] == "past"


def _upcoming_event_with_attended_row(db, status="registered"):
    """Eski sürümde override ile oluşabilen durum: başlamamış etkinlikte yoklamalı kayıt."""
    mgr = mk_student(db, "m@x.edu", "club_manager")
    ev = mk_event(db, mk_club(db, "A", mgr), start=now_tr() + timedelta(days=2))
    s = mk_student(db, "s@x.edu")
    reg = EventRegistration(
        event_id=ev.id,
        student_id=student_of(db, s).id,
        status=status,
        attended=True,
        attended_at=utcnow(),
    )
    db.add(reg)
    db.commit()
    return ev, reg


def test_x004_cancel_cannot_erase_recorded_attendance(client, db_session):
    ev, reg = _upcoming_event_with_attended_row(db_session)
    h = login(client, "s@x.edu")
    r = client.delete(f"/api/v1/events/{ev.id}/registrations/me", headers=h)
    assert r.status_code == 409 and r.json()["code"] == "attendance_recorded"
    db_session.refresh(reg)
    assert (reg.status, reg.attended) == ("registered", True)


def test_x004_re_registration_keeps_the_attendance_mark(client, db_session):
    ev, reg = _upcoming_event_with_attended_row(db_session, status="cancelled")
    h = login(client, "s@x.edu")
    assert client.post(f"/api/v1/events/{ev.id}/registrations", headers=h).status_code == 201
    db_session.refresh(reg)
    assert (reg.status, reg.attended) == ("registered", True) and reg.attended_at is not None


def test_x004_account_closure_keeps_attended_registration(client, db_session):
    ev, reg = _upcoming_event_with_attended_row(db_session)
    h = login(client, "s@x.edu")
    assert client.delete("/api/v1/users/me", headers=h).status_code == 204
    db_session.refresh(reg)
    assert (reg.status, reg.attended) == ("registered", True)


def test_x004_certificate_of_a_future_event_is_not_valid(client, db_session):
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    ev = mk_event(db_session, mk_club(db_session, "A", mgr), start=now_tr() + timedelta(days=1))
    s = mk_student(db_session, "s@x.edu")
    cert = Certificate(event_id=ev.id, student_id=student_of(db_session, s).id)
    db_session.add(cert)
    db_session.commit()
    assert client.get(f"/api/v1/certificates/verify/{cert.code}").status_code == 404


# ====================== R4-X-010: override gerekçesi ======================
@pytest.mark.parametrize(
    "reason",
    ["​" * 12, "‮" * 12, "." * 12, "​‌‍﻿" * 4, "- - - - - - -"],
    ids=["sifir-genislik", "rtl", "noktalar", "bicim-karisik", "tire"],
)
def test_x010_invisible_or_punctuation_only_reason_is_rejected(client, db_session, reason):
    ev = _past_event_with_attendance(db_session)
    h = login(client, "adm@x.edu")
    r = client.patch(
        f"/api/v1/events/{ev.id}",
        json={"title": "Yeni Başlık", "override_reason": reason},
        headers=h,
    )
    assert r.status_code == 422 and r.json()["code"] == "validation_error"
    assert db_session.scalar(select(func.count()).select_from(AuditLog)) == 0


def test_x010_reason_is_normalized_before_audit(client, db_session):
    ev = _past_event_with_attendance(db_session)
    h = login(client, "adm@x.edu")
    reason = "‮Tarih​ yanlış　girilmişti！  "
    r = client.patch(
        f"/api/v1/events/{ev.id}",
        json={"title": "Yeni Başlık", "override_reason": reason},
        headers=h,
    )
    assert r.status_code == 200
    log = db_session.scalar(select(AuditLog).where(AuditLog.action == "event.locked_override"))
    assert log.extra["reason"] == "Tarih yanlış girilmişti!"


# ====================== R4-X-013: yorum sırası zaman sırasını vermez ======================
def test_x013_ratings_of_a_day_are_not_ordered_by_time(client, db_session):
    from app.modules.ratings.repository import list_stmt

    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    ev = mk_event(db_session, mk_club(db_session, "A", mgr), start=now_tr() - timedelta(days=2))
    a, b, c = (student_of(db_session, mk_student(db_session, f"{n}@x.edu")) for n in "abc")
    t = utcnow().replace(hour=9, minute=0)  # Türkiye günü 12:00 civarı, aynı gün
    db_session.add_all(
        [  # yazılış sırası: c (5), b (4), a (4); a ve b aynı puan/yorum
            EventRating(event_id=ev.id, student_id=c.id, score=5, comment="x", rated_at=t),
            EventRating(
                event_id=ev.id,
                student_id=b.id,
                score=4,
                comment="iyi",
                rated_at=t + timedelta(hours=1),
            ),
            EventRating(
                event_id=ev.id,
                student_id=a.id,
                score=4,
                comment="iyi",
                rated_at=t + timedelta(hours=2),
            ),
        ]
    )
    db_session.commit()
    rows = db_session.scalars(list_stmt(ev.id)).all()
    # gün içinde en yeni önce DEĞİL: puan, yorum, sonra öğrenci kimliği (zamanla ilişkisiz)
    assert [(r.student_id, r.score) for r in rows] == [(c.id, 5), (a.id, 4), (b.id, 4)]
