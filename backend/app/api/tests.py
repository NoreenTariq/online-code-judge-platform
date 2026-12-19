from collections import Counter
import csv
from datetime import datetime, timezone
import io
import secrets
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.core.rate_limit import client_ip
from app.core.security import hash_password, require_roles, verify_password
from app.core.timer import compute_effective_end_time, ensure_utc, is_time_expired, remaining_seconds
from app.db import get_db
from app.models import (
    Draft,
    IntegrityEvent,
    Problem,
    Submission,
    Test,
    TestEnrollment,
    TestProblem,
    User,
    utcnow,
)
from app.schemas import (
    DraftSaveRequest,
    IntegrityEventRequest,
    JoinTestRequest,
    TestCreate,
    TestUpdate,
)
from app.services.audit_service import record_audit
from app.services.config_service import get_platform_settings
from app.services.email_service import build_email_content, queue_email
from app.services.test_service import (
    auto_submit_enrollment_drafts,
    auto_submit_expired_enrollments,
    compute_student_test_scores,
)

router = APIRouter(tags=["tests"])
require_judge = require_roles("teacher", "admin")
require_student = require_roles("student")


def _test_summary_dict(t: Test, db: Session) -> dict:
    tps = (
        db.query(TestProblem)
        .filter(TestProblem.test_id == t.id)
        .order_by(TestProblem.order_index.asc())
        .all()
    )
    probs = {p.id: p for p in db.query(Problem).filter(Problem.id.in_([x.problem_id for x in tps])).all()} if tps else {}
    return {
        "id": t.id,
        "creator_id": t.creator_id,
        "title": t.title,
        "description": t.description,
        "start_time": t.start_time,
        "end_time": t.end_time,
        "duration_minutes": t.duration_minutes,
        "allowed_languages": t.allowed_languages,
        "submission_limit": t.submission_limit,
        "scoring_mode": t.scoring_mode,
        "attempt_selection": t.attempt_selection,
        "wrong_attempt_penalty": t.wrong_attempt_penalty,
        "access_code": t.access_code,
        "has_password": bool(t.access_password_hash),
        "results_released": t.results_released,
        "leaderboard_enabled": t.leaderboard_enabled,
        "created_at": t.created_at,
        "problems": [
            {
                "problem_id": tp.problem_id,
                "order_index": tp.order_index,
                "max_marks": tp.max_marks,
                "title": probs[tp.problem_id].title if tp.problem_id in probs else "",
                "difficulty": probs[tp.problem_id].difficulty if tp.problem_id in probs else "",
            }
            for tp in tps
        ],
    }


@router.get("/api/tests")
def list_tests(db: Session = Depends(get_db), _: User = Depends(require_judge)) -> list[dict]:
    tests = db.query(Test).order_by(Test.created_at.desc()).all()
    return [_test_summary_dict(t, db) for t in tests]


