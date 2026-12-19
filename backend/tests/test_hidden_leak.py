from datetime import datetime, timedelta, timezone
import json
from unittest.mock import patch

from app.models import Problem, Test, TestCase, TestEnrollment, TestProblem
from app.services.ai_judge import build_judge_messages
from app.services.grading_service import process_submission
from tests.conftest import auth_headers, make_user


def test_no_hidden_data_leaked_to_student_endpoints(client, db_session):
    tch = make_user(db_session, "judge_leak@test.local", "teacher")
    stu = make_user(db_session, "student_secret_name@test.local", "student", name="Confidential Student")

    secret_in = "SECRET_HIDDEN_INPUT_9911"
    secret_out = "SECRET_HIDDEN_OUTPUT_8822"
    secret_actual = "SECRET_ACTUAL_STDOUT_7733"

    p = Problem(
        author_id=tch.id,
        title="Leak Check Problem",
        statement_md="Return output.",
        reference_solution_lang="python",
        reference_solution_code="print('ok')",
        reference_verified=True,
        status="published",
    )
    db_session.add(p)
    db_session.flush()

    pub1 = TestCase(problem_id=p.id, order_index=0, is_public=True, stdin_text="PUB1", expected_output="OUT1")
    pub2 = TestCase(problem_id=p.id, order_index=1, is_public=True, stdin_text="PUB2", expected_output="OUT2")
    hid_cases = [
        TestCase(problem_id=p.id, order_index=2 + i, is_public=False, stdin_text=f"{secret_in}_{i}", expected_output=f"{secret_out}_{i}")
        for i in range(8)
    ]
    db_session.add_all([pub1, pub2, *hid_cases])
    db_session.flush()

    now = datetime.now(timezone.utc)
    t = Test(
        creator_id=tch.id,
        title="Leak Test",
        start_time=now - timedelta(minutes=5),
        end_time=now + timedelta(hours=1),
        duration_minutes=60,
        allowed_languages=["python"],
        access_code="LEAK-CHK",
        results_released=True,
    )
    db_session.add(t)
    db_session.flush()
    db_session.add(TestProblem(test_id=t.id, problem_id=p.id, order_index=0, max_marks=100.0))
    db_session.add(
        TestEnrollment(
            test_id=t.id,
            student_id=stu.id,
            started_at=now,
            effective_end_time=now + timedelta(hours=1),
        )
    )
    db_session.commit()

    # Check solve view
    r_sv = client.get(f"/api/student/tests/{t.id}", headers=auth_headers(stu))
    assert r_sv.status_code == 200
    sv_raw = json.dumps(r_sv.json())
    assert secret_in not in sv_raw
    assert secret_out not in sv_raw
    assert "reference_solution" not in sv_raw

    # Submit and process with mocked runner producing secret_actual on hidden tests
    r_sub = client.post(
        "/api/submissions",
        headers=auth_headers(stu),
        json={"test_id": t.id, "problem_id": p.id, "language": "python", "code": "print('OUT1')"},
    )
    assert r_sub.status_code == 202
    sid = r_sub.json()["id"]

    with patch("app.services.grading_service.execute_batch") as mock_batch:
        mock_batch.return_value = {
            "compiled": True,
            "results": [
                {"test_case_id": tc.id, "status": "OK", "stdout": "OUT1" if tc.is_public else secret_actual, "stderr": "", "time_ms": 5, "memory_kb": 1000}
                for tc in [pub1, pub2, *hid_cases]
            ],
        }
        with patch("app.services.grading_service.evaluate_submission_with_ai") as mock_ai:
            mock_ai.return_value = {
                "status": "completed",
                "model_name": "mock",
                "prompt_version": "v2",
                "assessment": "partially_correct",
                "score": 50.0,
                "reasoning": "ok",
                "issues": [],
                "time_complexity": "O(1)",
                "space_complexity": "O(1)",
                "readability": "good",
                "confidence": 0.9,
                "flags": [],
                "raw_response": "{}",
            }
            process_submission(db_session, sid, send_email=False)

    # Verify student endpoints NEVER contain hidden input, expected output, or hidden actual output
    for url in [
        f"/api/submissions/{sid}",
        f"/api/submissions/mine?test_id={t.id}",
        f"/api/student/tests/{t.id}/results",
    ]:
        res = client.get(url, headers=auth_headers(stu))
        assert res.status_code == 200
        raw = json.dumps(res.json())
        assert secret_in not in raw
        assert secret_out not in raw
        assert secret_actual not in raw

    # Verify AI prompt builder NEVER receives hidden I/O or student PII
    msgs = build_judge_messages(
        problem_title=p.title,
        statement_md=p.statement_md,
        constraints_md="",
        marking_notes="",
        language="python",
        student_code="print(1)",
        overall_verdict="Wrong Answer",
        passed_count=1,
        total_count=10,
        public_outcomes=[{"stdin": "PUB1", "expected": "OUT1", "actual": "OUT1", "verdict": "Accepted"}],
    )
    prompt_blob = json.dumps(msgs)
    assert secret_in not in prompt_blob
    assert secret_out not in prompt_blob
    assert "Confidential Student" not in prompt_blob
    assert "student_secret_name@test.local" not in prompt_blob
