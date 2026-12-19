from sqlalchemy.orm import Session
from app.models import AuditLog, User


def record_audit(
    db: Session,
    action: str,
    target_type: str = "",
    target_id: str = "",
    metadata: dict | None = None,
    actor: User | None = None,
    ip_address: str = "",
) -> AuditLog:
    entry = AuditLog(
        actor_id=actor.id if actor else None,
        actor_email=actor.email if actor else "system",
        actor_role=actor.role if actor else "system",
        action=action,
        target_type=target_type,
        target_id=str(target_id),
        metadata_json=metadata or {},
        ip_address=ip_address,
    )
    db.add(entry)
    db.commit()
    return entry
