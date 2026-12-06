"""fix/meryem-guvenlik-r6: doğrulanmamış hesap temizliği, hesap işleri, tek canlı jeton,
değişim postası (R4-X-001..003, R4-X-006, R4-X-007, R4-X-011).

Her test, bulgunun üretildiği eski kodda kırmızı, düzeltilmiş kodda yeşildir (rapor 11).
"""

import threading
from datetime import timedelta

import pytest
from sqlalchemy import event, func, select, update

from app.core import mailer
from app.core.clock import now_tr, utcnow
from app.core.config import get_settings
from app.modules.audit.models import AuditLog
from app.modules.auth import repository as auth_repo
from app.modules.auth import service as auth_service
from app.modules.auth.models import (
    EmailVerificationToken,
    PasswordResetToken,
    RevokedSession,
    Student,
    User,
)
from app.modules.certificates.models import Certificate
from app.modules.clubs.models import MembershipRequest
from app.modules.events.models import EventRating, EventRegistration, EventWaitlist
from app.modules.messages.models import Message
from app.modules.notifications import outbox
from app.modules.notifications.models import EmailOutbox
from cli import prune_notifications
from tests.conftest import login, mk_club, mk_event, mk_student, student_of
from tests.test_badge_migration import migration_db  # noqa: F401  (fixture)

REG = {"email": "a@x.edu", "password": "Passw0rd!x", "full_name": "Ayşe Yılmaz"}
VERIFY = "/api/v1/auth/verify-email"


@pytest.fixture()
def verify_on(monkeypatch):
    monkeypatch.setattr(get_settings(), "EMAIL_VERIFICATION_REQUIRED", True)


def _set_verification(monkeypatch, on: bool) -> None:
    monkeypatch.setattr(get_settings(), "EMAIL_VERIFICATION_REQUIRED", on)


def _user_by(db, email) -> User | None:
    db.expire_all()
    return db.scalar(select(User).where(User.email == email))


def _age_out(db, email) -> None:
    """Kayıt `UNVERIFIED_ACCOUNT_DAYS` öncesine çekilir, bağlantıları da süresi dolmuş olur."""
    u = _user_by(db, email)
    old = utcnow() - timedelta(days=get_settings().UNVERIFIED_ACCOUNT_DAYS, hours=1)
    db.execute(update(User).where(User.id == u.id).values(created_at=old))
    db.execute(
        update(EmailVerificationToken)
        .where(EmailVerificationToken.user_id == u.id)
        .values(expires_at=old)
    )
    db.commit()


def _register_unverified(client, db, email="a@x.edu") -> User:
    assert client.post("/api/v1/auth/register", json={**REG, "email": email}).status_code == 202
    u = _user_by(db, email)
    assert u is not None and u.email_verified_at is None
    return u


# ====================== R4-X-001 / 002 / 003: doğrulanmamış hesap temizliği ======================
def test_x001_login_while_verification_off_marks_account_verified(
    client, db_session, monkeypatch, verify_on
):
    _register_unverified(client, db_session)
    _set_verification(monkeypatch, False)
    creds = {"email": REG["email"], "password": REG["password"]}
    assert client.post("/api/v1/auth/login", json=creds).status_code == 200
    assert _user_by(db_session, "a@x.edu").email_verified_at is not None


def test_x001_purge_never_runs_while_verification_is_off(
    client, db_session, monkeypatch, verify_on
):
    _register_unverified(client, db_session)
    _age_out(db_session, "a@x.edu")
    _set_verification(monkeypatch, False)  # operatör ayarı kapattı; hesap girişe açık
    assert prune_notifications.run(db_session)["unverified_accounts"] == 0
    assert _user_by(db_session, "a@x.edu") is not None


