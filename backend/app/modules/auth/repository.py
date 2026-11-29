from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import count
from app.modules.auth.models import LoginAttempt, Student, User


def get_user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email.lower()))


def get_student_by_user(db: Session, user_id: int) -> Student | None:
    return db.scalar(select(Student).where(Student.user_id == user_id))


def record_attempt(db: Session, email: str, success: bool) -> None:
    db.add(LoginAttempt(email=email.lower(), success=success))


def recent_failures(db: Session, email: str, minutes: int) -> int:
    since = datetime.now(UTC).replace(tzinfo=None) - timedelta(minutes=minutes)
    return count(
        db,
        select(func.count())
        .select_from(LoginAttempt)
        .where(
            LoginAttempt.email == email.lower(),
            LoginAttempt.success.is_(False),
            LoginAttempt.attempted_at >= since,
        ),
    )


def clear_failures(db: Session, email: str) -> None:
    db.query(LoginAttempt).filter(LoginAttempt.email == email.lower()).delete()
