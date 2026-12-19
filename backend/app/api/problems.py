import csv
import io
import json
import re
import zipfile
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from sqlalchemy.orm import Session

from app.core.comparison import map_test_case_verdict
from app.core.rate_limit import client_ip
from app.core.security import require_roles
from app.db import get_db
from app.models import Problem, TestCase, User
from app.schemas import (
    ApproveSuggestedTestsRequest,
    ProblemCreate,
    ProblemUpdate,
    SuggestEdgeCasesRequest,
)
from app.services.ai_judge import propose_edge_cases_with_ai
from app.services.audit_service import record_audit
from app.services.runner_client import execute_batch

router = APIRouter(prefix="/api/problems", tags=["problems"])
require_judge = require_roles("teacher", "admin")


def _problem_dict(p: Problem, include_cases: bool = True) -> dict:
    pub_cnt = sum(1 for tc in p.test_cases if tc.is_public)
    hid_cnt = sum(1 for tc in p.test_cases if not tc.is_public)
    data = {
        "id": p.id,
        "author_id": p.author_id,
        "title": p.title,
        "statement_md": p.statement_md,
        "input_format": p.input_format,
        "output_format": p.output_format,
        "constraints_md": p.constraints_md,
        "marking_notes": p.marking_notes,
        "difficulty": p.difficulty,
        "tags": p.tags,
        "time_limit_ms": p.time_limit_ms,
        "memory_limit_mb": p.memory_limit_mb,
        "output_limit_bytes": p.output_limit_bytes,
        "marks": p.marks,
        "starter_code": p.starter_code,
        "reference_solution_lang": p.reference_solution_lang,
        "reference_solution_code": p.reference_solution_code,
        "reference_verified": p.reference_verified,
        "output_mode": p.output_mode,
        "float_tolerance": p.float_tolerance,
        "stop_on_first_fail": p.stop_on_first_fail,
        "execution_weight_pct": p.execution_weight_pct,
        "ai_weight_pct": p.ai_weight_pct,
        "status": p.status,
        "is_bank_reusable": p.is_bank_reusable,
        "public_test_count": pub_cnt,
        "hidden_test_count": hid_cnt,
        "created_at": p.created_at,
        "updated_at": p.updated_at,
    }
    if include_cases:
        data["test_cases"] = [
            {
                "id": tc.id,
                "order_index": tc.order_index,
                "is_public": tc.is_public,
                "stdin_text": tc.stdin_text,
                "expected_output": tc.expected_output,
                "weight": tc.weight,
                "notes": tc.notes,
            }
            for tc in p.test_cases
        ]
    return data


@router.get("")
def list_problems(
    status_filter: str | None = None,
    difficulty: str | None = None,
    tag: str | None = None,
    db: Session = Depends(get_db),
    _: User = Depends(require_judge),
) -> list[dict]:
    q = db.query(Problem)
    if status_filter:
        q = q.filter(Problem.status == status_filter)
    if difficulty:
        q = q.filter(Problem.difficulty == difficulty)
    problems = q.order_by(Problem.created_at.desc()).all()
    if tag:
        problems = [p for p in problems if tag.lower() in [t.lower() for t in (p.tags or [])]]
    return [_problem_dict(p, include_cases=False) for p in problems]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_problem(
    payload: ProblemCreate,
    request: Request,
    db: Session = Depends(get_db),
    judge: User = Depends(require_judge),
) -> dict:
    if payload.execution_weight_pct + payload.ai_weight_pct != 100:
        raise HTTPException(status_code=400, detail="execution_weight_pct + ai_weight_pct must equal 100")

    p = Problem(
        author_id=judge.id,
        title=payload.title,
        statement_md=payload.statement_md,
        input_format=payload.input_format,
        output_format=payload.output_format,
        constraints_md=payload.constraints_md,
        marking_notes=payload.marking_notes,
        difficulty=payload.difficulty,
        tags=payload.tags,
        time_limit_ms=payload.time_limit_ms,
        memory_limit_mb=payload.memory_limit_mb,
        output_limit_bytes=payload.output_limit_bytes,
        marks=payload.marks,
        starter_code=payload.starter_code,
        reference_solution_lang=payload.reference_solution_lang,
        reference_solution_code=payload.reference_solution_code,
        reference_verified=False,
        output_mode=payload.output_mode,
        float_tolerance=payload.float_tolerance,
        stop_on_first_fail=payload.stop_on_first_fail,
        execution_weight_pct=payload.execution_weight_pct,
        ai_weight_pct=payload.ai_weight_pct,
        status="draft",
        is_bank_reusable=payload.is_bank_reusable,
    )
    db.add(p)
    db.flush()

    for idx, tc in enumerate(payload.test_cases):
        db.add(
            TestCase(
                problem_id=p.id,
                order_index=idx,
                is_public=tc.is_public,
                stdin_text=tc.stdin_text,
                expected_output=tc.expected_output,
                weight=tc.weight,
                notes=tc.notes,
            )
        )
    db.commit()
    db.refresh(p)
    record_audit(db, "problem_created", "problem", p.id, actor=judge, ip_address=client_ip(request))
    return _problem_dict(p)


