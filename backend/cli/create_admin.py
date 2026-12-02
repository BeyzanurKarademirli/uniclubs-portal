"""İlk sistem yöneticisini oluşturur (öğrenci profiliyle birlikte).

    python -m cli.create_admin admin@firat.edu.tr            # parola gizli sorulur (getpass)
    ADMIN_PASSWORD=... python -m cli.create_admin admin@firat.edu.tr
    python -m cli.create_admin admin@firat.edu.tr "Parola123!"   # kabuk geçmişine yazılır

`--name "Ad Soyad"` verilmezse e-postanın yerel kısmı kullanılır.
"""

import argparse
import getpass
import os

from email_validator import EmailNotValidError, validate_email
from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.security import hash_password
from app.modules.auth.models import Student, User
from app.modules.notifications.models import NotificationPreference


def run(db, email: str, password: str, full_name: str | None = None) -> User:
    try:
        email = validate_email(email, check_deliverability=False).normalized.lower()
    except EmailNotValidError as e:
        raise SystemExit(f"Geçersiz e-posta: {e}") from None
    if len(password) < 8:
        raise SystemExit("Parola en az 8 karakter olmalı")
    if len(password.encode()) > 72:
        raise SystemExit("Parola en fazla 72 bayt olabilir")
    if db.scalar(select(User.id).where(User.email == email)) or db.scalar(
        select(Student.id).where(Student.email == email)
    ):
        raise SystemExit(f"Bu e-posta zaten kayıtlı: {email}")
    u = User(email=email, hashed_password=hash_password(password), role="admin")
    # admin de öğrenci yeteneklerine sahiptir (yetki matrisi): Student profili açılır
    u.student = Student(full_name=full_name or email.split("@")[0], email=email)
    db.add(u)
    db.flush()
    db.add(NotificationPreference(user_id=u.id))
    db.commit()
    return u


def _password(arg: str | None) -> str:
    if arg:
        return arg
    if os.environ.get("ADMIN_PASSWORD"):
        return os.environ["ADMIN_PASSWORD"]
    first = getpass.getpass("Parola: ")
    if first != getpass.getpass("Parola (tekrar): "):
        raise SystemExit("Parolalar eşleşmiyor")
    return first


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m cli.create_admin")
    ap.add_argument("email")
    ap.add_argument("password", nargs="?", help="verilmezse ADMIN_PASSWORD ya da gizli soru")
    ap.add_argument("--name", help="ad soyad (varsayılan: e-posta yerel kısmı)")
    a = ap.parse_args(argv)
    with SessionLocal() as session:
        print("Oluşturuldu:", run(session, a.email, _password(a.password), a.name).email)


if __name__ == "__main__":
    main()