@router.post("/api/tests", status_code=status.HTTP_201_CREATED)
def create_test(
    payload: TestCreate,
    request: Request,
    db: Session = Depends(get_db),
    judge: User = Depends(require_judge),
) -> dict:
    if ensure_utc(payload.end_time) <= ensure_utc(payload.start_time):
        raise HTTPException(status_code=400, detail="end_time must be after start_time")

    code = (payload.access_code or f"OCJ-{secrets.token_hex(3)}").upper().strip()
    if db.query(Test).filter(Test.access_code == code).first():
        raise HTTPException(status_code=409, detail="Access code already in use")

    t = Test(
        creator_id=judge.id,
        title=payload.title,
        description=payload.description,
        start_time=ensure_utc(payload.start_time),
        end_time=ensure_utc(payload.end_time),
        duration_minutes=payload.duration_minutes,
        allowed_languages=payload.allowed_languages,
        submission_limit=payload.submission_limit,
        scoring_mode=payload.scoring_mode,
        attempt_selection=payload.attempt_selection,
        wrong_attempt_penalty=payload.wrong_attempt_penalty,
        access_code=code,
        access_password_hash=hash_password(payload.access_password) if payload.access_password else None,
        results_released=False,
        leaderboard_enabled=payload.leaderboard_enabled,
    )
    db.add(t)
    db.flush()

    for idx, item in enumerate(payload.problems):
        prob = db.get(Problem, item.problem_id)
        if not prob:
            raise HTTPException(status_code=404, detail=f"Problem {item.problem_id} not found")
        db.add(
            TestProblem(
                test_id=t.id,
                problem_id=prob.id,
                order_index=item.order_index if item.order_index else idx,
                max_marks=item.max_marks if item.max_marks is not None else prob.marks,
            )
        )

    db.commit()
    db.refresh(t)

    for email in payload.assigned_student_emails:
        stu = db.query(User).filter(User.email == email.lower().strip()).first()
        name = stu.name if stu else email
        subj, body = build_email_content(
            "test_assigned",
            name=name,
            test_title=t.title,
            access_code=t.access_code,
            window=f"{t.start_time.isoformat()} to {t.end_time.isoformat()}",
        )
        queue_email(db, email.lower().strip(), "test_assigned", subj, body)

    record_audit(db, "test_created", "test", t.id, actor=judge, ip_address=client_ip(request))
    return _test_summary_dict(t, db)


@router.get("/api/tests/{test_id}")
def get_test_judge(test_id: str, db: Session = Depends(get_db), _: User = Depends(require_judge)) -> dict:
    t = db.get(Test, test_id)
    if not t:
        raise HTTPException(status_code=404, detail="Test not found")
    return _test_summary_dict(t, db)


@router.patch("/api/tests/{test_id}")
def update_test(
    test_id: str,
    payload: TestUpdate,
    request: Request,
    db: Session = Depends(get_db),
    judge: User = Depends(require_judge),
) -> dict:
    t = db.get(Test, test_id)
    if not t:
        raise HTTPException(status_code=404, detail="Test not found")
    updates = payload.model_dump(exclude_none=True, exclude={"problems"})
    for k, v in updates.items():
        if k in ("start_time", "end_time"):
            v = ensure_utc(v)
        setattr(t, k, v)
    if payload.problems is not None:
        db.query(TestProblem).filter(TestProblem.test_id == t.id).delete()
        for idx, item in enumerate(payload.problems):
            prob = db.get(Problem, item.problem_id)
            if not prob:
                raise HTTPException(status_code=404, detail=f"Problem {item.problem_id} not found")
            db.add(
                TestProblem(
                    test_id=t.id,
                    problem_id=prob.id,
                    order_index=item.order_index if item.order_index else idx,
                    max_marks=item.max_marks if item.max_marks is not None else prob.marks,
                )
            )
    db.commit()
    db.refresh(t)
    record_audit(db, "test_updated", "test", t.id, actor=judge, ip_address=client_ip(request))
    return _test_summary_dict(t, db)


@router.post("/api/tests/{test_id}/send-reminders")
def send_reminders(
    test_id: str,
    db: Session = Depends(get_db),
    _: User = Depends(require_judge),
) -> dict:
    t = db.get(Test, test_id)
    if not t:
        raise HTTPException(status_code=404, detail="Test not found")
    enrollments = db.query(TestEnrollment).filter(TestEnrollment.test_id == t.id).all()
    student_ids = [e.student_id for e in enrollments]
    students = db.query(User).filter(User.id.in_(student_ids)).all() if student_ids else db.query(User).filter(User.role == "student").all()
    queued = 0
    for s in students:
        subj, body = build_email_content(
            "reminder",
            name=s.name,
            test_title=t.title,
            access_code=t.access_code,
            window=f"{t.start_time.isoformat()} to {t.end_time.isoformat()}",
        )
        queue_email(db, s.email, "reminder", subj, body)
        queued += 1
    return {"queued": queued}


