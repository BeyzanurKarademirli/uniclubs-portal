import csv
from datetime import datetime
from io import BytesIO, StringIO

import pytest
from openpyxl import load_workbook

from app.modules.clubs.models import MembershipRequest
from app.modules.events.models import EventRegistration
from tests.conftest import login, mk_club, mk_event, mk_student

XLSX_MEDIA = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
EVENT_DAY = datetime(2026, 5, 1, 0, 15)
UTC_BEFORE_LOCAL_DAY = datetime(2026, 4, 30, 20, 59, 59)
UTC_FIRST_OF_LOCAL_DAY = datetime(2026, 4, 30, 21)
UTC_LAST_OF_LOCAL_DAY = datetime(2026, 5, 1, 20, 59, 59)


def _path(club_id, kind="members", fmt="csv"):
    return f"/api/v1/clubs/{club_id}/export/{kind}.{fmt}"


def _csv_rows(response):
    assert response.content.startswith(b"\xef\xbb\xbf")
    return list(csv.reader(StringIO(response.content.decode("utf-8-sig"), newline="")))


def _xlsx_rows(response):
    with BytesIO(response.content) as stream:
        workbook = load_workbook(stream, read_only=True, data_only=False)
        try:
            rows = []
            for row in workbook.active.iter_rows():
                assert all(cell.data_type != "f" for cell in row)
                rows.append([cell.value for cell in row])
            return rows
        finally:
            workbook.close()


@pytest.fixture
def export_world(db_session):
    manager = mk_student(db_session, "export-manager@x.edu", "club_manager")
    other_mgr = mk_student(db_session, "export-other@x.edu", "club_manager")
    club = mk_club(db_session, "Rapor", manager=manager)
    other = mk_club(db_session, "Diğer", manager=other_mgr)
    first = mk_student(db_session, "export-renk@x.edu", name="İpek, Şen")
    second = mk_student(db_session, "export-math@x.edu", name="=1+1")
    excluded = mk_student(db_session, "export-excluded@x.edu", name="Dışarıdaki Öğrenci")
    third = mk_student(db_session, "export-never@x.edu", name="Çağrı Ham")
    event = mk_event(db_session, club, start=EVENT_DAY, title='Atölye, "Giriş"')
    old = mk_event(db_session, club, start=datetime(2026, 4, 30, 20), title="Önceki gün")
    draft = mk_event(db_session, club, start=EVENT_DAY, title="Taslak", approved=False)
    foreign = mk_event(db_session, other, start=EVENT_DAY, title="Başka kulüp")
    db_session.add_all(
        [
            MembershipRequest(
                club_id=club.id, student_id=first.student.id, applied_at=UTC_FIRST_OF_LOCAL_DAY
            ),
            MembershipRequest(
                club_id=club.id, student_id=second.student.id, applied_at=UTC_LAST_OF_LOCAL_DAY
            ),
            MembershipRequest(
                club_id=club.id, student_id=third.student.id, applied_at=UTC_BEFORE_LOCAL_DAY
            ),
            MembershipRequest(
                club_id=club.id,
                student_id=excluded.student.id,
                status="pending",
                applied_at=UTC_FIRST_OF_LOCAL_DAY,
            ),
            MembershipRequest(
                club_id=other.id, student_id=excluded.student.id, applied_at=UTC_FIRST_OF_LOCAL_DAY
            ),
        ]
    )
    db_session.add_all(
        [
            EventRegistration(
                event_id=event.id,
                student_id=first.student.id,
                attended=True,
                attended_at=UTC_LAST_OF_LOCAL_DAY,
            ),
            EventRegistration(event_id=event.id, student_id=second.student.id),
            EventRegistration(
                event_id=event.id, student_id=excluded.student.id, status="cancelled"
            ),
            EventRegistration(event_id=old.id, student_id=third.student.id, attended=True),
            EventRegistration(event_id=draft.id, student_id=excluded.student.id, attended=True),
            EventRegistration(event_id=foreign.id, student_id=excluded.student.id, attended=True),
        ]
    )
    db_session.commit()
    return manager, other_mgr, club, event


