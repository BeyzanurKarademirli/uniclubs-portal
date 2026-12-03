import re
from datetime import datetime
from uuid import UUID

import pytest

from tests.conftest import login, mk_club, mk_event, mk_student


def _path(event_id):
    return f"/api/v1/events/{event_id}/calendar.ics"


def _properties(body):
    lines = body.replace(b"\r\n ", b"").decode("utf-8").split("\r\n")
    assert lines[:4] == [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//UniClubs Portal//Etkinlik Takvimi//TR",
        "BEGIN:VEVENT",
    ]
    assert lines[-3:] == ["END:VEVENT", "END:VCALENDAR", ""]
    return dict(line.split(":", 1) for line in lines[4:-3])


@pytest.mark.parametrize(
    ("start", "start_utc", "end_utc"),
    [
        (datetime(2027, 1, 1, 0, 30), "20261231T213000Z", "20261231T230000Z"),
        (datetime(2027, 7, 1, 23, 30), "20270701T203000Z", "20270701T220000Z"),
    ],
)
def test_download_public_calendar_in_utc(client, db_session, start, start_utc, end_utc):
    event = mk_event(db_session, mk_club(db_session), start=start, minutes=90)
    response = client.get(_path(event.id))

    assert response.status_code == 200
    assert response.headers["content-type"] == "text/calendar; charset=utf-8"
    assert response.headers["content-disposition"] == f'attachment; filename="event-{event.id}.ics"'
    assert response.headers["cache-control"] == "no-store"
    values = _properties(response.content)
    assert values["DTSTART"] == start_utc
    assert values["DTEND"] == end_utc
    assert re.fullmatch(r"\d{8}T\d{6}Z", values["DTSTAMP"])
    assert UUID(values["UID"]).version == 5
    assert values["UID"] == _properties(client.get(_path(event.id)).content)["UID"]
    assert values["SUMMARY"] == event.title and values["LOCATION"] == event.location


def test_calendar_escapes_text_and_folds_utf8_octets(client, db_session):
    title = "ö" * 38 + " Çalıştay, salon; A\\B\r\nİkinci\rÜçüncü\nDördüncü"
    event = mk_event(
        db_session, mk_club(db_session), title=title, location="Şube:\x1b Salon; 1, A\\B"
    )
    body = client.get(_path(event.id)).content

    assert b"\r\n " in body
    assert not re.search(rb"(?<!\r)\n|\r(?!\n)", body)
    for line in body.split(b"\r\n"):
        assert len(line) <= 75
        line.decode("utf-8")
    values = _properties(body)
    assert set(values) == {"UID", "DTSTAMP", "DTSTART", "DTEND", "SUMMARY", "LOCATION"}
    assert values["SUMMARY"] == "ö" * 38 + r" Çalıştay\, salon\; A\\B\nİkinci\nÜçüncü\nDördüncü"
    assert values["LOCATION"] == r"Şube: Salon\; 1\, A\\B"


def test_calendar_only_exports_public_events(client, db_session):
    manager = mk_student(db_session, "calendar-manager@x.edu", "club_manager")
    club = mk_club(db_session, manager=manager)
    pending = mk_event(db_session, club, approved=False)
    inactive_club = mk_club(db_session, name="Pasif kulüp", is_active=False)
    inactive_event = mk_event(db_session, inactive_club)

    for event_id in (pending.id, inactive_event.id, 999):
        response = client.get(_path(event_id))
        assert response.status_code == 404
        assert response.json()["code"] == "not_found"
        assert "content-disposition" not in response.headers

    login(client, manager.email)
    assert client.get(f"/api/v1/events/{pending.id}").status_code == 200
    assert client.get(_path(pending.id)).status_code == 404


def test_calendar_route_contract(client):
    invalid = client.get(_path(0))
    assert invalid.status_code == 422
    assert invalid.json()["code"] == "validation_error"
    document = client.get("/openapi.json").json()
    responses = document["paths"][_path("{event_id}")]["get"]["responses"]
    ok = responses["200"]
    assert ok["content"] == {"text/calendar": {"schema": {"type": "string", "format": "binary"}}}
    assert ok["headers"]["Content-Disposition"]["schema"] == {"type": "string"}
    for status, schema in (("404", "CalendarErrorResponse"), ("422", "ErrorResponse")):
        assert responses[status]["content"]["application/json"]["schema"] == {
            "$ref": f"#/components/schemas/{schema}"
        }
        assert document["components"]["schemas"][schema]["required"] == [
            "code",
            "message",
            "details",
        ]
