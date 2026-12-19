from datetime import datetime, timezone
from sqlalchemy.orm import Session

from app.core.scoring import select_problem_score
from app.core.timer import is_time_expired
from app.models import (
    Draft,
    Problem,
    Submission,
    Test,
    TestEnrollment,
    TestProblem,
    User,
    utcnow,
)


def auto_submit_enrollment_drafts(db: Session, enrollment: TestEnrollment, dispatch: bool = True) -> int:
    """Convert latest unsubmitted drafts into auto-submitted submissions for an expired enrollment."""
    if enrollment.submitted_at is not None:
        return 0

    test = db.get(Test, enrollment.test_id)
    if not test:
        return 0

    test_problems = db.query(TestProblem).filter(TestProblem.test_id == test.id).all()
    created_ids: list[str] = []

    for tp in test_problems:
        existing_sub = (
            db.query(Submission)
            .filter(
                Submission.test_id == test.id,
                Submission.problem_id == tp.problem_id,
                Submission.student_id == enrollment.student_id,
            )
            .first()
        )
        # Auto-submit latest draft if student hasn't submitted yet or has a newer draft
        latest_draft = (
            db.query(Draft)
            .filter(
                Draft.test_id == test.id,
                Draft.problem_id == tp.problem_id,
                Draft.student_id == enrollment.student_id,
            )
            .order_by(Draft.updated_at.desc())
            .first()
        )
        if not latest_draft or not latest_draft.code.strip():
            continue
        if existing_sub and existing_sub.created_at >= latest_draft.updated_at:
            continue

        attempt_num = (
            db.query(Submission)
            .filter(
                Submission.test_id == test.id,
                Submission.problem_id == tp.problem_id,
                Submission.student_id == enrollment.student_id,
            )
            .count()
            + 1
        )
        sub = Submission(
            test_id=test.id,
            problem_id=tp.problem_id,
            student_id=enrollment.student_id,
            language=latest_draft.language,
            code=latest_draft.code,
            status="queued",
            verdict="Pending",
            is_auto_submitted=True,
            attempt_number=attempt_num,
        )
        db.add(sub)
        db.flush()
        created_ids.append(sub.id)

    enrollment.submitted_at = utcnow()
    enrollment.auto_submitted = True
    db.commit()

    if dispatch and created_ids:
        try:
            from app.tasks.submission_tasks import evaluate_submission_task

            for sid in created_ids:
                evaluate_submission_task.delay(sid)
        except Exception:
            pass

    return len(created_ids)


def auto_submit_expired_enrollments(db: Session, test_id: str | None = None) -> int:
    q = db.query(TestEnrollment).filter(TestEnrollment.submitted_at.is_(None))
    if test_id:
        q = q.filter(TestEnrollment.test_id == test_id)
    now = datetime.now(timezone.utc)
    count = 0
    for enr in q.all():
        if is_time_expired(enr.effective_end_time, now=now):
            auto_submit_enrollment_drafts(db, enr)
            count += 1
    return count


def compute_student_test_scores(db: Session, test: Test) -> list[dict]:
    test_problems = (
        db.query(TestProblem)
        .filter(TestProblem.test_id == test.id)
        .order_by(TestProblem.order_index.asc())
        .all()
    )
    enrollments = db.query(TestEnrollment).filter(TestEnrollment.test_id == test.id).all()
    student_ids = {e.student_id for e in enrollments}
    sub_rows = db.query(Submission).filter(Submission.test_id == test.id).all()
    for s in sub_rows:
        student_ids.add(s.student_id)

    students = {u.id: u for u in db.query(User).filter(User.id.in_(list(student_ids))).all()} if student_ids else {}
    problems = {p.id: p for p in db.query(Problem).filter(Problem.id.in_([tp.problem_id for tp in test_problems])).all()}

    results = []
    for sid in student_ids:
        user = students.get(sid)
        if not user:
            continue
        per_problem = {}
        total_score = 0.0
        max_total = 0.0
        solved_count = 0
        for tp in test_problems:
            max_total += tp.max_marks
            subs = [
                {
                    "id": s.id,
                    "verdict": s.verdict,
                    "final_score": s.final_score,
                    "override_score": s.override_score,
                    "created_at": s.created_at,
                }
                for s in sub_rows
                if s.student_id == sid and s.problem_id == tp.problem_id and s.status == "finished"
            ]
            pscore = select_problem_score(
                subs,
                attempt_selection=test.attempt_selection,
                wrong_attempt_penalty=test.wrong_attempt_penalty,
            )
            solved = any(s["verdict"] == "Accepted" for s in subs)
            if solved:
                solved_count += 1
            total_score += pscore
            prob = problems.get(tp.problem_id)
            per_problem[tp.problem_id] = {
                "problem_id": tp.problem_id,
                "title": prob.title if prob else "",
                "score": pscore,
                "max_marks": tp.max_marks,
                "attempts": len(subs),
                "solved": solved,
            }
        results.append(
            {
                "student_id": sid,
                "student_name": user.name,
                "student_email": user.email,
                "total_score": round(total_score, 2),
                "max_total": round(max_total, 2),
                "solved_count": solved_count,
                "problems": per_problem,
            }
        )

    results.sort(key=lambda r: (-r["total_score"], -r["solved_count"], r["student_name"]))
    for idx, row in enumerate(results, start=1):
        row["rank"] = idx
    return results
