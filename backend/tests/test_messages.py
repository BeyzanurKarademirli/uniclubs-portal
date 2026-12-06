from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta
from threading import Event
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select
from sqlalchemy.exc import IntegrityError, StatementError
from sqlalchemy.orm import Session, sessionmaker

from app.core import mailer, rate_limit
from app.core.database import Base, get_db, make_engine
from app.core.errors import ErrorResponse
from app.core.rate_limit import RateLimiter
from app.core.security import ACCESS_COOKIE, CSRF_COOKIE, create_access_token
from app.main import create_app
from app.modules.auth.models import RevokedSession, User
from app.modules.clubs.models import Club
from app.modules.messages.models import Message
from app.modules.messages.schemas import MessageOut, MessagePage
from app.modules.notifications.models import Notification, NotificationPreference
from app.modules.notifications.service import notify
from cli import prune_notifications
from tests.conftest import mk_club, mk_student

MESSAGES = "/api/v1/messages"


@contextmanager
def _messaging_app(database):
    app = create_app()
    app.dependency_overrides[get_db] = database
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client, app


@pytest.fixture
def messaging(db_session):
    def database():
        # Hata yanıtı da gerçek istek sonunda açık işlemi bırakır.
        try:
            yield db_session
        finally:
            if db_session.in_transaction():
                db_session.rollback()

    with _messaging_app(database) as api:
        yield api


@pytest.fixture
def parties(db_session):
    sender = mk_student(db_session, "sender@x.edu", name="Çağla Çelik")
    manager = mk_student(db_session, "manager@x.edu", "club_manager", name="Kulüp Yöneticisi")
    club = mk_club(db_session, manager=manager)
    return SimpleNamespace(sender=sender, manager=manager, club=club)


def _headers(user):
    token = create_access_token(user.id, user.role, token_version=user.token_version)
    return {"Authorization": f"Bearer {token}"}


def _send(client, club, user, content="Merhaba"):
    return client.post(
        f"/api/v1/clubs/{club.id}/messages", headers=_headers(user), json={"content": content}
    )


def _reply(client, message_id, user, content="Yanıt"):
    return client.post(
        f"{MESSAGES}/{message_id}/reply", headers=_headers(user), json={"content": content}
    )


def _list(client, user, **params):
    return client.get(MESSAGES, headers=_headers(user), params=params)


def _read(client, message_id, user):
    return client.patch(f"{MESSAGES}/{message_id}/read", headers=_headers(user))


def _assign_manager(client, club_id, admin_headers, manager_email):
    return client.patch(
        f"/api/v1/clubs/{club_id}/manager",
        headers=admin_headers,
        json={"email": manager_email},
    )


def _out(response, status=201):
    assert response.status_code == status, response.text
    return MessageOut.model_validate_json(response.content, strict=True)


def _page(response):
    assert response.status_code == 200, response.text
    return MessagePage.model_validate_json(response.content, strict=True)


def _error(response, status, code):
    assert response.status_code == status, response.text
    assert ErrorResponse.model_validate_json(response.content, strict=True).code == code


def _count(db, model):
    return db.scalar(select(func.count()).select_from(model))


def _stored(db, message):
    db.add(message)
    db.flush()
    return message


def test_tc28_content_boundaries_and_session_identity(messaging, db_session, parties):
    client, _ = messaging
    endpoint = f"/api/v1/clubs/{parties.club.id}/messages"
    headers = _headers(parties.sender)
    for content in ("", " \t\n", "ğ" * 1001, "abc\x00def", None):
        _error(
            client.post(endpoint, headers=headers, json={"content": content}),
            422,
            "validation_error",
        )
    _error(
        client.post(
            endpoint,
            headers={**headers, "X-User-Id": str(parties.manager.id)},
            json={
                "content": "Merhaba",
                "sender_id": parties.manager.id,
                "sender_name": "Sahte",
                "role": "club_manager",
            },
        ),
        422,
        "validation_error",
    )
    short = _out(
        client.post(endpoint, headers={**headers, "X-User-Id": "1"}, json={"content": " ü "})
    )
    long = _out(_send(client, parties.club, parties.sender, "ş" * 1000))
    plain = _out(_send(client, parties.club, parties.sender, "<b>Merhaba</b>"))
    assert (short.content, len(long.content), plain.content) == ("ü", 1000, "<b>Merhaba</b>")
    row = db_session.get(Message, short.id)
    assert (row.sender_id, row.receiver_club_id, row.parent_id, row.message_kind) == (
        parties.sender.id,
        parties.club.id,
        None,
        "root",
    )
    assert short.sender_name == parties.sender.student.full_name
    assert set(short.model_dump()) == {
        "id",
        "receiver_club_id",
        "parent_id",
        "sender_name",
        "content",
        "sent_at",
        "is_read",
        "is_hidden",
    }
    assert _count(db_session, Message) == 3


