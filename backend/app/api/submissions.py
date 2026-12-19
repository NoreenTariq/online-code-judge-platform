from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.comparison import map_test_case_verdict
from app.core.rate_limit import check_rate_limit, client_ip
from app.core.security import get_current_user, require_roles
from app.core.timer import is_time_expired
from app.db import get_db
from app.models import (
    Problem,
    Submission,
    Test,
    TestCase,
    TestEnrollment,
    TestProblem,
    User,
)
from app.schemas import OverrideGradeRequest, RunCodeRequest, SubmitCodeRequest
from app.services.audit_service import record_audit
from app.services.config_service import get_platform_settings
from app.services.runner_client import RunnerUnavailableError, execute_batch

router = APIRouter(prefix="/api/submissions", tags=["submissions"])
require_judge = require_roles("teacher", "admin")


def _validate_language(db: Session, test: Test, language: str) -> None:
    cfg = get_platform_settings(db)
    enabled = set(cfg.get("enabled_languages", []))
    if language not in enabled:
        raise HTTPException(status_code=400, detail=f"Language '{language}' is currently disabled by admin")
    if language not in (test.allowed_languages or []):
        raise HTTPException(status_code=400, detail=f"Language '{language}' is not allowed in this test")


@router.post("/run")
def run_public_or_custom(
    payload: RunCodeRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    cfg = get_platform_settings(db)
    check_rate_limit(f"run:{user.id}", limit=int(cfg.get("rate_limit_runs_per_min", 20)), window_seconds=60)

    test = db.get(Test, payload.test_id)
    problem = db.get(Problem, payload.problem_id)
    if not test or not problem:
        raise HTTPException(status_code=404, detail="Test or problem not found")

    if user.role == "student":
        enr = (
            db.query(TestEnrollment)
            .filter(TestEnrollment.test_id == test.id, TestEnrollment.student_id == user.id)
            .first()
        )
        if not enr:
            raise HTTPException(status_code=403, detail="Not enrolled in this test")
        if enr.submitted_at is not None or is_time_expired(enr.effective_end_time):
            raise HTTPException(status_code=400, detail="Test session has ended")

    _validate_language(db, test, payload.language)

    tp = db.query(TestProblem).filter(TestProblem.test_id == test.id, TestProblem.problem_id == problem.id).first()
    if not tp:
        raise HTTPException(status_code=404, detail="Problem is not part of this test")

    # STRICTLY public test cases only — never touch hidden test cases
    public_cases = (
        db.query(TestCase)
        .filter(TestCase.problem_id == problem.id, TestCase.is_public.is_(True))
        .order_by(TestCase.order_index.asc())
        .all()
    )

    batch_inputs = [{"test_case_id": tc.id, "stdin": tc.stdin_text} for tc in public_cases]
    if payload.custom_input is not None:
        batch_inputs.append({"test_case_id": "custom", "stdin": payload.custom_input})

    try:
        batch = execute_batch(
            language=payload.language,
            source_code=payload.code,
            test_cases=batch_inputs,
            time_limit_ms=problem.time_limit_ms,
            memory_limit_mb=problem.memory_limit_mb,
            output_limit_bytes=problem.output_limit_bytes,
            stop_on_first_fail=False,
        )
    except RunnerUnavailableError as exc:
        raise HTTPException(status_code=503, detail=f"Execution runner temporarily unavailable: {exc}")

    if not batch.get("compiled", True):
        return {
            "compiled": False,
            "compile_error": batch.get("compile_error", "Compilation Error"),
            "results": [],
            "custom_result": None,
        }

    by_id = {r["test_case_id"]: r for r in batch.get("results", [])}
    pub_out = []
    for tc in public_cases:
        rr = by_id.get(tc.id, {"status": "IE", "stdout": "", "stderr": "", "time_ms": 0, "memory_kb": 0})
        verdict = map_test_case_verdict(
            rr["status"],
            tc.expected_output,
            rr.get("stdout", ""),
            output_mode=problem.output_mode,
            float_tolerance=problem.float_tolerance,
        )
        pub_out.append(
            {
                "test_case_id": tc.id,
                "input": tc.stdin_text,
                "expected": tc.expected_output,
                "actual": rr.get("stdout", ""),
                "stderr": rr.get("stderr", ""),
                "verdict": verdict,
                "time_ms": rr.get("time_ms", 0),
                "memory_kb": rr.get("memory_kb", 0),
            }
        )

    custom_res = None
    if payload.custom_input is not None and "custom" in by_id:
        cr = by_id["custom"]
        custom_res = {
            "input": payload.custom_input,
            "actual": cr.get("stdout", ""),
            "stderr": cr.get("stderr", ""),
            "status": cr.get("status", "OK"),
            "time_ms": cr.get("time_ms", 0),
            "memory_kb": cr.get("memory_kb", 0),
        }

    return {
        "compiled": True,
        "compile_error": batch.get("compile_error", ""),
        "results": pub_out,
        "custom_result": custom_res,
    }


@router.post("", status_code=status.HTTP_202_ACCEPTED)
def create_submission(
    payload: SubmitCodeRequest,
    db: Session = Depends(get_db),
    student: User = Depends(require_roles("student")),
) -> dict:
    cfg = get_platform_settings(db)
    check_rate_limit(f"submit:{student.id}", limit=int(cfg.get("rate_limit_submits_per_min", 6)), window_seconds=60)

    test = db.get(Test, payload.test_id)
    problem = db.get(Problem, payload.problem_id)
    if not test or not problem:
        raise HTTPException(status_code=404, detail="Test or problem not found")

    enr = (
        db.query(TestEnrollment)
        .filter(TestEnrollment.test_id == test.id, TestEnrollment.student_id == student.id)
        .first()
    )
    if not enr:
        raise HTTPException(status_code=403, detail="Not enrolled in this test")
    if enr.submitted_at is not None or is_time_expired(enr.effective_end_time):
        raise HTTPException(status_code=400, detail="Test time has expired")

    tp = db.query(TestProblem).filter(TestProblem.test_id == test.id, TestProblem.problem_id == problem.id).first()
    if not tp:
        raise HTTPException(status_code=404, detail="Problem is not part of this test")

    _validate_language(db, test, payload.language)

    # Enforce one submission in progress per problem
    in_flight = (
        db.query(Submission)
        .filter(
            Submission.test_id == test.id,
            Submission.problem_id == problem.id,
            Submission.student_id == student.id,
            Submission.status.in_(["queued", "running"]),
        )
        .first()
    )
    if in_flight:
        raise HTTPException(
            status_code=409,
            detail="A submission for this problem is already in progress. Please wait for it to finish.",
        )

    existing_count = (
        db.query(Submission)
        .filter(
            Submission.test_id == test.id,
            Submission.problem_id == problem.id,
            Submission.student_id == student.id,
        )
        .count()
    )
    if test.submission_limit > 0 and existing_count >= test.submission_limit:
        raise HTTPException(
            status_code=400,
            detail=f"Submission limit ({test.submission_limit}) reached for this problem",
        )

    total_cases = db.query(TestCase).filter(TestCase.problem_id == problem.id).count()
    sub = Submission(
        test_id=test.id,
        problem_id=problem.id,
        student_id=student.id,
        language=payload.language,
        code=payload.code,
        status="queued",
        verdict="Pending",
        total_count=total_cases,
        attempt_number=existing_count + 1,
    )
    db.add(sub)
    db.commit()
    db.refresh(sub)

    try:
        from app.tasks.submission_tasks import evaluate_submission_task

        evaluate_submission_task.delay(sub.id)
    except Exception:
        pass

    return {
        "id": sub.id,
        "status": sub.status,
        "verdict": sub.verdict,
        "attempt_number": sub.attempt_number,
        "total_count": sub.total_count,
    }


def _serialize_submission_for_student(sub: Submission, test: Test, db: Session) -> dict:
    # NEVER expose hidden test inputs, expected outputs, actual outputs, or stderr!
    pub_cases = {
        tc.id: tc
        for tc in db.query(TestCase)
        .filter(TestCase.problem_id == sub.problem_id, TestCase.is_public.is_(True))
        .all()
    }
    public_results = []
    hidden_passed = 0
    hidden_total = 0
    for tr in sub.test_results:
        if tr.is_public and tr.test_case_id in pub_cases:
            tc = pub_cases[tr.test_case_id]
            public_results.append(
                {
                    "input": tc.stdin_text,
                    "expected": tc.expected_output,
                    "actual": tr.actual_output,
                    "stderr": tr.stderr,
                    "verdict": tr.verdict,
                    "time_ms": tr.time_ms,
                    "memory_kb": tr.memory_kb,
                }
            )
        else:
            hidden_total += 1
            if tr.verdict == "Accepted":
                hidden_passed += 1

    data = {
        "id": sub.id,
        "test_id": sub.test_id,
        "problem_id": sub.problem_id,
        "language": sub.language,
        "code": sub.code,
        "status": sub.status,
        "verdict": sub.verdict,
        "passed_count": sub.passed_count,
        "total_count": sub.total_count,
        "compile_output": sub.compile_output,
        "max_time_ms": sub.max_time_ms,
        "max_memory_kb": sub.max_memory_kb,
        "attempt_number": sub.attempt_number,
        "is_auto_submitted": sub.is_auto_submitted,
        "created_at": sub.created_at,
        "completed_at": sub.completed_at,
        "public_results": public_results,
        "hidden_summary": {"passed": hidden_passed, "total": hidden_total},
        "results_released": test.results_released,
    }
    if test.results_released:
        data["final_score"] = sub.override_score if sub.override_score is not None else sub.final_score
        data["teacher_feedback"] = sub.teacher_feedback
        data["override_reason"] = sub.override_reason
    return data


@router.get("/mine")
def my_submissions(
    test_id: str,
    problem_id: str | None = None,
    db: Session = Depends(get_db),
    student: User = Depends(require_roles("student")),
) -> list[dict]:
    test = db.get(Test, test_id)
    if not test:
        raise HTTPException(status_code=404, detail="Test not found")
    q = db.query(Submission).filter(Submission.test_id == test_id, Submission.student_id == student.id)
    if problem_id:
        q = q.filter(Submission.problem_id == problem_id)
    subs = q.order_by(Submission.created_at.desc()).all()
    return [_serialize_submission_for_student(s, test, db) for s in subs]


@router.get("/{submission_id}")
def get_submission_detail(
    submission_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    sub = db.get(Submission, submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Submission not found")
    test = db.get(Test, sub.test_id)
    if not test:
        raise HTTPException(status_code=404, detail="Test not found")

    if user.role == "student":
        if sub.student_id != user.id:
            raise HTTPException(status_code=403, detail="Access denied")
        return _serialize_submission_for_student(sub, test, db)

    # Teacher / Admin full view
    ai = sub.ai_assessment
    return {
        "id": sub.id,
        "test_id": sub.test_id,
        "problem_id": sub.problem_id,
        "student_id": sub.student_id,
        "language": sub.language,
        "code": sub.code,
        "status": sub.status,
        "verdict": sub.verdict,
        "passed_count": sub.passed_count,
        "total_count": sub.total_count,
        "execution_score": sub.execution_score,
        "ai_score": sub.ai_score,
        "final_score": sub.final_score,
        "override_score": sub.override_score,
        "override_reason": sub.override_reason,
        "teacher_feedback": sub.teacher_feedback,
        "disagreement_flagged": sub.disagreement_flagged,
        "disagreement_reason": sub.disagreement_reason,
        "compile_output": sub.compile_output,
        "max_time_ms": sub.max_time_ms,
        "max_memory_kb": sub.max_memory_kb,
        "attempt_number": sub.attempt_number,
        "is_auto_submitted": sub.is_auto_submitted,
        "created_at": sub.created_at,
        "completed_at": sub.completed_at,
        "test_results": [
            {
                "id": tr.id,
                "test_case_id": tr.test_case_id,
                "is_public": tr.is_public,
                "verdict": tr.verdict,
                "time_ms": tr.time_ms,
                "memory_kb": tr.memory_kb,
                "actual_output": tr.actual_output,
                "stderr": tr.stderr,
                "earned_weight": tr.earned_weight,
                "max_weight": tr.max_weight,
            }
            for tr in sub.test_results
        ],
        "ai_assessment": (
            {
                "status": ai.status,
                "model_name": ai.model_name,
                "prompt_version": ai.prompt_version,
                "assessment": ai.assessment,
                "score": ai.score,
                "reasoning": ai.reasoning,
                "issues": ai.issues,
                "time_complexity": ai.time_complexity,
                "space_complexity": ai.space_complexity,
                "readability": ai.readability,
                "confidence": ai.confidence,
                "flags": ai.flags,
            }
            if ai
            else None
        ),
    }


@router.post("/{submission_id}/rejudge")
def rejudge_submission(
    submission_id: str,
    request: Request,
    db: Session = Depends(get_db),
    judge: User = Depends(require_judge),
) -> dict:
    sub = db.get(Submission, submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Submission not found")
    sub.status = "queued"
    sub.verdict = "Pending"
    db.commit()
    try:
        from app.tasks.submission_tasks import evaluate_submission_task

        evaluate_submission_task.delay(sub.id)
    except Exception:
        pass
    record_audit(db, "submission_rejudged", "submission", sub.id, actor=judge, ip_address=client_ip(request))
    return {"ok": True, "id": sub.id, "status": sub.status}


@router.patch("/{submission_id}/grade")
def override_grade(
    submission_id: str,
    payload: OverrideGradeRequest,
    request: Request,
    db: Session = Depends(get_db),
    judge: User = Depends(require_judge),
) -> dict:
    sub = db.get(Submission, submission_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Submission not found")
    if payload.override_score is not None:
        sub.override_score = payload.override_score
        sub.overridden_by = judge.id
    if payload.override_reason is not None:
        sub.override_reason = payload.override_reason
    if payload.teacher_feedback is not None:
        sub.teacher_feedback = payload.teacher_feedback
    db.commit()
    record_audit(
        db,
        "submission_grade_overridden",
        "submission",
        sub.id,
        metadata=payload.model_dump(exclude_none=True),
        actor=judge,
        ip_address=client_ip(request),
    )
    return {
        "ok": True,
        "override_score": sub.override_score,
        "override_reason": sub.override_reason,
        "teacher_feedback": sub.teacher_feedback,
    }