@router.post("/api/tests/{test_id}/release-results")
def release_results(
    test_id: str,
    request: Request,
    db: Session = Depends(get_db),
    judge: User = Depends(require_judge),
) -> dict:
    t = db.get(Test, test_id)
    if not t:
        raise HTTPException(status_code=404, detail="Test not found")

    auto_submit_expired_enrollments(db, test_id=t.id)
    t.results_released = True
    db.commit()

    enrollments = db.query(TestEnrollment).filter(TestEnrollment.test_id == t.id).all()
    sids = [e.student_id for e in enrollments]
    students = db.query(User).filter(User.id.in_(sids)).all() if sids else []
    for stu in students:
        subj, body = build_email_content("results_released", name=stu.name, test_title=t.title, test_id=t.id)
        queue_email(db, stu.email, "results_released", subj, body)

    record_audit(db, "results_released", "test", t.id, actor=judge, ip_address=client_ip(request))
    return {"ok": True, "results_released": True}


@router.get("/api/tests/{test_id}/submissions")
def list_test_submissions_judge(
    test_id: str,
    flagged_only: bool = False,
    db: Session = Depends(get_db),
    _: User = Depends(require_judge),
) -> list[dict]:
    auto_submit_expired_enrollments(db, test_id=test_id)
    q = db.query(Submission).filter(Submission.test_id == test_id)
    if flagged_only:
        q = q.filter(Submission.disagreement_flagged.is_(True))
    subs = q.order_by(Submission.created_at.desc()).all()

    sids = list({s.student_id for s in subs})
    pids = list({s.problem_id for s in subs})
    users = {u.id: u for u in db.query(User).filter(User.id.in_(sids)).all()} if sids else {}
    probs = {p.id: p for p in db.query(Problem).filter(Problem.id.in_(pids)).all()} if pids else {}

    out = []
    for s in subs:
        u = users.get(s.student_id)
        p = probs.get(s.problem_id)
        ai = s.ai_assessment
        out.append(
            {
                "id": s.id,
                "student_id": s.student_id,
                "student_name": u.name if u else "",
                "student_email": u.email if u else "",
                "problem_id": s.problem_id,
                "problem_title": p.title if p else "",
                "language": s.language,
                "code": s.code,
                "status": s.status,
                "verdict": s.verdict,
                "passed_count": s.passed_count,
                "total_count": s.total_count,
                "execution_score": s.execution_score,
                "ai_score": s.ai_score,
                "final_score": s.final_score,
                "override_score": s.override_score,
                "override_reason": s.override_reason,
                "teacher_feedback": s.teacher_feedback,
                "disagreement_flagged": s.disagreement_flagged,
                "disagreement_reason": s.disagreement_reason,
                "max_time_ms": s.max_time_ms,
                "max_memory_kb": s.max_memory_kb,
                "is_auto_submitted": s.is_auto_submitted,
                "attempt_number": s.attempt_number,
                "created_at": s.created_at,
                "ai_assessment": (
                    {
                        "status": ai.status,
                        "assessment": ai.assessment,
                        "score": ai.score,
                        "reasoning": ai.reasoning,
                        "issues": ai.issues,
                        "time_complexity": ai.time_complexity,
                        "space_complexity": ai.space_complexity,
                        "readability": ai.readability,
                        "confidence": ai.confidence,
                        "flags": ai.flags,
                        "model_name": ai.model_name,
                        "prompt_version": ai.prompt_version,
                    }
                    if ai
                    else None
                ),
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
                    for tr in s.test_results
                ],
            }
        )
    return out


@router.get("/api/tests/{test_id}/drafts")
def list_unsubmitted_drafts(
    test_id: str,
    db: Session = Depends(get_db),
    _: User = Depends(require_judge),
) -> list[dict]:
    drafts = db.query(Draft).filter(Draft.test_id == test_id).order_by(Draft.updated_at.desc()).all()
    sids = list({d.student_id for d in drafts})
    pids = list({d.problem_id for d in drafts})
    users = {u.id: u for u in db.query(User).filter(User.id.in_(sids)).all()} if sids else {}
    probs = {p.id: p for p in db.query(Problem).filter(Problem.id.in_(pids)).all()} if pids else {}
    return [
        {
            "id": d.id,
            "student_id": d.student_id,
            "student_name": users[d.student_id].name if d.student_id in users else "",
            "student_email": users[d.student_id].email if d.student_id in users else "",
            "problem_id": d.problem_id,
            "problem_title": probs[d.problem_id].title if d.problem_id in probs else "",
            "language": d.language,
            "code": d.code,
            "updated_at": d.updated_at,
        }
        for d in drafts
    ]


