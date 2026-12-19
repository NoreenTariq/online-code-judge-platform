import logging
from app.db import SessionLocal
from app.services.grading_service import process_submission
from app.services.runner_client import RunnerUnavailableError
from app.tasks.celery_app import celery_app

logger = logging.getLogger("ocj.tasks.submission")


@celery_app.task(bind=True, max_retries=3, default_retry_delay=5)
def evaluate_submission_task(self, submission_id: str) -> dict:
    db = SessionLocal()
    try:
        sub = process_submission(db, submission_id)
        return {"submission_id": sub.id, "verdict": sub.verdict, "status": sub.status}
    except RunnerUnavailableError as exc:
        logger.error("Runner unavailable, retrying submission", extra={"extra_data": {"submission_id": submission_id}})
        raise self.retry(exc=exc, countdown=5 * (self.request.retries + 1))
    finally:
        db.close()


@celery_app.task
def sweep_expired_enrollments_task() -> int:
    from app.services.test_service import auto_submit_expired_enrollments

    db = SessionLocal()
    try:
        return auto_submit_expired_enrollments(db)
    finally:
        db.close()
