import logging
from app.db import SessionLocal
from app.services.email_service import send_email_sync
from app.tasks.celery_app import celery_app

logger = logging.getLogger("ocj.tasks.email")


@celery_app.task(bind=True, max_retries=3, default_retry_delay=10)
def send_email_task(self, email_log_id: str, body_text: str, body_html: str | None = None) -> bool:
    db = SessionLocal()
    try:
        ok = send_email_sync(db, email_log_id, body_text, body_html)
        if not ok:
            raise RuntimeError("SMTP delivery failed")
        return True
    except Exception as exc:
        logger.warning("Retrying email task", extra={"extra_data": {"email_log_id": email_log_id, "error": str(exc)}})
        raise self.retry(exc=exc, countdown=10 * (self.request.retries + 1))
    finally:
        db.close()
