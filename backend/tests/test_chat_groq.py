"""M15 Groq sağlayıcısı: ağa çıkmadan istek biçimi, etkinleşme ve hata yalıtımı (FR-30)."""

import asyncio
import io
import json
import urllib.error
from datetime import date, datetime, time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import CSRF_HEADER
from app.main import create_app
from app.modules.announcements.models import Announcement
from app.modules.auth.models import Student
from app.modules.chat import groq, service
from app.modules.chat.repository import (
    PublicAnnouncement,
    PublicClub,
    PublicContext,
    PublicEvent,
    public_context,
)
from app.modules.events.models import EventRegistration
from tests.conftest import mk_club, mk_event, mk_student

ORIGIN = "https://portal.test"
KEY = "test-groq-key-SAHTE"
CONTEXT = PublicContext(
    clubs=(PublicClub("Yazılım Kulübü", "Kod ve proje"),),
    events=(PublicEvent("Bahar Konseri", "Müzik Kulübü", date(2026, 12, 14), time(19, 0), "Amfi"),),
)


class _Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _fake_urlopen(captured, body):
    def urlopen(request, timeout):
        captured.append((request, timeout))
        if isinstance(body, Exception):
            raise body
        return _Response(json.dumps(body).encode())

    return urlopen


def _ok(content="Yazılım Kulübü kod ve proje odaklıdır."):
    return {"choices": [{"message": {"role": "assistant", "content": content}}]}


@pytest.fixture
def settings(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "GROQ_API_KEY", KEY)
    monkeypatch.setattr(s, "GROQ_MODEL", "openai/gpt-oss-20b")
    return s


def test_provider_disabled_without_key(monkeypatch):
    monkeypatch.setattr(get_settings(), "GROQ_API_KEY", "  ")
    assert service.get_chat_provider() is None


def test_provider_enabled_with_key(settings):
    assert service.get_chat_provider() is groq.groq_reply


def test_request_shape_and_public_context_only(settings, monkeypatch):
    captured: list = []
    monkeypatch.setattr(groq.urllib.request, "urlopen", _fake_urlopen(captured, _ok()))

    reply = asyncio.run(groq.groq_reply("Hangi kulüpler var?", CONTEXT))

    assert reply == "Yazılım Kulübü kod ve proje odaklıdır."
    request, timeout = captured[0]
    assert request.full_url == groq.GROQ_CHAT_URL
    assert request.get_method() == "POST"
    assert request.get_header("Authorization") == f"Bearer {KEY}"
    assert timeout == groq.HTTP_TIMEOUT_SECONDS
    payload = json.loads(request.data)
    assert payload["model"] == "openai/gpt-oss-20b"
    assert payload["reasoning_effort"] == "low"
    assert payload["stream"] is False
    system, user = payload["messages"]
    assert system["role"] == "system" and user == {"role": "user", "content": "Hangi kulüpler var?"}
    assert "Yazılım Kulübü: Kod ve proje" in system["content"]
    assert "Bahar Konseri (Müzik Kulübü), 14 Aralık" in system["content"]
    assert "Hangi kulüpler var?" not in system["content"]
    assert KEY not in json.dumps(payload)


def _system(ctx, now):
    return groq.build_messages("?", ctx, now=now)[0]["content"]


def _ctx(*events):
    return PublicContext(
        clubs=(), events=tuple(PublicEvent(t, "K", d, h, "B2") for t, d, h in events)
    )


def _line(system, label):
    return next(x for x in system.splitlines() if x.startswith(f"- {label}"))


def test_context_separates_past_and_upcoming():
    """Canlı denemede geçmiş etkinlik "yaklaşan" sayıldı; bugün başlamış olan da geçmiştir."""
    ctx = _ctx(
        ("Konser", date(2026, 12, 14), time(19, 0)),
        ("Akşam", date(2026, 12, 5), time(18, 0)),
        ("Sabah", date(2026, 12, 5), time(9, 0)),
        ("Eski", date(2026, 11, 28), time(14, 0)),
    )
    system = _system(ctx, datetime(2026, 12, 5, 12, 0))
    assert "Şu an: 5 Aralık 2026 Cumartesi saat 12.00" in system
    upcoming, past = system.split("Yaklaşan etkinlikler:\n")[1].split("Geçmiş etkinlikler:\n")
    past = past.split("\n\n")[0]
    assert upcoming.index("Akşam") < upcoming.index("Konser") and "Sabah" not in upcoming
    assert past.index("Eski") < past.index("Sabah") and "Konser" not in past
    today = _line(system, "Bugün")
    assert "Sabah, 5 Aralık Cumartesi 09.00 (bitti)" in today and "Akşam" in today


