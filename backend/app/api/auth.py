from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.rate_limit import check_rate_limit, client_ip
from app.core.security import (
    COOKIE_NAME,
    create_access_token,
    generate_secure_token,
    get_current_user,
    hash_password,
    verify_password,
)
from app.core.timer import ensure_utc
from app.db import get_db
from app.models import User
from app.schemas import (
    ForgotPasswordRequest,
    LoginRequest,
    RegisterRequest,
    ResetPasswordRequest,
    TokenActionRequest,
    UserOut,
)
from app.services.audit_service import record_audit
from app.services.email_service import build_email_content, queue_email

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _set_auth_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        secure=settings.SESSION_COOKIE_SECURE,
        samesite="lax",
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        path="/",
    )


def _user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        email=user.email,
        name=user.name,
        role=user.role,
        is_active=user.is_active,
        is_verified=user.is_verified,
        created_at=user.created_at,
    )


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register_student(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> dict:
    check_rate_limit(f"auth:register:{client_ip(request)}", limit=10, window_seconds=60)
    email = payload.email.lower().strip()
    existing = db.query(User).filter(User.email == email).first()
    if existing:
        raise HTTPException(status_code=409, detail="Email already registered")

    vtoken = generate_secure_token(24)
    user = User(
        email=email,
        name=payload.name.strip(),
        role="student",
        password_hash=hash_password(payload.password),
        is_active=True,
        is_verified=False,
        verification_token=vtoken,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    subj, body = build_email_content("verification", name=user.name, token=vtoken)
    queue_email(db, user.email, "verification", subj, body)
    record_audit(db, "student_registered", "user", user.id, actor=user, ip_address=client_ip(request))

    token = create_access_token(user.id, user.role, user.email)
    _set_auth_cookie(response, token)
    return {"access_token": token, "token_type": "bearer", "user": _user_out(user)}


def _authenticate_user(db: Session, email: str, password: str, request: Request, required_role: str | None = None) -> User:
    ip = client_ip(request)
    check_rate_limit(f"auth:login:{ip}", limit=20, window_seconds=60)

    user = db.query(User).filter(User.email == email.lower().strip()).first()
    now = datetime.now(timezone.utc)

    if user and user.locked_until and ensure_utc(user.locked_until) > now:
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail="Account temporarily locked due to too many failed attempts. Try again later.",
        )

    if not user or not verify_password(password, user.password_hash):
        if user:
            user.failed_login_attempts += 1
            if user.failed_login_attempts >= 5:
                user.locked_until = now + timedelta(minutes=15)
                record_audit(db, "account_locked", "user", user.id, actor=user, ip_address=ip)
            db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")

    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is disabled")

    if required_role and user.role != required_role:
        record_audit(db, "admin_login_denied", "user", user.id, actor=user, ip_address=ip)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin credentials required")

    user.failed_login_attempts = 0
    user.locked_until = None
    db.commit()
    return user


@router.post("/login")
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> dict:
    user = _authenticate_user(db, payload.email, payload.password, request)
    token = create_access_token(user.id, user.role, user.email)
    _set_auth_cookie(response, token)
    record_audit(db, "user_login", "user", user.id, actor=user, ip_address=client_ip(request))
    return {"access_token": token, "token_type": "bearer", "user": _user_out(user)}


@router.post("/admin-login")
def admin_login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> dict:
    user = _authenticate_user(db, payload.email, payload.password, request, required_role="admin")
    token = create_access_token(user.id, user.role, user.email)
    _set_auth_cookie(response, token)
    record_audit(db, "admin_login", "user", user.id, actor=user, ip_address=client_ip(request))
    return {"access_token": token, "token_type": "bearer", "user": _user_out(user)}


@router.post("/logout")
def logout(response: Response) -> dict:
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"ok": True}


@router.get("/me", response_model=UserOut)
def me(current_user: User = Depends(get_current_user)) -> UserOut:
    return _user_out(current_user)


@router.post("/verify-email")
def verify_email(payload: TokenActionRequest, db: Session = Depends(get_db)) -> dict:
    user = db.query(User).filter(User.verification_token == payload.token).first()
    if not user:
        raise HTTPException(status_code=400, detail="Invalid or expired verification token")
    user.is_verified = True
    user.verification_token = None
    db.commit()
    record_audit(db, "email_verified", "user", user.id, actor=user)
    return {"ok": True, "email": user.email}


@router.post("/forgot-password")
def forgot_password(payload: ForgotPasswordRequest, request: Request, db: Session = Depends(get_db)) -> dict:
    check_rate_limit(f"auth:forgot:{client_ip(request)}", limit=5, window_seconds=60)
    user = db.query(User).filter(User.email == payload.email.lower().strip()).first()
    if user:
        rtok = generate_secure_token(24)
        user.reset_token = rtok
        user.reset_token_expires_at = datetime.now(timezone.utc) + timedelta(hours=1)
        db.commit()
        subj, body = build_email_content("password_reset", name=user.name, token=rtok)
        queue_email(db, user.email, "password_reset", subj, body)
        record_audit(db, "password_reset_requested", "user", user.id, actor=user, ip_address=client_ip(request))
    return {"ok": True, "message": "If that email exists, a reset link has been sent."}


@router.post("/reset-password")
def reset_password(payload: ResetPasswordRequest, db: Session = Depends(get_db)) -> dict:
    user = db.query(User).filter(User.reset_token == payload.token).first()
    now = datetime.now(timezone.utc)
    if not user or not user.reset_token_expires_at or ensure_utc(user.reset_token_expires_at) < now:
        raise HTTPException(status_code=400, detail="Invalid or expired reset token")
    user.password_hash = hash_password(payload.new_password)
    user.reset_token = None
    user.reset_token_expires_at = None
    user.failed_login_attempts = 0
    user.locked_until = None
    db.commit()
    record_audit(db, "password_reset_completed", "user", user.id, actor=user)
    return {"ok": True}