@router.get("/{problem_id}")
def get_problem(
    problem_id: str,
    db: Session = Depends(get_db),
    _: User = Depends(require_judge),
) -> dict:
    p = db.get(Problem, problem_id)
    if not p:
        raise HTTPException(status_code=404, detail="Problem not found")
    return _problem_dict(p)


@router.patch("/{problem_id}")
def update_problem(
    problem_id: str,
    payload: ProblemUpdate,
    request: Request,
    db: Session = Depends(get_db),
    judge: User = Depends(require_judge),
) -> dict:
    p = db.get(Problem, problem_id)
    if not p:
        raise HTTPException(status_code=404, detail="Problem not found")

    updates = payload.model_dump(exclude_none=True, exclude={"test_cases"})
    exec_w = updates.get("execution_weight_pct", p.execution_weight_pct)
    ai_w = updates.get("ai_weight_pct", p.ai_weight_pct)
    if exec_w + ai_w != 100:
        raise HTTPException(status_code=400, detail="execution_weight_pct + ai_weight_pct must equal 100")

    needs_reverify = any(
        k in updates
        for k in [
            "reference_solution_lang",
            "reference_solution_code",
            "output_mode",
            "float_tolerance",
            "time_limit_ms",
            "memory_limit_mb",
        ]
    )

    for k, v in updates.items():
        setattr(p, k, v)

    if payload.test_cases is not None:
        db.query(TestCase).filter(TestCase.problem_id == p.id).delete()
        for idx, tc in enumerate(payload.test_cases):
            db.add(
                TestCase(
                    problem_id=p.id,
                    order_index=idx,
                    is_public=tc.is_public,
                    stdin_text=tc.stdin_text,
                    expected_output=tc.expected_output,
                    weight=tc.weight,
                    notes=tc.notes,
                )
            )
        needs_reverify = True

    if needs_reverify:
        p.reference_verified = False

    db.commit()
    db.refresh(p)
    record_audit(db, "problem_updated", "problem", p.id, actor=judge, ip_address=client_ip(request))
    return _problem_dict(p)


@router.delete("/{problem_id}")
def delete_problem(
    problem_id: str,
    request: Request,
    db: Session = Depends(get_db),
    judge: User = Depends(require_judge),
) -> dict:
    p = db.get(Problem, problem_id)
    if not p:
        raise HTTPException(status_code=404, detail="Problem not found")
    db.delete(p)
    db.commit()
    record_audit(db, "problem_deleted", "problem", problem_id, actor=judge, ip_address=client_ip(request))
    return {"ok": True}


@router.post("/{problem_id}/verify-reference")
def verify_reference_solution(
    problem_id: str,
    db: Session = Depends(get_db),
    judge: User = Depends(require_judge),
) -> dict:
    p = db.get(Problem, problem_id)
    if not p:
        raise HTTPException(status_code=404, detail="Problem not found")
    if not p.reference_solution_lang or not p.reference_solution_code:
        raise HTTPException(status_code=400, detail="Reference solution language and code are required")
    if not p.test_cases:
        raise HTTPException(status_code=400, detail="Add test cases before verifying reference solution")

    batch = execute_batch(
        language=p.reference_solution_lang,
        source_code=p.reference_solution_code,
        test_cases=[{"test_case_id": tc.id, "stdin": tc.stdin_text} for tc in p.test_cases],
        time_limit_ms=p.time_limit_ms,
        memory_limit_mb=p.memory_limit_mb,
        output_limit_bytes=p.output_limit_bytes,
        stop_on_first_fail=False,
    )
    if not batch.get("compiled", True):
        p.reference_verified = False
        db.commit()
        return {"verified": False, "compile_error": batch.get("compile_error", ""), "results": []}

    by_id = {r["test_case_id"]: r for r in batch.get("results", [])}
    case_reports = []
    all_passed = True
    for tc in p.test_cases:
        rr = by_id.get(tc.id, {"status": "IE", "stdout": "", "stderr": "", "time_ms": 0, "memory_kb": 0})
        verdict = map_test_case_verdict(
            rr["status"],
            tc.expected_output,
            rr.get("stdout", ""),
            output_mode=p.output_mode,
            float_tolerance=p.float_tolerance,
        )
        if verdict != "Accepted":
            all_passed = False
        case_reports.append(
            {
                "test_case_id": tc.id,
                "is_public": tc.is_public,
                "verdict": verdict,
                "expected": tc.expected_output,
                "actual": rr.get("stdout", ""),
                "time_ms": rr.get("time_ms", 0),
                "memory_kb": rr.get("memory_kb", 0),
            }
        )

    p.reference_verified = all_passed
    db.commit()
    return {"verified": all_passed, "results": case_reports}