def test_prompt_has_no_raw_rows():
    """Model ham "a | b | 2026-12-30" satırlarını yanıta kopyalıyordu: veri cümle biçiminde."""
    system = _system(_ctx(("Sunum", date(2026, 12, 30), time(15, 0))), datetime(2026, 12, 27, 20))
    data = system.split("Şu an:")[1]
    assert "Sunum (K), 30 Aralık Çarşamba saat 15.00, bitiş 17.00, yer: B2" in data
    assert "|" not in data and "2026-12-30" not in data
    assert "Join club" in system and "onay gerekmez" in system
    assert groq.FALLBACK_REPLY_TR in system


def test_schedule_states_empty_periods_and_next_event():
    """27.12.2026 (pazar) denemesi: bugün boşken "bilgim yok" veya başka günün etkinliği geldi."""
    ctx = _ctx(
        ("Konser", date(2027, 1, 6), time(19, 0)),
        ("Sunum", date(2026, 12, 30), time(15, 0)),
        ("Atölye", date(2026, 12, 20), time(14, 0)),
    )
    system = _system(ctx, datetime(2026, 12, 27, 20, 0))
    for label in ("Bugün", "Yarın", "Bu hafta sonu", "Bu hafta:"):
        line = _line(system, label)
        assert line.endswith(": etkinlik yok"), line
    assert "Sunum (K), 30 Aralık Çarşamba saat 15.00" in _line(system, "Sıradaki etkinlik")
    assert "Sunum" in _line(system, "Gelecek hafta") and "Konser" not in _line(system, "Gelecek h")
    assert "Sunum" in _line(system, "Bu ay (Aralık)") and "Atölye" not in _line(system, "Bu ay")
    assert "- 31 Aralık Perşembe: etkinlik yok\n- 1 Ocak 2027 Cuma: etkinlik yok\n" in system
    assert "- 30 Aralık Çarşamba: Sunum" in system
    assert "Konser, 6 Ocak 2027 Çarşamba 19.00" in _line(system, "Gelecek ay (Ocak)")

    assert "Sunum" in _line(_system(ctx, datetime(2026, 12, 29, 9)), "Yarın")
    assert "Sunum" in _line(_system(ctx, datetime(2026, 12, 29, 9)), "Bu hafta:")
    assert _line(_system(ctx, datetime(2027, 1, 7, 9)), "Sıradaki etkinlik").endswith(": yok")


def test_schedule_past_periods_and_special_days():
    ctx = _ctx(
        ("Atölye", date(2026, 12, 20), time(14, 0)),
        ("Tören", date(2026, 11, 10), time(9, 0)),
        ("Yılbaşı Partisi", date(2026, 12, 31), time(20, 0)),
    )
    system = _system(ctx, datetime(2026, 12, 27, 20))
    assert "Atölye" in _line(system, "Geçen hafta")
    assert "Tören" in _line(system, "Geçen ay (Kasım)")
    assert _line(system, "Dün").endswith("etkinlik yok")
    assert "Yılbaşı Partisi" in _line(system, "Yılbaşı gecesi (31 Aralık Perşembe)")
    assert _line(system, "Yılbaşı (1 Ocak 2027 Cuma)").endswith("etkinlik yok")
    assert "Sevgililer Günü" not in system  # 45 günden uzak


@pytest.mark.parametrize("day", [date(2026, 1, 1), date(2028, 2, 29), date(2026, 12, 31)])
def test_schedule_handles_calendar_edges(day):
    ctx = _ctx(("Güncel", day, time(12, 0)))
    system = _system(ctx, datetime.combine(day, time(13, 0)))
    assert "(şu an sürüyor)" in _line(system, "Bugün")
    assert "Güncel" in system.split("Şu an süren etkinlikler:")[1].split("\n\n")[0]


def test_public_details_are_in_context(db_session):
    club = mk_club(db_session, name="Robotik")
    club.is_recruiting = club.is_core_team_recruiting = True
    full = mk_event(db_session, club, title="Dolu", cap=1)
    full.description = "Arduino\nile giriş"
    mk_event(db_session, club, title="Boş", cap=5)
    mk_student(db_session, "chat-reg@x.edu")
    student_id = db_session.scalar(select(Student.id).where(Student.email == "chat-reg@x.edu"))
    db_session.add(EventRegistration(event_id=full.id, student_id=student_id))
    db_session.commit()
    system = _system(public_context(db_session), datetime(2020, 1, 1))
    lines = system.split("Yaklaşan etkinlikler:")[1].split("\n\n")[0].splitlines()
    dolu = next(x for x in lines if x.startswith("- Dolu"))
    assert "kontenjan dolu" in dolu and "konu: Arduino ile giriş" in dolu
    assert "5 boş yer var; konu: yazılmamış" in next(x for x in lines if x.startswith("- Boş"))
    assert "yeni üye arıyor; çekirdek ekip başvurusu açık" in system
    assert "chat-reg@x.edu" not in system


