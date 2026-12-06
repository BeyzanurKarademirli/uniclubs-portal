"""D-004/D-005/D-006/D-013: açılış yapılandırması, geliştirme anahtarı, orig_iat, SMTP güvenliği."""

import logging
import multiprocessing
import os
import smtplib
import ssl
import stat
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import jwt
import pytest
from pydantic import ValidationError

from app.core import config as config_module
from app.core import mailer
from app.core.config import DEFAULT_SECRET_KEY, Settings, get_settings
from app.core.security import ALGO, session_expired, session_start
from tests.conftest import mk_student
from tests.test_security_hardening import cfg


# ---------- üretim doğrulaması ----------
@pytest.mark.parametrize(
    "bad",
    [
        {"EMAIL_BACKEND": "memory"},
        {"EMAIL_BACKEND": "smtp", "SMTP_HOST": ""},
        {"EMAIL_BACKEND": "smtp", "SMTP_HOST": "   "},
        {"SMTP_SECURITY": "none"},
        {"SMTP_FROM": "UniClubs <no-reply@uniclubs.local>"},
        {"BCRYPT_ROUNDS": 4},
        {"RATE_LIMIT_ENABLED": False},
    ],
)
def test_production_rejects_weak_mail_and_security_settings(bad):
    with pytest.raises(ValidationError):
        cfg(**bad)


def test_email_backend_typo_is_rejected_in_every_env():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, EMAIL_BACKEND="smpt")
    with pytest.raises(ValidationError):
        cfg(EMAIL_BACKEND="smpt")
    assert cfg(SMTP_SECURITY="ssl").SMTP_SECURITY == "ssl"


@pytest.mark.parametrize(
    "bad",
    [
        {"MAX_REQUEST_BODY_BYTES": 0},
        {"MAX_UPLOAD_BODY_BYTES": 10, "MAX_REQUEST_BODY_BYTES": 20},
        {"EMAIL_SEND_ATTEMPTS": 0},
    ],
)
def test_limits_are_validated(bad):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **bad)


# ---------- geliştirme SECRET_KEY'i ----------
@pytest.fixture()
def dev_env(monkeypatch, tmp_path):
    monkeypatch.setattr(config_module, "DEV_SECRET_FILE", tmp_path / ".dev_secret_key")
    monkeypatch.setenv("ENV", "development")
    monkeypatch.setenv("SECRET_KEY", DEFAULT_SECRET_KEY)
    get_settings.cache_clear()
    yield tmp_path / ".dev_secret_key"
    get_settings.cache_clear()
    monkeypatch.undo()
    get_settings()


def test_development_never_uses_the_public_default_secret(dev_env, caplog):
    with caplog.at_level(logging.WARNING, logger="uniclubs.config"):
        first = get_settings().SECRET_KEY
    assert first != DEFAULT_SECRET_KEY and len(first) >= 32
    assert any("SECRET_KEY" in r.message for r in caplog.records)
    assert dev_env.read_text(encoding="utf-8") == first
    if sys.platform != "win32":
        assert stat.S_IMODE(os.stat(dev_env).st_mode) == 0o600
    get_settings.cache_clear()
    assert get_settings().SECRET_KEY == first  # yeniden başlatmada (ve diğer işçide) aynı anahtar


def test_development_replaces_weak_placeholder_and_keeps_strong_key(dev_env, monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "degistir-bunu-uzun-rastgele-bir-deger")
    get_settings.cache_clear()
    assert not get_settings().SECRET_KEY.startswith("degistir")
    monkeypatch.setenv("SECRET_KEY", "k" * 40)
    get_settings.cache_clear()
    assert get_settings().SECRET_KEY == "k" * 40  # kullanıcının güçlü anahtarına dokunulmaz


def test_unwritable_dev_secret_file_falls_back_to_process_key(dev_env, monkeypatch):
    monkeypatch.setattr(config_module, "DEV_SECRET_FILE", dev_env / "yok" / "dizin" / "key")
    get_settings.cache_clear()
    assert get_settings().SECRET_KEY != DEFAULT_SECRET_KEY


def _race_worker(paths, barrier, out):
    """Ayrı süreç (spawn, Windows ile aynı): her turda tüm işçiler aynı anda anahtar ister."""
    from app.core import config as cfg

    for path in paths:
        cfg.DEV_SECRET_FILE = Path(path)
        barrier.wait()
        out.put((path, cfg._persisted_dev_secret()))


