import os
import tempfile

os.environ.setdefault("MEDIA_DIR", tempfile.mkdtemp(prefix="uc-media-"))
os.environ["MAINTENANCE_INTERVAL_SECONDS"] = "0"  # testlerde arka plan bakım döngüsü kapalı
os.environ["EMAIL_OUTBOX_POLL_SECONDS"] = "0"  # testlerde arka plan e-posta göndericisi kapalı
os.environ["BCRYPT_ROUNDS"] = "4"  # testlerde hızlı parola özeti (üretim varsayılanı 12)
os.environ["RATE_LIMIT_ENABLED"] = "false"  # süreç-içi sınırlayıcı testlerde kapalı
os.environ.setdefault("ENV", "test")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.core.database import Base, get_db, make_engine
from app.core.security import hash_password
from app.main import app
from app.modules.auth.models import User


@pytest.fixture(autouse=True)
def _test_settings():
    from app.core import mailer
    from app.core.config import get_settings

    cfg = get_settings()
    old = (cfg.EMAIL_BACKEND, cfg.STATS_CACHE_SECONDS)
    cfg.EMAIL_BACKEND, cfg.STATS_CACHE_SECONDS = "memory", 0
    mailer.outbox.clear()
    yield
    cfg.EMAIL_BACKEND, cfg.STATS_CACHE_SECONDS = old


def all_on_postgres() -> bool:
    """`TEST_ALL_ON_POSTGRES=1` + `TEST_POSTGRES_URL`: tüm testler PostgreSQL'de koşar (CI)."""
    return bool(os.environ.get("TEST_POSTGRES_URL")) and (
        os.environ.get("TEST_ALL_ON_POSTGRES") == "1"
    )


def pytest_collection_modifyitems(config, items):
    """`@pytest.mark.postgres` testleri yalnızca tüm testler PostgreSQL'de koşarken çalışır
    (SQLite sütun uzunluğu, NUL, tamsayı taşması gibi kısıtları uygulamaz)."""
    if all_on_postgres():
        return
    skip = pytest.mark.skip(reason="PostgreSQL gerekir (TEST_ALL_ON_POSTGRES=1)")
    for item in items:
        if "postgres" in item.keywords:
            item.add_marker(skip)


@pytest.fixture()
def db_session():
    if all_on_postgres():
        engine = make_engine(os.environ["TEST_POSTGRES_URL"])
        Base.metadata.drop_all(engine)
    else:
        engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    s = Session()
    yield s
    s.close()
    if all_on_postgres():
        Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture()
def client(db_session):
    def _get_db():
        yield db_session

    app.dependency_overrides[get_db] = _get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def _mk_user(db, email, role, pw="Passw0rd!x"):
    u = User(email=email, hashed_password=hash_password(pw), role=role)
    db.add(u)
    db.commit()
    return u


@pytest.fixture()
def make_user(db_session):
    return lambda email, role="student": _mk_user(db_session, email, role)


def login(client: TestClient, email: str, pw: str = "Passw0rd!x") -> dict:
    """Giriş yapar, CSRF başlığını döndürür."""
    r = client.post("/api/v1/auth/login", json={"email": email, "password": pw})
    assert r.status_code == 200, r.text
    return {"X-CSRF-Token": client.cookies.get("csrf_token")}


@pytest.fixture()
def as_admin(client, make_user):
    make_user("admin@x.edu", "admin")
    return login(client, "admin@x.edu")


def mk_club(db, name="Robotik", manager=None, **kw):
    from app.modules.clubs.models import Club

    c = Club(name=name, is_approved=True, manager_id=manager.id if manager else None, **kw)
    db.add(c)
    db.commit()
    return c


def mk_student(db, email, role="student", name="Öğrenci"):
    from app.modules.auth.models import Student

    u = _mk_user(db, email, role)
    db.add(Student(user_id=u.id, full_name=name, email=email))
    db.commit()
    return u


@pytest.fixture()
def concurrent_db(tmp_path):
    """Eşzamanlılık testleri için gerçek, çok bağlantılı veritabanı (NFR-12, TC-08).

    `TEST_POSTGRES_URL` tanımlıysa (CI adım 3) PostgreSQL'de, değilse dosya SQLite'ta çalışır.
    """
    url = os.environ.get("TEST_POSTGRES_URL") or f"sqlite:///{tmp_path}/concurrency.db"
    engine = make_engine(url)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.drop_all(engine)
    engine.dispose()


# ---------- ortak test yardımcıları ----------
def student_of(db, user):
    from sqlalchemy import select

    from app.modules.auth.models import Student

    return db.scalar(select(Student).where(Student.user_id == user.id))


def mk_event(
    db, club, *, start=None, minutes=60, cap=5, approved=True, title="Atölye", location="A1"
):
    """`start` Türkiye yerel saatidir (varsayılan: şimdi + 2 gün)."""
    from datetime import timedelta

    from app.core.clock import now_tr
    from app.modules.events.models import Event

    start = start or now_tr() + timedelta(days=2)
    e = Event(
        club_id=club.id,
        title=title,
        location=location,
        event_date=start.date(),
        event_time=start.time().replace(second=0, microsecond=0),
        duration_minutes=minutes,
        max_participants=cap,
        is_approved=approved,
    )
    db.add(e)
    db.commit()
    return e


def png_bytes(size=(50, 50), fmt="PNG", color="red") -> bytes:
    from io import BytesIO

    from PIL import Image

    buf = BytesIO()
    Image.new("RGB", size, color).save(buf, format=fmt)
    return buf.getvalue()


def api_routes(app):
    """Uygulamanın etkin HTTP rotaları: (yol, yöntemler, dependant).

    Yeni FastAPI `include_router` ile eklenen rotaları `app.routes`'ta tembel bir
    `_IncludedRouter` içinde tutar; doğrudan `APIRoute` aramak onları atlar.
    """
    from fastapi.routing import APIRoute

    for route in app.routes:
        if isinstance(route, APIRoute):
            yield route.path, set(route.methods), route.dependant
        contexts = getattr(route, "effective_route_contexts", None)
        if contexts is not None:
            for context in contexts():
                yield context.path, set(context.methods), context.dependant
