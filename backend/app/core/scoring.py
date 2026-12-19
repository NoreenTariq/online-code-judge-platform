from dataclasses import dataclass


@dataclass
class CaseOutcome:
    verdict: str
    weight: float


def compute_execution_score(
    outcomes: list[CaseOutcome],
    max_marks: float,
    scoring_mode: str = "partial",
) -> float:
    if not outcomes or max_marks <= 0:
        return 0.0
    total_weight = sum(max(0.0, o.weight) for o in outcomes)
    if total_weight <= 0:
        return 0.0

    if scoring_mode == "all_or_nothing":
        if all(o.verdict == "Accepted" for o in outcomes):
            return round(max_marks, 2)
        return 0.0

    # Partial scoring weighted per test case
    earned_weight = sum(max(0.0, o.weight) for o in outcomes if o.verdict == "Accepted")
    return round(max_marks * (earned_weight / total_weight), 2)


def combine_scores(
    execution_score: float,
    max_marks: float,
    ai_score_0_100: float | None,
    execution_weight_pct: int,
    ai_weight_pct: int,
    ai_available: bool,
) -> float:
    """Combine execution score (0..max_marks) and AI score (0..100 scaled to max_marks)."""
    if ai_weight_pct <= 0 or not ai_available or ai_score_0_100 is None:
        return round(execution_score, 2)

    total_pct = execution_weight_pct + ai_weight_pct
    if total_pct <= 0:
        return round(execution_score, 2)

    exec_w = execution_weight_pct / total_pct
    ai_w = ai_weight_pct / total_pct
    ai_scaled = max(0.0, min(100.0, ai_score_0_100)) / 100.0 * max_marks
    return round(execution_score * exec_w + ai_scaled * ai_w, 2)


def detect_disagreement(
    execution_score: float,
    max_marks: float,
    overall_verdict: str,
    ai_assessment: str | None,
    ai_score_0_100: float | None,
    ai_flags: list[str] | None,
) -> tuple[bool, str | None]:
    reasons: list[str] = []
    flags = ai_flags or []
    suspicious_flags = {
        "hardcoded_output",
        "ignored_constraints",
        "cheating_suspected",
        "prompt_injection_detected",
        "inefficient_code",
    }
    matched_flags = [f for f in flags if f in suspicious_flags]
    if matched_flags:
        reasons.append(f"AI flagged: {', '.join(matched_flags)}")

    if max_marks > 0 and ai_score_0_100 is not None and ai_assessment and ai_assessment != "unavailable":
        exec_pct = (execution_score / max_marks) * 100.0
        if overall_verdict == "Accepted" and (ai_assessment == "likely_incorrect" or ai_score_0_100 < 50.0):
            reasons.append(f"Passed all tests ({exec_pct:.0f}%) but AI assessed '{ai_assessment}' ({ai_score_0_100:.0f}%)")
        elif exec_pct < 30.0 and (ai_assessment == "likely_correct" or ai_score_0_100 >= 75.0):
            reasons.append(f"Low test pass score ({exec_pct:.0f}%) but AI assessed '{ai_assessment}' ({ai_score_0_100:.0f}%)")
        elif abs(exec_pct - ai_score_0_100) >= 40.0:
            reasons.append(f"Large gap between execution ({exec_pct:.0f}%) and AI score ({ai_score_0_100:.0f}%)")

    if reasons:
        return True, "; ".join(reasons)
    return False, None


def select_problem_score(
    submissions: list[dict],
    attempt_selection: str = "best",
    wrong_attempt_penalty: float = 0.0,
) -> float:
    """Select final problem score across attempts with optional penalty per wrong attempt."""
    if not submissions:
        return 0.0

    # Sort chronologically
    ordered = sorted(submissions, key=lambda s: s["created_at"])

    if attempt_selection == "last":
        chosen = ordered[-1]
        base = chosen["override_score"] if chosen.get("override_score") is not None else chosen["final_score"]
        wrong_count = sum(1 for s in ordered[:-1] if s.get("verdict") != "Accepted")
        return round(max(0.0, base - wrong_count * wrong_attempt_penalty), 2)

    # Best attempt (consider override_score first)
    def effective(s: dict) -> float:
        return s["override_score"] if s.get("override_score") is not None else s["final_score"]

    best_idx = max(range(len(ordered)), key=lambda i: effective(ordered[i]))
    base = effective(ordered[best_idx])
    wrong_before_best = sum(1 for s in ordered[:best_idx] if s.get("verdict") != "Accepted")
    return round(max(0.0, base - wrong_before_best * wrong_attempt_penalty), 2)