def test_unauthenticated_and_invalid_cookie_csrf_are_rejected(messaging, db_session, parties):
    client, _ = messaging
    endpoint = f"/api/v1/clubs/{parties.club.id}/messages"
    _error(client.post(endpoint, json={"content": "Mesaj"}), 401, "unauthenticated")
    _error(client.get(MESSAGES), 401, "unauthenticated")
    client.cookies.set(ACCESS_COOKIE, create_access_token(parties.sender.id, parties.sender.role))
    client.cookies.set(CSRF_COOKIE, "test-csrf")
    for headers in ({}, {"X-CSRF-Token": "wrong"}):
        _error(
            client.post(endpoint, json={"content": "Mesaj"}, headers=headers), 403, "csrf_failed"
        )
    assert _count(db_session, Message) == 0
    _out(client.post(endpoint, json={"content": "Mesaj"}, headers={"X-CSRF-Token": "test-csrf"}))
    root = _page(client.get(MESSAGES)).items[0]
    client.cookies.set(ACCESS_COOKIE, create_access_token(parties.manager.id, parties.manager.role))
    _error(client.patch(f"{MESSAGES}/{root.id}/read"), 403, "csrf_failed")
    _error(
        client.post(f"{MESSAGES}/{root.id}/reply", json={"content": "Yanıt"}), 403, "csrf_failed"
    )
    assert not db_session.get(Message, root.id).is_read
    assert _count(db_session, Message) == 1


@pytest.mark.parametrize("loss", ["logout", "expired", "inactive"])
def test_unusable_sessions_cannot_read_or_write(messaging, db_session, parties, loss):
    client, _ = messaging
    root = _out(_send(client, parties.club, parties.sender))
    auth = client.post(
        "/api/v1/auth/token",
        data={"username": parties.manager.email, "password": "Passw0rd!x"},
    )
    assert auth.status_code == 200, auth.text
    headers = {"Authorization": f"Bearer {auth.json()['access_token']}"}
    assert _page(_list(client, parties.manager, scope="inbox")).items == [root]
    if loss == "logout":
        # D-025: çıkış yalnız bu oturumu (sid) iptal eder; token_version değişmez
        token_version = parties.manager.token_version
        assert client.post("/api/v1/auth/logout", headers=headers).status_code == 204
        db_session.refresh(parties.manager)
        assert parties.manager.token_version == token_version
        assert db_session.scalar(select(func.count()).select_from(RevokedSession)) == 1
    elif loss == "inactive":
        parties.manager.is_active = False
        db_session.commit()
    else:
        token = create_access_token(
            parties.manager.id,
            parties.manager.role,
            token_version=parties.manager.token_version,
            orig_iat=0,
        )
        headers = {"Authorization": f"Bearer {token}"}

    responses = [
        client.get(MESSAGES, params={"scope": "inbox", "thread_id": root.id}, headers=headers),
        client.post(
            f"/api/v1/clubs/{parties.club.id}/messages", headers=headers, json={"content": "Mesaj"}
        ),
        client.post(f"{MESSAGES}/{root.id}/reply", headers=headers, json={"content": "Yanıt"}),
        client.patch(f"{MESSAGES}/{root.id}/read", headers=headers),
    ]
    for response in responses:
        _error(response, 401, "unauthenticated")
    assert not db_session.get(Message, root.id).is_read
    assert _count(db_session, Message) == 1
    assert _count(db_session, Notification) == 0 and mailer.outbox == []


def test_overflowing_and_nonpositive_path_ids_are_validation_errors(messaging, db_session, parties):
    client, _ = messaging
    headers = _headers(parties.manager)
    for invalid_id in (0, 2**31):
        for response in (
            client.post(
                f"/api/v1/clubs/{invalid_id}/messages", headers=headers, json={"content": "Mesaj"}
            ),
            client.post(
                f"{MESSAGES}/{invalid_id}/reply", headers=headers, json={"content": "Yanıt"}
            ),
            client.patch(f"{MESSAGES}/{invalid_id}/read", headers=headers),
            _list(client, parties.manager, scope="inbox", thread_id=invalid_id),
        ):
            _error(response, 422, "validation_error")
    assert _count(db_session, Message) == 0


def test_new_messages_require_publicly_open_club(messaging, db_session, parties):
    client, _ = messaging
    for attribute in ("is_active", "is_approved"):
        setattr(parties.club, attribute, False)
        db_session.commit()
        _error(_send(client, parties.club, parties.manager), 404, "not_found")
        setattr(parties.club, attribute, True)
        db_session.commit()
    missing = client.post(
        "/api/v1/clubs/2147483647/messages",
        headers=_headers(parties.sender),
        json={"content": "Mesaj"},
    )
    _error(missing, 404, "not_found")
    assert _count(db_session, Message) == 0
    no_profile = User(email="no-profile@x.edu", hashed_password="fixture")
    db_session.add(no_profile)
    db_session.commit()
    assert _out(_send(client, parties.club, no_profile)).sender_name == "Kullanıcı"