def test_x001_flip_true_false_true_used_account_and_certificate_survive(
    client, db_session, monkeypatch, verify_on
):
    """kanit5/a1: açıkken kayıt -> kapat -> giriş + kayıt + yoklama + sertifika -> zaman geçer
    -> ayar yeniden açık -> temizlik. Hesap, kayıt ve sertifika durur; doğrulama kodu 200."""
    _register_unverified(client, db_session)
    _set_verification(monkeypatch, False)
    login(client, "a@x.edu")
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    ev = mk_event(db_session, mk_club(db_session, "A", mgr), start=now_tr() - timedelta(days=2))
    st = student_of(db_session, _user_by(db_session, "a@x.edu"))
    db_session.add(EventRegistration(event_id=ev.id, student_id=st.id, attended=True))
    cert = Certificate(event_id=ev.id, student_id=st.id)
    db_session.add(cert)
    db_session.commit()
    _age_out(db_session, "a@x.edu")
    _set_verification(monkeypatch, True)
    assert prune_notifications.run(db_session)["unverified_accounts"] == 0
    assert _user_by(db_session, "a@x.edu") is not None
    assert client.get(f"/api/v1/certificates/verify/{cert.code}").status_code == 200


def _data_factories():
    def registration(db, st, uid, ev):
        db.add(EventRegistration(event_id=ev.id, student_id=st.id))

    def waitlist(db, st, uid, ev):
        db.add(EventWaitlist(event_id=ev.id, student_id=st.id, joined_at=utcnow()))

    def certificate(db, st, uid, ev):
        db.add(Certificate(event_id=ev.id, student_id=st.id))

    def rating(db, st, uid, ev):
        db.add(EventRating(event_id=ev.id, student_id=st.id, score=4, comment=""))

    def membership(db, st, uid, ev):
        db.add(MembershipRequest(student_id=st.id, club_id=ev.club_id))

    def message(db, st, uid, ev):
        db.add(
            Message(
                sender_id=uid,
                sender_name="Ayşe Yılmaz",
                receiver_club_id=ev.club_id,
                content="Merhaba kulüp",
                message_kind="root",
            )
        )

    def revoked_session(db, st, uid, ev):
        db.add(RevokedSession(sid="s" * 20, user_id=uid, expires_at=utcnow() + timedelta(days=1)))

    def audit_target(db, st, uid, ev):
        db.add(AuditLog(action="student.update", target_type="student", target_id=st.id))

    def audit_actor(db, st, uid, ev):
        db.add(AuditLog(actor_id=uid, action="x"))

    return {
        f.__name__: f
        for f in (
            registration,
            waitlist,
            certificate,
            rating,
            membership,
            message,
            revoked_session,
            audit_target,
            audit_actor,
        )
    }


@pytest.mark.parametrize("kind", sorted(_data_factories()))
def test_x001_purge_keeps_unverified_account_with_any_business_data(
    client, db_session, verify_on, kind
):
    u = _register_unverified(client, db_session)
    mgr = mk_student(db_session, "m@x.edu", "club_manager")
    ev = mk_event(db_session, mk_club(db_session, "A", mgr), start=now_tr() - timedelta(days=2))
    _data_factories()[kind](db_session, student_of(db_session, u), u.id, ev)
    db_session.commit()
    _age_out(db_session, "a@x.edu")
    assert prune_notifications.run(db_session)["unverified_accounts"] == 0
    assert _user_by(db_session, "a@x.edu") is not None
    if kind == "message":  # R4-X-003: mesaj adı/içeriği ve gönderen bağı bozulmadı
        m = db_session.scalar(select(Message))
        assert (m.sender_id, m.sender_name, m.content) == (u.id, "Ayşe Yılmaz", "Merhaba kulüp")


def test_x001_purge_keeps_closed_anonymized_accounts(client, db_session, verify_on):
    """Kapalı (anonim) hesap sertifika doğrulama kaydını taşır; temizlik ona dokunmaz."""
    u = _register_unverified(client, db_session)
    auth_service.close_account(db_session, u)
    db_session.commit()
    db_session.execute(
        update(User)
        .where(User.id == u.id)
        .values(created_at=utcnow() - timedelta(days=get_settings().UNVERIFIED_ACCOUNT_DAYS + 1))
    )
    db_session.commit()
    assert prune_notifications.run(db_session)["unverified_accounts"] == 0
    assert db_session.get(User, u.id) is not None


