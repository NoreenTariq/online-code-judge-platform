from fastapi import APIRouter, Depends, Response, status
import redis
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.services.runner_client import check_runner_health

router = APIRouter(tags=["health"])


@router.get("/health")
def health_check(response: Response, db: Session = Depends(get_db)) -> dict:
    settings = get_settings()
    db_ok = False
    db_error = None
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except Exception as exc:
        db_error = str(exc)

    queue_ok = False
    queue_depth = 0
    queue_error = None
    try:
        r = redis.Redis.from_url(settings.CELERY_BROKER_URL, socket_timeout=2.0)
        r.ping()
        queue_depth = int(r.llen("celery"))
        queue_ok = True
    except Exception as exc:
        queue_error = str(exc)

    runner_status = check_runner_health()
    runner_ok = bool(runner_status.get("ok"))

    overall_ok = db_ok and queue_ok and runner_ok
    if not overall_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return {
        "status": "ok" if overall_ok else "degraded",
        "database": {"ok": db_ok, "error": db_error},
        "queue": {"ok": queue_ok, "depth": queue_depth, "error": queue_error},
        "runner": runner_status,
    }
