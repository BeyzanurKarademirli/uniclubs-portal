from datetime import time, timedelta

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.modules.attendance import service as att
from app.modules.audit.models import AuditLog
from app.modules.certificates.models import Certificate
from app.modules.events.models import Event, EventRating, EventRegistration
from app.modules.events.service import now_tr
from tests.conftest import login, mk_club, mk_student


def mk_event(db, club, start_delta_min=-30, duration=120, cap=10):
    start = now_tr() + timedelta(minutes=start_delta_min)
    e = Event(
        club_id=club.id,
        title="Siber Güvenlik Atölyesi",
        location="A1",
        event_date=start.date(),
        event_time=time(start.hour, start.minute),
        duration_minutes=duration,
        max_participants=cap,
        is_approved=True,
    )
    db.add(e)
    db.commit()
    return e


def world(db, **kw):
    mgr = mk_student(db, "m@x.edu", "club_manager")
    club = mk_club(db, "A", mgr)
    ev = mk_event(db, club, **kw)
    studs = {n: mk_student(db, f"{n}@x.edu", name=n.capitalize()) for n in ("ali", "veli", "zeki")}
    return ev, studs


def register(db, ev, *users):
    from app.modules.auth.models import Student

    for u in users:
        st = db.scalar(select(Student).where(Student.user_id == u.id))
        db.add(EventRegistration(event_id=ev.id, student_id=st.id))
    db.commit()


def sid(db, user):
    from app.modules.auth.models import Student

    return db.scalar(select(Student.id).where(Student.user_id == user.id))


def open_att(client):
    h = login(client, "m@x.edu")
    return h, client.post  # noqa


# ---------- M09 ----------
def test_registration_qr_png_public(client, db_session):
    ev, _ = world(db_session)
    r = client.get(f"/api/v1/events/{ev.id}/qr.png")
    assert r.status_code == 200 and r.content[:4] == b"\x89PNG"


def test_open_requires_own_club_manager(client, db_session):
    ev, _ = world(db_session)
    mk_student(db_session, "o@x.edu", "club_manager")
    assert client.post(f"/api/v1/events/{ev.id}/attendance/open").status_code == 401
    h = login(client, "ali@x.edu")
    assert client.post(f"/api/v1/events/{ev.id}/attendance/open", headers=h).status_code == 403
    h = login(client, "o@x.edu")
    assert client.post(f"/api/v1/events/{ev.id}/attendance/open", headers=h).status_code == 403
    h = login(client, "m@x.edu")
    assert client.post(f"/api/v1/events/{ev.id}/attendance/open", headers=h).status_code == 200


def test_open_before_start_rejected(client, db_session):
    ev, _ = world(db_session, start_delta_min=60)
    h = login(client, "m@x.edu")
    r = client.post(f"/api/v1/events/{ev.id}/attendance/open", headers=h)
    assert r.status_code == 409 and r.json()["code"] == "attendance_window"


def test_token_only_while_open_and_only_manager(client, db_session):
    ev, _ = world(db_session)
    h = login(client, "m@x.edu")
    assert client.get(f"/api/v1/events/{ev.id}/attendance/token").status_code == 409
    client.post(f"/api/v1/events/{ev.id}/attendance/open", headers=h)
    t = client.get(f"/api/v1/events/{ev.id}/attendance/token").json()
    assert t["expires_in"] == 120 and t["refresh_every"] == 60
    login(client, "ali@x.edu")
    assert client.get(f"/api/v1/events/{ev.id}/attendance/token").status_code == 403


def test_tc09_old_and_foreign_and_tampered_tokens_rejected():
    tok = att.make_token(1, now=1000)
    assert att.verify_token(tok, 1, now=1000 + 119)
    assert not att.verify_token(tok, 1, now=1000 + 181)  # 3 dk önce üretilmiş
    assert not att.verify_token(tok, 2, now=1000 + 5)  # başka etkinlik tokeni
    assert not att.verify_token(tok[:-2] + "xx", 1, now=1000 + 5)  # kurcalanmış
    assert not att.verify_token(tok, 1, now=1000 - 60)  # gelecekte üretilmiş


def _start(client, db_session, ev):
    h = login(client, "m@x.edu")
    client.post(f"/api/v1/events/{ev.id}/attendance/open", headers=h)
    return client.get(f"/api/v1/events/{ev.id}/attendance/token").json()["token"]


def test_tc10_unregistered_student_rejected(client, db_session):
    ev, s = world(db_session)
    tok = _start(client, db_session, ev)
    h = login(client, "veli@x.edu")
    r = client.post(f"/api/v1/events/{ev.id}/check-in", json={"token": tok}, headers=h)
    assert r.status_code == 403 and r.json()["code"] == "not_registered"


def test_tc11_check_in_is_idempotent(client, db_session):
    ev, s = world(db_session)
    register(db_session, ev, s["ali"])
    tok = _start(client, db_session, ev)
    h = login(client, "ali@x.edu")
    r1 = client.post(f"/api/v1/events/{ev.id}/check-in", json={"token": tok}, headers=h)
    r2 = client.post(f"/api/v1/events/{ev.id}/check-in", json={"token": tok}, headers=h)
    assert r1.status_code == r2.status_code == 200
    assert r1.json()["attended_at"] == r2.json()["attended_at"] and r1.json()["attended"]
    assert db_session.query(EventRegistration).filter_by(event_id=ev.id).count() == 1


