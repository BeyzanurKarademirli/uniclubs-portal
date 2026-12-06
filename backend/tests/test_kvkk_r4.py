"""D-022 (KVKK): hesap kapatmada mesaj içeriği maskelenir (açık şikâyetteki inceleme için
korunur), adsız puan yorumunda zaman yalnız gün düzeyinde yayımlanır."""

from datetime import datetime

import pytest
from sqlalchemy import select

from app.core.rate_limit import RateLimiter
from app.modules.auth.repository import DELETED_MESSAGE_TEXT, DELETED_SENDER_NAME
from app.modules.events.models import EventRating
from app.modules.messages.models import Message, MessageReport
from cli import prune_notifications
from tests.conftest import login, mk_club, mk_student
from tests.test_attendance_certs_ratings import _attended, past_world


@pytest.fixture(autouse=True)
def _fresh_message_quota(client):
    """M25 mesaj kotası uygulama ömrü boyunca süreç içidir; her test kendi kotasıyla başlar."""
    client.app.state.rate_limits = RateLimiter()


def _world(client, db):
    mgr = mk_student(db, "m@x.edu", "club_manager")
    club = mk_club(db, "A", mgr)
    mk_student(db, "s@x.edu", name="Ayşe Gizli")
    mk_student(db, "adm@x.edu", "admin")
    h = login(client, "s@x.edu")
    ids = []
    for text in ("Telefonum 0555 000 00 00", "Adresim Fırat Mah.", "Sıradan soru"):
        r = client.post(f"/api/v1/clubs/{club.id}/messages", json={"content": text}, headers=h)
        assert r.status_code == 201, r.text
        ids.append(r.json()["id"])
    return h, ids


def _msg(db, mid) -> Message:
    db.expire_all()
    return db.get(Message, mid)


def test_close_account_masks_content_but_keeps_open_reported_message_for_review(client, db_session):
    h, (plain, reported, dismissed) = _world(client, db_session)
    mh = login(client, "m@x.edu")
    for mid in (reported, dismissed):
        r = client.post(f"/api/v1/messages/{mid}/report", json={"reason": "taciz"}, headers=mh)
        assert r.status_code == 201, r.text
    ah = login(client, "adm@x.edu")
    dismissed_report = db_session.scalar(
        select(MessageReport.id).where(MessageReport.message_id == dismissed)
    )
    r = client.post(
        f"/api/v1/admin/message-reports/{dismissed_report}/resolve",
        json={"action": "dismiss"},
        headers=ah,
    )
    assert r.status_code == 200, r.text
    h = login(client, "s@x.edu")
    assert client.delete("/api/v1/users/me", headers=h).status_code == 204

    row = _msg(db_session, plain)
    assert (row.content, row.sender_name, row.sender_id) == (
        DELETED_MESSAGE_TEXT,
        DELETED_SENDER_NAME,
        None,
    )
    assert _msg(db_session, dismissed).content == DELETED_MESSAGE_TEXT  # şikâyet kapalıydı
    kept = _msg(db_session, reported)
    assert kept.content == "Adresim Fırat Mah." and kept.sender_name == DELETED_SENDER_NAME
    assert kept.sender_id is not None  # sonradan maskelemek için bağ (kapalı, adsız hesap)

    # Kulüp gelen kutusunda ad ve maskelenmiş içerik
    mh = login(client, "m@x.edu")
    inbox = client.get("/api/v1/messages", params={"scope": "inbox"}, headers=mh).json()
    texts = {i["id"]: (i["content"], i["sender_name"]) for i in inbox["items"]}
    assert texts[plain] == (DELETED_MESSAGE_TEXT, DELETED_SENDER_NAME)

    # İnceleme (M13.2) içeriği hâlâ açabilir; bekleyen temizlik dokunmaz
    report_id = db_session.scalar(
        select(MessageReport.id).where(MessageReport.message_id == reported)
    )
    ah = login(client, "adm@x.edu")
    review = client.post(f"/api/v1/admin/message-reports/{report_id}/review", headers=ah)
    assert review.status_code == 200 and review.json()["message"]["content"] == "Adresim Fırat Mah."
    assert prune_notifications.run(db_session)["closed_account_messages"] == 0
    assert _msg(db_session, reported).content == "Adresim Fırat Mah."

    # Karar sonrası günlük temizlik maskeler ve bağı kaldırır
    r = client.post(
        f"/api/v1/admin/message-reports/{report_id}/resolve", json={"action": "hide"}, headers=ah
    )
    assert r.status_code == 200
    assert prune_notifications.run(db_session)["closed_account_messages"] == 1
    row = _msg(db_session, reported)
    assert (row.content, row.sender_id, row.is_hidden) == (DELETED_MESSAGE_TEXT, None, True)
    assert prune_notifications.run(db_session)["closed_account_messages"] == 0  # idempotent


def test_active_senders_messages_are_never_touched_by_cleanup(client, db_session):
    _h, ids = _world(client, db_session)
    assert prune_notifications.run(db_session)["closed_account_messages"] == 0
    assert _msg(db_session, ids[0]).content == "Telefonum 0555 000 00 00"


def test_public_rating_exposes_only_the_istanbul_day(client, db_session):
    ev, s = past_world(db_session)
    _attended(db_session, ev, s, ["ali"])
    h = login(client, "ali@x.edu")
    client.post(f"/api/v1/events/{ev.id}/ratings", json={"score": 5, "comment": "İyi"}, headers=h)
    row = db_session.scalar(select(EventRating))
    row.rated_at = datetime(2026, 11, 30, 22, 30, 15)  # UTC → Türkiye'de 1 Aralık 01:30
    db_session.commit()
    (item,) = client.get(f"/api/v1/events/{ev.id}/ratings").json()["items"]
    assert item == {"score": 5, "comment": "İyi", "rated_on": "2026-12-01"}
    mine = client.get(f"/api/v1/events/{ev.id}/ratings/me", headers=h).json()
    assert mine["rated_on"] == "2026-12-01" and "rated_at" not in mine
