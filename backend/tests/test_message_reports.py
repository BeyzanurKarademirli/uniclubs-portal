# ruff: noqa: F811  (test_messages fikstürleri parametre adıyla kullanılır)
"""M13.2 şikâyet ve moderasyon (ADR-013): yalnız konuşma tarafları şikâyet eder, sistem
yöneticisi yalnız şikâyet edilen mesajı görür, her erişim audit log'a içeriksiz yazılır."""

import threading
from concurrent.futures import ThreadPoolExecutor
from time import sleep

import pytest
from sqlalchemy import delete, event, func, select

from app.modules.audit.models import AuditLog
from app.modules.messages.models import Message, MessageReport
from tests.conftest import mk_club, mk_student
from tests.test_messages import (  # noqa: F401  (pytest fikstürleri)
    MESSAGES,
    _headers,
    _list,
    _messaging_app,
    _out,
    _reply,
    _send,
    messaging,
    parties,
)

REPORTS = "/api/v1/admin/message-reports"
SECRET = "Gizli içerik 4242"


def _report(client, message_id, user, reason=None):
    body = None if reason is None else {"reason": reason}
    return client.post(f"{MESSAGES}/{message_id}/report", headers=_headers(user), json=body)


def _conversation(client, parties):
    root = _out(_send(client, parties.club, parties.sender, SECRET))
    answer = _out(_reply(client, root.id, parties.manager, "Yönetici yanıtı " + SECRET))
    return root, answer


def test_parties_report_each_other_but_not_themselves_or_twice(messaging, db_session, parties):
    client, _ = messaging
    root, answer = _conversation(client, parties)

    by_sender = _report(client, answer.id, parties.sender, "  hakaret  ")
    assert by_sender.status_code == 201, by_sender.text
    body = by_sender.json()
    assert (body["message_id"], body["status"], body["reason"]) == (answer.id, "open", "hakaret")
    assert "content" not in body
    assert _report(client, root.id, parties.manager).status_code == 201

    own = _report(client, root.id, parties.sender)
    assert (own.status_code, own.json()["code"]) == (403, "forbidden")
    again = _report(client, answer.id, parties.sender)
    assert (again.status_code, again.json()["code"]) == (409, "duplicate_request")
    assert _report(client, root.id, parties.sender, "x" * 301).status_code == 422


def test_outsiders_cannot_report_or_list(messaging, db_session, parties):
    client, _ = messaging
    root, answer = _conversation(client, parties)
    stranger = mk_student(db_session, "stranger@x.edu")
    other_manager = mk_student(db_session, "other@x.edu", "club_manager")
    mk_club(db_session, "Satranç", manager=other_manager)

    for user in (stranger, other_manager):
        for message_id in (root.id, answer.id):
            response = _report(client, message_id, user)
            assert (response.status_code, response.json()["code"]) == (404, "not_found")
    assert _report(client, 999_999, parties.sender).status_code == 404
    assert client.get(REPORTS, headers=_headers(parties.manager)).status_code == 403
    assert db_session.scalar(select(MessageReport.id)) is None


def test_admin_reviews_only_reported_message_and_hides_it(messaging, db_session, parties):
    client, _ = messaging
    admin = mk_student(db_session, "admin@x.edu", "admin")
    root, answer = _conversation(client, parties)
    first = _report(client, answer.id, parties.sender).json()

    listed = client.get(REPORTS, headers=_headers(admin))
    assert listed.status_code == 200
    page = listed.json()
    assert page["total"] == 1 and page["items"][0]["id"] == first["id"]
    assert SECRET not in listed.text  # liste içerik göstermez

    review = client.post(f"{REPORTS}/{first['id']}/review", headers=_headers(admin))
    assert review.status_code == 200, review.text
    opened = review.json()["message"]
    assert opened["id"] == answer.id and SECRET in opened["content"]
    assert root.content not in review.text.replace(opened["content"], "")  # bağlam açılmaz

    hide = client.post(
        f"{REPORTS}/{first['id']}/resolve", headers=_headers(admin), json={"action": "hide"}
    )
    assert hide.status_code == 200 and hide.json()["status"] == "hidden"
    assert hide.json()["resolved_at"] is not None
    again = client.post(
        f"{REPORTS}/{first['id']}/resolve", headers=_headers(admin), json={"action": "dismiss"}
    )
    assert (again.status_code, again.json()["code"]) == (409, "already_decided")

    thread = _list(client, parties.sender, thread_id=root.id).json()
    hidden = next(item for item in thread["items"] if item["id"] == answer.id)
    assert (hidden["is_hidden"], hidden["content"]) == (True, "")
    assert thread["thread"]["is_hidden"] is False and thread["thread"]["content"] == SECRET
    db_session.expire_all()
    assert db_session.get(Message, answer.id).content.endswith(SECRET)  # silinmez, gizlenir

    actions = db_session.scalars(select(AuditLog).order_by(AuditLog.id)).all()
    names = [row.action for row in actions]
    assert names[-3:] == ["message.report", "message_report.review", "message_report.hide"]
    for row in actions:
        assert SECRET not in f"{row.target_repr} {row.extra}"


