"""D-025: yoklaması/sertifikası olan etkinlikte admin'in denetimli geçersiz kılması."""

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core.clock import now_tr
from app.core.config import get_settings
from app.modules.audit.models import AuditLog
from app.modules.certificates.models import Certificate
from app.modules.events.models import Event, EventRegistration
from app.modules.notifications.models import Notification
from tests.conftest import login, mk_club, mk_event, mk_student, student_of

REASON = "Başlıkta yazım hatası vardı, kulüp başkanının yazılı talebi"


def _world(db, *, past=True):
    mgr = mk_student(db, "m@x.edu", "club_manager")
    club = mk_club(db, "A", mgr)
    mk_student(db, "adm@x.edu", "admin")
    start = now_tr() - timedelta(days=3) if past else now_tr() + timedelta(days=3)
    ev = mk_event(db, club, start=start, title="Yapay Zeka Atolyesi")
    holder = mk_student(db, "holder@x.edu", name="Ali")
    attended = mk_student(db, "att@x.edu", name="Ayşe")
    outsider = mk_student(db, "out@x.edu", name="Veli")
    db.add(Certificate(event_id=ev.id, student_id=student_of(db, holder).id))
    db.add(EventRegistration(event_id=ev.id, student_id=student_of(db, holder).id, attended=True))
    db.add(EventRegistration(event_id=ev.id, student_id=student_of(db, attended).id, attended=True))
    db.commit()
    return ev, holder, attended, outsider


def _notes(db, user):
    return list(db.scalars(select(Notification).where(Notification.user_id == user.id)))


def test_manager_lock_unchanged_even_with_reason(client, db_session):
    ev, *_ = _world(db_session)
    h = login(client, "m@x.edu")
    for body in ({"title": "Yeni"}, {"title": "Yeni", "override_reason": REASON}):
        r = client.patch(f"/api/v1/events/{ev.id}", json=body, headers=h)
        assert r.status_code == 409 and r.json()["code"] == "event_locked"
    assert (
        db_session.scalar(select(AuditLog).where(AuditLog.action == "event.locked_override"))
        is None
    )


def test_admin_needs_explicit_reason(client, db_session):
    ev, *_ = _world(db_session)
    h = login(client, "adm@x.edu")
    r = client.patch(f"/api/v1/events/{ev.id}", json={"title": "Yeni Ad"}, headers=h)
    assert r.status_code == 409 and r.json()["code"] == "event_locked"
    short = client.patch(
        f"/api/v1/events/{ev.id}",
        json={"title": "Yeni Ad", "override_reason": "   kısa   "},
        headers=h,
    )
    assert short.status_code == 422 and short.json()["code"] == "validation_error"


def test_admin_override_audits_old_and_new_values_and_notifies_holders(client, db_session):
    ev, holder, attended, outsider = _world(db_session)
    old_date = ev.event_date
    h = login(client, "adm@x.edu")
    new_date = (old_date - timedelta(days=1)).isoformat()
    r = client.patch(
        f"/api/v1/events/{ev.id}",
        json={
            "title": "Yapay Zekâ Atölyesi",
            "event_date": new_date,
            "duration_minutes": 90,
            "override_reason": f"  {REASON}  ",
        },
        headers=h,
    )
    assert r.status_code == 200, r.text
    assert r.json()["title"] == "Yapay Zekâ Atölyesi" and r.json()["is_approved"] is True
    row = db_session.scalar(select(AuditLog).where(AuditLog.action == "event.locked_override"))
    assert row.target_id == ev.id and row.actor_id is not None and row.ip_address
    assert row.extra["reason"] == REASON  # baştaki/sondaki boşluk kırpılır
    assert row.extra["changes"] == {
        "duration_minutes": {"old": "60", "new": "90"},
        "event_date": {"old": old_date.isoformat(), "new": new_date},
        "title": {"old": "Yapay Zeka Atolyesi", "new": "Yapay Zekâ Atölyesi"},
    }
    for user in (holder, attended):  # bitmiş etkinlikte de haber verilir
        (note,) = _notes(db_session, user)
        assert note.type == "event_updated" and "düzeltildi" in note.title
    assert _notes(db_session, outsider) == []


def test_unlocked_fields_and_reason_alone_need_no_override(client, db_session):
    ev, *_ = _world(db_session, past=False)
    h = login(client, "adm@x.edu")
    r = client.patch(
        f"/api/v1/events/{ev.id}",
        json={"location": "B2", "override_reason": REASON},
        headers=h,
    )
    assert r.status_code == 200
    assert (
        db_session.scalar(select(AuditLog).where(AuditLog.action == "event.locked_override"))
        is None
    )


def test_certificate_pdf_fingerprint_follows_the_override(
    client, db_session, tmp_path, monkeypatch
):
    """Parmak izi başlık ve tarihi kapsar: düzeltilen etkinliğin PDF'i yeniden üretilir."""
    monkeypatch.setattr(get_settings(), "MEDIA_DIR", str(tmp_path))
    ev, holder, *_ = _world(db_session)
    code = db_session.scalar(select(Certificate.code))
    folder = tmp_path / "certificates"
    login(client, "holder@x.edu")
    first_pdf = client.get(f"/api/v1/certificates/{code}/pdf")
    assert first_pdf.status_code == 200
    first = sorted(p.name for p in folder.glob(f"{code}*.pdf"))
    h = login(client, "adm@x.edu")
    assert (
        client.patch(
            f"/api/v1/events/{ev.id}",
            json={"title": "Düzeltilmiş Başlık", "override_reason": REASON},
            headers=h,
        ).status_code
        == 200
    )
    login(client, "holder@x.edu")
    second_pdf = client.get(f"/api/v1/certificates/{code}/pdf")
    assert second_pdf.status_code == 200 and second_pdf.content != first_pdf.content
    second = sorted(p.name for p in folder.glob(f"{code}*.pdf"))
    assert len(first) == len(second) == 1 and first != second
    verify = client.get(f"/api/v1/certificates/verify/{code}").json()
    assert verify["event_title"] == "Düzeltilmiş Başlık"


# R4-X-004: override etkinliği geçmiş içinde düzeltir (geleceğe taşıma ayrı testte 422)
@pytest.mark.parametrize("field,value", [("event_time", "09:15"), ("event_date", "2025-06-01")])
def test_time_override_closes_open_attendance_window(client, db_session, field, value):
    ev, *_ = _world(db_session)
    ev.attendance_open_until = now_tr() + timedelta(minutes=30)
    db_session.commit()
    h = login(client, "adm@x.edu")
    r = client.patch(
        f"/api/v1/events/{ev.id}", json={field: value, "override_reason": REASON}, headers=h
    )
    assert r.status_code == 200
    db_session.refresh(ev)
    assert ev.attendance_open_until is None
    assert db_session.get(Event, ev.id) is not None
