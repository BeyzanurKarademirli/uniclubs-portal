from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import count
from app.modules.auth.models import LoginAttempt, Student, User


def get_user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email.lower()))


def get_student_by_user(db: Session, user_id: int) -> Student | None:
    return db.scalar(select(Student).where(Student.user_id == user_id))


def email_taken(db: Session, email: str, exclude_user_id: int) -> bool:
    return bool(
        db.scalar(select(User.id).where(User.email == email.lower(), User.id != exclude_user_id))
        or db.scalar(
            select(Student.id).where(
                Student.email == email.lower(), Student.user_id != exclude_user_id
            )
        )
    )


def student_number_taken(db: Session, number: str, exclude_student_id: int) -> bool:
    return bool(
        db.scalar(
            select(Student.id).where(Student.student_id == number, Student.id != exclude_student_id)
        )
    )


def has_managed_club(db: Session, user_id: int) -> bool:
    from app.modules.clubs.models import Club

    return bool(db.scalar(select(Club.id).where(Club.manager_id == user_id)))


def anonymize_messages(db: Session, user_id: int) -> None:
    from app.modules.messages.models import Message

    db.query(Message).filter(Message.sender_id == user_id).update(
        {"sender_name": "Silinmiş Kullanıcı", "sender_id": None}
    )


def delete_notifications(db: Session, user_id: int) -> None:
    from app.modules.notifications.models import Notification

    db.query(Notification).filter(Notification.user_id == user_id).delete()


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


def drop_club_ties(db: Session, student_id: int) -> None:
    """Hesap kapanınca kulüp üyelikleri, çekirdek ekip başvuruları ve ekip istekleri silinir;
    sahibi olduğu açık ekip ilanları kapanır."""
    from sqlalchemy import delete, update

    from app.modules.clubs.models import CoreTeamApplication, MembershipRequest
    from app.modules.teams.models import ProjectTeam, TeamJoinRequest

    db.execute(delete(MembershipRequest).where(MembershipRequest.student_id == student_id))
    db.execute(delete(CoreTeamApplication).where(CoreTeamApplication.student_id == student_id))
    db.execute(
        delete(TeamJoinRequest).where(
            TeamJoinRequest.student_id == student_id, TeamJoinRequest.status == "pending"
        )
    )
    db.execute(
        update(ProjectTeam)
        .where(ProjectTeam.owner_id == student_id, ProjectTeam.status == "open")
        .values(status="closed")
    )
