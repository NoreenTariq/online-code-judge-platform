from datetime import datetime
import re
from typing import Annotated, Literal
from pydantic import AfterValidator, BaseModel, Field

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


def _validate_flexible_email(v: str) -> str:
    cleaned = v.strip().lower()
    if not _EMAIL_RE.fullmatch(cleaned):
        raise ValueError("Invalid email address format")
    return cleaned


EmailStr = Annotated[str, AfterValidator(_validate_flexible_email)]


class RegisterRequest(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class TokenActionRequest(BaseModel):
    token: str = Field(min_length=10, max_length=256)


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=10, max_length=256)
    new_password: str = Field(min_length=8, max_length=128)


class UserOut(BaseModel):
    id: str
    email: str
    name: str
    role: str
    is_active: bool
    is_verified: bool
    created_at: datetime


class AdminCreateUserRequest(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    email: EmailStr
    role: Literal["teacher", "student", "admin"] = "student"
    password: str | None = Field(default=None, min_length=8, max_length=128)
    is_verified: bool = True


class AdminUpdateUserRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=150)
    role: Literal["teacher", "student", "admin"] | None = None
    is_active: bool | None = None
    is_verified: bool | None = None
    password: str | None = Field(default=None, min_length=8, max_length=128)


class PlatformSettingsUpdate(BaseModel):
    enabled_languages: list[Literal["python", "cpp", "c", "java", "javascript"]] | None = None
    default_time_limit_ms: int | None = Field(default=None, ge=200, le=30000)
    max_time_limit_ms: int | None = Field(default=None, ge=500, le=60000)
    default_memory_limit_mb: int | None = Field(default=None, ge=32, le=2048)
    max_memory_limit_mb: int | None = Field(default=None, ge=64, le=2048)
    ai_judge_enabled: bool | None = None
    rate_limit_runs_per_min: int | None = Field(default=None, ge=1, le=200)
    rate_limit_submits_per_min: int | None = Field(default=None, ge=1, le=100)


class TestCaseIn(BaseModel):
    is_public: bool = False
    stdin_text: str = ""
    expected_output: str = ""
    weight: float = Field(default=1.0, gt=0.0, le=1000.0)
    notes: str = ""


class ProblemCreate(BaseModel):
    title: str = Field(min_length=3, max_length=255)
    statement_md: str = Field(min_length=10)
    input_format: str = ""
    output_format: str = ""
    constraints_md: str = ""
    marking_notes: str = ""
    difficulty: Literal["easy", "medium", "hard"] = "medium"
    tags: list[str] = Field(default_factory=list)
    time_limit_ms: int = Field(default=2000, ge=200, le=30000)
    memory_limit_mb: int = Field(default=256, ge=32, le=2048)
    output_limit_bytes: int = Field(default=65536, ge=1024, le=4194304)
    marks: float = Field(default=100.0, gt=0.0, le=10000.0)
    starter_code: dict[str, str] = Field(default_factory=dict)
    reference_solution_lang: Literal["python", "cpp", "c", "java", "javascript"] | None = None
    reference_solution_code: str | None = None
    output_mode: Literal["exact", "ignore_trailing_whitespace", "token_by_token", "float_tolerance"] = "ignore_trailing_whitespace"
    float_tolerance: float = Field(default=1e-6, gt=0.0, le=1.0)
    stop_on_first_fail: bool = False
    execution_weight_pct: int = Field(default=80, ge=0, le=100)
    ai_weight_pct: int = Field(default=20, ge=0, le=100)
    is_bank_reusable: bool = True
    test_cases: list[TestCaseIn] = Field(default_factory=list)


class ProblemUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=255)
    statement_md: str | None = None
    input_format: str | None = None
    output_format: str | None = None
    constraints_md: str | None = None
    marking_notes: str | None = None
    difficulty: Literal["easy", "medium", "hard"] | None = None
    tags: list[str] | None = None
    time_limit_ms: int | None = Field(default=None, ge=200, le=30000)
    memory_limit_mb: int | None = Field(default=None, ge=32, le=2048)
    output_limit_bytes: int | None = Field(default=None, ge=1024, le=4194304)
    marks: float | None = Field(default=None, gt=0.0, le=10000.0)
    starter_code: dict[str, str] | None = None
    reference_solution_lang: Literal["python", "cpp", "c", "java", "javascript"] | None = None
    reference_solution_code: str | None = None
    output_mode: Literal["exact", "ignore_trailing_whitespace", "token_by_token", "float_tolerance"] | None = None
    float_tolerance: float | None = Field(default=None, gt=0.0, le=1.0)
    stop_on_first_fail: bool | None = None
    execution_weight_pct: int | None = Field(default=None, ge=0, le=100)
    ai_weight_pct: int | None = Field(default=None, ge=0, le=100)
    is_bank_reusable: bool | None = None
    test_cases: list[TestCaseIn] | None = None


class SuggestEdgeCasesRequest(BaseModel):
    count: int = Field(default=3, ge=1, le=10)


class ApproveSuggestedTestsRequest(BaseModel):
    cases: list[TestCaseIn]


class TestProblemItem(BaseModel):
    problem_id: str
    order_index: int = 0
    max_marks: float | None = None


class TestCreate(BaseModel):
    title: str = Field(min_length=3, max_length=255)
    description: str = ""
    start_time: datetime
    end_time: datetime
    duration_minutes: int = Field(ge=5, le=1440)
    allowed_languages: list[Literal["python", "cpp", "c", "java", "javascript"]] = Field(
        default_factory=lambda: ["python", "cpp", "c", "java", "javascript"]
    )
    submission_limit: int = Field(default=10, ge=0, le=1000)
    scoring_mode: Literal["partial", "all_or_nothing"] = "partial"
    attempt_selection: Literal["best", "last"] = "best"
    wrong_attempt_penalty: float = Field(default=0.0, ge=0.0, le=100.0)
    access_code: str | None = Field(default=None, min_length=4, max_length=32)
    access_password: str | None = None
    leaderboard_enabled: bool = True
    problems: list[TestProblemItem] = Field(min_length=1)
    assigned_student_emails: list[EmailStr] = Field(default_factory=list)


class TestUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    start_time: datetime | None = None
    end_time: datetime | None = None
    duration_minutes: int | None = Field(default=None, ge=5, le=1440)
    allowed_languages: list[Literal["python", "cpp", "c", "java", "javascript"]] | None = None
    submission_limit: int | None = Field(default=None, ge=0, le=1000)
    scoring_mode: Literal["partial", "all_or_nothing"] | None = None
    attempt_selection: Literal["best", "last"] | None = None
    wrong_attempt_penalty: float | None = Field(default=None, ge=0.0, le=100.0)
    leaderboard_enabled: bool | None = None
    problems: list[TestProblemItem] | None = None


class JoinTestRequest(BaseModel):
    access_code: str = Field(min_length=3, max_length=32)
    password: str | None = None


class DraftSaveRequest(BaseModel):
    problem_id: str
    language: Literal["python", "cpp", "c", "java", "javascript"]
    code: str


class IntegrityEventRequest(BaseModel):
    event_type: Literal["tab_switch", "focus_loss", "paste", "fullscreen_exit"]
    details: str = ""


class RunCodeRequest(BaseModel):
    test_id: str
    problem_id: str
    language: Literal["python", "cpp", "c", "java", "javascript"]
    code: str
    custom_input: str | None = None


class SubmitCodeRequest(BaseModel):
    test_id: str
    problem_id: str
    language: Literal["python", "cpp", "c", "java", "javascript"]
    code: str


class OverrideGradeRequest(BaseModel):
    override_score: float | None = Field(default=None, ge=0.0, le=10000.0)
    override_reason: str | None = None
    teacher_feedback: str | None = None