@router.get("/api/tests/{test_id}/integrity-events")
def list_integrity_events(
    test_id: str,
    db: Session = Depends(get_db),
    _: User = Depends(require_judge),
) -> list[dict]:
    events = db.query(IntegrityEvent).filter(IntegrityEvent.test_id == test_id).order_by(IntegrityEvent.created_at.desc()).all()
    sids = list({e.student_id for e in events})
    users = {u.id: u for u in db.query(User).filter(User.id.in_(sids)).all()} if sids else {}
    return [
        {
            "id": e.id,
            "student_id": e.student_id,
            "student_name": users[e.student_id].name if e.student_id in users else "",
            "student_email": users[e.student_id].email if e.student_id in users else "",
            "event_type": e.event_type,
            "details": e.details,
            "created_at": e.created_at,
        }
        for e in events
    ]


@router.get("/api/tests/{test_id}/analytics")
def test_analytics(
    test_id: str,
    db: Session = Depends(get_db),
    _: User = Depends(require_judge),
) -> dict:
    t = db.get(Test, test_id)
    if not t:
        raise HTTPException(status_code=404, detail="Test not found")

    subs = db.query(Submission).filter(Submission.test_id == t.id, Submission.status == "finished").all()
    verdict_counts = Counter(s.verdict for s in subs)
    total_subs = len(subs)
    accepted_subs = verdict_counts.get("Accepted", 0)
    acceptance_rate = round((accepted_subs / total_subs) * 100.0, 2) if total_subs else 0.0

    student_scores = compute_student_test_scores(db, t)
    totals = [r["total_score"] for r in student_scores]
    avg_score = round(sum(totals) / len(totals), 2) if totals else 0.0

    buckets = {"0-25%": 0, "25-50%": 0, "50-75%": 0, "75-100%": 0}
    for r in student_scores:
        pct = (r["total_score"] / r["max_total"] * 100.0) if r["max_total"] > 0 else 0.0
        if pct < 25:
            buckets["0-25%"] += 1
        elif pct < 50:
            buckets["25-50%"] += 1
        elif pct < 75:
            buckets["50-75%"] += 1
        else:
            buckets["75-100%"] += 1

    return {
        "total_submissions": total_subs,
        "enrolled_students": len(student_scores),
        "acceptance_rate_pct": acceptance_rate,
        "average_score": avg_score,
        "score_distribution": buckets,
        "common_verdicts": dict(verdict_counts),
        "disagreement_count": sum(1 for s in subs if s.disagreement_flagged),
        "leaderboard": student_scores,
    }


@router.get("/api/tests/{test_id}/export-csv")
def export_test_csv(
    test_id: str,
    db: Session = Depends(get_db),
    _: User = Depends(require_judge),
) -> Response:
    t = db.get(Test, test_id)
    if not t:
        raise HTTPException(status_code=404, detail="Test not found")

    scores = compute_student_test_scores(db, t)
    tps = db.query(TestProblem).filter(TestProblem.test_id == t.id).order_by(TestProblem.order_index.asc()).all()
    probs = {p.id: p for p in db.query(Problem).filter(Problem.id.in_([x.problem_id for x in tps])).all()}

    buf = io.StringIO()
    writer = csv.writer(buf)
    header = ["Rank", "Student Name", "Student Email", "Total Score", "Max Total", "Solved"]
    for tp in tps:
        header.append(f"{probs[tp.problem_id].title if tp.problem_id in probs else tp.problem_id} ({tp.max_marks})")
    writer.writerow(header)

    for row in scores:
        line = [row["rank"], row["student_name"], row["student_email"], row["total_score"], row["max_total"], row["solved_count"]]
        for tp in tps:
            line.append(row["problems"].get(tp.problem_id, {}).get("score", 0.0))
        writer.writerow(line)

    return Response(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="test-{t.access_code}-results.csv"'},
    )