@router.post("/{problem_id}/publish")
def publish_problem(
    problem_id: str,
    request: Request,
    db: Session = Depends(get_db),
    judge: User = Depends(require_judge),
) -> dict:
    p = db.get(Problem, problem_id)
    if not p:
        raise HTTPException(status_code=404, detail="Problem not found")

    pub_cnt = sum(1 for tc in p.test_cases if tc.is_public)
    hid_cnt = sum(1 for tc in p.test_cases if not tc.is_public)
    if pub_cnt < 2:
        raise HTTPException(status_code=400, detail="Problem must have at least 2 public test cases before publishing")
    if hid_cnt < 8:
        raise HTTPException(status_code=400, detail="Problem must have at least 8 hidden test cases before publishing")
    if not p.reference_verified:
        raise HTTPException(status_code=400, detail="Reference solution must pass all test cases before publishing")

    p.status = "published"
    db.commit()
    record_audit(db, "problem_published", "problem", p.id, actor=judge, ip_address=client_ip(request))
    return _problem_dict(p)


@router.post("/{problem_id}/archive")
def archive_problem(
    problem_id: str,
    request: Request,
    db: Session = Depends(get_db),
    judge: User = Depends(require_judge),
) -> dict:
    p = db.get(Problem, problem_id)
    if not p:
        raise HTTPException(status_code=404, detail="Problem not found")
    p.status = "archived"
    db.commit()
    record_audit(db, "problem_archived", "problem", p.id, actor=judge, ip_address=client_ip(request))
    return {"ok": True, "status": p.status}


@router.post("/{problem_id}/test-cases/bulk-upload")
async def bulk_upload_test_cases(
    problem_id: str,
    replace: bool = False,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    _: User = Depends(require_judge),
) -> dict:
    p = db.get(Problem, problem_id)
    if not p:
        raise HTTPException(status_code=404, detail="Problem not found")

    content = await file.read()
    filename = (file.filename or "").lower()
    parsed_cases: list[dict] = []

    if filename.endswith(".json"):
        data = json.loads(content.decode("utf-8"))
        items = data if isinstance(data, list) else data.get("test_cases", [])
        for it in items:
            parsed_cases.append(
                {
                    "is_public": bool(it.get("is_public", False)),
                    "stdin_text": str(it.get("stdin_text", it.get("stdin", ""))),
                    "expected_output": str(it.get("expected_output", it.get("expected", ""))),
                    "weight": float(it.get("weight", 1.0)),
                    "notes": str(it.get("notes", "")),
                }
            )
    elif filename.endswith(".csv"):
        reader = csv.DictReader(io.StringIO(content.decode("utf-8", errors="replace")))
        for row in reader:
            pub_raw = str(row.get("is_public", "false")).strip().lower()
            parsed_cases.append(
                {
                    "is_public": pub_raw in ("1", "true", "yes", "public"),
                    "stdin_text": row.get("stdin_text") or row.get("stdin") or "",
                    "expected_output": row.get("expected_output") or row.get("expected") or "",
                    "weight": float(row.get("weight") or 1.0),
                    "notes": row.get("notes") or "",
                }
            )
    elif filename.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            names = zf.namelist()
            inputs: dict[str, tuple[bool, str]] = {}
            outputs: dict[str, str] = {}
            for n in names:
                if n.endswith("/"):
                    continue
                low = n.lower()
                is_pub = "public" in low or "sample" in low
                m_in = re.search(r"in(?:put)?[_-]?(\d+)\.txt$", low)
                m_out = re.search(r"(?:out|expected)(?:put)?[_-]?(\d+)\.txt$", low)
                raw_txt = zf.read(n).decode("utf-8", errors="replace")
                if m_in:
                    key = f"{'pub' if is_pub else 'hid'}_{m_in.group(1)}"
                    inputs[key] = (is_pub, raw_txt)
                elif m_out:
                    key = f"{'pub' if is_pub else 'hid'}_{m_out.group(1)}"
                    outputs[key] = raw_txt
            for key in sorted(inputs.keys()):
                if key in outputs:
                    is_pub, stdin_txt = inputs[key]
                    parsed_cases.append(
                        {
                            "is_public": is_pub,
                            "stdin_text": stdin_txt,
                            "expected_output": outputs[key],
                            "weight": 1.0,
                            "notes": key,
                        }
                    )
    else:
        raise HTTPException(status_code=400, detail="Supported formats: .zip, .json, .csv")

    if not parsed_cases:
        raise HTTPException(status_code=400, detail="No valid test cases found in uploaded file")

    if replace:
        db.query(TestCase).filter(TestCase.problem_id == p.id).delete()
        start_idx = 0
    else:
        start_idx = len(p.test_cases)

    for offset, tc in enumerate(parsed_cases):
        db.add(
            TestCase(
                problem_id=p.id,
                order_index=start_idx + offset,
                is_public=tc["is_public"],
                stdin_text=tc["stdin_text"],
                expected_output=tc["expected_output"],
                weight=tc["weight"],
                notes=tc["notes"],
            )
        )
    p.reference_verified = False
    db.commit()
    db.refresh(p)
    return {"added": len(parsed_cases), "problem": _problem_dict(p)}


