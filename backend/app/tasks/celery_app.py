from celery import Celery
from app.config import get_settings

settings = get_settings()

celery_app = Celery(
    "ocj_worker",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
    include=["app.tasks.submission_tasks", "app.tasks.email_tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    task_publish_retry=False,
    broker_transport_options={
        "max_retries": 1,
        "socket_connect_timeout": 0.5,
        "socket_timeout": 0.5,
    },
    beat_schedule={
        "auto-submit-expired-enrollments": {
            "task": "app.tasks.submission_tasks.sweep_expired_enrollments_task",
            "schedule": 30.0,
        }
    },
)
