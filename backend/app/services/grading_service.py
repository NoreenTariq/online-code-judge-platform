import json
import logging
from typing import Any

import httpx
import redis
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.comparison import (
    VERDICT_COMPILATION_ERROR,
    VERDICT_INTERNAL_ERROR,
    aggregate_submission_verdict,
    map_test_case_verdict,
)
from app.core.scoring import (
    CaseOutcome,
    combine_scores,
    compute_execution_score,
    detect_disagreement,
)
from app.models import (
    AIAssessment,
    Problem,
    Submission,
    SubmissionTestResult,
    Test,
    TestCase,
    TestProblem,
    User,
    utcnow,
)
from app.services.ai_judge import evaluate_submission_with_ai
from app.services.config_service import get_platform_settings
from app.services.email_service import build_email_content, queue_email
from app.services.runner_client import RunnerUnavailableError, execute_batch

logger = logging.getLogger("ocj.grading")


def publish_submission_event(submission_id: str, student_id: str, payload: dict[str, Any]) -> None:
    try:
        r = redis.Redis.from_url(
            get_settings().REDIS_URL,
            decode_responses=True,
            socket_timeout=0.3,
            socket_connect_timeout=0.3,
        )
        msg = json.dumps(payload)
        r.publish(f"submission_events:{submission_id}", msg)
        r.publish(f"student_events:{student_id}", msg)
    except Exception:
        pass


