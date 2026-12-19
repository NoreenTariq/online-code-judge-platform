import os
import sys
from pathlib import Path
from typing import Generator

os.environ.setdefault("APP_ENV", "development")
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-pytest-only-32-chars")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_ocj.db")
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:6399/0")
os.environ.setdefault("CELERY_BROKER_URL", "redis://127.0.0.1:6399/1")
os.environ.setdefault("RUNNER_URL", "http://127.0.0.1:29999")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings
from app.core.security import create_access_token, hash_password
from app.db import Base, get_db
from app.main import app
from app.models import Problem, TestCase, User
from app.seed import DEMO_PROBLEMS, seed_essentials

get_settings.cache_clear()


@pytest.fixture(autouse=True)
def _disable_celery_network_dispatch(monkeypatch):
    from app.tasks import email_tasks, submission_tasks

    monkeypatch.setattr(submission_tasks.evaluate_submission_task, "delay", lambda *a, **kw: None)
    monkeypatch.setattr(email_tasks.send_email_task, "delay", lambda *a, **kw: None)


@pytest.fixture(scope="function")
def db_session() -> Generator[Session, None, None]:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    db = TestingSession()
    seed_essentials(db)
    try:
        yield db
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture(scope="function")
def client(db_session: Session) -> Generator[TestClient, None, None]:
    def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def make_user(db: Session, email: str, role: str, name: str = "Test User", password: str = "Password123!") -> User:
    u = User(
        email=email,
        name=name,
        role=role,
        password_hash=hash_password(password),
        is_active=True,
        is_verified=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def auth_headers(user: User) -> dict[str, str]:
    tok = create_access_token(user.id, user.role, user.email)
    return {"Authorization": f"Bearer {tok}"}


def create_full_problem(db: Session, author: User, title: str = "Sample Sum") -> Problem:
    spec = DEMO_PROBLEMS[0]
    p = Problem(
        author_id=author.id,
        title=title,
        statement_md=spec["statement_md"],
        input_format=spec["input_format"],
        output_format=spec["output_format"],
        constraints_md=spec["constraints_md"],
        marking_notes=spec["marking_notes"],
        difficulty="easy",
        tags=["arrays"],
        time_limit_ms=2000,
        memory_limit_mb=256,
        output_limit_bytes=65536,
        marks=100.0,
        starter_code={"python": "# code"},
        reference_solution_lang="python",
        reference_solution_code=spec["ref_code"],
        reference_verified=True,
        output_mode="ignore_trailing_whitespace",
        execution_weight_pct=80,
        ai_weight_pct=20,
        status="published",
    )
    db.add(p)
    db.flush()
    for idx, (is_pub, sin, sout) in enumerate(spec["cases"]):
        db.add(
            TestCase(
                problem_id=p.id,
                order_index=idx,
                is_public=is_pub,
                stdin_text=sin,
                expected_output=sout,
                weight=1.0,
                notes="pub" if is_pub else "hid",
            )
        )
    db.commit()
    db.refresh(p)
    return p
