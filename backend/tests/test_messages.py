import os
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Column, ForeignKey, Integer, MetaData, Table, func, select
from sqlalchemy.exc import StatementError

from app.core import mailer, rate_limit
from app.core.database import get_db
from app.core.errors import ErrorResponse
from app.core.rate_limit import RateLimiter
from app.core.security import ACCESS_COOKIE, CSRF_COOKIE, create_access_token
from app.main import create_app
from app.modules.auth.models import User
from app.modules.messages.models import Message
from app.modules.messages.router import create_router
from app.modules.messages.schemas import MessageOut, MessagePage
from app.modules.notifications.models import Notification, NotificationPreference
from cli import prune_notifications
from tests.conftest import mk_club, mk_student

MESSAGES = "/api/v1/messages"
ROOT_EVIDENCE = Table(
    "test_message_evidence",
    MetaData(),
    Column(
        "message_id",
        Integer,
        ForeignKey(Message.__table__.c.id, ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("root_id", Integer),
    Column("manager_id", Integer),
)


class FixtureConversationEvidence:
    """Yalnızca izole uygulamada kullanılan, aynı işleme bağlı test kanıtı."""

    def root_ids(self, *, manager_id=None):
        statement = select(ROOT_EVIDENCE.c.message_id).where(ROOT_EVIDENCE.c.root_id.is_(None))
        if manager_id is not None:
            statement = statement.where(ROOT_EVIDENCE.c.manager_id == manager_id)
        return statement

    def reply_ids(self, root_id):
        return select(ROOT_EVIDENCE.c.message_id).where(ROOT_EVIDENCE.c.root_id == root_id)

    def record(self, db, message, *, manager_id=None):
        db.execute(
            ROOT_EVIDENCE.insert().values(
                message_id=message.id, root_id=message.parent_id, manager_id=manager_id
            )
        )


def isolated_app():
    app = create_app()
    app.include_router(create_router(FixtureConversationEvidence()), prefix="/api/v1")
    return app


@pytest.fixture
def message_db(request):
    if os.environ.get("TEST_POSTGRES_URL"):
        sessions = request.getfixturevalue("concurrent_db")
        with sessions() as db:
            yield db
    else:
        yield request.getfixturevalue("db_session")


@pytest.fixture
def messaging(message_db):
    engine = message_db.get_bind()
    ROOT_EVIDENCE.create(engine)
    app = isolated_app()

    def database():
        # Hata yanıtı da gerçek istek sonunda açık işlemi bırakır.
        try:
            yield message_db
        finally:
            if message_db.in_transaction():
                message_db.rollback()

    app.dependency_overrides[get_db] = database
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            yield client, app
    finally:
        message_db.rollback()
        ROOT_EVIDENCE.drop(engine)


@pytest.fixture
def parties(message_db):
    sender = mk_student(message_db, "sender@x.edu", name="Çağla Çelik")
    manager = mk_student(message_db, "manager@x.edu", "club_manager", name="Kulüp Yöneticisi")
    club = mk_club(message_db, manager=manager)
    return SimpleNamespace(sender=sender, manager=manager, club=club)


def _headers(user):
    return {"Authorization": f"Bearer {create_access_token(user.id, user.role)}"}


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


def _stored(db, message, *, manager_id=None):
    db.add(message)
    db.flush()
    FixtureConversationEvidence().record(db, message, manager_id=manager_id)
    return message


def test_tc28_content_boundaries_and_session_identity(messaging, message_db, parties):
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
    row = message_db.get(Message, short.id)
    assert (row.sender_id, row.receiver_club_id, row.parent_id) == (
        parties.sender.id,
        parties.club.id,
        None,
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
    }
    assert _count(message_db, Message) == 3


def test_unauthenticated_and_invalid_cookie_csrf_are_rejected(messaging, message_db, parties):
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
    assert _count(message_db, Message) == 0
    _out(client.post(endpoint, json={"content": "Mesaj"}, headers={"X-CSRF-Token": "test-csrf"}))
    root = _page(client.get(MESSAGES)).items[0]
    client.cookies.set(ACCESS_COOKIE, create_access_token(parties.manager.id, parties.manager.role))
    _error(client.patch(f"{MESSAGES}/{root.id}/read"), 403, "csrf_failed")
    _error(
        client.post(f"{MESSAGES}/{root.id}/reply", json={"content": "Yanıt"}), 403, "csrf_failed"
    )
    assert not message_db.get(Message, root.id).is_read
    assert _count(message_db, Message) == 1


def test_new_messages_require_publicly_open_club(messaging, message_db, parties):
    client, _ = messaging
    for attribute in ("is_active", "is_approved"):
        setattr(parties.club, attribute, False)
        message_db.commit()
        _error(_send(client, parties.club, parties.manager), 404, "not_found")
        setattr(parties.club, attribute, True)
        message_db.commit()
    missing = client.post(
        "/api/v1/clubs/2147483647/messages",
        headers=_headers(parties.sender),
        json={"content": "Mesaj"},
    )
    _error(missing, 404, "not_found")
    assert _count(message_db, Message) == 0
    no_profile = User(email="no-profile@x.edu", hashed_password="fixture")
    message_db.add(no_profile)
    message_db.commit()
    assert _out(_send(client, parties.club, no_profile)).sender_name == "Kullanıcı"


def test_tc23_private_threads_counts_and_mutations(messaging, message_db, parties):
    client, _ = messaging
    stranger = mk_student(message_db, "stranger@x.edu")
    admin = mk_student(message_db, "admin@x.edu", "admin")
    other_manager = mk_student(message_db, "other-manager@x.edu", "club_manager")
    mk_club(message_db, "Diğer Kulüp", other_manager)
    root = _out(_send(client, parties.club, parties.sender, "Özel ana mesaj"))
    reply = _out(_reply(client, root.id, parties.manager, "Özel yanıt"))
    admin_root = _out(_send(client, parties.club, admin, "Yöneticinin kendi mesajı"))
    baseline = (_count(message_db, Message), _count(message_db, Notification), list(mailer.outbox))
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
        _count(message_db, Message),
        _count(message_db, Notification),
        list(mailer.outbox),
    ) == baseline
    assert not message_db.get(Message, root.id).is_read


def test_inbox_and_read_share_root_scope_and_get_never_marks_read(messaging, message_db, parties):
    client, _ = messaging
    first = _out(_send(client, parties.club, parties.sender))
    second = _out(_send(client, parties.club, parties.sender))
    _out(_reply(client, first.id, parties.manager))
    page = _page(_list(client, parties.manager, scope="inbox", page=1, size=1))
    assert (page.items, page.total, page.unread) == ([second], 2, 2)
    thread = _page(_list(client, parties.manager, scope="inbox", thread_id=first.id))
    assert (thread.thread, thread.unread) == (first, 2)
    assert [
        r.is_read for r in message_db.scalars(select(Message).where(Message.parent_id.is_(None)))
    ] == [False, False]
    for _ in range(2):
        assert _out(_read(client, first.id, parties.manager), 200).is_read
    assert _page(_list(client, parties.manager, scope="inbox", size=1)).unread == 1
    assert _page(_list(client, parties.sender)).unread == 0


def test_root_and_reply_pagination_break_timestamp_ties_by_id(messaging, message_db, parties):
    client, _ = messaging
    same_time = datetime(2026, 1, 1)
    roots = [
        _stored(
            message_db,
            Message(
                sender_id=parties.sender.id,
                receiver_club_id=parties.club.id,
                sender_name="Gönderen",
                content=f"{i}",
                sent_at=same_time,
            ),
            manager_id=parties.manager.id,
        )
        for i in range(101)
    ]
    children = [
        _stored(
            message_db,
            Message(
                sender_id=parties.manager.id,
                receiver_club_id=parties.club.id,
                parent_id=roots[0].id,
                sender_name="Yönetici",
                content=f"Yanıt {i}",
                sent_at=same_time,
            ),
        )
        for i in range(101)
    ]
    message_db.commit()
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


def test_tc27_reply_notification_contains_only_generic_data(messaging, message_db, parties):
    client, _ = messaging
    root = _out(_send(client, parties.club, parties.sender))
    responses = [_out(_reply(client, root.id, parties.manager, "Gizli yanıt")) for _ in range(2)]
    assert responses[0].id != responses[1].id
    assert all(r.parent_id == root.id and r.receiver_club_id == parties.club.id for r in responses)
    assert _page(_list(client, parties.sender, thread_id=root.id)).items == responses
    rows = list(message_db.scalars(select(Notification).order_by(Notification.id)))
    assert len(rows) == 2
    assert all(
        row.dedupe_key.startswith(f"message_reply:{reply.id}:")
        for row, reply in zip(rows, responses, strict=True)
    )
    assert len({row.dedupe_key for row in rows}) == 2
    assert all(n.user_id == parties.sender.id and n.type == "message_reply" for n in rows)
    assert all(n.url == f"/messages?t={root.id}" and "Gizli" not in n.title + n.body for n in rows)
    assert [mail["to"] for mail in mailer.outbox] == [parties.sender.email] * 2
    assert all("Gizli" not in mail["body"] for mail in mailer.outbox)


def test_message_id_reuse_cannot_suppress_a_new_notification(messaging, message_db, parties):
    client, _ = messaging
    root = _out(_send(client, parties.club, parties.sender))
    first = _out(_reply(client, root.id, parties.manager))
    now = datetime(2026, 12, 2)
    message_db.get(Message, root.id).sent_at = now - timedelta(days=360)
    message_db.get(Message, first.id).sent_at = now - timedelta(days=366)
    message_db.commit()
    assert prune_notifications.run(message_db, include_all=True, now=now)["messages"] == 1
    second = _out(_reply(client, root.id, parties.manager))
    if message_db.get_bind().dialect.name == "sqlite":
        assert second.id == first.id
    assert _count(message_db, Notification) == len(mailer.outbox) == 2


@pytest.mark.parametrize("db_error", [False, True], ids=["runtime", "sql"])
def test_reply_preserves_email_preference_and_rolls_back_pending_mail(
    messaging, message_db, parties, monkeypatch, caplog, db_error
):
    client, _ = messaging
    root = _out(_send(client, parties.club, parties.sender))
    pref = NotificationPreference(user_id=parties.sender.id, email_enabled=False)
    message_db.add(pref)
    message_db.commit()
    _out(_reply(client, root.id, parties.manager))
    assert _count(message_db, Notification) == 1 and mailer.outbox == []
    pref.email_enabled = True
    message_db.commit()

    def fail_commit():
        assert message_db.info["pending_emails"][0][0] == parties.sender.email
        assert mailer.outbox == []
        message_db.flush()
        assert _count(message_db, Message) == 3
        assert _count(message_db, Notification) == 2
        if db_error:
            raise StatementError("fixture", "INSERT", {"content": "özel fixture metni"}, None)
        raise RuntimeError("fixture commit failure")

    with monkeypatch.context() as patch:
        patch.setattr(message_db, "commit", fail_commit)
        _error(_reply(client, root.id, parties.manager), 500, "internal_error")
    assert _count(message_db, Message) == 2
    assert _count(message_db, Notification) == 1
    assert _count(message_db, ROOT_EVIDENCE) == 2
    assert not message_db.info.get("pending_emails") and mailer.outbox == []
    if db_error:
        assert "StatementError" in caplog.text
        assert "özel fixture metni" not in caplog.text


def test_retention_detached_reply_never_appears_as_new_conversation(messaging, message_db, parties):
    client, _ = messaging
    now = datetime(2026, 12, 2)
    root = _out(_send(client, parties.club, parties.sender))
    reply = _out(_reply(client, root.id, parties.manager, "Süre sonu yanıtı"))
    message_db.get(Message, root.id).sent_at = now - timedelta(days=366)
    message_db.get(Message, reply.id).sent_at = now - timedelta(days=350)
    message_db.commit()
    assert prune_notifications.run(message_db, include_all=True, now=now)["messages"] == 1
    message_db.expire_all()
    assert message_db.get(Message, root.id) is None
    survivor = message_db.get(Message, reply.id)
    assert survivor is not None and survivor.parent_id is None
    assert _count(message_db, Message) == 1
    for actor in (parties.sender, parties.manager):
        for scope in ("sent", "inbox"):
            page = _page(_list(client, actor, scope=scope))
            assert (page.items, page.total, page.unread) == ([], 0, 0)
            for identifier in (root.id, reply.id):
                _error(_list(client, actor, scope=scope, thread_id=identifier), 404, "not_found")
    assert message_db.get(Message, reply.id).content == "Süre sonu yanıtı"


def test_inconsistent_reply_relationship_is_excluded(messaging, message_db, parties):
    client, _ = messaging
    root = _out(_send(client, parties.club, parties.sender))
    another = _out(_send(client, parties.club, parties.sender))
    valid = _out(_reply(client, root.id, parties.manager))
    wrong_club = mk_club(message_db, "Başka kulüp")
    _stored(
        message_db,
        Message(
            sender_id=parties.manager.id,
            receiver_club_id=wrong_club.id,
            parent_id=root.id,
            sender_name="Yönetici",
            content="Yanlış kulüp",
        ),
    )
    unidentified = Message(
        sender_id=parties.manager.id,
        receiver_club_id=parties.club.id,
        parent_id=root.id,
        sender_name="Yönetici",
        content="Kökeni belirsiz",
    )
    message_db.add(unidentified)
    message_db.commit()
    relocated = _out(_reply(client, root.id, parties.manager))
    message_db.get(Message, relocated.id).parent_id = another.id
    message_db.commit()
    assert _page(_list(client, parties.sender, thread_id=root.id)).items == [valid]
    assert _page(_list(client, parties.sender, thread_id=another.id)).items == []


def test_account_anonymization_does_not_create_new_rights_or_notification(
    messaging, message_db, parties
):
    client, _ = messaging
    sender_headers = _headers(parties.sender)
    root = _out(_send(client, parties.club, parties.sender))
    assert client.delete("/api/v1/users/me", headers=sender_headers).status_code == 204
    row = message_db.get(Message, root.id)
    assert row.sender_id is None and row.sender_name == "Silinmiş Kullanıcı"
    _error(client.get(MESSAGES, headers=sender_headers), 401, "unauthenticated")
    thread = _page(_list(client, parties.manager, scope="inbox", thread_id=root.id))
    assert thread.thread.sender_name == "Silinmiş Kullanıcı"
    _out(_reply(client, root.id, parties.manager))
    assert _count(message_db, Notification) == 0 and mailer.outbox == []


def test_manager_change_denies_ambiguous_history_in_isolated_policy(messaging, message_db, parties):
    client, _ = messaging
    root = _out(_send(client, parties.club, parties.sender))
    previous_reply = _out(_reply(client, root.id, parties.manager))
    replacement = mk_student(message_db, "replacement@x.edu", "club_manager")
    parties.club.manager_id = replacement.id
    message_db.commit()
    for actor in (parties.manager, replacement):
        listing = _page(_list(client, actor, scope="inbox"))
        assert (listing.items, listing.total, listing.unread) == ([], 0, 0)
        _error(_list(client, actor, scope="inbox", thread_id=root.id), 404, "not_found")
        _error(_reply(client, root.id, actor), 404, "not_found")
        _error(_read(client, root.id, actor), 404, "not_found")
    assert _page(_list(client, parties.sender, thread_id=root.id)).items == [previous_reply]
    fresh = _out(_send(client, parties.club, parties.sender))
    assert _page(_list(client, replacement, scope="inbox")).items == [fresh]


def test_inactive_club_keeps_party_history_and_blocks_new_replies(messaging, message_db, parties):
    client, _ = messaging
    root = _out(_send(client, parties.club, parties.sender))
    parties.club.is_active = False
    message_db.commit()
    assert _page(_list(client, parties.sender, thread_id=root.id)).thread == root
    assert _page(_list(client, parties.manager, scope="inbox")).items == [root]
    _error(_reply(client, root.id, parties.manager), 404, "not_found")
    assert _count(message_db, Message) == 1 and _count(message_db, Notification) == 0


def test_m25_shares_writes_and_leaves_reads_outside_quota(
    messaging, message_db, parties, monkeypatch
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
    assert _count(message_db, Message) == 6
    assert _count(message_db, Notification) == len(mailer.outbox) == 1


def test_m25_capacity_returns_503_before_persistence(messaging, message_db, parties):
    client, app = messaging
    app.state.rate_limits = RateLimiter(max_active_keys=1)
    root = _out(_send(client, parties.club, parties.sender))
    for response in (
        _send(client, parties.club, parties.manager),
        _reply(client, root.id, parties.manager),
    ):
        _error(response, 503, "rate_limiter_unavailable")
        assert response.json()["details"] is None and "Retry-After" not in response.headers
    assert _count(message_db, Message) == 1
    assert _count(message_db, Notification) == 0 and mailer.outbox == []


def test_openapi_isolated_routes_use_shared_contract_without_changing_production(messaging):
    client, _ = messaging
    document = client.get("/openapi.json").json()
    base = create_app().openapi()
    endpoints = {
        ("/api/v1/clubs/{club_id}/messages", "post"): "201",
        (MESSAGES, "get"): "200",
        (f"{MESSAGES}/{{message_id}}/reply", "post"): "201",
        (f"{MESSAGES}/{{message_id}}/read", "patch"): "200",
    }
    assert set(document["paths"]) - set(base["paths"]) == {path for path, _ in endpoints}
    assert all(document["paths"][path] == value for path, value in base["paths"].items())
    for (path, verb), success in endpoints.items():
        responses = document["paths"][path][verb]["responses"]
        statuses = ("401", "404", "422")
        if verb == "post":
            statuses += ("403", "429", "503")
            assert responses["429"]["headers"]["Retry-After"]["schema"]["minimum"] == 1
        if verb == "patch":
            statuses += ("403",)
        for status in statuses:
            assert responses[status]["content"]["application/json"]["schema"] == {
                "$ref": "#/components/schemas/ErrorResponse"
            }
        model = "MessagePage" if verb == "get" else "MessageOut"
        assert responses[success]["content"]["application/json"]["schema"] == {
            "$ref": f"#/components/schemas/{model}"
        }