def process_submission(
    db: Session,
    submission_id: str,
    ai_http_client: httpx.Client | None = None,
    send_email: bool = True,
) -> Submission:
    sub = db.get(Submission, submission_id)
    if not sub:
        raise ValueError(f"Submission {submission_id} not found")

    problem = db.get(Problem, sub.problem_id)
    test = db.get(Test, sub.test_id)
    student = db.get(User, sub.student_id)
    if not problem or not test or not student:
        raise ValueError("Missing problem, test, or student for submission")

    tp = (
        db.query(TestProblem)
        .filter(TestProblem.test_id == test.id, TestProblem.problem_id == problem.id)
        .first()
    )
    max_marks = tp.max_marks if tp else problem.marks

    sub.status = "running"
    sub.verdict = "Running"
    db.commit()
    publish_submission_event(
        sub.id,
        sub.student_id,
        {"submission_id": sub.id, "problem_id": sub.problem_id, "status": "running", "verdict": "Running"},
    )

    test_cases = (
        db.query(TestCase)
        .filter(TestCase.problem_id == problem.id)
        .order_by(TestCase.order_index.asc())
        .all()
    )
    sub.total_count = len(test_cases)

    # Clear previous results if rejudging
    db.query(SubmissionTestResult).filter(SubmissionTestResult.submission_id == sub.id).delete()
    db.query(AIAssessment).filter(AIAssessment.submission_id == sub.id).delete()
    db.commit()

    try:
        batch_res = execute_batch(
            language=sub.language,
            source_code=sub.code,
            test_cases=[{"test_case_id": tc.id, "stdin": tc.stdin_text} for tc in test_cases],
            time_limit_ms=problem.time_limit_ms,
            memory_limit_mb=problem.memory_limit_mb,
            output_limit_bytes=problem.output_limit_bytes,
            stop_on_first_fail=problem.stop_on_first_fail,
        )
    except RunnerUnavailableError as exc:
        sub.status = "internal_error"
        sub.verdict = VERDICT_INTERNAL_ERROR
        sub.compile_output = f"Internal execution error (retry queued): {exc}"
        sub.execution_score = 0.0
        sub.final_score = 0.0
        sub.completed_at = utcnow()
        db.commit()
        publish_submission_event(
            sub.id,
            sub.student_id,
            {
                "submission_id": sub.id,
                "problem_id": sub.problem_id,
                "status": "internal_error",
                "verdict": VERDICT_INTERNAL_ERROR,
            },
        )
        raise

    public_outcomes: list[dict[str, Any]] = []

    if not batch_res.get("compiled", True):
        sub.verdict = VERDICT_COMPILATION_ERROR
        sub.compile_output = batch_res.get("compile_error", "Compilation Error")
        sub.passed_count = 0
        sub.execution_score = 0.0
        sub.max_time_ms = 0
        sub.max_memory_kb = 0
    else:
        sub.compile_output = batch_res.get("compile_error") or None
        raw_results = batch_res.get("results", [])
        result_by_id = {r["test_case_id"]: r for r in raw_results}
        outcomes: list[CaseOutcome] = []
        verdicts: list[str] = []
        max_time = 0
        max_mem = 0
        passed = 0

        for tc in test_cases:
            rr = result_by_id.get(tc.id)
            if rr is None:
                # Skipped due to stop_on_first_fail
                verdict = "Skipped"
                time_ms = 0
                mem_kb = 0
                actual_out = ""
                stderr_out = ""
            else:
                verdict = map_test_case_verdict(
                    runner_status=rr["status"],
                    expected_output=tc.expected_output,
                    actual_output=rr.get("stdout", ""),
                    output_mode=problem.output_mode,
                    float_tolerance=problem.float_tolerance,
                )
                time_ms = int(rr.get("time_ms", 0))
                mem_kb = int(rr.get("memory_kb", 0))
                actual_out = rr.get("stdout", "")[:65536]
                stderr_out = rr.get("stderr", "")[:16384]
                max_time = max(max_time, time_ms)
                max_mem = max(max_mem, mem_kb)
                verdicts.append(verdict)
                if verdict == "Accepted":
                    passed += 1

            earned = tc.weight if verdict == "Accepted" else 0.0
            outcomes.append(CaseOutcome(verdict=verdict, weight=tc.weight))
            db.add(
                SubmissionTestResult(
                    submission_id=sub.id,
                    test_case_id=tc.id,
                    is_public=tc.is_public,
                    verdict=verdict,
                    time_ms=time_ms,
                    memory_kb=mem_kb,
                    actual_output=actual_out,
                    stderr=stderr_out,
                    earned_weight=earned,
                    max_weight=tc.weight,
                )
            )
            if tc.is_public:
                public_outcomes.append(
                    {
                        "stdin": tc.stdin_text[:500],
                        "expected": tc.expected_output[:500],
                        "actual": actual_out[:500],
                        "verdict": verdict,
                    }
                )

        sub.passed_count = passed
        sub.verdict = aggregate_submission_verdict(verdicts)
        sub.execution_score = compute_execution_score(outcomes, max_marks, test.scoring_mode)
        sub.max_time_ms = max_time
        sub.max_memory_kb = max_mem

    # AI Judge stage
    platform_cfg = get_platform_settings(db)
    ai_enabled = bool(platform_cfg.get("ai_judge_enabled", True)) and problem.ai_weight_pct > 0

    if ai_enabled and sub.verdict != VERDICT_COMPILATION_ERROR:
        ai_res = evaluate_submission_with_ai(
            problem_title=problem.title,
            statement_md=problem.statement_md,
            constraints_md=problem.constraints_md,
            marking_notes=problem.marking_notes,
            language=sub.language,
            student_code=sub.code,
            overall_verdict=sub.verdict,
            passed_count=sub.passed_count,
            total_count=sub.total_count,
            public_outcomes=public_outcomes,
            http_client=ai_http_client,
        )
        ai_row = AIAssessment(
            submission_id=sub.id,
            status=ai_res["status"],
            model_name=ai_res["model_name"],
            prompt_version=ai_res["prompt_version"],
            assessment=ai_res["assessment"],
            score=ai_res["score"],
            reasoning=ai_res["reasoning"],
            issues=ai_res["issues"],
            time_complexity=ai_res["time_complexity"],
            space_complexity=ai_res["space_complexity"],
            readability=ai_res["readability"],
            confidence=ai_res["confidence"],
            flags=ai_res["flags"],
            raw_response=ai_res["raw_response"],
        )
        db.add(ai_row)

        ai_avail = ai_res["status"] == "completed"
        sub.ai_score = ai_res["score"] if ai_avail else None
        sub.final_score = combine_scores(
            execution_score=sub.execution_score,
            max_marks=max_marks,
            ai_score_0_100=sub.ai_score,
            execution_weight_pct=problem.execution_weight_pct,
            ai_weight_pct=problem.ai_weight_pct,
            ai_available=ai_avail,
        )
        flagged, reason = detect_disagreement(
            execution_score=sub.execution_score,
            max_marks=max_marks,
            overall_verdict=sub.verdict,
            ai_assessment=ai_res["assessment"],
            ai_score_0_100=sub.ai_score,
            ai_flags=ai_res["flags"],
        )
        sub.disagreement_flagged = flagged
        sub.disagreement_reason = reason
    else:
        sub.ai_score = None
        sub.final_score = sub.execution_score
        sub.disagreement_flagged = False
        sub.disagreement_reason = None
        db.add(
            AIAssessment(
                submission_id=sub.id,
                status="disabled",
                model_name="",
                prompt_version="disabled",
                assessment="unavailable",
                score=0.0,
                reasoning="AI Judge disabled for this problem or platform.",
                issues=[],
                time_complexity="",
                space_complexity="",
                readability="",
                confidence=0.0,
                flags=[],
                raw_response="",
            )
        )

    sub.status = "finished"
    sub.completed_at = utcnow()
    db.commit()
    db.refresh(sub)

    publish_submission_event(
        sub.id,
        sub.student_id,
        {
            "submission_id": sub.id,
            "problem_id": sub.problem_id,
            "status": "finished",
            "verdict": sub.verdict,
            "passed_count": sub.passed_count,
            "total_count": sub.total_count,
            "max_time_ms": sub.max_time_ms,
            "max_memory_kb": sub.max_memory_kb,
        },
    )

    if send_email:
        subj, body = build_email_content(
            "submission_received",
            name=student.name,
            problem_title=problem.title,
            test_title=test.title,
            submission_id=sub.id,
            verdict=sub.verdict,
        )
        queue_email(db, student.email, "submission_received", subj, body)

    return sub
