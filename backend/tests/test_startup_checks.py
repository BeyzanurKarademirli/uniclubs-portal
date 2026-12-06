"""Açılış denetimleri ve son yönetici koruması: yalnız uyarır, açılışı engellemez."""

import logging

import pytest

from app.core.errors import AppError
from app.core.startup import check_active_admin, run_startup_checks
from app.modules.auth.service import close_account


def test_warns_when_no_active_admin(db_session, caplog):
    with caplog.at_level(logging.WARNING, logger="uniclubs.startup"):
        assert check_active_admin(db_session) is False
    assert "yöneticisi yok" in caplog.text


def test_no_warning_with_active_admin(db_session, caplog):
    from app.core.security import hash_password
    from app.modules.auth.models import User

    db_session.add(User(email="a@x.edu", hashed_password=hash_password("Abcdef12!"), role="admin"))
    db_session.commit()
    assert check_active_admin(db_session) is True


def test_close_account_refuses_admin(db_session):
    from app.core.security import hash_password
    from app.modules.auth.models import User

    admin = User(email="a@x.edu", hashed_password=hash_password("Abcdef12!"), role="admin")
    db_session.add(admin)
    db_session.commit()
    with pytest.raises(AppError) as err:
        close_account(db_session, admin)
    assert err.value.code == "admin_delete"
    assert admin.is_active is True


def test_startup_checks_never_raise():
    def broken():
        raise RuntimeError("db yok")

    run_startup_checks(broken)
