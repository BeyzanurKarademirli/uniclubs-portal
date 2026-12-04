from datetime import datetime

from sqlalchemy.orm import Session

from app.core.clock import now_tr, utcnow
from app.modules.badges import repository as repo

ATTENDANCE_MILESTONES = ((1, "first_step"), (5, "regular"), (10, "campus_star"))


def award_attendance(db: Session, student_ids: set[int], now: datetime | None = None) -> None:
    if student_ids:
        counts = repo.closed_attendance_counts(db, student_ids, now or now_tr())
        repo.award(
            db,
            {
                student_id: [code for minimum, code in ATTENDANCE_MILESTONES if count >= minimum]
                for student_id, count in counts
            },
            utcnow(),
        )


def award_critic(db: Session, student_id: int) -> None:
    repo.award(db, {student_id: ["critic"]}, utcnow())


def award_team_spirit(db: Session, student_id: int) -> None:
    repo.award(db, {student_id: ["team_spirit"]}, utcnow())
