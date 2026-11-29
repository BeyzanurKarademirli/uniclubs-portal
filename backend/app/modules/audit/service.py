from fastapi import Request
from sqlalchemy.orm import Session

from app.modules.audit.models import AuditLog
from app.modules.auth.models import User


def log(
    db: Session,
    actor: User | None,
    action: str,
    target_type: str = "",
    target_id: int | None = None,
    target_repr: str = "",
    request: Request | None = None,
    metadata: dict | None = None,
) -> None:
    db.add(
        AuditLog(
            actor_id=actor.id if actor else None,
            action=action,
            target_type=target_type,
            target_id=target_id,
            target_repr=target_repr[:255],
            ip_address=request.client.host if request and request.client else None,
            extra=metadata,
        )
    )