def test_tc23_private_threads_counts_and_mutations(messaging, db_session, parties):
    client, _ = messaging
    stranger = mk_student(db_session, "stranger@x.edu")
    admin = mk_student(db_session, "admin@x.edu", "admin")
    other_manager = mk_student(db_session, "other-manager@x.edu", "club_manager")
    mk_club(db_session, "Diğer Kulüp", other_manager)
    root = _out(_send(client, parties.club, parties.sender, "Özel ana mesaj"))
    reply = _out(_reply(client, root.id, parties.manager, "Özel yanıt"))
    admin_root = _out(_send(client, parties.club, admin, "Yöneticinin kendi mesajı"))
    baseline = (_count(db_session, Message), _count(db_session, Notification), list(mailer.outbox))
    for stranger_user in (stranger, admin, other_manager):
        for scope in ("sent", "inbox"):
            listing = _page(_list(client, stranger_user, scope=scope, size=1))
            expected_ids = [admin_root.id] if stranger_user is admin and scope == "sent" else []
            assert [r.id for r in listing.items] == expected_ids
            assert (listing.total, listing.unread) == (len(expected_ids), 0)
            assert all("Özel" not in r.content for r in listing.items)
            for object_id in (root.id, reply.id):
                blocked = _list(client, stranger_user, scope=scope, thread_id=object_id)
                missing = _list(client, stranger_user, scope=scope, thread_id=2147483647)
                _error(blocked, 404, "not_found")
                assert blocked.json() == missing.json()
        _error(_reply(client, root.id, stranger_user), 404, "not_found")
        _error(_read(client, root.id, stranger_user), 404, "not_found")
    _error(_reply(client, root.id, parties.sender), 404, "not_found")
    _error(_read(client, root.id, parties.sender), 404, "not_found")
    _error(_reply(client, reply.id, parties.manager), 404, "not_found")
    _error(_read(client, reply.id, parties.manager), 404, "not_found")
    assert _page(_list(client, admin, thread_id=admin_root.id)).thread == admin_root
    assert _page(_list(client, parties.sender, thread_id=root.id)).items == [reply]
    assert (
        _page(_list(client, parties.manager)).total == 0
    )  # Yöneticinin yanıtı bir gönderilen kök değildir.
    assert (
        _count(db_session, Message),
        _count(db_session, Notification),
        list(mailer.outbox),
    ) == baseline
    assert not db_session.get(Message, root.id).is_read


def test_inbox_and_read_share_root_scope_and_get_never_marks_read(messaging, db_session, parties):
    client, _ = messaging
    first = _out(_send(client, parties.club, parties.sender))
    second = _out(_send(client, parties.club, parties.sender))
    _out(_reply(client, first.id, parties.manager))
    page = _page(_list(client, parties.manager, scope="inbox", page=1, size=1))
    assert (page.items, page.total, page.unread) == ([second], 2, 2)
    thread = _page(_list(client, parties.manager, scope="inbox", thread_id=first.id))
    assert (thread.thread, thread.unread) == (first, 2)
    assert [
        r.is_read for r in db_session.scalars(select(Message).where(Message.parent_id.is_(None)))
    ] == [False, False]
    for _ in range(2):
        assert _out(_read(client, first.id, parties.manager), 200).is_read
    assert _page(_list(client, parties.manager, scope="inbox", size=1)).unread == 1
    assert _page(_list(client, parties.sender)).unread == 0


def test_root_and_reply_pagination_break_timestamp_ties_by_id(messaging, db_session, parties):
    client, _ = messaging
    same_time = datetime(2026, 1, 1)
    roots = [
        _stored(
            db_session,
            Message(
                sender_id=parties.sender.id,
                receiver_club_id=parties.club.id,
                sender_name="Gönderen",
                content=f"{i}",
                sent_at=same_time,
                message_kind="root",
            ),
        )
        for i in range(101)
    ]
    children = [
        _stored(
            db_session,
            Message(
                sender_id=parties.manager.id,
                receiver_club_id=parties.club.id,
                parent_id=roots[0].id,
                sender_name="Yönetici",
                content=f"Yanıt {i}",
                sent_at=same_time,
                message_kind="reply",
            ),
        )
        for i in range(101)
    ]
    db_session.commit()
    a = _page(_list(client, parties.manager, scope="inbox", size=100))
    b = _page(_list(client, parties.manager, scope="inbox", size=100, page=2))
    assert [m.id for m in a.items + b.items] == [m.id for m in reversed(roots)]
    assert a.total == b.unread == 101
    p1 = _page(_list(client, parties.sender, thread_id=roots[0].id, size=100))
    p2 = _page(_list(client, parties.sender, thread_id=roots[0].id, size=100, page=2))
    assert [m.id for m in p1.items + p2.items] == [m.id for m in children]
    assert p2.total == 101
    beyond = _page(_list(client, parties.sender, page=100_000, size=100))
    assert beyond.items == [] and beyond.total == 101
    _error(_list(client, parties.sender, size=101), 422, "validation_error")
    _error(_list(client, parties.sender, scope="all"), 422, "validation_error")
    _error(_list(client, parties.sender, thread_id=10**30), 422, "validation_error")