def test_x001_purge_keeps_account_while_its_link_is_still_live(client, db_session, verify_on):
    _register_unverified(client, db_session)
    db_session.execute(
        update(User).values(created_at=utcnow() - timedelta(days=30))
    )  # bağlantı (yeniden gönderilmiş) hâlâ geçerli
    db_session.commit()
    assert prune_notifications.run(db_session)["unverified_accounts"] == 0


def test_x001_unused_unverified_account_is_still_removed(client, db_session, verify_on):
    _register_unverified(client, db_session)
    _register_unverified(client, db_session, "taze@x.edu")
    _age_out(db_session, "a@x.edu")
    assert prune_notifications.run(db_session)["unverified_accounts"] == 1
    assert _user_by(db_session, "a@x.edu") is None
    assert _user_by(db_session, "taze@x.edu") is not None


def test_x001_every_table_linked_to_an_account_blocks_the_purge():
    """Hesaba bağlı her tablo ya bilinçli CASCADE listesinde ya da silmeyi engeller (yeni bir
    tablo eklenince varsayılan "koru"dur)."""
    from app.core.database import Base

    linked = {
        t.name
        for t in Base.metadata.sorted_tables
        for fk in t.foreign_keys
        if fk.column.table.name in ("users", "students")
    }
    assert auth_repo.PURGE_CASCADE_TABLES <= linked | {"students"}
    blocking = linked - auth_repo.PURGE_CASCADE_TABLES
    assert {"event_registrations", "certificates", "messages", "memberships"} <= blocking
    conds = auth_repo._unused_account_conditions(utcnow())
    sql = " ".join(str(c) for c in conds)
    for table in blocking:
        assert table in sql, table


def test_x002_account_verified_after_candidate_list_is_not_deleted(
    client, db_session, monkeypatch, verify_on
):
    """kanit5/a2: aday listesi alındıktan hemen sonra bağlantı açılır; silme koşulu yeniden
    denetlenir, doğrulanmış hesap silinmez."""
    _register_unverified(client, db_session)
    raw = [m for m in mailer.outbox if m["to"] == "a@x.edu"][-1]["body"].split("token=")[1]
    raw = raw.split()[0]
    _age_out(db_session, "a@x.edu")
    original = auth_repo.stale_unverified_user_ids

    def candidates_then_user_verifies(db, cutoff):
        ids = original(db, cutoff)
        db.execute(update(User).where(User.id.in_(ids)).values(email_verified_at=utcnow()))
        db.commit()  # eşzamanlı onay (raw jetonla aynı etki)
        return ids

    monkeypatch.setattr(auth_repo, "stale_unverified_user_ids", candidates_then_user_verifies)
    assert raw
    assert prune_notifications.run(db_session)["unverified_accounts"] == 0
    assert _user_by(db_session, "a@x.edu") is not None


@pytest.mark.concurrency
def test_x002_purge_skips_account_locked_by_inflight_transaction(concurrent_db, monkeypatch):
    """PostgreSQL: kullanıcı satırını kilitleyen (kayıt/mesaj/onay) işlem sürerken temizlik
    hesabı atlar (SKIP LOCKED); işlem veri yazıp commit edince hesap artık aday değildir."""
    with concurrent_db() as db:
        if db.get_bind().dialect.name != "postgresql":
            pytest.skip("satır kilidi yalnız PostgreSQL'de anlamlı (SQLite yazıcı kilidi tektir)")
    _set_verification(monkeypatch, True)
    with concurrent_db() as db:
        u = User(email="k@x.edu", hashed_password="h", role="student")
        u.student = Student(full_name="K", email="k@x.edu")
        db.add(u)
        db.flush()
        u.email_verified_at = None
        u.created_at = utcnow() - timedelta(days=30)
        mgr = User(email="m@x.edu", hashed_password="h", role="club_manager")
        db.add(mgr)
        db.commit()
        uid, sid = u.id, u.student.id
        ev = mk_event(db, mk_club(db, "A", mgr), start=now_tr() + timedelta(days=2))
        eid = ev.id
    holder = concurrent_db()
    auth_repo.lock_user(holder, uid)  # kayıt yolu: FOR SHARE
    try:
        with concurrent_db() as db:
            assert auth_service.purge_unverified_accounts(db, utcnow()) == 0
        holder.add(EventRegistration(event_id=eid, student_id=sid))
        holder.commit()
    finally:
        holder.close()
    with concurrent_db() as db:
        assert auth_service.purge_unverified_accounts(db, utcnow()) == 0
        assert db.get(User, uid) is not None


