"""M15 Groq sağlayıcısı: ağa çıkmadan istek biçimi, etkinleşme ve hata yalıtımı (FR-30)."""

import asyncio
import io
import json
import urllib.error
from datetime import date, datetime, time

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import CSRF_HEADER
from app.main import create_app
from app.modules.announcements.models import Announcement
from app.modules.chat import groq, service
from app.modules.chat.repository import (
    PublicAnnouncement,
    PublicClub,
    PublicContext,
    PublicEvent,
    public_context,
)
from tests.conftest import mk_club, mk_event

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
    assert "Bahar Konseri | Müzik Kulübü | 2026-12-14 19:00" in system["content"]
    assert groq.FALLBACK_REPLY in system["content"]
    assert "Hangi kulüpler var?" not in system["content"]
    assert KEY not in json.dumps(payload)


def test_context_marks_past_events_and_today():
    """Canlı denemede geçmiş etkinlik "yaklaşan" sayıldı: bağlam bugünü ve durumu taşır."""
    ctx = PublicContext(
        clubs=(),
        events=(
            # Depo tarihe göre azalan sırada verir; bağlam kronolojik olmalı.
            PublicEvent("Bahar Konseri", "K", date(2026, 12, 14), time(19, 0), "Amfi"),
            PublicEvent("Bugünkü Sunum", "K", date(2026, 12, 5), time(15, 0), "B2"),
            PublicEvent("Eski Atölye", "K", date(2026, 11, 28), time(14, 0), "A1"),
        ),
    )
    system = groq.build_messages("Yaklaşan etkinlikler?", ctx, today=date(2026, 12, 5))[0][
        "content"
    ]
    assert "Today (Europe/Istanbul): 2026-12-05" in system
    assert "Eski Atölye | K | 2026-11-28 14:00 (Europe/Istanbul) | A1 (past)" in system
    assert "Bugünkü Sunum" in system and "B2 (today)" in system
    assert "Amfi (upcoming)" in system
    assert "same language as the user's message" in system
    assert "Join club" in system  # ürün rehberi ekrandaki düğme adlarıyla
    assert system.index("Eski Atölye") < system.index("Bugünkü") < system.index("Bahar Konseri")
    assert groq.FALLBACK_REPLY_TR in system
    assert "no Markdown" in system  # pencere metni olduğu gibi gösterir (#60), ** görünmesin


def _system(ctx, today, message="Bugün ne var?"):
    return groq.build_messages(message, ctx, today=today)[0]["content"]


def test_schedule_states_empty_periods_and_next_event():
    """27.12.2026 (pazar) denemesi: bugün boşken "bilgim yok" veya başka günün etkinliği geldi."""
    ctx = PublicContext(
        clubs=(),
        events=(
            PublicEvent("Konser", "K", date(2027, 1, 6), time(19, 0), "Amfi"),
            PublicEvent("Sunum", "K", date(2026, 12, 30), time(15, 0), "B2"),
            PublicEvent("Atölye", "K", date(2026, 12, 20), time(14, 0), "A1"),
        ),
    )
    system = _system(ctx, date(2026, 12, 27))
    assert "2026-12-27 (Sunday)" in system
    assert "- Today (2026-12-27): no events; next event: Sunum (2026-12-30)\n" in system
    assert "- Tomorrow (2026-12-28): no events" in system
    assert "- Rest of this week (2026-12-27): no events" in system
    assert "- Next week (2026-12-28 to 2027-01-03): Sunum (2026-12-30)\n" in system

    system = _system(ctx, date(2026, 12, 29))
    assert "- Tomorrow (2026-12-30): Sunum (2026-12-30)" in system
    assert "- Rest of this week (2026-12-29 to 2027-01-03): Sunum (2026-12-30)\n" in system
    assert "- Today (2027-01-07): no events; next event: none" in _system(ctx, date(2027, 1, 7))


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("BUGÜN etkinlik var mı", True),
        ("Yarın ne var?", True),
        ("Which events are this week?", True),
        ("Hangi etkinlikler var?", False),
        ("Son duyurular neler?", False),
    ],
)
def test_schedule_only_for_period_questions(message, expected):
    system = _system(PublicContext(clubs=(), events=()), date(2026, 12, 27), message)
    assert ("Schedule:\n" in system) is expected


def test_announcements_and_membership_rule_in_prompt():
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
    system = _system(ctx, date(2026, 12, 27))
    assert "- Hoş geldiniz! | UniClubs Portal | 2026-12-27 | İlk duyuru" in system
    assert "no approval is needed" in system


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
    assert "- (none)" in payload["messages"][0]["content"]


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
