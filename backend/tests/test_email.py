from app.models import EmailLog
from app.services.email_service import build_email_content, queue_email, send_email_sync


class FakeEmailTransport:
    def __init__(self, should_fail: bool = False):
        self.should_fail = should_fail
        self.sent: list[dict] = []

    def send(self, recipient: str, subject: str, body_text: str, body_html: str | None = None) -> None:
        if self.should_fail:
            raise ConnectionError("SMTP connection refused")
        self.sent.append({"recipient": recipient, "subject": subject, "body_text": body_text})


def test_all_email_types_and_logging(db_session):
    tx = FakeEmailTransport()
    email_types = [
        ("invite_welcome", {"name": "Alice", "role": "student", "email": "alice@test.local", "temp_password": "abc", "token": "t1"}),
        ("verification", {"name": "Alice", "token": "t2"}),
        ("password_reset", {"name": "Alice", "token": "t3"}),
        ("test_assigned", {"name": "Alice", "test_title": "Midterm", "access_code": "OCJ-1", "window": "now"}),
        ("submission_received", {"name": "Alice", "problem_title": "Two Sum", "test_title": "Midterm", "submission_id": "s1", "verdict": "Accepted"}),
        ("results_released", {"name": "Alice", "test_title": "Midterm", "test_id": "tid1"}),
    ]

    for etype, ctx in email_types:
        subj, body = build_email_content(etype, **ctx)
        log_row = queue_email(db_session, "alice@test.local", etype, subj, body, dispatch_async=False)
        assert log_row.status == "queued"
        ok = send_email_sync(db_session, log_row.id, body, transport=tx)
        assert ok is True
        db_session.refresh(log_row)
        assert log_row.status == "sent"
        assert log_row.attempts == 1

    assert len(tx.sent) == 6

    # Verify failed delivery is logged properly without crashing
    failing_tx = FakeEmailTransport(should_fail=True)
    log_fail = queue_email(db_session, "fail@test.local", "reminder", "Subj", "Body", dispatch_async=False)
    ok_fail = send_email_sync(db_session, log_fail.id, "Body", transport=failing_tx)
    assert ok_fail is False
    row = db_session.get(EmailLog, log_fail.id)
    assert row.status == "failed"
    assert "SMTP connection refused" in (row.error_message or "")
