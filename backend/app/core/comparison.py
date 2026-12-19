import math

VERDICT_ACCEPTED = "Accepted"
VERDICT_WRONG_ANSWER = "Wrong Answer"
VERDICT_COMPILATION_ERROR = "Compilation Error"
VERDICT_RUNTIME_ERROR = "Runtime Error"
VERDICT_TLE = "Time Limit Exceeded"
VERDICT_MLE = "Memory Limit Exceeded"
VERDICT_OLE = "Output Limit Exceeded"
VERDICT_INTERNAL_ERROR = "Internal Error"

RUNNER_STATUS_MAP = {
    "TLE": VERDICT_TLE,
    "MLE": VERDICT_MLE,
    "OLE": VERDICT_OLE,
    "RE": VERDICT_RUNTIME_ERROR,
    "CE": VERDICT_COMPILATION_ERROR,
    "IE": VERDICT_INTERNAL_ERROR,
}


def normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def compare_outputs(
    expected: str,
    actual: str,
    mode: str = "ignore_trailing_whitespace",
    float_tolerance: float = 1e-6,
) -> bool:
    exp = normalize_newlines(expected)
    act = normalize_newlines(actual)

    if mode == "exact":
        return exp == act

    if mode == "ignore_trailing_whitespace":
        exp_lines = [line.rstrip() for line in exp.split("\n")]
        act_lines = [line.rstrip() for line in act.split("\n")]
        while exp_lines and exp_lines[-1] == "":
            exp_lines.pop()
        while act_lines and act_lines[-1] == "":
            act_lines.pop()
        return exp_lines == act_lines

    if mode == "token_by_token":
        return exp.split() == act.split()

    if mode == "float_tolerance":
        exp_tokens = exp.split()
        act_tokens = act.split()
        if len(exp_tokens) != len(act_tokens):
            return False
        for et, at in zip(exp_tokens, act_tokens):
            try:
                ef = float(et)
                af = float(at)
                if math.isnan(ef) or math.isnan(af):
                    return False
                if math.isinf(ef) or math.isinf(af):
                    if ef != af:
                        return False
                    continue
                if abs(ef - af) > float_tolerance * max(1.0, abs(ef)):
                    return False
            except ValueError:
                if et != at:
                    return False
        return True

    raise ValueError(f"Unknown output comparison mode: {mode}")


def map_test_case_verdict(
    runner_status: str,
    expected_output: str,
    actual_output: str,
    output_mode: str = "ignore_trailing_whitespace",
    float_tolerance: float = 1e-6,
) -> str:
    if runner_status != "OK":
        return RUNNER_STATUS_MAP.get(runner_status, VERDICT_INTERNAL_ERROR)
    matched = compare_outputs(
        expected=expected_output,
        actual=actual_output,
        mode=output_mode,
        float_tolerance=float_tolerance,
    )
    return VERDICT_ACCEPTED if matched else VERDICT_WRONG_ANSWER


def aggregate_submission_verdict(verdicts: list[str]) -> str:
    if not verdicts:
        return VERDICT_INTERNAL_ERROR
    if all(v == VERDICT_ACCEPTED for v in verdicts):
        return VERDICT_ACCEPTED
    priority = [
        VERDICT_INTERNAL_ERROR,
        VERDICT_COMPILATION_ERROR,
        VERDICT_MLE,
        VERDICT_OLE,
        VERDICT_TLE,
        VERDICT_RUNTIME_ERROR,
        VERDICT_WRONG_ANSWER,
    ]
    for p in priority:
        if p in verdicts:
            return p
    return VERDICT_WRONG_ANSWER