# ====================== R4-X-006: zamanlama — istek sabit iş ======================
def _request_statements(client, db_session, path, body) -> list[str]:
    stmts: list[str] = []

    def rec(conn, cursor, statement, params, context, executemany):
        stmts.append(" ".join(statement.split()))

    engine = db_session.get_bind()
    event.listen(engine, "before_cursor_execute", rec)
    try:
        r = client.post(path, json=body)
    finally:
        event.remove(engine, "before_cursor_execute", rec)
    assert r.status_code == 202, r.text
    return stmts


@pytest.mark.parametrize(
    "path,existing,missing",
    [
        ("/api/v1/auth/password-reset/request", {"email": "s@x.edu"}, {"email": "yok@x.edu"}),
        (f"{VERIFY}/resend", {"email": "u@x.edu"}, {"email": "yok@x.edu"}),
        ("/api/v1/auth/register", {**REG, "email": "s@x.edu"}, {**REG, "email": "yeni@x.edu"}),
    ],
    ids=["reset", "resend", "register"],
)
def test_x006_request_does_identical_db_work_whether_or_not_account_exists(
    client, db_session, monkeypatch, verify_on, path, existing, missing
):
    """Yanıt süresini belirleyen istek işi hesaba göre değişmez: aynı SQL ifadeleri, aynı
    sırada (hesap araması/jeton/posta göndericide). Zamanlama ölçümü: rapor 11, kanit6/t1."""
    mk_student(db_session, "s@x.edu")
    u = mk_student(db_session, "u@x.edu")
    u.email_verified_at = None
    db_session.commit()
    monkeypatch.setattr(get_settings(), "EMAIL_BACKEND", "console")  # işler kuyrukta kalsın
    a = _request_statements(client, db_session, path, existing)
    b = _request_statements(client, db_session, path, missing)
    assert a == b and any("email_outbox" in s for s in a)
    assert not any("FROM users" in s for s in a)  # hesap araması istekte yok


def test_x006_jobs_deliver_the_same_mails_as_before(client, db_session, verify_on):
    mk_student(db_session, "s@x.edu")
    client.post("/api/v1/auth/password-reset/request", json={"email": "s@x.edu"})
    client.post("/api/v1/auth/password-reset/request", json={"email": "yok@x.edu"})
    assert [m["to"] for m in mailer.outbox] == ["s@x.edu"]
    jobs = db_session.scalars(select(EmailOutbox).where(EmailOutbox.kind.like("job:%"))).all()
    assert {(j.status, j.body) for j in jobs} == {("sent", "")}  # KVKK: iş gövdesi boşaltıldı


def test_x006_queued_register_job_creates_the_account_in_the_sender(
    client, db_session, monkeypatch, verify_on
):
    monkeypatch.setattr(get_settings(), "EMAIL_BACKEND", "console")
    sent: list[str] = []
    monkeypatch.setattr(mailer, "deliver", lambda to, s, b: sent.append(to))
    assert client.post("/api/v1/auth/register", json=REG).status_code == 202
    assert _user_by(db_session, "a@x.edu") is None  # istek hesap açmadı
    outbox.drain(db_session)  # iş: hesap + jeton + posta satırı
    outbox.drain(db_session)  # posta
    assert _user_by(db_session, "a@x.edu").email_verified_at is None and sent == ["a@x.edu"]


# ====================== R4-X-007: tek canlı jeton, fazladan posta yok ======================
def _live(db, model, uid) -> int:
    db.expire_all()
    return db.scalar(
        select(func.count())
        .select_from(model)
        .where(model.user_id == uid, model.used_at.is_(None), model.expires_at > utcnow())
    )