def test_tc27_reply_notification_contains_only_generic_data(messaging, db_session, parties):
    client, _ = messaging
    root = _out(_send(client, parties.club, parties.sender))
    responses = [_out(_reply(client, root.id, parties.manager, "Gizli yanıt")) for _ in range(2)]
    assert responses[0].id != responses[1].id
    assert all(r.parent_id == root.id and r.receiver_club_id == parties.club.id for r in responses)
    assert _page(_list(client, parties.sender, thread_id=root.id)).items == responses
    rows = list(db_session.scalars(select(Notification).order_by(Notification.id)))
    assert len(rows) == 2
    assert all(n.dedupe_key is None for n in rows)
    assert all(n.user_id == parties.sender.id and n.type == "message_reply" for n in rows)
    assert all(n.url == f"/messages?t={root.id}" and "Gizli" not in n.title + n.body for n in rows)
    assert [mail["to"] for mail in mailer.outbox] == [parties.sender.email] * 2
    assert all("Gizli" not in mail["body"] for mail in mailer.outbox)


def test_pruned_reply_has_distinct_following_notification(messaging, db_session, parties):
    client, _ = messaging
    root = _out(_send(client, parties.club, parties.sender))
    first = _out(_reply(client, root.id, parties.manager))
    now = datetime(2026, 12, 2)
    db_session.get(Message, root.id).sent_at = now - timedelta(days=360)
    db_session.get(Message, first.id).sent_at = now - timedelta(days=366)
    db_session.commit()
    assert prune_notifications.run(db_session, include_all=True, now=now)["messages"] == 1
    second = _out(_reply(client, root.id, parties.manager))
    assert second.id > first.id
    assert _count(db_session, Notification) == len(mailer.outbox) == 2


@pytest.mark.parametrize("db_error", [False, True], ids=["runtime", "sql"])
def test_reply_preserves_email_preference_and_rolls_back_pending_mail(
    messaging, db_session, parties, monkeypatch, caplog, db_error
):
    client, _ = messaging
    root = _out(_send(client, parties.club, parties.sender))
    pref = NotificationPreference(user_id=parties.sender.id, email_enabled=False)
    db_session.add(pref)
    db_session.commit()
    _out(_reply(client, root.id, parties.manager))
    assert _count(db_session, Notification) == 1 and mailer.outbox == []
    pref.email_enabled = True
    db_session.commit()

    def fail_commit():
        assert db_session.info["pending_emails"][0][0] == parties.sender.email
        assert mailer.outbox == []
        db_session.flush()
        assert _count(db_session, Message) == 3
        assert _count(db_session, Notification) == 2
        if db_error:
            raise StatementError("fixture", "INSERT", {"content": "özel fixture metni"}, None)
        raise RuntimeError("fixture commit failure")

    with monkeypatch.context() as patch:
        patch.setattr(db_session, "commit", fail_commit)
        _error(_reply(client, root.id, parties.manager), 500, "internal_error")
    assert _count(db_session, Message) == 2
    assert _count(db_session, Notification) == 1
    assert not db_session.info.get("pending_emails") and mailer.outbox == []
    if db_error:
        assert "StatementError" in caplog.text
        assert "özel fixture metni" not in caplog.text