@pytest.mark.parametrize(
    ("message", "english"),
    [
        ("How do I get my certificate?", True),
        ("which events are today?", True),
        ("bugun etknlik varmı", False),
        ("hangi etkinlikler var", False),
        ("What is Müzik Kulübü?", False),  # Türkçe harf: karar modele kalır
    ],
)
def test_english_message_gets_english_rule(message, english):
    system = groq.build_messages(message, _ctx(), now=datetime(2026, 12, 27, 9))[0]["content"]
    assert (groq.ENGLISH_RULE in system) is english


def test_bold_markers_are_removed(settings, monkeypatch):
    answer = _ok("**Join club** düğmesine bas.")
    monkeypatch.setattr(groq.urllib.request, "urlopen", _fake_urlopen([], answer))
    assert asyncio.run(groq.groq_reply("?", _ctx())) == "Join club düğmesine bas."


def test_announcements_in_prompt():
    ctx = PublicContext(
        clubs=(),
        events=(),
        announcements=(
            # 22:30 UTC = Türkiye'de ertesi gün
            PublicAnnouncement(
                "Hoş geldiniz!", "İlk\nduyuru", None, datetime(2026, 12, 26, 22, 30)
            ),
        ),
    )
    system = _system(ctx, datetime(2026, 12, 27, 9))
    assert "- Hoş geldiniz! (portal geneli, 27 Aralık Pazar): İlk duyuru" in system


def test_context_has_only_public_announcements(db_session):
    open_club = mk_club(db_session, name="Açık Kulüp")
    closed = mk_club(db_session, name="Pasif Kulüp")
    closed.is_active = False
    for title, club_id, published in (
        ("Genel", None, True),
        ("Kulüp", open_club.id, True),
        ("Taslak", open_club.id, False),
        ("Pasif", closed.id, True),
    ):
        db_session.add(
            Announcement(title=title, content="x" * 500, club_id=club_id, is_published=published)
        )
    db_session.commit()
    found = public_context(db_session).announcements
    assert {(a.title, a.club_name) for a in found} == {("Genel", None), ("Kulüp", "Açık Kulüp")}
    assert all(len(a.content) == 200 for a in found)


def test_non_reasoning_model_has_no_reasoning_parameter(settings, monkeypatch):
    captured: list = []
    monkeypatch.setattr(settings, "GROQ_MODEL", "llama-3.3-70b-versatile")
    monkeypatch.setattr(groq.urllib.request, "urlopen", _fake_urlopen(captured, _ok()))
    asyncio.run(groq.groq_reply("Merhaba", PublicContext(clubs=(), events=())))
    payload = json.loads(captured[0][0].data)
    assert "reasoning_effort" not in payload
    assert "- (yok)" in payload["messages"][0]["content"]


@pytest.fixture
def client(db_session, settings, monkeypatch):
    monkeypatch.setattr(settings, "ALLOWED_ORIGINS", ORIGIN)
    app = create_app()

    def fixture_db():
        yield db_session

    app.dependency_overrides[get_db] = fixture_db
    with TestClient(app, base_url=ORIGIN) as c:
        yield c


def _visitor(client):
    token = client.post("/api/v1/chat/csrf", headers={"Origin": ORIGIN}).json()["csrf_token"]
    return {"Origin": ORIGIN, CSRF_HEADER: token}


def test_endpoint_uses_groq_with_real_public_context(client, db_session, monkeypatch):
    club = mk_club(db_session, name="Robotik Kulübü")
    mk_event(db_session, club, title="Robot Atölyesi")
    captured: list = []
    monkeypatch.setattr(
        groq.urllib.request, "urlopen", _fake_urlopen(captured, _ok(" Atölye var. "))
    )

    response = client.post("/api/v1/chat", headers=_visitor(client), json={"message": "Ne var?"})

    assert response.status_code == 200, response.text
    assert response.json() == {"reply": "Atölye var."}
    system = json.loads(captured[0][0].data)["messages"][0]["content"]
    assert "Robotik Kulübü" in system and "Robot Atölyesi" in system


@pytest.mark.parametrize(
    "body",
    [
        urllib.error.HTTPError(groq.GROQ_CHAT_URL, 401, "invalid key " + KEY, {}, None),
        urllib.error.URLError("dns"),
        TimeoutError(),
        {"choices": []},
        {"choices": [{"message": {"content": None}}]},
        {"choices": [{"message": {"content": "   "}}]},
    ],
)
def test_provider_failures_become_sanitized_503(client, monkeypatch, caplog, body):
    monkeypatch.setattr(groq.urllib.request, "urlopen", _fake_urlopen([], body))
    secret_message = "OZEL_KULLANICI_METNI"

    response = client.post(
        "/api/v1/chat", headers=_visitor(client), json={"message": secret_message}
    )

    assert response.status_code == 503
    assert response.json()["code"] == "internal_error"
    for leaked in (KEY, secret_message):
        assert leaked not in response.text and leaked not in caplog.text
