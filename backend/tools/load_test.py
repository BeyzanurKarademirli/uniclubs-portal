"""Yük testi (doküman §25: 100 eşzamanlı kullanıcı, p95 < 3 sn, hata < %1).

Çalışan bir backend'e 100 eşzamanlı istek gönderir ve her senaryo için p95 süresini ve hata
oranını ölçer:

- ``register``: 100 öğrenci aynı anda 40 kişilik etkinliğe kaydolur (201 veya 202 + sıra).
- ``check_in``: 100 kayıtlı öğrenci aynı anda QR yoklama koduyla giriş yapar.
- ``home``, ``clubs``, ``events``: 100 ziyaretçi herkese açık listeleri okur.

Kullanıcılar ve etkinlikler, sunucunun kullandığı veritabanına doğrudan yazılır (``DATABASE_URL``
aynı olmalı). Bu nedenle betik ``ENV=production`` ile çalışmaz; yalnızca yerel ya da atılabilir bir
veritabanında kullanın. Her çalıştırma kendi etiketiyle yeni kayıtlar açar, var olanlara dokunmaz.

    # backend/ içinde, ayrı terminalde: tek worker, aynı veritabanı
    alembic upgrade head && uvicorn app.main:app --port 8000
    python -m tools.load_test --base-url http://127.0.0.1:8000 --out yuk-testi.json

Herhangi bir hedef tutmazsa çıkış kodu 1 olur. ``httpx`` geliştirme bağımlılığıdır
(``requirements-dev.txt``).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import sys
import time
from collections import Counter
from collections.abc import Iterable
from contextlib import AsyncExitStack
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import func, insert, select
from sqlalchemy.orm import Session

import app.models  # noqa: F401  (tüm ORM tablolarını kaydeder)
from app.core.clock import now_tr, utcnow
from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.security import ACCESS_COOKIE, CSRF_COOKIE, CSRF_HEADER, new_csrf_token
from app.modules.auth.models import Student, User
from app.modules.auth.service import issue_token
from app.modules.clubs.models import Club
from app.modules.events.models import Event, EventRegistration, EventWaitlist

API = "/api/v1"
USERS = 100
CAPACITY = 40
P95_TARGET_MS = 3000.0
ERROR_TARGET_PERCENT = 1.0
# Parola hiçbir zaman kullanılmaz (oturumlar doğrudan üretilir); geçerli bir özet olmayan bu
# değerle hesaplara parolayla giriş yapılamaz.
UNUSABLE_PASSWORD = "!load-test-no-login"


@dataclass(frozen=True)
class Fixture:
    tag: str
    register_event: int
    attendance_event: int
    manager: dict[str, str]
    students: list[dict[str, str]]


def _session(user: User) -> dict[str, str]:
    return {ACCESS_COOKIE: issue_token(user), CSRF_COOKIE: new_csrf_token()}


def _event(db: Session, club_id: int, title: str, capacity: int, start_offset: timedelta) -> int:
    start = now_tr() + start_offset
    row = Event(
        club_id=club_id,
        title=title,
        location=title,
        is_approved=True,
        max_participants=capacity,
        event_date=start.date(),
        event_time=start.time().replace(microsecond=0),
    )
    db.add(row)
    db.flush()
    return row.id


def prepare(db: Session, users: int = USERS, tag: str | None = None) -> Fixture:
    """Yük kullanıcılarını, bir kulübü ve iki etkinliği oluşturur (çağıran commit eder)."""
    if get_settings().is_production:
        raise SystemExit("ENV=production: yük testi verisi üretim veritabanına yazılmaz")
    tag = tag or utcnow().strftime("%Y%m%d%H%M%S")
    manager = User(
        email=f"load-{tag}-manager@load.test",
        role="club_manager",
        hashed_password=UNUSABLE_PASSWORD,
    )
    db.add(manager)
    db.flush()
    club = Club(name=f"Yük testi {tag}", manager_id=manager.id, is_approved=True)
    db.add(club)
    db.flush()
    learners, profiles = [], []
    for index in range(users):
        email = f"load-{tag}-{index:03}@load.test"
        learner = User(email=email, role="student", hashed_password=UNUSABLE_PASSWORD)
        learner.student = profile = Student(email=email, full_name=f"Yük {index:03}")
        learners.append(learner)
        profiles.append(profile)
    db.add_all(learners)
    db.flush()
    register_event = _event(
        db, club.id, f"Yük kayıt {tag}", min(CAPACITY, users), timedelta(days=2)
    )
    # Yoklama penceresi etkinlik başlangıcında açılır: başlangıç birkaç dakika önce.
    attendance_event = _event(db, club.id, f"Yük yoklama {tag}", users, -timedelta(minutes=3))
    db.execute(
        insert(EventRegistration),
        [{"event_id": attendance_event, "student_id": p.id} for p in profiles],
    )
    return Fixture(
        tag=tag,
        register_event=register_event,
        attendance_event=attendance_event,
        manager=_session(manager),
        students=[_session(u) for u in learners],
    )


def summarize(records: Iterable[tuple[int | str, float]], valid: set[int]) -> dict[str, Any]:
    """Durum kodları ve süreler (sn) üzerinden p95 ve hata oranını hesaplar."""
    rows = list(records)
    if not rows:
        raise ValueError("ölçüm yok")
    codes = Counter(code for code, _ in rows)
    durations = sorted(duration for _, duration in rows)
    p95 = durations[math.ceil(len(durations) * 0.95) - 1] * 1000
    errors = sum(count for code, count in codes.items() if code not in valid)
    error_rate = 100 * errors / len(rows)
    return {
        "requests": len(rows),
        "p95_ms": round(p95, 2),
        "max_ms": round(durations[-1] * 1000, 2),
        "errors_percent": round(error_rate, 2),
        "statuses": {str(code): count for code, count in sorted(codes.items(), key=str)},
        "target_pass": p95 < P95_TARGET_MS and error_rate < ERROR_TARGET_PERCENT,
    }


async def burst(
    base_url: str,
    method: str,
    path: str,
    sessions: list[dict[str, str] | None],
    valid: set[int],
    body: dict[str, Any] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Her oturum için ayrı istemci açar ve tüm istekleri aynı anda başlatır."""
    async with AsyncExitStack() as stack:
        workers = []
        for cookies in sessions:
            headers = {CSRF_HEADER: cookies[CSRF_COOKIE]} if cookies else {}
            workers.append(
                await stack.enter_async_context(
                    httpx.AsyncClient(
                        base_url=base_url,
                        cookies=cookies,
                        headers=headers,
                        timeout=30,
                        trust_env=False,
                        transport=transport,
                    )
                )
            )
        gate = asyncio.Event()

        async def one(worker: httpx.AsyncClient) -> tuple[int | str, float]:
            await gate.wait()
            began = time.perf_counter()
            try:
                code: int | str = (await worker.request(method, path, json=body)).status_code
            except httpx.HTTPError as exc:
                code = type(exc).__name__
            return code, time.perf_counter() - began

        tasks = [asyncio.create_task(one(worker)) for worker in workers]
        gate.set()
        records = await asyncio.gather(*tasks)
    return summarize(records, valid)