@pytest.mark.postgres
@pytest.mark.parametrize("commit_outer", [True, False], ids=["commit", "rollback"])
def test_reply_mail_waits_for_outer_transaction_after_a_savepoint(
    messaging, db_session, parties, monkeypatch, commit_outer
):
    client, _ = messaging
    root = _out(_send(client, parties.club, parties.sender))
    original_notify = notify
    original_commit = db_session.commit

    def queue_after_savepoint(db, *args, **kwargs):
        # M13 aynı işlemde birden çok bildirimi ana commit'e kadar kuyrukta tutar.
        with db.begin_nested():
            assert _count(db, Message) == 2
        assert mailer.outbox == []
        result = original_notify(db, *args, **kwargs)
        original_notify(db, parties.sender.id, "message_reply", "İkinci bildirim")
        return result

    def finish_transaction():
        db_session.flush()
        assert _count(db_session, Message) == 2
        assert _count(db_session, Notification) == 2
        assert len(db_session.info["pending_emails"]) == 2 and mailer.outbox == []
        if not commit_outer:
            raise RuntimeError("fixture outer rollback")
        original_commit()

    with monkeypatch.context() as patch:
        patch.setattr("app.modules.messages.service.notify", queue_after_savepoint)
        patch.setattr(db_session, "commit", finish_transaction)
        response = _reply(client, root.id, parties.manager)
    if commit_outer:
        _out(response)
        assert _count(db_session, Message) == 2
        assert _count(db_session, Notification) == 2
        assert [email["to"] for email in mailer.outbox] == [parties.sender.email] * 2
        assert len({email["subject"] for email in mailer.outbox}) == 2
    else:
        _error(response, 500, "internal_error")
        assert _count(db_session, Message) == 1
        assert _count(db_session, Notification) == 0 and mailer.outbox == []
    assert not db_session.info.get("pending_emails")


def test_retention_detached_reply_never_appears_as_new_conversation(messaging, db_session, parties):
    client, _ = messaging
    now = datetime(2026, 12, 2)
    root = _out(_send(client, parties.club, parties.sender))
    reply = _out(_reply(client, root.id, parties.manager, "Süre sonu yanıtı"))
    db_session.get(Message, root.id).sent_at = now - timedelta(days=366)
    db_session.get(Message, reply.id).sent_at = now - timedelta(days=350)
    db_session.commit()
    assert prune_notifications.run(db_session, include_all=True, now=now)["messages"] == 1
    db_session.expire_all()
    assert db_session.get(Message, root.id) is None
    survivor = db_session.get(Message, reply.id)
    assert survivor is not None and survivor.parent_id is None and survivor.message_kind == "reply"
    assert _count(db_session, Message) == 1
    for actor in (parties.sender, parties.manager):
        for scope in ("sent", "inbox"):
            page = _page(_list(client, actor, scope=scope))
            assert (page.items, page.total, page.unread) == ([], 0, 0)
            for identifier in (root.id, reply.id):
                _error(_list(client, actor, scope=scope, thread_id=identifier), 404, "not_found")
    assert db_session.get(Message, reply.id).content == "Süre sonu yanıtı"


def test_old_notification_link_does_not_open_a_later_root(messaging, db_session, parties):
    client, _ = messaging
    now = datetime(2026, 12, 2)
    original = _out(_send(client, parties.club, parties.sender))
    reply = _out(_reply(client, original.id, parties.manager))
    notification = db_session.scalar(select(Notification))
    link = urlsplit(notification.url)
    stale_id = int(parse_qs(link.query)["t"][0])
    assert link.path == "/messages" and stale_id == original.id
    for obsolete in (original.id, reply.id):
        db_session.get(Message, obsolete).sent_at = now - timedelta(days=366)
    db_session.commit()
    assert prune_notifications.run(db_session, include_all=True, now=now)["messages"] == 2
    assert _count(db_session, Message) == 0 and _count(db_session, Notification) == 1

    new = _out(_send(client, parties.club, parties.sender, "Yeni konuşma"))
    assert new.id > reply.id
    assert _page(_list(client, parties.sender)).items == [new]
    _error(_list(client, parties.sender, thread_id=stale_id), 404, "not_found")
    _error(_list(client, parties.manager, scope="inbox", thread_id=stale_id), 404, "not_found")


def test_inconsistent_reply_relationship_is_excluded(messaging, db_session, parties):
    client, _ = messaging
    root = _out(_send(client, parties.club, parties.sender))
    another = _out(_send(client, parties.club, parties.sender))
    valid = _out(_reply(client, root.id, parties.manager))
    wrong_club = mk_club(db_session, "Başka kulüp")
    _stored(
        db_session,
        Message(
            sender_id=parties.manager.id,
            receiver_club_id=wrong_club.id,
            parent_id=root.id,
            sender_name="Yönetici",
            content="Yanlış kulüp",
            message_kind="reply",
        ),
    )
    nested = _stored(
        db_session,
        Message(
            sender_id=parties.manager.id,
            receiver_club_id=parties.club.id,
            parent_id=valid.id,
            sender_name="Yönetici",
            content="İç içe yanıt",
            message_kind="reply",
        ),
    )
    db_session.commit()
    assert _page(_list(client, parties.sender, thread_id=root.id)).items == [valid]
    assert _page(_list(client, parties.sender, thread_id=another.id)).items == []
    _error(_list(client, parties.sender, thread_id=nested.id), 404, "not_found")
    _error(_list(client, parties.manager, scope="inbox", thread_id=valid.id), 404, "not_found")


