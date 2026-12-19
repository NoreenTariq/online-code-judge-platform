import csv
import io
import secrets
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
import redis
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.rate_limit import client_ip
from app.core.security import generate_secure_token, hash_password, require_roles
from app.db import get_db
from app.models import AuditLog, EmailLog, Problem, Submission, Test, User
from app.schemas import AdminCreateUserRequest, AdminUpdateUserRequest, PlatformSettingsUpdate, UserOut
from app.services.audit_service import record_audit
from app.services.config_service import get_platform_settings, update_platform_settings
from app.services.email_service import build_email_content, queue_email
from app.services.runner_client import check_runner_health

router = APIRouter(prefix="/api/admin", tags=["admin"])
require_admin = require_roles("admin")


@router.get("/users", response_model=list[UserOut])
def list_users(
    role: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
) -> list[UserOut]:
    q = db.query(User)
    if role:
        q = q.filter(User.role == role)
    users = q.order_by(User.created_at.desc()).all()
    return [
        UserOut(
            id=u.id,
            email=u.email,
            name=u.name,
            role=u.role,
            is_active=u.is_active,
            is_verified=u.is_verified,
            created_at=u.created_at,
        )
        for u in users
    ]


@router.post("/users", status_code=status.HTTP_201_CREATED, response_model=UserOut)
def create_user(
    payload: AdminCreateUserRequest,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> UserOut:
    email = payload.email.lower().strip()
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=409, detail="User with this email already exists")

    raw_pwd = payload.password or secrets.token_urlsafe(12)
    vtoken = None if payload.is_verified else generate_secure_token(24)
    user = User(
        email=email,
        name=payload.name.strip(),
        role=payload.role,
        password_hash=hash_password(raw_pwd),
        is_active=True,
        is_verified=payload.is_verified,
        verification_token=vtoken,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    subj, body = build_email_content(
        "invite_welcome",
        name=user.name,
        role=user.role,
        email=user.email,
        temp_password="(provided by admin)" if payload.password else raw_pwd,
        token=vtoken or "",
    )
    queue_email(db, user.email, "invite_welcome", subj, body)
    record_audit(
        db,
        "admin_create_user",
        "user",
        user.id,
        metadata={"role": user.role, "email": user.email},
        actor=admin,
        ip_address=client_ip(request),
    )
    return UserOut(
        id=user.id,
        email=user.email,
        name=user.name,
        role=user.role,
        is_active=user.is_active,
        is_verified=user.is_verified,
        created_at=user.created_at,
    )


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(
    user_id: str,
    payload: AdminUpdateUserRequest,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> UserOut:
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if payload.name is not None:
        user.name = payload.name.strip()
    if payload.role is not None:
        user.role = payload.role
    if payload.is_active is not None:
        user.is_active = payload.is_active
    if payload.is_verified is not None:
        user.is_verified = payload.is_verified
    if payload.password is not None:
        user.password_hash = hash_password(payload.password)

    db.commit()
    db.refresh(user)
    record_audit(
        db,
        "admin_update_user",
        "user",
        user.id,
        metadata=payload.model_dump(exclude_none=True, exclude={"password"}),
        actor=admin,
        ip_address=client_ip(request),
    )
    return UserOut(
        id=user.id,
        email=user.email,
        name=user.name,
        role=user.role,
        is_active=user.is_active,
        is_verified=user.is_verified,
        created_at=user.created_at,
    )


@router.delete("/users/{user_id}")
def delete_user(
    user_id: str,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> dict:
    if user_id == admin.id:
        raise HTTPException(status_code=400, detail="Cannot delete your own admin account")
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    email = user.email
    db.delete(user)
    db.commit()
    record_audit(
        db,
        "admin_delete_user",
        "user",
        user_id,
        metadata={"email": email},
        actor=admin,
        ip_address=client_ip(request),
    )
    return {"ok": True}


@router.post("/users/bulk-csv")
async def bulk_import_students(
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> dict:
    raw = (await file.read()).decode("utf-8", errors="replace")
    reader = csv.DictReader(io.StringIO(raw))
    created = 0
    skipped = 0
    errors: list[str] = []

    for idx, row in enumerate(reader, start=2):
        email = (row.get("email") or "").strip().lower()
        name = (row.get("name") or "").strip()
        pwd = (row.get("password") or "").strip() or secrets.token_urlsafe(10)
        if not email or "@" not in email or not name:
            errors.append(f"Row {idx}: missing valid name/email")
            continue
        if db.query(User).filter(User.email == email).first():
            skipped += 1
            continue
        user = User(
            email=email,
            name=name,
            role="student",
            password_hash=hash_password(pwd),
            is_active=True,
            is_verified=True,
        )
        db.add(user)
        db.flush()
        subj, body = build_email_content(
            "invite_welcome",
            name=user.name,
            role="student",
            email=user.email,
            temp_password=pwd,
            token="",
        )
        queue_email(db, user.email, "invite_welcome", subj, body)
        created += 1

    db.commit()
    record_audit(
        db,
        "admin_bulk_csv_import",
        "user",
        "bulk",
        metadata={"created": created, "skipped": skipped, "errors": len(errors)},
        actor=admin,
        ip_address=client_ip(request),
    )
    return {"created": created, "skipped": skipped, "errors": errors}


@router.get("/settings")
def get_settings_endpoint(db: Session = Depends(get_db), _: User = Depends(require_admin)) -> dict:
    return get_platform_settings(db)


@router.patch("/settings")
def update_settings_endpoint(
    payload: PlatformSettingsUpdate,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> dict:
    updated = update_platform_settings(db, payload.model_dump(exclude_none=True))
    record_audit(
        db,
        "admin_update_settings",
        "system_config",
        "platform_settings",
        metadata=payload.model_dump(exclude_none=True),
        actor=admin,
        ip_address=client_ip(request),
    )
    return updated


@router.get("/monitor")
def monitor_system(db: Session = Depends(get_db), _: User = Depends(require_admin)) -> dict:
    settings = get_settings()
    queue_depth = 0
    workers: list[dict] = []
    redis_ok = False
    try:
        r = redis.Redis.from_url(settings.CELERY_BROKER_URL, socket_timeout=1.5)
        r.ping()
        queue_depth = int(r.llen("celery"))
        redis_ok = True
    except Exception:
        pass

    try:
        from app.tasks.celery_app import celery_app

        insp = celery_app.control.inspect(timeout=1.5)
        ping_res = insp.ping() or {}
        active_res = insp.active() or {}
        for name in ping_res:
            workers.append({"name": name, "status": "online", "active_tasks": len(active_res.get(name, []))})
    except Exception:
        pass

    recent_emails = (
        db.query(EmailLog).order_by(EmailLog.created_at.desc()).limit(20).all()
    )
    return {
        "redis_ok": redis_ok,
        "queue_depth": queue_depth,
        "workers": workers,
        "runner": check_runner_health(),
        "counts": {
            "users": db.query(User).count(),
            "problems": db.query(Problem).count(),
            "tests": db.query(Test).count(),
            "submissions": db.query(Submission).count(),
            "queued_submissions": db.query(Submission).filter(Submission.status.in_(["queued", "running"])).count(),
        },
        "recent_emails": [
            {
                "id": e.id,
                "recipient": e.recipient,
                "email_type": e.email_type,
                "status": e.status,
                "attempts": e.attempts,
                "error_message": e.error_message,
                "created_at": e.created_at,
            }
            for e in recent_emails
        ],
    }


@router.get("/audit-logs")
def get_audit_logs(
    limit: int = 100,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
) -> list[dict]:
    rows = db.query(AuditLog).order_by(AuditLog.created_at.desc()).limit(min(limit, 500)).all()
    return [
        {
            "id": a.id,
            "actor_email": a.actor_email,
            "actor_role": a.actor_role,
            "action": a.action,
            "target_type": a.target_type,
            "target_id": a.target_id,
            "metadata": a.metadata_json,
            "ip_address": a.ip_address,
            "created_at": a.created_at,
        }
        for a in rows
    ]
