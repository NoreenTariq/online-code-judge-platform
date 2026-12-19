from email.message import EmailMessage
import logging
import smtplib
from typing import Protocol

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import EmailLog, utcnow

logger = logging.getLogger("ocj.email")


class EmailTransport(Protocol):
    def send(self, recipient: str, subject: str, body_text: str, body_html: str | None = None) -> None: ...


class SmtpEmailTransport:
    def send(self, recipient: str, subject: str, body_text: str, body_html: str | None = None) -> None:
        settings = get_settings()
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = settings.SMTP_FROM
        msg["To"] = recipient
        msg.set_content(body_text)
        if body_html:
            msg.add_alternative(body_html, subtype="html")

        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as smtp:
            if settings.SMTP_TLS:
                smtp.starttls()
            if settings.SMTP_USER:
                smtp.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
            smtp.send_message(msg)


def send_email_sync(
    db: Session,
    email_log_id: str,
    body_text: str,
    body_html: str | None = None,
    transport: EmailTransport | None = None,
) -> bool:
    log_row = db.get(EmailLog, email_log_id)
    if not log_row:
        return False

    tx = transport or SmtpEmailTransport()
    log_row.attempts += 1
    try:
        tx.send(log_row.recipient, log_row.subject, body_text, body_html)
        log_row.status = "sent"
        log_row.sent_at = utcnow()
        log_row.error_message = None
        db.commit()
        return True
    except Exception as exc:
        log_row.status = "failed"
        log_row.error_message = str(exc)
        db.commit()
        logger.warning("Email send failed", extra={"extra_data": {"recipient": log_row.recipient, "error": str(exc)}})
        return False


def queue_email(
    db: Session,
    recipient: str,
    email_type: str,
    subject: str,
    body_text: str,
    body_html: str | None = None,
    dispatch_async: bool = True,
) -> EmailLog:
    log_row = EmailLog(
        recipient=recipient,
        email_type=email_type,
        subject=subject,
        status="queued",
        attempts=0,
    )
    db.add(log_row)
    db.commit()
    db.refresh(log_row)

    if dispatch_async:
        try:
            from app.tasks.email_tasks import send_email_task

            send_email_task.delay(log_row.id, body_text, body_html)
        except Exception as exc:
            # Never block user request if broker is unavailable during tests/local dev
            logger.warning("Failed to enqueue email task", extra={"extra_data": {"error": str(exc)}})
    return log_row


def build_email_content(email_type: str, **ctx: str) -> tuple[str, str]:
    frontend = get_settings().FRONTEND_URL.rstrip("/")
    if email_type == "invite_welcome":
        subj = "Welcome to Online Code Judge Platform"
        body = (
            f"Hello {ctx.get('name', 'User')},\n\n"
            f"Your {ctx.get('role', 'student')} account has been created.\n"
            f"Email: {ctx.get('email', '')}\n"
            f"Temporary Password: {ctx.get('temp_password', '(set by you)')}\n"
            f"Verify your email: {frontend}/verify-email?token={ctx.get('token', '')}\n"
            f"Login at: {frontend}/login\n"
        )
        return subj, body
    if email_type == "verification":
        subj = "Verify your Online Code Judge email"
        body = (
            f"Hello {ctx.get('name', 'User')},\n\n"
            f"Please verify your account by opening:\n"
            f"{frontend}/verify-email?token={ctx.get('token', '')}\n"
        )
        return subj, body
    if email_type == "password_reset":
        subj = "Reset your Online Code Judge password"
        body = (
            f"Hello {ctx.get('name', 'User')},\n\n"
            f"Reset your password using this link (valid for 1 hour):\n"
            f"{frontend}/reset-password?token={ctx.get('token', '')}\n"
        )
        return subj, body
    if email_type in ("test_assigned", "reminder"):
        subj = f"Test Reminder: {ctx.get('test_title', 'Coding Assessment')}"
        body = (
            f"Hello {ctx.get('name', 'Student')},\n\n"
            f"You have a coding test: {ctx.get('test_title', '')}\n"
            f"Access Code: {ctx.get('access_code', '')}\n"
            f"Window: {ctx.get('window', '')}\n"
            f"Join at: {frontend}/student\n"
        )
        return subj, body
    if email_type == "submission_received":
        subj = f"Submission Received: {ctx.get('problem_title', 'Problem')}"
        body = (
            f"Hello {ctx.get('name', 'Student')},\n\n"
            f"Your submission for '{ctx.get('problem_title', '')}' in '{ctx.get('test_title', '')}' "
            f"has been received (ID: {ctx.get('submission_id', '')}, Verdict: {ctx.get('verdict', 'Pending')}).\n"
        )
        return subj, body
    if email_type == "results_released":
        subj = f"Results Released: {ctx.get('test_title', 'Coding Test')}"
        body = (
            f"Hello {ctx.get('name', 'Student')},\n\n"
            f"Results have been released for '{ctx.get('test_title', '')}'.\n"
            f"View your score and feedback at: {frontend}/student/tests/{ctx.get('test_id', '')}\n"
        )
        return subj, body
    return ctx.get("subject", "OCJ Notification"), ctx.get("body", "")