def test_hide_closes_all_open_reports_dismiss_closes_one(messaging, db_session, parties):
    client, _ = messaging
    admin = mk_student(db_session, "admin@x.edu", "admin")
    root, answer = _conversation(client, parties)
    on_root = _report(client, root.id, parties.manager).json()
    on_answer = _report(client, answer.id, parties.sender).json()

    dismissed = client.post(
        f"{REPORTS}/{on_root['id']}/resolve", headers=_headers(admin), json={"action": "dismiss"}
    )
    assert dismissed.json()["status"] == "dismissed"
    inbox = _list(client, parties.manager, scope="inbox").json()
    assert inbox["items"][0]["content"] == SECRET  # reddedilen şikâyet mesajı gizlemez

    open_only = client.get(REPORTS, headers=_headers(admin)).json()
    assert [item["id"] for item in open_only["items"]] == [on_answer["id"]]
    closed = client.get(REPORTS, headers=_headers(admin), params={"status": "dismissed"}).json()
    assert [item["id"] for item in closed["items"]] == [on_root["id"]]
    bad = client.post(
        f"{REPORTS}/{on_answer['id']}/resolve", headers=_headers(admin), json={"action": "delete"}
    )
    assert bad.status_code == 422
    assert client.post(f"{REPORTS}/999999/review", headers=_headers(admin)).status_code == 404


def test_reports_are_removed_with_retention_of_message(messaging, db_session, parties):
    client, _ = messaging
    root, answer = _conversation(client, parties)
    _report(client, answer.id, parties.sender)
    db_session.delete(db_session.get(Message, answer.id))
    db_session.commit()
    assert db_session.scalar(select(MessageReport.id)) is None


@pytest.mark.concurrency
@pytest.mark.parametrize("second", ["hide", "dismiss"])
def test_concurrent_decisions_on_one_message_do_not_deadlock(concurrent_db, second):
    """İki admin aynı mesajın iki şikâyetine aynı anda karar verir (ADR-013, M13.2).

    Kilit sırası şikâyet → mesaj olsaydı PostgreSQL bir işlemi deadlock ile iptal eder ve
    admin 500 görürdü. Sıra mesaj → şikâyetler olduğu için ikinci karar bekler, sonra
    güncel durumu görür.
    """
    sessions = concurrent_db
    engine = sessions.kw["bind"]
    if engine.dialect.name != "postgresql":
        pytest.skip("satır kilitleri yalnız PostgreSQL'de; SQLite tek yazıcıyla sıralar")
    with sessions() as db:
        sender = mk_student(db, "sender@x.edu")
        manager = mk_student(db, "manager@x.edu", "club_manager")
        first_admin = mk_student(db, "admin@x.edu", "admin")
        second_admin = mk_student(db, "admin2@x.edu", "admin")
        club = mk_club(db, manager=manager)

    def database():
        with sessions() as db:
            yield db

    with _messaging_app(database) as (client, _):
        root = _out(_send(client, club, sender, SECRET))
        answer = _out(_reply(client, root.id, manager, "Yanıt"))
        by_sender = _report(client, answer.id, sender).json()
        # Aynı mesaja ikinci şikâyet: konuşmanın tek öbür tarafı zaten şikâyet etti;
        # hesabı silinmiş bir şikâyetçinin kaydı (reporter_id NULL) ikinciyi temsil eder.
        with sessions() as db:
            db.add(MessageReport(message_id=answer.id, reporter_id=None, status="open"))
            db.commit()
            ids = sorted(db.scalars(select(MessageReport.id)).all())
        assert len(ids) == 2

        first_connection: list[object] = []
        first_locked, release_first = threading.Event(), threading.Event()
        second_locking = threading.Event()

        def is_first_report(statement, params):
            values = params.values() if isinstance(params, dict) else params or ()
            return "MESSAGE_REPORTS.ID =" in statement.upper() and ids[0] in values

        def before_execute(conn, _cursor, statement, params, _context, _many):
            if not first_connection and is_first_report(statement, params):
                first_connection.append(conn.connection.dbapi_connection)
            elif (
                first_connection
                and conn.connection.dbapi_connection is not first_connection[0]
                and "FOR UPDATE" in statement.upper()
            ):
                second_locking.set()

        def after_execute(conn, _cursor, statement, _params, _context, _many):
            if (
                first_connection
                and conn.connection.dbapi_connection is first_connection[0]
                and "FOR UPDATE" in statement.upper()
                and not first_locked.is_set()
            ):
                first_locked.set()  # ilk satır kilidini tutarken bekle
                if not release_first.wait(10):
                    raise RuntimeError("fixture synchronization timed out")

        def decide(report_id, admin, action):
            return client.post(
                f"{REPORTS}/{report_id}/resolve", headers=_headers(admin), json={"action": action}
            )

        event.listen(engine, "after_cursor_execute", after_execute)
        event.listen(engine, "before_cursor_execute", before_execute)
        try:
            with ThreadPoolExecutor(max_workers=2) as workers:
                first = workers.submit(decide, ids[0], first_admin, "hide")
                try:
                    assert first_locked.wait(5)
                    later = workers.submit(decide, ids[1], second_admin, second)
                    assert second_locking.wait(5)
                    sleep(0.5)  # ikinci işlem kilit beklemesine girsin
                finally:
                    release_first.set()
                responses = [first.result(timeout=15), later.result(timeout=15)]
        finally:
            event.remove(engine, "after_cursor_execute", after_execute)
            event.remove(engine, "before_cursor_execute", before_execute)

    assert [r.status_code for r in responses] == [200, 409], [r.text for r in responses]
    assert responses[1].json()["code"] == "already_decided"
    with sessions() as db:
        reports = db.scalars(select(MessageReport).order_by(MessageReport.id)).all()
        assert [row.status for row in reports] == ["hidden", "hidden"]
        assert {row.resolved_by for row in reports} == {first_admin.id}
        assert db.get(Message, answer.id).is_hidden is True
        assert by_sender["id"] == ids[0]