# ---------------- Student Test Endpoints ---------------- #


@router.post("/api/student/tests/join")
def join_test(
    payload: JoinTestRequest,
    request: Request,
    db: Session = Depends(get_db),
    student: User = Depends(require_student),
) -> dict:
    t = db.query(Test).filter(Test.access_code == payload.access_code.upper().strip()).first()
    if not t:
        raise HTTPException(status_code=404, detail="Invalid access code")

    if t.access_password_hash:
        if not payload.password or not verify_password(payload.password, t.access_password_hash):
            raise HTTPException(status_code=403, detail="Invalid test password")

    now = datetime.now(timezone.utc)
    if now < ensure_utc(t.start_time):
        raise HTTPException(status_code=400, detail="Test has not started yet")

    existing = (
        db.query(TestEnrollment)
        .filter(TestEnrollment.test_id == t.id, TestEnrollment.student_id == student.id)
        .first()
    )
    if existing:
        return {
            "test_id": t.id,
            "enrollment_id": existing.id,
            "effective_end_time": existing.effective_end_time,
            "remaining_seconds": remaining_seconds(existing.effective_end_time, now=now),
        }

    if now >= ensure_utc(t.end_time):
        raise HTTPException(status_code=400, detail="Test window has already ended")

    eff_end = compute_effective_end_time(now, t.duration_minutes, t.end_time)
    enr = TestEnrollment(
        test_id=t.id,
        student_id=student.id,
        joined_at=now,
        started_at=now,
        effective_end_time=eff_end,
    )
    db.add(enr)
    db.commit()
    db.refresh(enr)
    record_audit(db, "student_joined_test", "test", t.id, actor=student, ip_address=client_ip(request))
    return {
        "test_id": t.id,
        "enrollment_id": enr.id,
        "effective_end_time": enr.effective_end_time,
        "remaining_seconds": remaining_seconds(enr.effective_end_time, now=now),
    }


@router.get("/api/student/tests")
def list_my_tests(
    db: Session = Depends(get_db),
    student: User = Depends(require_student),
) -> list[dict]:
    enrollments = (
        db.query(TestEnrollment)
        .filter(TestEnrollment.student_id == student.id)
        .order_by(TestEnrollment.joined_at.desc())
        .all()
    )
    tids = [e.test_id for e in enrollments]
    tests = {t.id: t for t in db.query(Test).filter(Test.id.in_(tids)).all()} if tids else {}
    now = datetime.now(timezone.utc)
    out = []
    for e in enrollments:
        t = tests.get(e.test_id)
        if not t:
            continue
        out.append(
            {
                "test_id": t.id,
                "title": t.title,
                "description": t.description,
                "access_code": t.access_code,
                "duration_minutes": t.duration_minutes,
                "started_at": e.started_at,
                "effective_end_time": e.effective_end_time,
                "remaining_seconds": remaining_seconds(e.effective_end_time, now=now),
                "submitted_at": e.submitted_at,
                "results_released": t.results_released,
                "leaderboard_enabled": t.leaderboard_enabled,
            }
        )
    return out


