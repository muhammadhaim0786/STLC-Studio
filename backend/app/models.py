"""Data model: Project -> Sprint -> Story -> TestCase -> TestRun/Result,
plus the traceability chain and release gate built on top of it (PRD Sec. 11).
"""
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow():
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(30), default="qa")  # admin|qa_lead|qa|dev|viewer
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(10), unique=True, index=True)  # e.g. DEMO
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    github_repo: Mapped[str] = mapped_column(String(200), default="")  # "owner/repo" for GitHub import + PR linking (not a secret)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    stories: Mapped[list["Story"]] = relationship(back_populates="project")
    sprints: Mapped[list["Sprint"]] = relationship(back_populates="project")


class Sprint(Base):
    __tablename__ = "sprints"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    goal: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="planned")  # planned|active|completed
    start_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    end_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    project: Mapped[Project] = relationship(back_populates="sprints")
    stories: Mapped[list["Story"]] = relationship(back_populates="sprint")


class Story(Base):
    __tablename__ = "stories"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    sprint_id: Mapped[int | None] = mapped_column(ForeignKey("sprints.id"), nullable=True, index=True)
    ref: Mapped[str] = mapped_column(String(20), index=True)  # e.g. ST-101
    title: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text, default="")
    acceptance_criteria: Mapped[str] = mapped_column(Text, default="")  # one criterion per line
    status: Mapped[str] = mapped_column(String(20), default="todo")  # todo|in_progress|in_review|done
    priority: Mapped[str] = mapped_column(String(20), default="medium")  # critical|high|medium|low
    points: Mapped[int] = mapped_column(Integer, default=0)
    # Import provenance (Build 4): set when the story came from an external
    # tracker; (project_id, external_source, external_id) is the dedup key
    # for re-imports. All three stay None for hand-written stories.
    external_source: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)  # github|linear
    external_id: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    external_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    project: Mapped[Project] = relationship(back_populates="stories")
    sprint: Mapped[Sprint | None] = relationship(back_populates="stories")
    test_cases: Mapped[list["TestCase"]] = relationship(back_populates="story")
    ambiguities: Mapped[list["AmbiguityItem"]] = relationship(back_populates="story")


class AmbiguityItem(Base):
    """An unclear or untestable acceptance criterion flagged by the STLC
    Engine during requirement analysis (PRD FR-03, hole 3). A human answers
    it with a clarification or dismisses it; the engine never resolves its
    own flags."""
    __tablename__ = "ambiguity_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    story_id: Mapped[int] = mapped_column(ForeignKey("stories.id"), index=True)
    criterion_text: Mapped[str] = mapped_column(Text)  # exact criterion line flagged
    category: Mapped[str] = mapped_column(String(30))  # missing_actor|vague_term|no_measurable_outcome|contradiction
    question: Mapped[str] = mapped_column(Text)  # the engine's clarification question
    status: Mapped[str] = mapped_column(String(20), default="open")  # open|answered|dismissed
    answer: Mapped[str] = mapped_column(Text, default="")  # human clarification note
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    resolved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    story: Mapped[Story] = relationship(back_populates="ambiguities")


class Leak(Base):
    """An escaped defect (bug leak): found in production or by a customer,
    logged with the phase where it should have been caught (PRD FR-11)."""
    __tablename__ = "leaks"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    story_id: Mapped[int | None] = mapped_column(ForeignKey("stories.id"), nullable=True, index=True)
    sprint_id: Mapped[int | None] = mapped_column(ForeignKey("sprints.id"), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(300))
    severity: Mapped[str] = mapped_column(String(20), default="medium")  # critical|high|medium|low
    escape_phase: Mapped[str] = mapped_column(String(20))  # requirements|design|dev|test
    root_cause: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TestCase(Base):
    __tablename__ = "test_cases"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    story_id: Mapped[int] = mapped_column(ForeignKey("stories.id"), index=True)
    ref: Mapped[str] = mapped_column(String(20), index=True)  # e.g. TC-101-1
    title: Mapped[str] = mapped_column(String(300))
    preconditions: Mapped[str] = mapped_column(Text, default="")
    steps: Mapped[str] = mapped_column(Text, default="")  # newline separated, exact repro steps
    expected_results: Mapped[str] = mapped_column(Text, default="")
    test_data: Mapped[str] = mapped_column(Text, default="")
    priority: Mapped[str] = mapped_column(String(20), default="medium")
    source: Mapped[str] = mapped_column(String(20), default="engine")  # engine|manual
    review_status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|accepted|rejected
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    story: Mapped[Story] = relationship(back_populates="test_cases")
    results: Mapped[list["TestResult"]] = relationship(back_populates="test_case")


class StoryComment(Base):
    """A human comment on a story (Build 5 collaboration). The author is
    shown with the comment; only the author or an admin may delete it."""
    __tablename__ = "story_comments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    story_id: Mapped[int] = mapped_column(ForeignKey("stories.id"), index=True)
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    story: Mapped[Story] = relationship()
    author: Mapped[User] = relationship()


class StoryActivity(Base):
    """One entry in a story's activity trail (Build 5). Rows are written by
    the endpoints where the events happen: story created, status changed,
    moved to a sprint, engine case generation on sprint start, and case
    review decisions. `actor_id` is None for system/engine events."""
    __tablename__ = "story_activity"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    story_id: Mapped[int] = mapped_column(ForeignKey("stories.id"), index=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    event: Mapped[str] = mapped_column(String(40))  # created|status_changed|sprint_changed|cases_generated|case_reviewed
    detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    story: Mapped[Story] = relationship()
    actor: Mapped[User | None] = relationship()


class AuditEvent(Base):
    """One entry in the admin/security audit trail (Build 6, PRD Sec. 14).
    Records WHO did WHAT to WHICH target: an API key or integration token
    was saved or cleared (never the secret value), a user was created, had
    a role change, was deactivated/reactivated, or a login lockout fired.
    `actor` is an email snapshot so the trail stays readable even for
    events whose actor is an email that never completed a login."""
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    actor: Mapped[str] = mapped_column(String(255), default="")  # email snapshot
    action: Mapped[str] = mapped_column(String(60))  # api_key_saved|api_key_cleared|integration_token_saved|integration_token_cleared|user_created|user_role_changed|user_deactivated|user_reactivated|login_lockout
    target: Mapped[str] = mapped_column(String(300), default="")
    detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    actor_user: Mapped[User | None] = relationship()


class TestRun(Base):
    __tablename__ = "test_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sprint_id: Mapped[int] = mapped_column(ForeignKey("sprints.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    results: Mapped[list["TestResult"]] = relationship(back_populates="run")


class TestResult(Base):
    __tablename__ = "test_results"
    __table_args__ = (UniqueConstraint("run_id", "test_case_id", name="uq_run_case"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("test_runs.id"), index=True)
    test_case_id: Mapped[int] = mapped_column(ForeignKey("test_cases.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="not_run")  # pass|fail|blocked|not_run
    notes: Mapped[str] = mapped_column(Text, default="")
    executed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    run: Mapped[TestRun] = relationship(back_populates="results")
    test_case: Mapped[TestCase] = relationship(back_populates="results")
