"""İlk sistem yöneticisini oluşturur.

python -m cli.create_admin admin@firat.edu.tr "Parola123!"
"""

import sys

from app.core.database import SessionLocal
from app.core.security import hash_password
from app.modules.auth.models import User
from app.modules.notifications.models import NotificationPreference


def run(db, email: str, password: str) -> User:
    if len(password) < 8:
        raise SystemExit("Parola en az 8 karakter olmalı")
    u = User(email=email.lower(), hashed_password=hash_password(password), role="admin")
    db.add(u)
    db.flush()
    db.add(NotificationPreference(user_id=u.id))
    db.commit()
    return u


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("Kullanım: python -m cli.create_admin <e-posta> <parola>")
    with SessionLocal() as session:
        print("Oluşturuldu:", run(session, sys.argv[1], sys.argv[2]).email)
