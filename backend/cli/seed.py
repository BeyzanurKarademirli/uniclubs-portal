"""Demo/örnek veri (yayın kontrol listesi: demo kullanıcıları ve örnek veri hazır).

    python -m cli.seed            # boş veritabanına yükler; doluysa reddeder
    python -m cli.seed --force-demo   # ENV=production'da bile (bilinen parolalı demo hesaplar!)
Sertifika doğrulama örneği: /api/v1/certificates/verify/DEMO-CERT-0004 (ogrenci1)
Hesaplar (parola Demo1234!): admin@demo.edu, yonetici@demo.edu, ogrenci1..5@demo.edu
"""

from datetime import time, timedelta

from sqlalchemy import select

from app.core.clock import utcnow
from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.security import hash_password
from app.modules.announcements.models import Announcement
from app.modules.auth.models import Student, User
from app.modules.badges.service import award_attendance, award_critic
from app.modules.certificates.models import Certificate
from app.modules.clubs.models import Club, MembershipRequest
from app.modules.events.models import Event, EventRating, EventRegistration
from app.modules.events.service import compute_status, now_tr
from app.modules.notifications.models import NotificationPreference

PW = "Demo1234!"


def _user(db, email, role, name):
    u = User(email=email, hashed_password=hash_password(PW), role=role)
    u.student = Student(full_name=name, email=email, department="Yazılım Mühendisliği")
    db.add(u)
    db.flush()
    db.add(NotificationPreference(user_id=u.id))
    return u


def run(db, force_demo: bool = False) -> dict:
    if get_settings().is_production and not force_demo:
        # demo hesaplar herkesçe bilinen parolayla (Demo1234!) açılır: üretimde yüklenmez
        raise SystemExit("ENV=production: demo verisi yüklenmez (zorlamak için --force-demo)")
    if db.scalar(select(User.id).limit(1)):
        raise SystemExit("Veritabanı boş değil; seed yalnızca boş veritabanına yüklenir")
    admin = _user(db, "admin@demo.edu", "admin", "Sistem Yöneticisi")
    m1 = _user(db, "yonetici@demo.edu", "club_manager", "Yazılım Kulübü Yöneticisi")
    m2 = _user(db, "yonetici2@demo.edu", "club_manager", "Müzik Kulübü Yöneticisi")
    studs = [_user(db, f"ogrenci{i}@demo.edu", "student", f"Öğrenci {i}") for i in range(1, 6)]
    c1 = Club(
        name="Yazılım Kulübü",
        category="Tech",
        description="Yazılım ve proje geliştirme",
        is_approved=True,
        is_recruiting=True,
        manager_id=m1.id,
    )
    c2 = Club(
        name="Müzik Kulübü",
        category="Art",
        description="Müzik ve konserler",
        is_approved=True,
        manager_id=m2.id,
    )
    db.add_all([c1, c2])
    db.flush()
    today = now_tr().date()

    def ev(club, title, days, hour, cap, loc):
        e = Event(
            club_id=club.id,
            title=title,
            location=loc,
            event_date=today + timedelta(days=days),
            event_time=time(hour, 0),
            duration_minutes=120,
            max_participants=cap,
            is_approved=True,
        )
        e.status = compute_status(e)
        db.add(e)
        db.flush()
        return e

    past = ev(c1, "FastAPI Atölyesi", -7, 14, 30, "Derslik A1")
    soon = ev(
        c1, "Siber Güvenlik Sunumu", 3, 15, 2, "Konferans Salonu"
    )  # küçük kontenjan: bekleme listesi
    ev(c2, "Bahar Konseri", 10, 19, 100, "Amfi")
    for s in studs[:4]:
        db.add(
            EventRegistration(
                event_id=past.id,
                student_id=s.student.id,
                attended=True,
                attended_at=utcnow() - timedelta(days=7),
            )
        )
        db.add(MembershipRequest(student_id=s.student.id, club_id=c1.id, status="approved"))
        # yoklama kapanınca katılanlara verilen sertifika (PDF ilk indirmede üretilir)
        db.add(Certificate(student_id=s.student.id, event_id=past.id, code=f"DEMO-CERT-{s.id:04d}"))
    for s, score in zip(studs[:3], (5, 4, 5), strict=True):
        db.add(
            EventRating(
                event_id=past.id, student_id=s.student.id, score=score, comment="Çok faydalıydı"
            )
        )
    for s in studs[:2]:
        db.add(EventRegistration(event_id=soon.id, student_id=s.student.id))
    db.flush()
    # Rozetler (M22) normalde yoklama kapanışında ve puanlamada verilir; seed bu adımları
    # atladığı için aynı kurallarla burada verilir (profilde "rozet yok" görünmesin).
    award_attendance(db, {s.student.id for s in studs[:4]})
    for s in studs[:3]:
        award_critic(db, s.student.id)
    db.add(
        Announcement(
            title="Hoş geldiniz!",
            content="UniClubs Portal'a hoş geldiniz.",
            announcement_type="general",
            published_at=utcnow(),
        )
    )
    db.commit()
    return {
        "users": db.query(User).count(),
        "clubs": 2,
        "events": 3,
        "certificates": db.query(Certificate).count(),
        "admin": admin.email,
    }


if __name__ == "__main__":
    import sys

    with SessionLocal() as session:
        print(run(session, force_demo="--force-demo" in sys.argv))
