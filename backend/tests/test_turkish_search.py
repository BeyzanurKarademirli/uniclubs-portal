"""D-009: Türkçe büyük/küçük harf duyarsız arama; SQLite ve PostgreSQL'de AYNI sonuç."""

import pytest

from app.core.textsearch import fold
from tests.conftest import mk_club, mk_event, mk_student

CLUBS = ["Işık Topluluğu", "Şeker Kulübü", "ÇAĞRI Merkezi", "Öğrenci Ünal", "İstanbul Gezginleri"]


@pytest.mark.parametrize(
    ("text", "folded"),
    [
        ("IŞIK", "işik"),
        ("ışık", "işik"),
        ("İŞİK", "işik"),
        ("Işık", "işik"),
        ("ŞEKER", "şeker"),
        ("ĞÜÖÇ", "ğüöç"),
        ("ÇAĞRI", "çağri"),
        ("Éclair Ñandú", "éclair ñandú"),
        ("sık", "sik"),
    ],
)
def test_fold_collapses_dotted_and_dotless_i_and_lowers_turkish_letters(text, folded):
    assert fold(text) == folded


def test_fold_keeps_diacritics_distinct():
    assert fold("sık") != fold("şık")


QUERIES = [
    ("ışık", "Işık Topluluğu"),
    ("IŞIK", "Işık Topluluğu"),
    ("işik", "Işık Topluluğu"),
    ("İŞİK", "Işık Topluluğu"),
    ("şeker", "Şeker Kulübü"),
    ("ŞEKER", "Şeker Kulübü"),
    ("Şeker", "Şeker Kulübü"),
    ("çağrı", "ÇAĞRI Merkezi"),
    ("ÇAĞRI", "ÇAĞRI Merkezi"),
    ("topluluğu", "Işık Topluluğu"),
    ("TOPLULUĞU", "Işık Topluluğu"),
    ("kulübü", "Şeker Kulübü"),
    ("KULÜBÜ", "Şeker Kulübü"),
    ("ISTANBUL", "İstanbul Gezginleri"),
    ("istanbul", "İstanbul Gezginleri"),
    ("ünal", "Öğrenci Ünal"),
    ("ÖĞRENCİ", "Öğrenci Ünal"),
]


def test_club_search_is_turkish_case_insensitive(client, db_session):
    for name in CLUBS:
        mk_club(db_session, name)
    for q, expected in QUERIES:
        names = [c["name"] for c in client.get("/api/v1/clubs", params={"q": q}).json()["items"]]
        assert names == [expected], (q, names)
    assert client.get("/api/v1/clubs", params={"q": "yok böyle"}).json()["total"] == 0


def test_search_wildcards_are_literal(client, db_session):
    mk_club(db_session, "A%B Kulübü")
    mk_club(db_session, "AxB Kulübü")
    assert client.get("/api/v1/clubs", params={"q": "a%b"}).json()["total"] == 1
    assert client.get("/api/v1/clubs", params={"q": "a_b"}).json()["total"] == 0


def test_event_search_is_turkish_case_insensitive(client, db_session):
    club = mk_club(db_session, "Kulüp")
    mk_event(db_session, club, title="ŞİFRELEME Atölyesi")
    mk_event(db_session, club, title="Işıkla Fotoğraf")
    assert client.get("/api/v1/events", params={"q": "şifreleme"}).json()["total"] == 1
    assert client.get("/api/v1/events", params={"q": "ŞİFRE"}).json()["total"] == 1
    assert client.get("/api/v1/events", params={"q": "IŞIKLA"}).json()["total"] == 1
    assert client.get("/api/v1/events", params={"q": "ışıkla"}).json()["total"] == 1


def test_student_search_folds_names_and_emails(client, db_session, as_admin):
    mk_student(db_session, "ogr@x.edu", name="Şükrü ÇİÇEK")
    mk_student(db_session, "isik@x.edu", name="Işıl Öztürk")
    for q in ("şükrü", "ŞÜKRÜ", "çiçek", "ÇİÇEK", "ÇIÇEK"):
        names = [
            s["full_name"] for s in client.get("/api/v1/students", params={"q": q}).json()["items"]
        ]
        assert names == ["Şükrü ÇİÇEK"], (q, names)
    assert client.get("/api/v1/students", params={"q": "IŞIL"}).json()["total"] == 1
    assert client.get("/api/v1/students", params={"q": "ISIK@X"}).json()["total"] == 1