@pytest.mark.postgres
@pytest.mark.concurrency
def test_resolve_locks_message_before_reports(concurrent_db):
    """Karar akışı önce mesajı, sonra şikâyetleri kilitler (PR #49 deadlock düzeltmesi).

    Mesaj silme (saklama, hesap kapatma) mesajı kilitleyip şikâyetleri CASCADE ile siler.
    Karar akışı şikâyeti önce kilitleseydi iki işlem birbirini bekler ve biri 500 alırdı.
    """
    sessions = concurrent_db
    engine = sessions.kw["bind"]
    with sessions() as db:
        sender = mk_student(db, "sender@x.edu")
        manager = mk_student(db, "manager@x.edu", "club_manager")
        admin = mk_student(db, "admin@x.edu", "admin")
        club = mk_club(db, manager=manager)

    def database():
        with sessions() as db:
            yield db

    with _messaging_app(database) as (client, _):
        root = _out(_send(client, club, sender, SECRET))
        answer = _out(_reply(client, root.id, manager, "Yanıt " + SECRET))
        report = _report(client, answer.id, sender).json()
        resolve_waits_for_message = threading.Event()

        def before_execute(_conn, _cursor, statement, _params, _context, _many):
            sql = " ".join(statement.upper().split())
            if (
                threading.current_thread() is not threading.main_thread()
                and "FROM MESSAGES" in sql
                and "FOR UPDATE" in sql
            ):
                resolve_waits_for_message.set()

        holder = sessions()
        event.listen(engine, "before_cursor_execute", before_execute)
        try:
            # Saklama temizliği gibi: önce mesaj kilitlenir.
            holder.execute(select(Message.id).where(Message.id == answer.id).with_for_update())
            with ThreadPoolExecutor(max_workers=1) as workers:
                decision = workers.submit(
                    client.post,
                    f"{REPORTS}/{report['id']}/resolve",
                    headers=_headers(admin),
                    json={"action": "hide"},
                )
                assert resolve_waits_for_message.wait(5)
                # Karar akışı şikâyeti tutmuyor olmalı: NOWAIT beklemeden kilitler.
                holder.execute(
                    select(MessageReport.id)
                    .where(MessageReport.message_id == answer.id)
                    .with_for_update(nowait=True)
                )
                holder.execute(delete(Message).where(Message.id == answer.id))
                holder.commit()
                response = decision.result(timeout=10)
        finally:
            event.remove(engine, "before_cursor_execute", before_execute)
            holder.close()

    assert (response.status_code, response.json()["code"]) == (404, "not_found")
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(MessageReport)) == 0