@pytest.mark.concurrency
def test_dev_secret_is_identical_across_racing_processes(tmp_path):
    """R3-X-001: 8 süreç × 20 tur, taze dosya; her turda tüm süreçler diskteki anahtarı alır."""
    workers, rounds = 8, 20
    paths = [str(tmp_path / f"r{i}" / ".dev_secret_key") for i in range(rounds)]
    for p in paths:
        Path(p).parent.mkdir()
    ctx = multiprocessing.get_context("spawn")
    barrier, out = ctx.Barrier(workers), ctx.Queue()
    procs = [ctx.Process(target=_race_worker, args=(paths, barrier, out)) for _ in range(workers)]
    for p in procs:
        p.start()
    got: dict[str, set[str]] = {p: set() for p in paths}
    for _ in range(workers * rounds):
        path, key = out.get(timeout=60)
        got[path].add(key)
    for p in procs:
        p.join(timeout=30)
        assert p.exitcode == 0
    for path, keys in got.items():
        assert keys == {Path(path).read_text(encoding="utf-8")}
    assert not list(tmp_path.rglob("*.tmp"))  # geçici dosya kalmaz


def test_empty_dev_secret_file_waits_for_writer_then_reads_it(dev_env, monkeypatch):
    """O_EXCL geri dönüşünde yazan işçinin penceresi: boş dosyayı gören efemerale düşmez."""
    dev_env.write_text("", encoding="utf-8")
    key = "w" * 48
    threading.Timer(0.2, lambda: dev_env.write_text(key, encoding="utf-8")).start()
    assert config_module._persisted_dev_secret() == key


def test_empty_dev_secret_file_fails_loudly(dev_env, monkeypatch):
    """Yazan işçi öldüyse dosya kalıcı boş kalır: her işçiye farklı anahtar yerine açık hata."""
    monkeypatch.setattr(config_module, "DEV_SECRET_WAIT_SECONDS", 0.2)
    dev_env.write_text("kısa", encoding="utf-8")
    with pytest.raises(RuntimeError, match="boş ya da geçersiz"):
        config_module._persisted_dev_secret()
    assert dev_env.read_text(encoding="utf-8") == "kısa"  # kullanıcının dosyası ezilmez


def test_dev_secret_without_hard_link_support_falls_back_to_exclusive_create(dev_env, monkeypatch):
    """FAT/ağ sürücüsü: os.link desteklenmezse O_EXCL ile yazılır, geçici dosya kalmaz."""

    def no_link(*_a, **_k):
        raise PermissionError("hard links not supported")

    monkeypatch.setattr(config_module.os, "link", no_link)
    first = config_module._persisted_dev_secret()
    assert dev_env.read_text(encoding="utf-8") == first and len(first) >= 32
    assert config_module._persisted_dev_secret() == first
    assert sorted(p.name for p in dev_env.parent.iterdir()) == [dev_env.name]


def test_forged_token_with_public_default_secret_is_rejected_in_development(
    dev_env, client, db_session
):
    u = mk_student(db_session, "victim@x.edu")
    now = datetime.now(UTC)
    forged = jwt.encode(
        {"sub": str(u.id), "exp": int((now + timedelta(hours=1)).timestamp()), "tv": 0},
        DEFAULT_SECRET_KEY,
        ALGO,
    )
    r = client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {forged}"})
    assert r.status_code == 401


def test_missing_env_is_warned(monkeypatch, caplog):
    monkeypatch.delenv("ENV", raising=False)
    get_settings.cache_clear()
    try:
        with caplog.at_level(logging.WARNING, logger="uniclubs.config"):
            get_settings()
        assert any("ENV ayarlanmamış" in r.message for r in caplog.records)
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
        get_settings()


# ---------- orig_iat tip doğrulaması ----------
@pytest.mark.parametrize("bad", ["1", "abc", None, True, [1], float("nan"), float("inf"), -1e400])
def test_invalid_orig_iat_type_expires_the_session(bad):
    now = datetime.now(UTC).timestamp()
    payload = {"orig_iat": bad, "iat": now, "exp": now + 600}
    assert session_start(payload) == 0.0
    assert session_expired(payload)


