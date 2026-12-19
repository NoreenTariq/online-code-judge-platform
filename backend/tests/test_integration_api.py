from datetime import datetime, timedelta, timezone
import io
import json
from unittest.mock import patch

from tests.conftest import auth_headers, create_full_problem, make_user


def test_auth_admin_separation_and_lockout(client, db_session):
    stu = make_user(db_session, "s1@test.local", "student")
    adm = make_user(db_session, "adm1@test.local", "admin")

    # Student blocked from admin login
    r = client.post("/api/auth/admin-login", json={"email": stu.email, "password": "Password123!"})
    assert r.status_code == 403

    # Admin login succeeds & security headers present
    r2 = client.post("/api/auth/admin-login", json={"email": adm.email, "password": "Password123!"})
    assert r2.status_code == 200
    assert r2.headers.get("X-Content-Type-Options") == "nosniff"
    assert r2.headers.get("X-Frame-Options") == "DENY"

    # Wrong password lockout after 5 attempts
    for _ in range(5):
        client.post("/api/auth/login", json={"email": stu.email, "password": "bad"})
    r_locked = client.post("/api/auth/login", json={"email": stu.email, "password": "Password123!"})
    assert r_locked.status_code == 423


def test_role_permissions_and_admin_endpoints(client, db_session):
    adm = make_user(db_session, "adm2@test.local", "admin")
    tch = make_user(db_session, "tch@test.local", "teacher")
    stu = make_user(db_session, "stu@test.local", "student")

    # Wrong roles rejected
    assert client.get("/api/admin/users", headers=auth_headers(stu)).status_code == 403
    assert client.get("/api/admin/users", headers=auth_headers(tch)).status_code == 403
    assert client.get("/api/problems", headers=auth_headers(stu)).status_code == 403

    # Admin creates user + CSV import + settings + audit
    r_create = client.post(
        "/api/admin/users",
        headers=auth_headers(adm),
        json={"name": "New Student", "email": "newstu@test.local", "role": "student"},
    )
    assert r_create.status_code == 201

    csv_content = "name,email,password\nBulk One,bulk1@test.local,Pass12345!\nBulk Two,bulk2@test.local,\n"
    r_csv = client.post(
        "/api/admin/users/bulk-csv",
        headers=auth_headers(adm),
        files={"file": ("students.csv", io.BytesIO(csv_content.encode()), "text/csv")},
    )
    assert r_csv.status_code == 200
    assert r_csv.json()["created"] == 2

    r_cfg = client.patch(
        "/api/admin/settings",
        headers=auth_headers(adm),
        json={"ai_judge_enabled": False, "enabled_languages": ["python", "cpp"]},
    )
    assert r_cfg.status_code == 200
    assert r_cfg.json()["ai_judge_enabled"] is False

    r_aud = client.get("/api/admin/audit-logs", headers=auth_headers(adm))
    assert r_aud.status_code == 200
    assert len(r_aud.json()) >= 2


def test_problem_publish_gates_and_bulk_upload(client, db_session):
    tch = make_user(db_session, "judge@test.local", "teacher")

    r = client.post(
        "/api/problems",
        headers=auth_headers(tch),
        json={
            "title": "Echo Int",
            "statement_md": "Read and print an integer.",
            "reference_solution_lang": "python",
            "reference_solution_code": "print(input())",
            "test_cases": [{"is_public": True, "stdin_text": "5", "expected_output": "5"}],
        },
    )
    assert r.status_code == 201
    pid = r.json()["id"]

    # Publish fails without >=2 public & >=8 hidden & verified reference
    assert client.post(f"/api/problems/{pid}/publish", headers=auth_headers(tch)).status_code == 400

    # Bulk upload JSON test cases (1 more public + 8 hidden)
    cases = [{"is_public": True, "stdin": "7", "expected": "7"}] + [
        {"is_public": False, "stdin": str(i), "expected": str(i)} for i in range(10, 18)
    ]
    r_up = client.post(
        f"/api/problems/{pid}/test-cases/bulk-upload",
        headers=auth_headers(tch),
        files={"file": ("cases.json", io.BytesIO(json.dumps(cases).encode()), "application/json")},
    )
    assert r_up.status_code == 200
    assert r_up.json()["added"] == 9

    # Still blocked until reference solution verified
    assert client.post(f"/api/problems/{pid}/publish", headers=auth_headers(tch)).status_code == 400

    with patch("app.api.problems.execute_batch") as mock_exec:
        def fake_batch(**kwargs):
            return {
                "compiled": True,
                "results": [
                    {"test_case_id": tc["test_case_id"], "status": "OK", "stdout": tc["stdin"], "stderr": "", "time_ms": 5, "memory_kb": 1000}
                    for tc in kwargs["test_cases"]
                ],
            }

        mock_exec.side_effect = fake_batch
        r_ver = client.post(f"/api/problems/{pid}/verify-reference", headers=auth_headers(tch))
        assert r_ver.status_code == 200
        assert r_ver.json()["verified"] is True

    r_pub = client.post(f"/api/problems/{pid}/publish", headers=auth_headers(tch))
    assert r_pub.status_code == 200
    assert r_pub.json()["status"] == "published"