@router.post("/{problem_id}/ai-suggest-tests")
def ai_suggest_test_cases(
    problem_id: str,
    payload: SuggestEdgeCasesRequest,
    db: Session = Depends(get_db),
    _: User = Depends(require_judge),
) -> dict:
    p = db.get(Problem, problem_id)
    if not p:
        raise HTTPException(status_code=404, detail="Problem not found")
    if not p.reference_solution_lang or not p.reference_solution_code:
        raise HTTPException(
            status_code=400,
            detail="A reference solution is required so expected outputs are generated deterministically",
        )

    proposals = propose_edge_cases_with_ai(
        problem_title=p.title,
        statement_md=p.statement_md,
        input_format=p.input_format,
        constraints_md=p.constraints_md,
        existing_inputs=[tc.stdin_text for tc in p.test_cases[:3]],
        count=payload.count,
    )
    if not proposals:
        return {"proposals": []}

    batch = execute_batch(
        language=p.reference_solution_lang,
        source_code=p.reference_solution_code,
        test_cases=[{"test_case_id": str(i), "stdin": c["stdin"]} for i, c in enumerate(proposals)],
        time_limit_ms=p.time_limit_ms,
        memory_limit_mb=p.memory_limit_mb,
        output_limit_bytes=p.output_limit_bytes,
    )
    if not batch.get("compiled", True):
        raise HTTPException(status_code=400, detail=f"Reference solution failed to compile: {batch.get('compile_error')}")

    by_id = {r["test_case_id"]: r for r in batch.get("results", [])}
    enriched = []
    for i, prop in enumerate(proposals):
        rr = by_id.get(str(i), {})
        if rr.get("status") == "OK":
            enriched.append(
                {
                    "is_public": False,
                    "stdin_text": prop["stdin"],
                    "expected_output": rr.get("stdout", ""),
                    "weight": 1.0,
                    "notes": prop.get("notes", "AI-proposed edge case"),
                    "reference_status": "OK",
                }
            )
    return {"proposals": enriched}


@router.post("/{problem_id}/approve-suggested-tests")
def approve_suggested_tests(
    problem_id: str,
    payload: ApproveSuggestedTestsRequest,
    db: Session = Depends(get_db),
    _: User = Depends(require_judge),
) -> dict:
    p = db.get(Problem, problem_id)
    if not p:
        raise HTTPException(status_code=404, detail="Problem not found")

    start_idx = len(p.test_cases)
    for offset, tc in enumerate(payload.cases):
        db.add(
            TestCase(
                problem_id=p.id,
                order_index=start_idx + offset,
                is_public=tc.is_public,
                stdin_text=tc.stdin_text,
                expected_output=tc.expected_output,
                weight=tc.weight,
                notes=tc.notes or "Approved AI edge case",
            )
        )
    db.commit()
    db.refresh(p)
    return {"added": len(payload.cases), "problem": _problem_dict(p)}