def test_future_orig_iat_is_rejected_and_valid_ones_work():
    now = datetime.now(UTC).timestamp()
    assert session_expired({"orig_iat": now + 3600, "iat": now, "exp": now + 600})
    assert not session_expired({"orig_iat": now - 60, "iat": now, "exp": now + 600})
    assert not session_expired({"iat": now, "exp": now + 600})  # eski jeton: iat'a düşer


def test_string_orig_iat_token_gets_401(client, db_session):
    u = mk_student(db_session, "oi@x.edu")
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "sub": str(u.id),
            "iat": int(now.timestamp()),
            "orig_iat": "1",
            "exp": int((now + timedelta(days=3650)).timestamp()),
            "tv": 0,
        },
        get_settings().SECRET_KEY,
        ALGO,
    )
    assert (
        client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token}"}).status_code
        == 401
    )


# ---------- SMTP ----------
class FakeSMTP:
    instances: list["FakeSMTP"] = []
    fail_times = 0

    def __init__(self, host, port, timeout=None, context=None):
        self.host, self.port, self.timeout, self.context = host, port, timeout, context
        self.calls: list[str] = []
        self.starttls_context = None
        FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, context=None):
        self.starttls_context = context
        self.calls.append("starttls")

    def login(self, user, password):
        self.calls.append("login")

    def send_message(self, msg):
        if FakeSMTP.fail_times > 0:
            FakeSMTP.fail_times -= 1
            raise smtplib.SMTPServerDisconnected("kapandı")
        self.calls.append("send")


@pytest.fixture()
def smtp_env(monkeypatch):
    FakeSMTP.instances, FakeSMTP.fail_times = [], 0
    s = get_settings()
    for k, v in {
        "EMAIL_BACKEND": "smtp",
        "SMTP_HOST": "smtp.example.edu",
        "SMTP_USER": "u",
        "SMTP_PASSWORD": "p",
        "SMTP_SECURITY": "starttls",
    }.items():
        monkeypatch.setattr(s, k, v)
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP)
    monkeypatch.setattr(time, "sleep", lambda _s: None)
    return s


def test_starttls_verifies_certificates_and_hostname(smtp_env):
    mailer._send("a@x.edu", "Konu", "Gövde")
    (client,) = FakeSMTP.instances
    assert client.calls == ["starttls", "login", "send"]
    ctx = client.starttls_context
    assert isinstance(ctx, ssl.SSLContext)
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname is True


def test_ssl_mode_uses_verified_context_without_starttls(smtp_env, monkeypatch):
    monkeypatch.setattr(smtp_env, "SMTP_SECURITY", "ssl")
    mailer._send("a@x.edu", "Konu", "Gövde")
    (client,) = FakeSMTP.instances
    assert "starttls" not in client.calls and client.calls[-1] == "send"
    assert client.context.verify_mode == ssl.CERT_REQUIRED


def test_none_mode_sends_without_tls(smtp_env, monkeypatch):
    monkeypatch.setattr(smtp_env, "SMTP_SECURITY", "none")
    mailer._send("a@x.edu", "Konu", "Gövde")
    assert FakeSMTP.instances[0].calls == ["login", "send"]


def test_transient_smtp_failure_is_retried_then_given_up(smtp_env, caplog):
    FakeSMTP.fail_times = 2
    mailer._send("a@x.edu", "Konu", "Gövde")
    assert FakeSMTP.instances[-1].calls[-1] == "send" and len(FakeSMTP.instances) == 3
    FakeSMTP.instances.clear()
    FakeSMTP.fail_times = 99
    with caplog.at_level(logging.ERROR, logger="uniclubs.mail"):
        mailer._send("a@x.edu", "Konu", "Gövde")  # istisna fırlatmaz (NFR-16)
    assert len(FakeSMTP.instances) == smtp_env.EMAIL_SEND_ATTEMPTS
    assert any("gönderilemedi" in r.message for r in caplog.records)


def test_mail_queue_is_bounded(smtp_env, monkeypatch, caplog):
    submitted = []
    monkeypatch.setattr(mailer._pool, "submit", lambda fn, *a: submitted.append(a))
    monkeypatch.setattr(smtp_env, "EMAIL_QUEUE_MAX", 2)
    monkeypatch.setattr(mailer, "_pending", 0)
    with caplog.at_level(logging.ERROR, logger="uniclubs.mail"):
        for i in range(5):
            mailer.send_async(f"u{i}@x.edu", "K", "G")
    assert len(submitted) == 2
    assert sum("kuyruğu dolu" in r.message for r in caplog.records) == 3