@router.get("/api/student/tests/{test_id}")
def get_student_solve_view(
    test_id: str,
    db: Session = Depends(get_db),
    student: User = Depends(require_student),
) -> dict:
    enr = (
        db.query(TestEnrollment)
        .filter(TestEnrollment.test_id == test_id, TestEnrollment.student_id == student.id)
        .first()
    )
    if not enr:
        raise HTTPException(status_code=403, detail="You are not enrolled in this test")

    t = db.get(Test, test_id)
    if not t:
        raise HTTPException(status_code=404, detail="Test not found")

    now = datetime.now(timezone.utc)
    if enr.submitted_at is None and is_time_expired(enr.effective_end_time, now=now):
        auto_submit_enrollment_drafts(db, enr)

    platform_cfg = get_platform_settings(db)
    enabled_global = set(platform_cfg.get("enabled_languages", []))
    allowed_langs = [lang for lang in t.allowed_languages if lang in enabled_global] or t.allowed_languages

    tps = (
        db.query(TestProblem)
        .filter(TestProblem.test_id == t.id)
        .order_by(TestProblem.order_index.asc())
        .all()
    )
    subs = (
        db.query(Submission)
        .filter(Submission.test_id == t.id, Submission.student_id == student.id)
        .all()
    )
    drafts = (
        db.query(Draft)
        .filter(Draft.test_id == t.id, Draft.student_id == student.id)
        .all()
    )

    draft_map: dict[str, dict[str, str]] = {}
    for d in drafts:
        draft_map.setdefault(d.problem_id, {})[d.language] = d.code

    problems_payload = []
    for tp in tps:
        p = db.get(Problem, tp.problem_id)
        if not p:
            continue
        psubs = [s for s in subs if s.problem_id == p.id]
        if any(s.verdict == "Accepted" for s in psubs):
            prob_status = "solved"
        elif psubs:
            prob_status = "attempted"
        else:
            prob_status = "not_attempted"

        # STRICTLY public test cases only — NEVER hidden cases, NEVER reference solution!
        public_cases = [
            {
                "id": tc.id,
                "order_index": tc.order_index,
                "stdin_text": tc.stdin_text,
                "expected_output": tc.expected_output,
            }
            for tc in p.test_cases
            if tc.is_public
        ]
        problems_payload.append(
            {
                "id": p.id,
                "title": p.title,
                "statement_md": p.statement_md,
                "input_format": p.input_format,
                "output_format": p.output_format,
                "constraints_md": p.constraints_md,
                "difficulty": p.difficulty,
                "tags": p.tags,
                "time_limit_ms": p.time_limit_ms,
                "memory_limit_mb": p.memory_limit_mb,
                "max_marks": tp.max_marks,
                "starter_code": p.starter_code,
                "public_test_cases": public_cases,
                "status": prob_status,
                "attempts_used": len(psubs),
                "drafts": draft_map.get(p.id, {}),
            }
        )

    return {
        "test": {
            "id": t.id,
            "title": t.title,
            "description": t.description,
            "allowed_languages": allowed_langs,
            "submission_limit": t.submission_limit,
            "scoring_mode": t.scoring_mode,
            "results_released": t.results_released,
            "leaderboard_enabled": t.leaderboard_enabled,
        },
        "server_time": now,
        "effective_end_time": enr.effective_end_time,
        "remaining_seconds": remaining_seconds(enr.effective_end_time, now=now),
        "submitted_at": enr.submitted_at,
        "monitoring_notice": "Integrity monitoring is active: tab switches, focus loss, paste events, and fullscreen exits are recorded.",
        "problems": problems_payload,
    }


@router.put("/api/student/tests/{test_id}/drafts")
def save_draft(
    test_id: str,
    payload: DraftSaveRequest,
    db: Session = Depends(get_db),
    student: User = Depends(require_student),
) -> dict:
    enr = (
        db.query(TestEnrollment)
        .filter(TestEnrollment.test_id == test_id, TestEnrollment.student_id == student.id)
        .first()
    )
    if not enr:
        raise HTTPException(status_code=403, detail="Not enrolled in this test")
    if enr.submitted_at is not None or is_time_expired(enr.effective_end_time):
        raise HTTPException(status_code=400, detail="Test session has ended")

    draft = (
        db.query(Draft)
        .filter(
            Draft.test_id == test_id,
            Draft.student_id == student.id,
            Draft.problem_id == payload.problem_id,
            Draft.language == payload.language,
        )
        .first()
    )
    if draft is None:
        draft = Draft(
            test_id=test_id,
            student_id=student.id,
            problem_id=payload.problem_id,
            language=payload.language,
            code=payload.code,
        )
        db.add(draft)
    else:
        draft.code = payload.code
        draft.updated_at = utcnow()
    db.commit()
    return {"ok": True, "updated_at": draft.updated_at}