def test_full_test_workflow_run_submit_override_release_csv(client, db_session):
    tch = make_user(db_session, "t@test.local", "teacher")
    stu1 = make_user(db_session, "s1@test.local", "student", name="Alice")
    stu2 = make_user(db_session, "s2@test.local", "student", name="Bob")
    prob = create_full_problem(db_session, tch)

    now = datetime.now(timezone.utc)
    r_test = client.post(
        "/api/tests",
        headers=auth_headers(tch),
        json={
            "title": "Quiz 1",
            "start_time": (now - timedelta(minutes=5)).isoformat(),
            "end_time": (now + timedelta(hours=2)).isoformat(),
            "duration_minutes": 45,
            "access_code": "QUIZ-101",
            "access_password": "secret",
            "problems": [{"problem_id": prob.id, "order_index": 0, "max_marks": 100}],
        },
    )
    assert r_test.status_code == 201
    tid = r_test.json()["id"]

    # Wrong password rejected
    assert client.post("/api/student/tests/join", headers=auth_headers(stu1), json={"access_code": "QUIZ-101", "password": "bad"}).status_code == 403
    # Correct join
    assert client.post("/api/student/tests/join", headers=auth_headers(stu1), json={"access_code": "QUIZ-101", "password": "secret"}).status_code == 200

    # Autosave & integrity event
    assert client.put(
        f"/api/student/tests/{tid}/drafts",
        headers=auth_headers(stu1),
        json={"problem_id": prob.id, "language": "python", "code": "print('0 1')"},
    ).status_code == 200
    assert client.post(
        f"/api/student/tests/{tid}/integrity",
        headers=auth_headers(stu1),
        json={"event_type": "tab_switch", "details": "Switched tab"},
    ).status_code == 200

    # Submit code -> queued -> 2nd concurrent submit blocked with 409!
    r_sub = client.post(
        "/api/submissions",
        headers=auth_headers(stu1),
        json={"test_id": tid, "problem_id": prob.id, "language": "python", "code": "print('0 1')"},
    )
    assert r_sub.status_code == 202
    sid = r_sub.json()["id"]

    r_sub2 = client.post(
        "/api/submissions",
        headers=auth_headers(stu1),
        json={"test_id": tid, "problem_id": prob.id, "language": "python", "code": "print('0 1')"},
    )
    assert r_sub2.status_code == 409

    # Stu2 cannot inspect Stu1 submission
    assert client.get(f"/api/submissions/{sid}", headers=auth_headers(stu2)).status_code == 403

    # Results blocked before release
    assert client.get(f"/api/student/tests/{tid}/results", headers=auth_headers(stu1)).status_code == 403

    # Teacher views drafts, integrity events, overrides grade, releases results, exports CSV
    assert len(client.get(f"/api/tests/{tid}/drafts", headers=auth_headers(tch)).json()) == 1
    assert len(client.get(f"/api/tests/{tid}/integrity-events", headers=auth_headers(tch)).json()) == 1
    assert client.patch(
        f"/api/submissions/{sid}/grade",
        headers=auth_headers(tch),
        json={"override_score": 88.0, "override_reason": "Partial logic", "teacher_feedback": "Good effort"},
    ).status_code == 200
    assert client.post(f"/api/tests/{tid}/release-results", headers=auth_headers(tch)).status_code == 200

    # Now student sees released results & leaderboard
    assert client.get(f"/api/student/tests/{tid}/results", headers=auth_headers(stu1)).status_code == 200
    assert client.get(f"/api/student/tests/{tid}/leaderboard", headers=auth_headers(stu1)).status_code == 200
    r_csv = client.get(f"/api/tests/{tid}/export-csv", headers=auth_headers(tch))
    assert r_csv.status_code == 200
    assert "Alice" in r_csv.text