def test_x007_new_reset_link_invalidates_older_ones(client, db_session, monkeypatch):
    u = mk_student(db_session, "s@x.edu")
    client.post("/api/v1/auth/password-reset/request", json={"email": "s@x.edu"})
    later = utcnow() + timedelta(seconds=61)  # bekleme süresi doldu
    monkeypatch.setattr(auth_service, "utcnow", lambda: later)
    client.post("/api/v1/auth/password-reset/request", json={"email": "s@x.edu"})
    assert len([m for m in mailer.outbox if m["to"] == "s@x.edu"]) == 2
    assert _live(db_session, PasswordResetToken, u.id) == 1


@pytest.mark.concurrency
@pytest.mark.parametrize("kind", ["reset", "resend"])
def test_x007_concurrent_requests_yield_one_live_token_and_one_mail(
    concurrent_db, monkeypatch, kind
):
    """kanit5/e1: 20 eşzamanlı istek + 4 eşzamanlı gönderici -> tek jeton, tek posta."""
    monkeypatch.setattr(get_settings(), "EMAIL_BACKEND", "console")
    monkeypatch.setattr(get_settings(), "EMAIL_VERIFICATION_REQUIRED", True)
    monkeypatch.setattr(mailer, "deliver", lambda to, s, b: None)
    with concurrent_db() as db:
        u = User(email="k@x.edu", hashed_password="h", role="student")
        db.add(u)
        db.flush()
        if kind == "resend":
            u.email_verified_at = None
        db.commit()
        uid = u.id
    request = (
        auth_service.request_password_reset
        if kind == "reset"
        else auth_service.request_verification_resend
    )
    errors: list[BaseException] = []

    def run(fn):
        def body():
            try:
                with concurrent_db() as db:
                    fn(db)
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        return body

    threads = [threading.Thread(target=run(lambda db: request(db, "k@x.edu"))) for _ in range(20)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    senders = [threading.Thread(target=run(outbox.drain)) for _ in range(4)]
    [t.start() for t in senders]
    [t.join() for t in senders]
    with concurrent_db() as db:
        outbox.drain(db)  # SQLite'ta meşgul kalanlar
        mail_kind = "password_reset" if kind == "reset" else "verify_email"
        mails = db.scalar(
            select(func.count()).select_from(EmailOutbox).where(EmailOutbox.kind == mail_kind)
        )
        model = PasswordResetToken if kind == "reset" else EmailVerificationToken
        live = _live(db, model, uid)
        pending = db.scalar(
            select(func.count())
            .select_from(EmailOutbox)
            .where(EmailOutbox.status.in_(("pending", "sending")))
        )
    assert not errors, errors
    assert (mails, live, pending) == (1, 1, 0)


# ====================== R4-X-011: e-posta değişimi postası ayrı ======================
def test_x011_email_change_mails_are_distinct_from_registration(client, db_session, verify_on):
    mk_student(db_session, "s@x.edu")
    h = login(client, "s@x.edu")
    client.patch(
        "/api/v1/users/me",
        json={"email": "yeni@x.edu", "current_password": "Passw0rd!x"},
        headers=h,
    )
    (to_new,) = [m for m in mailer.outbox if m["to"] == "yeni@x.edu"]
    (to_old,) = [m for m in mailer.outbox if m["to"] == "s@x.edu"]
    client.post("/api/v1/auth/register", json={**REG, "email": "kayit@x.edu"})
    (reg,) = [m for m in mailer.outbox if m["to"] == "kayit@x.edu"]
    assert to_new["subject"] != reg["subject"] and "DEĞİŞİKLİĞİ" in to_new["subject"]
    assert "s***@x.edu" in to_new["body"] and "kayıt postası DEĞİLDİR" in to_new["body"]
    assert "AÇMAYIN" in to_new["body"] and "verify-email?token=" in to_new["body"]
    assert "YENİ bir hesap" in reg["body"] and "VAR OLAN" not in reg["body"]
    assert "değiştiriliyor" in to_old["subject"] and "y***@x.edu" in to_old["body"]
    assert "SİZ yapmadıysanız" in to_old["body"] and "token=" not in to_old["body"]