def test_unknown_historical_rows_are_excluded_from_lists_and_counts(messaging, db_session, parties):
    client, _ = messaging
    root = _out(_send(client, parties.club, parties.sender))
    historical_null = _stored(
        db_session,
        Message(
            sender_id=parties.sender.id,
            receiver_club_id=parties.club.id,
            sender_name="Gönderen",
            content="Bağlantısız eski kayıt",
        ),
    )
    historical_linked = _stored(
        db_session,
        Message(
            sender_id=parties.manager.id,
            receiver_club_id=parties.club.id,
            parent_id=root.id,
            sender_name="Yönetici",
            content="Bağlantılı eski kayıt",
            message_kind="unknown",
        ),
    )
    db_session.commit()
    assert historical_null.message_kind == historical_linked.message_kind == "unknown"
    assert _page(_list(client, parties.sender)).items == [root]
    inbox = _page(_list(client, parties.manager, scope="inbox"))
    assert (inbox.items, inbox.unread, inbox.total) == ([root], 1, 1)
    assert _page(_list(client, parties.sender, thread_id=root.id)).items == []
    for identifier in (historical_null.id, historical_linked.id):
        _error(_list(client, parties.sender, thread_id=identifier), 404, "not_found")
        _error(
            _list(client, parties.manager, scope="inbox", thread_id=identifier), 404, "not_found"
        )
        _error(_reply(client, identifier, parties.manager), 404, "not_found")
        _error(_read(client, identifier, parties.manager), 404, "not_found")


@pytest.mark.parametrize("kind", ["root", "reply", "invalid"])
def test_database_rejects_invalid_provenance_or_parent(db_session, parties, kind):
    root = _stored(
        db_session,
        Message(
            sender_id=parties.sender.id,
            receiver_club_id=parties.club.id,
            sender_name="Gönderen",
            content="Gönderilen ileti",
            message_kind="root",
        ),
    )
    db_session.commit()
    row = Message(
        id=root.id + 1,
        sender_id=parties.manager.id,
        receiver_club_id=parties.club.id,
        parent_id=root.id + 1 if kind == "reply" else root.id,
        sender_name="Yönetici",
        content="Geçersiz ilişki",
        message_kind=kind,
    )
    db_session.add(row)
    with pytest.raises(IntegrityError, match="ck_messages_kind_parent"):
        db_session.flush()
    db_session.rollback()
    assert _count(db_session, Message) == 1


def test_account_anonymization_does_not_create_new_rights_or_notification(
    messaging, db_session, parties
):
    client, _ = messaging
    sender_headers = _headers(parties.sender)
    root = _out(_send(client, parties.club, parties.sender))
    assert client.delete("/api/v1/users/me", headers=sender_headers).status_code == 204
    row = db_session.get(Message, root.id)
    assert row.sender_id is None and row.sender_name == "Silinmiş Kullanıcı"
    _error(client.get(MESSAGES, headers=sender_headers), 401, "unauthenticated")
    thread = _page(_list(client, parties.manager, scope="inbox", thread_id=root.id))
    assert thread.thread.sender_name == "Silinmiş Kullanıcı"
    _out(_reply(client, root.id, parties.manager))
    assert _count(db_session, Notification) == 0 and mailer.outbox == []


def test_manager_handover_and_reassignment_follow_current_ownership(messaging, db_session, parties):
    client, _ = messaging
    admin = mk_student(db_session, "admin@x.edu", "admin")
    root = _out(_send(client, parties.club, parties.sender))
    previous_reply = _out(_reply(client, root.id, parties.manager))
    own = _out(_send(client, parties.club, parties.manager, "Yöneticinin başlattığı konuşma"))
    replacement = mk_student(db_session, "replacement@x.edu")
    changed = _assign_manager(client, parties.club.id, _headers(admin), replacement.email)
    assert changed.status_code == 200, changed.text
    assert (parties.manager.role, replacement.role) == ("student", "club_manager")
    former_inbox = _page(_list(client, parties.manager, scope="inbox"))
    assert (former_inbox.items, former_inbox.total, former_inbox.unread) == ([], 0, 0)
    _error(_list(client, parties.manager, scope="inbox", thread_id=root.id), 404, "not_found")
    _error(_list(client, parties.manager, thread_id=root.id), 404, "not_found")
    _error(_reply(client, root.id, parties.manager), 404, "not_found")
    _error(_read(client, root.id, parties.manager), 404, "not_found")
    assert _page(_list(client, parties.manager)).items == [own]
    assert _page(_list(client, parties.sender, thread_id=root.id)).items == [previous_reply]
    inbox = _page(_list(client, replacement, scope="inbox"))
    assert (inbox.items, inbox.total, inbox.unread) == ([own, root], 2, 2)
    assert _page(_list(client, replacement, scope="inbox", thread_id=root.id)).items == [
        previous_reply
    ]
    assert _out(_read(client, root.id, replacement), 200).is_read
    new_reply = _out(_reply(client, root.id, replacement))
    assert _page(_list(client, parties.sender, thread_id=root.id)).items == [
        previous_reply,
        new_reply,
    ]

    reverted = _assign_manager(client, parties.club.id, _headers(admin), parties.manager.email)
    assert reverted.status_code == 200, reverted.text
    inbox = _page(_list(client, parties.manager, scope="inbox"))
    assert ([item.id for item in inbox.items], inbox.unread) == ([own.id, root.id], 1)
    assert _page(_list(client, parties.manager, scope="inbox", thread_id=root.id)).items == [
        previous_reply,
        new_reply,
    ]
    assert _page(_list(client, replacement, scope="inbox")).total == 0
    _error(_list(client, replacement, scope="inbox", thread_id=root.id), 404, "not_found")
    assert _count(db_session, Notification) == len(mailer.outbox) == 2


