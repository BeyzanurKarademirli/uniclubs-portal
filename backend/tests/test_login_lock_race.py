"""D-021: eşzamanlı yanlış parola patlaması LOGIN_MAX_ATTEMPTS sınırını aşamaz."""

import threading

import pytest
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import hash_password
from app.modules.auth import service
from app.modules.auth.models import LoginAttempt, User


@pytest.mark.concurrency
def test_burst_of_wrong_passwords_cannot_exceed_the_limit(concurrent_db):
    limit = get_settings().LOGIN_MAX_ATTEMPTS
    with concurrent_db() as db:
        db.add(User(email="race@x.edu", hashed_password=hash_password("Dogru-Parola1!")))
        db.commit()
    results: list[str] = []
    start = threading.Barrier(limit * 3)

    def attempt():
        with concurrent_db() as db:
            start.wait()
            try:
                service.authenticate(db, "race@x.edu", "yanlis-parola", "10.0.0.1")
                results.append("ok")
            except AppError as error:
                results.append(error.code)

    threads = [threading.Thread(target=attempt) for _ in range(limit * 3)]
    [t.start() for t in threads]
    [t.join() for t in threads]

    assert results.count("login_locked") == limit * 2, results
    with concurrent_db() as db:
        assert db.scalar(select(func.count()).select_from(LoginAttempt)) == limit