def test_check_in_with_bad_token_or_closed_window(client, db_session):
    ev, s = world(db_session)
    register(db_session, ev, s["ali"])
    h = login(client, "ali@x.edu")
    bad = client.post(f"/api/v1/events/{ev.id}/check-in", json={"token": "abc"}, headers=h)
    assert bad.status_code == 403 and bad.json()["code"] == "invalid_token"
    good = att.make_token(ev.id)  # imzalı ama pencere kapalı
    r = client.post(f"/api/v1/events/{ev.id}/check-in", json={"token": good}, headers=h)
    assert r.status_code == 409 and r.json()["code"] == "attendance_closed"


def test_manual_mark_audited_and_only_registered(client, db_session):
    ev, s = world(db_session)
    register(db_session, ev, s["ali"])
    h = login(client, "m@x.edu")
    a, v = sid(db_session, s["ali"]), sid(db_session, s["veli"])
    assert (
        client.patch(
            f"/api/v1/events/{ev.id}/attendance/{v}", json={"attended": True}, headers=h
        ).status_code
        == 404
    )
    r = client.patch(f"/api/v1/events/{ev.id}/attendance/{a}", json={"attended": True}, headers=h)
    assert r.json()["attended"] is True
    assert db_session.query(AuditLog).filter_by(action="attendance.manual").count() == 1


# ---------- M10 ----------
def _attend_and_close(client, db_session, ev, s, who):
    register(db_session, ev, *[s[w] for w in who])
    h = login(client, "m@x.edu")
    client.post(f"/api/v1/events/{ev.id}/attendance/open", headers=h)
    return h


def test_tc12_tc13_close_issues_only_for_attended_once(client, db_session):
    ev, s = world(db_session)
    h = _attend_and_close(client, db_session, ev, s, ["ali", "veli"])
    client.patch(
        f"/api/v1/events/{ev.id}/attendance/{sid(db_session, s['ali'])}",
        json={"attended": True},
        headers=h,
    )
    assert client.post(f"/api/v1/events/{ev.id}/attendance/close", headers=h).json() == {
        "certificates_issued": 1
    }
    assert client.post(f"/api/v1/events/{ev.id}/attendance/close", headers=h).json() == {
        "certificates_issued": 0
    }
    certs = db_session.scalars(select(Certificate)).all()
    assert [c.student_id for c in certs] == [sid(db_session, s["ali"])]


def test_manual_after_close_issues_and_revokes(client, db_session):
    ev, s = world(db_session)
    h = _attend_and_close(client, db_session, ev, s, ["ali"])
    client.post(f"/api/v1/events/{ev.id}/attendance/close", headers=h)
    a = sid(db_session, s["ali"])
    client.patch(f"/api/v1/events/{ev.id}/attendance/{a}", json={"attended": True}, headers=h)
    assert db_session.query(Certificate).count() == 1
    client.patch(f"/api/v1/events/{ev.id}/attendance/{a}", json={"attended": False}, headers=h)
    assert db_session.query(Certificate).count() == 0


@pytest.fixture()
def cert(client, db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "MEDIA_DIR", str(tmp_path))
    ev, s = world(db_session)
    s["ali"].student.full_name = "Şükrü Çağlar İğdır"
    db_session.commit()
    h = _attend_and_close(client, db_session, ev, s, ["ali"])
    client.patch(
        f"/api/v1/events/{ev.id}/attendance/{sid(db_session, s['ali'])}",
        json={"attended": True},
        headers=h,
    )
    client.post(f"/api/v1/events/{ev.id}/attendance/close", headers=h)
    return db_session.scalar(select(Certificate)).code, tmp_path


def test_pdf_generated_cached_owner_only(client, db_session, cert):
    code, media = cert
    login(client, "veli@x.edu")
    assert client.get(f"/api/v1/certificates/{code}/pdf").status_code == 403
    assert client.get(f"/api/v1/certificates/{code}/pdf").status_code == 403
    login(client, "ali@x.edu")
    r = client.get(f"/api/v1/certificates/{code}/pdf")
    assert r.status_code == 200 and r.content[:5] == b"%PDF-"
    assert len(list((media / "certificates").glob(f"{code}-*.pdf"))) == 1
    assert client.get(f"/api/v1/certificates/{code}/pdf").content == r.content  # statik dosya


def test_pdf_requires_login(client, cert):
    client.cookies.clear()
    assert client.get(f"/api/v1/certificates/{cert[0]}/pdf").status_code == 401


def test_font_has_turkish_glyphs():
    from reportlab.pdfbase import pdfmetrics

    from app.modules.certificates.service import _fonts

    _fonts()
    cmap = pdfmetrics.getFont("DejaVu").face.charToGlyph
    for ch in "ığüşöçİĞÜŞÖÇ":
        assert ord(ch) in cmap


