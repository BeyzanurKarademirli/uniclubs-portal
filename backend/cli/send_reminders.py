"""Etkinlikten ~24 saat önce hatırlatma (FR-40). Saatlik çalıştırılır; tekrar çalışsa da tek.

python -m cli.send_reminders
"""

from datetime import datetime, timedelta

from sqlalchemy import select

from app.core.database import SessionLocal
from app.modules.auth.models import Student
from app.modules.events.models import Event, EventRegistration
from app.modules.events.service import now_tr, start_of
from app.modules.notifications.service import notify


def run(db, now: datetime | None = None) -> int:
    now = now or now_tr()
    lo, hi = now + timedelta(hours=23), now + timedelta(hours=25)
    count = 0
    events = db.scalars(
        select(Event).where(
            Event.is_approved.is_(True),
            Event.event_date.between(lo.date(), hi.date()),
        )
    ).all()
    for e in events:
        if not (lo <= start_of(e) <= hi):
            continue
        rows = db.execute(
            select(Student.user_id)
            .join(EventRegistration, EventRegistration.student_id == Student.id)
            .where(EventRegistration.event_id == e.id, EventRegistration.status == "registered")
        ).all()
        for (user_id,) in rows:
            n = notify(
                db,
                user_id,
                "event_reminder",
                f"Yarın: {e.title}",
                f"{e.event_date:%d.%m.%Y} {e.event_time:%H:%M} · {e.location}",
                f"/events/{e.id}",
                dedupe_key=f"reminder:{e.id}:{user_id}",
            )
            count += 1 if n else 0
    db.commit()
    return count


if __name__ == "__main__":
    with SessionLocal() as session:
        print(f"{run(session)} hatırlatma üretildi")
