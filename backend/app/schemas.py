from pydantic import BaseModel, Field

# EmailStr needs the email-validator package; fall back to plain str validation
# done in the API layer if it is unavailable. We keep a simple pattern instead:
from pydantic import field_validator
import re

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class RegisterIn(BaseModel):
    email: str
    name: str = Field(min_length=1, max_length=120)
    # Length/strength is enforced by the password policy in the route so a
    # violation returns 400 with a plain message (Build 6), not a 422.
    password: str = Field(min_length=1, max_length=128)
    role: str = "qa"

    @field_validator("email")
    @classmethod
    def email_ok(cls, v: str) -> str:
        if not EMAIL_RE.match(v):
            raise ValueError("invalid email")
        return v.lower()


class LoginIn(BaseModel):
    email: str
    password: str


class ProjectIn(BaseModel):
    key: str = Field(min_length=2, max_length=10, pattern=r"^[A-Z0-9]+$")
    name: str = Field(min_length=1, max_length=200)
    description: str = ""
    github_repo: str = Field(default="", max_length=200)  # "owner/repo", not a secret


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    github_repo: str | None = Field(default=None, max_length=200)


class SprintIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    goal: str = ""


class StoryIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    description: str = ""
    acceptance_criteria: str = ""
    priority: str = "medium"
    points: int = Field(default=0, ge=0, le=100)
    sprint_id: int | None = None


class StoryUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    acceptance_criteria: str | None = None
    priority: str | None = None
    points: int | None = None
    status: str | None = None
    sprint_id: int | None = None


class CaseIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    preconditions: str = ""
    steps: str = ""
    expected_results: str = ""
    test_data: str = ""
    priority: str = "medium"


class CaseUpdate(BaseModel):
    title: str | None = None
    preconditions: str | None = None
    steps: str | None = None
    expected_results: str | None = None
    test_data: str | None = None
    priority: str | None = None
    review_status: str | None = None  # accepted | rejected | pending


class RunIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class ResultIn(BaseModel):
    test_case_id: int
    status: str  # pass|fail|blocked|not_run
    notes: str = ""


class AmbiguityUpdateIn(BaseModel):
    action: str  # answer | dismiss
    answer: str = Field(default="", max_length=2000)  # clarification note (required for "answer")

    @field_validator("action")
    @classmethod
    def action_ok(cls, v: str) -> str:
        if v not in ("answer", "dismiss"):
            raise ValueError("action must be 'answer' or 'dismiss'")
        return v


class LeakIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    severity: str = "medium"  # critical|high|medium|low
    escape_phase: str  # requirements|design|dev|test
    root_cause: str = Field(default="", max_length=2000)
    story_id: int | None = None
    sprint_id: int | None = None

    @field_validator("severity")
    @classmethod
    def severity_ok(cls, v: str) -> str:
        if v not in ("critical", "high", "medium", "low"):
            raise ValueError("invalid severity")
        return v

    @field_validator("escape_phase")
    @classmethod
    def phase_ok(cls, v: str) -> str:
        if v not in ("requirements", "design", "dev", "test"):
            raise ValueError("invalid escape_phase")
        return v


class ProvidersUpdateIn(BaseModel):
    """Settings save for AI providers. In `keys`, a string sets a key, an
    explicit null clears it, and an empty string (or a missing provider)
    leaves the stored key unchanged."""
    keys: dict[str, str | None] = {}
    models: dict[str, str] = {}
    chain: list[str] | None = None


class ProviderTestIn(BaseModel):
    provider: str
    api_key: str | None = None  # falls back to the stored key when omitted
    model: str | None = None     # falls back to the provider's model


class IntegrationsUpdateIn(BaseModel):
    """Settings save for integration credentials. Same semantics as the AI
    provider keys: a string sets, an explicit null clears, an empty string
    (or a missing field) leaves the stored secret unchanged. team_id is
    not a secret, so any provided string sets it ("" clears it)."""
    github_token: str | None = None
    linear_api_key: str | None = None
    team_id: str | None = None


class IntegrationTestIn(BaseModel):
    secret: str | None = None  # typed value; falls back to the stored one


# ---------- Build 5: team management + story comments ----------

TEAM_ROLES = ("admin", "qa_lead", "qa", "viewer")


class UserCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: str
    password: str = Field(min_length=1, max_length=128)  # temporary; policy enforced in the route (400, Build 6)
    role: str = "qa"

    @field_validator("email")
    @classmethod
    def email_ok(cls, v: str) -> str:
        if not EMAIL_RE.match(v):
            raise ValueError("invalid email")
        return v.lower()

    @field_validator("role")
    @classmethod
    def role_ok(cls, v: str) -> str:
        if v not in TEAM_ROLES:
            raise ValueError("invalid role")
        return v


class UserUpdateIn(BaseModel):
    role: str | None = None
    is_active: bool | None = None

    @field_validator("role")
    @classmethod
    def role_ok(cls, v: str | None) -> str | None:
        if v is not None and v not in TEAM_ROLES:
            raise ValueError("invalid role")
        return v


class CommentIn(BaseModel):
    body: str = Field(min_length=1, max_length=4000)
