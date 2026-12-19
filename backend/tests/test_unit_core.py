from datetime import datetime, timedelta, timezone
import pytest

from app.config import Settings
from app.core.comparison import (
    VERDICT_ACCEPTED,
    VERDICT_COMPILATION_ERROR,
    VERDICT_INTERNAL_ERROR,
    VERDICT_MLE,
    VERDICT_OLE,
    VERDICT_RUNTIME_ERROR,
    VERDICT_TLE,
    VERDICT_WRONG_ANSWER,
    aggregate_submission_verdict,
    compare_outputs,
    map_test_case_verdict,
)
from app.core.scoring import (
    CaseOutcome,
    combine_scores,
    compute_execution_score,
    detect_disagreement,
    select_problem_score,
)
from app.core.security import hash_password, verify_password
from app.core.timer import compute_effective_end_time, is_time_expired, remaining_seconds


def test_comparison_modes():
    assert compare_outputs("hello\n", "hello\n", mode="exact")
    assert not compare_outputs("hello\n", "hello \n", mode="exact")

    assert compare_outputs("1 2\n3 4\n", "1 2  \r\n3 4\t\n\n", mode="ignore_trailing_whitespace")
    assert not compare_outputs("1 2\n", "1  2\n", mode="ignore_trailing_whitespace")

    assert compare_outputs("1   2\n\n3", "1 2 3", mode="token_by_token")
    assert not compare_outputs("1 2", "1 3", mode="token_by_token")

    assert compare_outputs("3.1415926", "3.1415929", mode="float_tolerance", float_tolerance=1e-6)
    assert not compare_outputs("3.14", "3.15", mode="float_tolerance", float_tolerance=1e-6)
    assert not compare_outputs("1.0", "nan", mode="float_tolerance")
    assert compare_outputs("inf ok", "inf ok", mode="float_tolerance")
    assert not compare_outputs("inf", "-inf", mode="float_tolerance")


def test_verdict_mapping_and_aggregation():
    assert map_test_case_verdict("OK", "42\n", "42\n") == VERDICT_ACCEPTED
    assert map_test_case_verdict("OK", "42\n", "43\n") == VERDICT_WRONG_ANSWER
    assert map_test_case_verdict("TLE", "42", "") == VERDICT_TLE
    assert map_test_case_verdict("MLE", "42", "") == VERDICT_MLE
    assert map_test_case_verdict("OLE", "42", "") == VERDICT_OLE
    assert map_test_case_verdict("RE", "42", "") == VERDICT_RUNTIME_ERROR
    assert map_test_case_verdict("CE", "42", "") == VERDICT_COMPILATION_ERROR
    assert map_test_case_verdict("IE", "42", "") == VERDICT_INTERNAL_ERROR

    assert aggregate_submission_verdict([VERDICT_ACCEPTED, VERDICT_ACCEPTED]) == VERDICT_ACCEPTED
    assert aggregate_submission_verdict([VERDICT_ACCEPTED, VERDICT_WRONG_ANSWER, VERDICT_TLE]) == VERDICT_TLE
    assert aggregate_submission_verdict([]) == VERDICT_INTERNAL_ERROR


def test_scoring_and_disagreement():
    outcomes = [CaseOutcome("Accepted", 1.0), CaseOutcome("Accepted", 3.0), CaseOutcome("Wrong Answer", 1.0)]
    assert compute_execution_score(outcomes, 100.0, "partial") == 80.0
    assert compute_execution_score(outcomes, 100.0, "all_or_nothing") == 0.0
    assert compute_execution_score([CaseOutcome("Accepted", 1.0)], 100.0, "all_or_nothing") == 100.0

    # 80/20 weighting vs 100/0 AI off vs AI unavailable fallback
    assert combine_scores(80.0, 100.0, 90.0, 80, 20, True) == 82.0
    assert combine_scores(80.0, 100.0, 10.0, 100, 0, True) == 80.0
    assert combine_scores(80.0, 100.0, 90.0, 80, 20, False) == 80.0

    flagged, reason = detect_disagreement(100.0, 100.0, "Accepted", "likely_incorrect", 20.0, ["hardcoded_output"])
    assert flagged and reason and "hardcoded_output" in reason

    flagged2, _ = detect_disagreement(100.0, 100.0, "Accepted", "likely_correct", 95.0, [])
    assert not flagged2


def test_attempt_selection_and_penalty():
    t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    subs = [
        {"created_at": t0, "verdict": "Wrong Answer", "final_score": 40.0, "override_score": None},
        {"created_at": t0 + timedelta(minutes=1), "verdict": "Accepted", "final_score": 95.0, "override_score": None},
        {"created_at": t0 + timedelta(minutes=2), "verdict": "Wrong Answer", "final_score": 20.0, "override_score": None},
    ]
    assert select_problem_score(subs, "best", 5.0) == 90.0
    assert select_problem_score(subs, "last", 5.0) == 15.0


def test_timer_logic():
    start = datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc)
    test_end = datetime(2026, 1, 1, 10, 45, tzinfo=timezone.utc)
    eff = compute_effective_end_time(start, 60, test_end)
    assert eff == test_end
    assert remaining_seconds(eff, now=datetime(2026, 1, 1, 10, 40, tzinfo=timezone.utc)) == 300
    assert is_time_expired(eff, now=datetime(2026, 1, 1, 10, 45, tzinfo=timezone.utc))


def test_password_hashing_and_prod_safety():
    h = hash_password("StrongSecret99!")
    assert verify_password("StrongSecret99!", h)
    assert not verify_password("wrong", h)

    prod_bad = Settings(APP_ENV="production", SECRET_KEY="short", ADMIN_PASSWORD="AdminChangeMe123!")
    with pytest.raises(RuntimeError):
        prod_bad.validate_production_safety()