@pytest.mark.parametrize("fmt", ["csv", "xlsx"])
@pytest.mark.parametrize("kind", ["members", "registrations", "attendance"])
def test_exports_match_club_and_inclusive_local_period(client, export_world, fmt, kind):
    manager, _, club, event = export_world
    login(client, manager.email)
    response = client.get(
        _path(club.id, kind, fmt),
        params={
            "date_from": "2026-05-01",
            "date_to": "2026-05-01",
        },
    )

    assert response.status_code == 200
    assert (
        response.headers["content-disposition"]
        == f'attachment; filename="club-{club.id}-{kind}.{fmt}"'
    )
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["content-type"] == (
        "text/csv; charset=utf-8" if fmt == "csv" else XLSX_MEDIA
    )
    rows = _csv_rows(response) if fmt == "csv" else _xlsx_rows(response)
    formula_text = "'=1+1" if fmt == "csv" else "=1+1"
    if kind == "members":
        assert rows == [
            ["Ad Soyad", "Bölüm", "Üyelik Zamanı (UTC)"],
            [formula_text, "General", "2026-05-01T20:59:59Z"],
            ["İpek, Şen", "General", "2026-04-30T21:00:00Z"],
        ]
        return
    assert rows[0][:4] == ["Etkinlik ID", "Etkinlik", "Etkinlik Tarihi", "Ad Soyad"]
    assert len(rows) == (2 if kind == "attendance" else 3)
    assert all(
        row[:3] == [str(event.id) if fmt == "csv" else event.id, event.title, "2026-05-01"]
        for row in rows[1:]
    )
    assert rows[-1][3] == "İpek, Şen"
    if kind == "attendance":
        assert rows[0][-1] == "Yoklama Zamanı (UTC)"
        assert rows[-1][-1] == "2026-05-01T20:59:59Z"
    else:
        assert rows[0][-1] == "Kayıt Zamanı (UTC)"
        assert rows[1][3] == formula_text
    assert all(len(row) == len(rows[0]) for row in rows)


def test_tc22_csv_escapes_formula_prefixes_and_xlsx_preserves_text(client, db_session, as_admin):
    club = mk_club(db_session)
    names = ("=1+1", "+1", "-1", "@metin", "　＝１", "\tbaşlık", 'x, "alıntı"', "#N/A")
    for i, name in enumerate(names):
        student = mk_student(db_session, f"export-formula-{i}@x.edu", name=name)
        db_session.add(MembershipRequest(club_id=club.id, student_id=student.student.id))
    db_session.commit()

    csv_response = client.get(_path(club.id))
    xlsx_response = client.get(_path(club.id, fmt="xlsx"))
    assert csv_response.status_code == xlsx_response.status_code == 200
    csv_names = {row[0] for row in _csv_rows(csv_response)[1:]}
    assert csv_names == {"'" + value for value in names[:6]} | set(names[6:])
    assert {row[0] for row in _xlsx_rows(xlsx_response)[1:]} == set(names)


def test_exports_enforce_role_scope_and_handover(client, db_session, export_world):
    manager, other, club, _ = export_world
    student = mk_student(db_session, "export-visitor@x.edu")
    admin = mk_student(db_session, "export-admin@x.edu", "admin")
    url = _path(club.id)
    assert client.get(url).status_code == 401
    for user in (student, other):
        login(client, user.email)
        response = client.get(url)
        assert response.status_code == 403
        assert "content-disposition" not in response.headers
    club.is_active = False
    db_session.commit()
    login(client, manager.email)
    assert client.get(url).status_code == 200
    headers = login(client, admin.email)
    assert client.get(url).status_code == 200
    assert client.get(_path(2147483647)).status_code == 404
    transfer = client.patch(
        f"/api/v1/clubs/{club.id}/manager", headers=headers, json={"email": student.email}
    )
    assert transfer.status_code == 200
    login(client, manager.email)
    assert client.get(url).status_code == 403
    login(client, student.email)
    assert client.get(url).status_code == 200


@pytest.mark.parametrize("fmt", ["csv", "xlsx"])
def test_empty_report_has_headers_and_invalid_filters_use_error_contract(
    client, db_session, as_admin, fmt
):
    club = mk_club(db_session)
    response = client.get(_path(club.id, fmt=fmt), params={"date_from": "0001-01-01"})
    assert response.status_code == 200
    rows = _csv_rows(response) if fmt == "csv" else _xlsx_rows(response)
    assert rows == [["Ad Soyad", "Bölüm", "Üyelik Zamanı (UTC)"]]
    for path, params in (
        (_path(club.id, fmt=fmt), {"date_from": "2026-05-02", "date_to": "2026-05-01"}),
        (_path(club.id, fmt=fmt), {"date_to": "2026-02-30"}),
        (_path(club.id, kind="private", fmt=fmt), {}),
        (_path(club.id, fmt="zip"), {}),
    ):
        error = client.get(path, params=params)
        assert error.status_code == 422
        assert error.json()["code"] == "validation_error"
        assert "content-disposition" not in error.headers