def _open_attendance(base_url: str, fixture: Fixture) -> str:
    cookies = fixture.manager
    with httpx.Client(
        base_url=base_url,
        cookies=cookies,
        headers={CSRF_HEADER: cookies[CSRF_COOKIE]},
        timeout=30,
        trust_env=False,
    ) as manager:
        prefix = f"{API}/events/{fixture.attendance_event}/attendance"
        manager.post(f"{prefix}/open").raise_for_status()
        token = manager.get(f"{prefix}/token")
        token.raise_for_status()
        return str(token.json()["token"])


def verify_counts(db: Session, fixture: Fixture) -> dict[str, int]:
    reg, wait = EventRegistration, EventWaitlist
    count = func.count()
    return {
        "registered": db.scalar(
            select(count).where(reg.event_id == fixture.register_event, reg.status == "registered")
        )
        or 0,
        "waiting": db.scalar(
            select(count).where(wait.event_id == fixture.register_event, wait.status == "waiting")
        )
        or 0,
        "checked_in": db.scalar(
            select(count).where(reg.event_id == fixture.attendance_event, reg.attended.is_(True))
        )
        or 0,
    }


def run(base_url: str, users: int = USERS) -> dict[str, Any]:
    with SessionLocal.begin() as db:
        fixture = prepare(db, users)
    students: list[dict[str, str] | None] = list(fixture.students)
    visitors: list[dict[str, str] | None] = [None] * users
    results: dict[str, Any] = {"tag": fixture.tag, "users": users, "base_url": base_url}
    scenarios: dict[str, Any] = {}
    scenarios["register"] = asyncio.run(
        burst(
            base_url,
            "POST",
            f"{API}/events/{fixture.register_event}/registrations",
            students,
            {201, 202},
        )
    )
    token = _open_attendance(base_url, fixture)
    scenarios["check_in"] = asyncio.run(
        burst(
            base_url,
            "POST",
            f"{API}/events/{fixture.attendance_event}/check-in",
            students,
            {200},
            {"token": token},
        )
    )
    for name, path in (("home", "/stats/home"), ("clubs", "/clubs"), ("events", "/events")):
        scenarios[name] = asyncio.run(burst(base_url, "GET", f"{API}{path}", visitors, {200}))
    with SessionLocal() as db:
        counts = verify_counts(db, fixture)
    capacity = min(CAPACITY, users)
    expected = {"registered": capacity, "waiting": users - capacity, "checked_in": users}
    results["scenarios"] = scenarios
    results["counts"] = counts
    results["counts_expected"] = expected
    results["pass"] = counts == expected and all(s["target_pass"] for s in scenarios.values())
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--users", type=int, default=USERS)
    parser.add_argument("--out", type=Path, help="sonuçları JSON olarak bu dosyaya yaz")
    args = parser.parse_args(argv)
    if args.users < 1:
        parser.error("--users en az 1 olmalı")
    results = run(args.base_url.rstrip("/"), args.users)
    text = json.dumps(results, ensure_ascii=False, indent=2)
    print(text)
    if args.out:
        args.out.write_text(text + "\n", encoding="utf-8")
    return 0 if results["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