@router.post("/api/student/tests/{test_id}/integrity")
def log_integrity_event(
    test_id: str,
    payload: IntegrityEventRequest,
    db: Session = Depends(get_db),
    student: User = Depends(require_student),
) -> dict:
    enr = (
        db.query(TestEnrollment)
        .filter(TestEnrollment.test_id == test_id, TestEnrollment.student_id == student.id)
        .first()
    )
    if not enr:
        raise HTTPException(status_code=403, detail="Not enrolled in this test")
    ev = IntegrityEvent(
        test_id=test_id,
        student_id=student.id,
        event_type=payload.event_type,
        details=payload.details[:1000],
    )
    db.add(ev)
    db.commit()
    return {"ok": True}


@router.post("/api/student/tests/{test_id}/finish")
def finish_test(
    test_id: str,
    db: Session = Depends(get_db),
    student: User = Depends(require_student),
) -> dict:
    enr = (
        db.query(TestEnrollment)
        .filter(TestEnrollment.test_id == test_id, TestEnrollment.student_id == student.id)
        .first()
    )
    if not enr:
        raise HTTPException(status_code=403, detail="Not enrolled")
    if enr.submitted_at is None:
        auto_submit_enrollment_drafts(db, enr)
    return {"ok": True, "submitted_at": enr.submitted_at}


@router.get("/api/student/tests/{test_id}/results")
def get_student_results(
    test_id: str,
    db: Session = Depends(get_db),
    student: User = Depends(require_student),
) -> dict:
    enr = (
        db.query(TestEnrollment)
        .filter(TestEnrollment.test_id == test_id, TestEnrollment.student_id == student.id)
        .first()
    )
    if not enr:
        raise HTTPException(status_code=403, detail="Not enrolled")
    t = db.get(Test, test_id)
    if not t:
        raise HTTPException(status_code=404, detail="Test not found")
    if not t.results_released:
        raise HTTPException(status_code=403, detail="Results have not been released yet")

    all_scores = compute_student_test_scores(db, t)
    mine = next((r for r in all_scores if r["student_id"] == student.id), None)
    subs = (
        db.query(Submission)
        .filter(Submission.test_id == t.id, Submission.student_id == student.id)
        .order_by(Submission.created_at.desc())
        .all()
    )
    return {
        "test_id": t.id,
        "test_title": t.title,
        "summary": mine,
        "submissions": [
            {
                "id": s.id,
                "problem_id": s.problem_id,
                "language": s.language,
                "verdict": s.verdict,
                "passed_count": s.passed_count,
                "total_count": s.total_count,
                "execution_score": s.execution_score,
                "ai_score": s.ai_score,
                "final_score": s.override_score if s.override_score is not None else s.final_score,
                "override_reason": s.override_reason,
                "teacher_feedback": s.teacher_feedback,
                "created_at": s.created_at,
            }
            for s in subs
        ],
    }


@router.get("/api/student/tests/{test_id}/leaderboard")
def get_student_leaderboard(
    test_id: str,
    db: Session = Depends(get_db),
    student: User = Depends(require_student),
) -> dict:
    enr = (
        db.query(TestEnrollment)
        .filter(TestEnrollment.test_id == test_id, TestEnrollment.student_id == student.id)
        .first()
    )
    if not enr:
        raise HTTPException(status_code=403, detail="Not enrolled")
    t = db.get(Test, test_id)
    if not t:
        raise HTTPException(status_code=404, detail="Test not found")
    if not t.results_released:
        raise HTTPException(status_code=403, detail="Results have not been released yet")
    if not t.leaderboard_enabled:
        raise HTTPException(status_code=403, detail="Leaderboard is disabled for this test")

    board = compute_student_test_scores(db, t)
    return {
        "test_id": t.id,
        "leaderboard": [
            {
                "rank": row["rank"],
                "student_name": row["student_name"],
                "total_score": row["total_score"],
                "max_total": row["max_total"],
                "solved_count": row["solved_count"],
                "is_me": row["student_id"] == student.id,
            }
            for row in board
        ],
    }