def test_message_provenance_survives_app_restart_with_file_database(tmp_path):
    url = f"sqlite:///{tmp_path / 'messaging.db'}"
    engine = make_engine(url)
    try:
        Base.metadata.create_all(engine)
        session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
        with session() as db:
            sender = mk_student(db, "sender@x.edu")
            manager = mk_student(db, "manager@x.edu", "club_manager")
            club = mk_club(db, manager=manager)

        def database() -> Iterator[Session]:
            with session() as db:
                yield db

        with _messaging_app(database) as (client, _):
            root = _out(_send(client, club, sender))
            reply = _out(_reply(client, root.id, manager))
    finally:
        engine.dispose()

    engine = make_engine(url)
    try:
        session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
        with _messaging_app(database) as (client, _):
            assert _page(_list(client, sender)).items == [root]
            assert _page(_list(client, manager, scope="inbox")).items == [root]
            assert _page(_list(client, sender, thread_id=root.id)).items == [reply]
        with session() as db:
            assert db.get(Message, root.id).message_kind == "root"
            assert db.get(Message, reply.id).message_kind == "reply"
            assert db.scalar(select(Notification)).url == f"/messages?t={root.id}"
    finally:
        engine.dispose()


@pytest.mark.concurrency
@pytest.mark.parametrize("operation", ["reply", "read"])
def test_manager_handover_serializes_with_former_manager_write(concurrent_db, operation):
    sessions = concurrent_db
    engine = sessions.kw["bind"]
    with sessions() as db:
        sender = mk_student(db, "sender@x.edu")
        former = mk_student(db, "manager@x.edu", "club_manager")
        admin = mk_student(db, "admin@x.edu", "admin")
        replacement = mk_student(db, "replacement@x.edu")
        club = mk_club(db, manager=former)
        former_headers, admin_headers = _headers(former), _headers(admin)

    def database():
        with sessions() as db:
            yield db

    with _messaging_app(database) as (client, _):
        root = _out(_send(client, club, sender))
        assignment_has_written = Event()
        allow_assignment_commit = Event()
        mutation_waiting = Event()
        lock_acquired = Event()

        def hold_assignment(db, _flush_context):
            if any(isinstance(row, Club) and row.id == club.id for row in db.dirty):
                assignment_has_written.set()
                if not allow_assignment_commit.wait(10):
                    raise RuntimeError("fixture assignment synchronization timed out")

        def request_is_locking(context):
            sql = " ".join(context.statement.upper().split())
            return sql == "BEGIN IMMEDIATE" or ("FROM USERS" in sql and "FOR SHARE" in sql)

        def before_execute(_conn, _cursor, _stmt, _params, context, _many):
            if assignment_has_written.is_set() and request_is_locking(context):
                mutation_waiting.set()

        def after_execute(_conn, _cursor, _stmt, _params, context, _many):
            if assignment_has_written.is_set() and request_is_locking(context):
                lock_acquired.set()

        def former_write():
            if operation == "reply":
                return client.post(
                    f"{MESSAGES}/{root.id}/reply",
                    headers=former_headers,
                    json={"content": "Eşzamanlı yanıt"},
                )
            return client.patch(f"{MESSAGES}/{root.id}/read", headers=former_headers)

        event.listen(sessions.class_, "after_flush", hold_assignment)
        event.listen(engine, "before_cursor_execute", before_execute)
        event.listen(engine, "after_cursor_execute", after_execute)
        try:
            with ThreadPoolExecutor(max_workers=2) as workers:
                assign = workers.submit(
                    _assign_manager, client, club.id, admin_headers, replacement.email
                )
                try:
                    assert assignment_has_written.wait(5)
                    mutation = workers.submit(former_write)
                    assert mutation_waiting.wait(5)
                    assert not lock_acquired.wait(0.25)
                finally:
                    allow_assignment_commit.set()
                assigned = assign.result(timeout=10)
                assert assigned.status_code == 200, assigned.text
                _error(mutation.result(timeout=10), 404, "not_found")
        finally:
            event.remove(sessions.class_, "after_flush", hold_assignment)
            event.remove(engine, "before_cursor_execute", before_execute)
            event.remove(engine, "after_cursor_execute", after_execute)
        assert lock_acquired.is_set()
        with sessions() as db:
            assert db.get(Club, club.id).manager_id == replacement.id
            assert not db.get(Message, root.id).is_read
            assert _count(db, Message) == 1
            assert _count(db, Notification) == 0 and mailer.outbox == []


