import io
import sys

from app.core.comparison import compare_outputs
from app.models import Problem, Submission, Test, User
from app.seed import DEMO_PROBLEMS, seed_demo, seed_essentials


def _run_python_inproc(code: str, stdin_text: str) -> str:
    old_in, old_out = sys.stdin, sys.stdout
    sys.stdin = io.StringIO(stdin_text)
    buf = io.StringIO()
    sys.stdout = buf
    ns = {"__name__": "__main__"}
    try:
        exec(compile(code, "<ref>", "exec"), ns)
    except SystemExit:
        pass
    finally:
        sys.stdin = old_in
        sys.stdout = old_out
    return buf.getvalue()


def test_seed_essentials_and_demo_idempotent(db_session):
    # First essentials run (already called in fixture, call again to verify idempotency)
    seed_essentials(db_session)
    assert db_session.query(User).filter(User.role == "admin").count() == 1
    assert db_session.query(User).filter(User.role == "teacher").count() == 0

    # Demo seed twice -> idempotent counts
    seed_demo(db_session)
    seed_demo(db_session)

    assert db_session.query(User).filter(User.role == "admin").count() == 1
    assert db_session.query(User).filter(User.role == "teacher").count() == 2
    assert db_session.query(User).filter(User.role == "student").count() == 10
    probs = db_session.query(Problem).all()
    assert len(probs) == 10
    for p in probs:
        pub = sum(1 for tc in p.test_cases if tc.is_public)
        hid = sum(1 for tc in p.test_cases if not tc.is_public)
        assert pub >= 2
        assert hid >= 8
        assert p.reference_verified is True

    t = db_session.query(Test).filter(Test.access_code == "OCJ-DEMO26").first()
    assert t is not None
    assert db_session.query(Submission).filter(Submission.test_id == t.id).count() == 5


def test_all_demo_reference_solutions_pass_all_cases():
    for spec in DEMO_PROBLEMS:
        mode = spec.get("output_mode", "ignore_trailing_whitespace")
        for idx, (_, sin, expected) in enumerate(spec["cases"]):
            actual = _run_python_inproc(spec["ref_code"], sin)
            assert compare_outputs(expected, actual, mode=mode), (
                f"{spec['title']} case {idx} mismatch: expected={expected!r}, got={actual!r}"
            )


def test_health_endpoint(client):
    r = client.get("/health")
    assert r.status_code in (200, 503)
    data = r.json()
    assert "database" in data
    assert data["database"]["ok"] is True
    assert "queue" in data
    assert "runner" in data