def test_register_verify_reset_run_analytics_and_admin_monitor(client, db_session):
    # Student self-register, verify, login, forgot/reset password, logout
    r_reg = client.post(
        "/api/auth/register",
        json={"name": "Self Stu", "email": "self@codejudge.local", "password": "Password123!"},
    )
    assert r_reg.status_code == 201
    from app.models import User

    u = db_session.query(User).filter(User.email == "self@codejudge.local").first()
    assert u and u.verification_token
    assert client.post("/api/auth/verify-email", json={"token": u.verification_token}).status_code == 200
    assert client.post("/api/auth/forgot-password", json={"email": u.email}).status_code == 200
    db_session.refresh(u)
    assert u.reset_token
    assert client.post("/api/auth/reset-password", json={"token": u.reset_token, "new_password": "NewPassword99!"}).status_code == 200
    assert client.post("/api/auth/login", json={"email": u.email, "password": "NewPassword99!"}).status_code == 200
    assert client.get("/api/auth/me", headers=auth_headers(u)).status_code == 200
    assert client.post("/api/auth/logout").status_code == 200

    # Admin update/delete/monitor
    adm = make_user(db_session, "adm3@codejudge.local", "admin")
    tch = make_user(db_session, "tch3@codejudge.local", "teacher")
    assert client.patch(f"/api/admin/users/{u.id}", headers=auth_headers(adm), json={"name": "Self Stu Updated"}).status_code == 200
    assert client.get("/api/admin/monitor", headers=auth_headers(adm)).status_code == 200
    assert client.delete(f"/api/admin/users/{u.id}", headers=auth_headers(adm)).status_code == 200

    # Problem edit/archive/AI suggest + Test run + analytics + rejudge + reminders + finish
    prob = create_full_problem(db_session, tch, title="Run Prob")
    assert client.patch(f"/api/problems/{prob.id}", headers=auth_headers(tch), json={"difficulty": "hard"}).status_code == 200
    with patch("app.api.problems.propose_edge_cases_with_ai", return_value=[{"stdin": "2 4\n2 2\n", "notes": "ai"}]), patch(
        "app.api.problems.execute_batch",
        return_value={"compiled": True, "results": [{"test_case_id": "0", "status": "OK", "stdout": "0 1\n", "time_ms": 5, "memory_kb": 1000}]},
    ):
        r_ai = client.post(f"/api/problems/{prob.id}/ai-suggest-tests", headers=auth_headers(tch), json={"count": 1})
        assert r_ai.status_code == 200
        assert len(r_ai.json()["proposals"]) == 1
        assert client.post(
            f"/api/problems/{prob.id}/approve-suggested-tests",
            headers=auth_headers(tch),
            json={"cases": r_ai.json()["proposals"]},
        ).status_code == 200

    stu = make_user(db_session, "runner_stu@codejudge.local", "student")
    now = datetime.now(timezone.utc)
    r_test = client.post(
        "/api/tests",
        headers=auth_headers(tch),
        json={
            "title": "Run Test",
            "start_time": (now - timedelta(minutes=5)).isoformat(),
            "end_time": (now + timedelta(hours=2)).isoformat(),
            "duration_minutes": 30,
            "access_code": "RUN-303",
            "problems": [{"problem_id": prob.id, "order_index": 0}],
        },
    )
    tid = r_test.json()["id"]
    assert client.post("/api/student/tests/join", headers=auth_headers(stu), json={"access_code": "RUN-303"}).status_code == 200

    with patch(
        "app.api.submissions.execute_batch",
        side_effect=lambda **kw: {
            "compiled": True,
            "results": [
                {"test_case_id": tc["test_case_id"], "status": "OK", "stdout": "0 1\n", "stderr": "", "time_ms": 4, "memory_kb": 900}
                for tc in kw["test_cases"]
            ],
        },
    ):
        r_run = client.post(
            "/api/submissions/run",
            headers=auth_headers(stu),
            json={"test_id": tid, "problem_id": prob.id, "language": "python", "code": "print('0 1')", "custom_input": "1 2\n"},
        )
        assert r_run.status_code == 200
        assert len(r_run.json()["results"]) == 2
        assert r_run.json()["custom_result"] is not None

    assert client.get(f"/api/tests/{tid}/analytics", headers=auth_headers(tch)).status_code == 200
    assert client.post(f"/api/tests/{tid}/send-reminders", headers=auth_headers(tch)).status_code == 200
    assert client.post(f"/api/student/tests/{tid}/finish", headers=auth_headers(stu)).status_code == 200
    assert client.post(f"/api/problems/{prob.id}/archive", headers=auth_headers(tch)).status_code == 200