def test_inactive_club_keeps_party_history_and_blocks_new_replies(messaging, db_session, parties):
    client, _ = messaging
    root = _out(_send(client, parties.club, parties.sender))
    parties.club.is_active = False
    db_session.commit()
    assert _page(_list(client, parties.sender, thread_id=root.id)).thread == root
    assert _page(_list(client, parties.manager, scope="inbox")).items == [root]
    _error(_reply(client, root.id, parties.manager), 404, "not_found")
    assert _count(db_session, Message) == 1 and _count(db_session, Notification) == 0


def test_m25_shares_writes_and_leaves_reads_outside_quota(
    messaging, db_session, parties, monkeypatch
):
    client, _ = messaging
    monkeypatch.setattr(rate_limit, "monotonic", lambda: 1234.0)
    root = _out(_send(client, parties.club, parties.sender))
    for _ in range(4):
        _out(_send(client, parties.club, parties.manager))
        assert _page(_list(client, parties.manager, scope="inbox")).total >= 1
        assert _out(_read(client, root.id, parties.manager), 200).is_read
    _out(_reply(client, root.id, parties.manager))
    for response in (
        _reply(client, root.id, parties.manager),
        _send(client, parties.club, parties.manager),
    ):
        _error(response, 429, "rate_limit_exceeded")
        assert response.headers["Retry-After"] == "60"
        assert response.json()["details"] is None
    assert _count(db_session, Message) == 6
    assert _count(db_session, Notification) == len(mailer.outbox) == 1


def test_m25_capacity_returns_503_before_persistence(messaging, db_session, parties):
    client, app = messaging
    app.state.rate_limits = RateLimiter(max_active_keys=1)
    root = _out(_send(client, parties.club, parties.sender))
    for response in (
        _send(client, parties.club, parties.manager),
        _reply(client, root.id, parties.manager),
    ):
        _error(response, 503, "rate_limiter_unavailable")
        assert response.json()["details"] is None and "Retry-After" not in response.headers
    assert _count(db_session, Message) == 1
    assert _count(db_session, Notification) == 0 and mailer.outbox == []


def test_production_openapi_routes_use_shared_contract(messaging):
    client, _ = messaging
    document = client.get("/openapi.json").json()
    endpoints = {
        ("/api/v1/clubs/{club_id}/messages", "post"): "201",
        (MESSAGES, "get"): "200",
        (f"{MESSAGES}/{{message_id}}/reply", "post"): "201",
        (f"{MESSAGES}/{{message_id}}/read", "patch"): "200",
        (f"{MESSAGES}/{{message_id}}/report", "post"): "201",
    }
    m13_paths = {
        path
        for path in document["paths"]
        if path.endswith("/messages") or path.startswith(f"{MESSAGES}/")
    }
    assert m13_paths == {path for path, _ in endpoints}
    schemas = document["components"]["schemas"]
    for key in ("type", "properties", "required"):
        assert schemas["MessageErrorResponse"][key] == schemas["ErrorResponse"][key]
    for (path, verb), success in endpoints.items():
        responses = document["paths"][path][verb]["responses"]
        statuses = ("401", "404", "422")
        if verb == "post":
            statuses += ("403", "429", "503")
            assert responses["429"]["headers"]["Retry-After"]["schema"]["minimum"] == 1
        if verb == "patch":
            statuses += ("403",)
        for status in statuses:
            error_model = "ErrorResponse" if status == "422" else "MessageErrorResponse"
            assert responses[status]["content"]["application/json"]["schema"] == {
                "$ref": f"#/components/schemas/{error_model}"
            }
        if path.endswith("/report"):
            assert responses["409"]["content"]["application/json"]["schema"] == {
                "$ref": "#/components/schemas/MessageErrorResponse"
            }
        model = {"get": "MessagePage"}.get(verb, "MessageOut")
        if path.endswith("/report"):
            model = "MessageReportOut"
        assert responses[success]["content"]["application/json"]["schema"] == {
            "$ref": f"#/components/schemas/{model}"
        }