def test_verify_public_minimal_fields(client, cert):
    r = client.get(f"/api/v1/certificates/verify/{cert[0]}")
    assert r.status_code == 200
    assert set(r.json()) == {"valid", "full_name", "event_title", "event_date"}
    assert r.json()["full_name"] == "Şükrü Çağlar İğdır"
    assert client.get("/api/v1/certificates/verify/yok").status_code == 404


def test_my_certificates_listing(client, cert):
    login(client, "ali@x.edu")
    page = client.get("/api/v1/certificates/me").json()
    items = page["items"]
    assert len(items) == 1 and items[0]["code"] == cert[0] and page["total"] == 1
    login(client, "veli@x.edu")
    assert client.get("/api/v1/certificates/me").json()["items"] == []


# ---------- M11 ----------
def past_world(db):
    ev, s = world(db, start_delta_min=-300, duration=60)  # 4 saat önce bitti
    return ev, s


def test_tc14_not_attended_cannot_rate(client, db_session):
    ev, s = past_world(db_session)
    register(db_session, ev, s["ali"])
    h = login(client, "ali@x.edu")
    r = client.post(f"/api/v1/events/{ev.id}/ratings", json={"score": 5}, headers=h)
    assert r.status_code == 403 and r.json()["code"] == "not_attended"


def test_tc15_unfinished_event_rejected(client, db_session):
    ev, s = world(db_session)  # sürüyor
    register(db_session, ev, s["ali"])
    db_session.query(EventRegistration).update({"attended": True})
    db_session.commit()
    h = login(client, "ali@x.edu")
    r = client.post(f"/api/v1/events/{ev.id}/ratings", json={"score": 5}, headers=h)
    assert r.status_code == 409 and r.json()["code"] == "event_not_finished"


def _attended(db, ev, s, who):
    register(db, ev, *[s[w] for w in who])
    db.query(EventRegistration).update({"attended": True})
    db.commit()


def test_rate_updates_single_row_and_average(client, db_session):
    ev, s = past_world(db_session)
    _attended(db_session, ev, s, ["ali", "veli"])
    h = login(client, "ali@x.edu")
    assert (
        client.post(f"/api/v1/events/{ev.id}/ratings", json={"score": 4}, headers=h).status_code
        == 200
    )
    client.post(
        f"/api/v1/events/{ev.id}/ratings", json={"score": 5, "comment": "Harika"}, headers=h
    )
    h = login(client, "veli@x.edu")
    client.post(f"/api/v1/events/{ev.id}/ratings", json={"score": 2}, headers=h)
    assert db_session.query(EventRating).count() == 2  # ikinci denemede güncellendi
    out = client.get(f"/api/v1/events/{ev.id}/ratings").json()
    assert out["average"] == 3.5 and out["count"] == 2
    # kimlik yok; zaman yalnız gün düzeyinde (D-022)
    assert all(set(i) == {"score", "comment", "rated_on"} for i in out["items"])
    ev_json = client.get(f"/api/v1/events/{ev.id}").json()
    assert ev_json["average_rating"] == 3.5 and ev_json["rating_count"] == 2


def test_score_bounds_422(client, db_session):
    ev, s = past_world(db_session)
    _attended(db_session, ev, s, ["ali"])
    h = login(client, "ali@x.edu")
    for bad in (0, 6):
        assert (
            client.post(
                f"/api/v1/events/{ev.id}/ratings", json={"score": bad}, headers=h
            ).status_code
            == 422
        )


def test_pdf_without_readable_logo_is_not_cached_and_logo_change_regenerates(
    client, db_session, cert
):
    """D-020: logo okunamıyorsa logosuz PDF önbelleğe yazılmaz; logo gelince yeniden üretilir."""
    from app.modules.certificates.service import URL_PREFIX
    from app.modules.clubs.models import Club
    from tests.conftest import png_bytes

    code, media = cert
    club = db_session.scalar(select(Club))
    club.logo = f"{URL_PREFIX}/club-logo.png"  # dosya henüz yok (ya da kilitli)
    db_session.commit()
    login(client, "ali@x.edu")
    first = client.get(f"/api/v1/certificates/{code}/pdf")
    assert first.status_code == 200
    assert list((media / "certificates").glob(f"{code}-*.pdf")) == []  # logosuz hâl yazılmadı

    (media / "images").mkdir(exist_ok=True)
    (media / "images" / "club-logo.png").write_bytes(png_bytes())
    second = client.get(f"/api/v1/certificates/{code}/pdf")
    assert second.content != first.content  # logo artık basıldı
    assert len(list((media / "certificates").glob(f"{code}-*.pdf"))) == 1


def test_profile_name_change_removes_old_named_pdfs(client, db_session, cert):
    code, media = cert
    login(client, "ali@x.edu")
    client.get(f"/api/v1/certificates/{code}/pdf")
    assert len(list((media / "certificates").glob(f"{code}-*.pdf"))) == 1
    h = login(client, "ali@x.edu")
    r = client.patch("/api/v1/users/me", json={"full_name": "Yeni Ad"}, headers=h)
    assert r.status_code == 200, r.text
    assert list((media / "certificates").glob(f"{code}-*.pdf")) == []
