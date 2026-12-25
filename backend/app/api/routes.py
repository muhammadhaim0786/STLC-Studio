"""REST API for the STLC Studio MVP golden path:
auth -> projects -> sprints -> stories -> engine generation -> review ->
execution -> traceability -> release gate.
"""
import csv
import io
import json
from datetime import datetime

from fastapi import APIRouter, Body, Depends, HTTPException, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from .. import models, schemas
from ..core import ai_config, integrations_config, rate_limit
from ..core.security import (
    create_access_token, decode_access_token, hash_password,
    password_policy_error, verify_password,
)
from ..db import get_db
from ..engine.provider import get_provider
from ..integrations import github as github_client
from ..integrations import linear as linear_client
from ..integrations.base import PROVIDERS
from ..integrations.common import IntegrationError

router = APIRouter(prefix="/api")
bearer = HTTPBearer(auto_error=False)

ROLES_WRITE = {"admin", "qa_lead", "qa", "dev"}


def current_user(creds: HTTPAuthorizationCredentials = Depends(bearer), db: Session = Depends(get_db)):
    if creds is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    try:
        payload = decode_access_token(creds.credentials)
        user = db.get(models.User, int(payload["sub"]))
    except Exception:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User not found")
    return user


def require_write(user: models.User = Depends(current_user)):
    if user.role not in ROLES_WRITE:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Role cannot modify data")
    return user


def require_roles(*roles):
    def dep(user: models.User = Depends(current_user)):
        if user.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Role cannot access this resource")
        return user
    return dep


# ---------- serialisers ----------

def user_out(u):
    return {"id": u.id, "email": u.email, "name": u.name, "role": u.role,
            "ai_enabled": ai_config.ai_enabled()}


def user_admin_out(u):
    """User payload for the admin Team list: never any password material."""
    return {"id": u.id, "email": u.email, "name": u.name, "role": u.role,
            "is_active": u.is_active, "created_at": u.created_at}


def comment_out(c):
    return {"id": c.id, "story_id": c.story_id, "author_id": c.author_id,
            "author_name": c.author.name if c.author else "Unknown",
            "body": c.body, "created_at": c.created_at}


def activity_out(a):
    return {"id": a.id, "story_id": a.story_id, "event": a.event,
            "detail": a.detail, "actor_id": a.actor_id,
            "actor_name": a.actor.name if a.actor else None,
            "created_at": a.created_at}


def record_activity(db, story_id, actor_id, event, detail=""):
    """Append one entry to a story's activity trail. The caller commits."""
    db.add(models.StoryActivity(story_id=story_id, actor_id=actor_id,
                                event=event, detail=detail))


def record_audit(db, actor, action, target, detail="", actor_label=None):
    """Append one entry to the admin/security audit trail (Build 6).
    `actor` is a User or None; the email snapshot is stored so the trail
    stays readable. `actor_label` overrides the snapshot for events whose
    actor never authenticated (a login lockout names the attempted
    email). Secret VALUES are never recorded, only the fact that one was
    saved or cleared. The caller commits."""
    db.add(models.AuditEvent(
        actor_id=actor.id if actor is not None else None,
        actor=actor_label if actor_label is not None
        else (actor.email if actor is not None else ""),
        action=action, target=target, detail=detail))


def audit_out(a):
    return {"id": a.id, "actor_id": a.actor_id, "actor": a.actor,
            "action": a.action, "target": a.target, "detail": a.detail,
            "created_at": a.created_at}


def project_out(p):
    return {"id": p.id, "key": p.key, "name": p.name, "description": p.description,
            "github_repo": p.github_repo or "", "owner_id": p.owner_id}


def sprint_out(s):
    return {"id": s.id, "project_id": s.project_id, "name": s.name, "goal": s.goal,
            "status": s.status, "start_date": s.start_date, "end_date": s.end_date}


def story_out(s, case_summary=None):
    out = {"id": s.id, "project_id": s.project_id, "sprint_id": s.sprint_id, "ref": s.ref,
           "title": s.title, "description": s.description,
           "acceptance_criteria": s.acceptance_criteria, "status": s.status,
           "priority": s.priority, "points": s.points,
           "external_source": s.external_source, "external_id": s.external_id,
           "external_url": s.external_url}
    if case_summary is not None:
        out["cases"] = case_summary
    return out


def case_out(c):
    return {"id": c.id, "story_id": c.story_id, "ref": c.ref, "title": c.title,
            "preconditions": c.preconditions, "steps": c.steps,
            "expected_results": c.expected_results, "test_data": c.test_data,
            "priority": c.priority, "source": c.source, "review_status": c.review_status}


def case_summary(db, story_id):
    cases = db.query(models.TestCase).filter_by(story_id=story_id).all()
    return {
        "total": len(cases),
        "pending": sum(1 for c in cases if c.review_status == "pending"),
        "accepted": sum(1 for c in cases if c.review_status == "accepted"),
        "rejected": sum(1 for c in cases if c.review_status == "rejected"),
    }


def open_ambiguity_count(db, story_id):
    return (db.query(models.AmbiguityItem)
            .filter_by(story_id=story_id, status="open").count())


def story_full(db, s):
    """Story payload with case counts and the open-ambiguity count the
    board uses for its AMBIGUOUS badge."""
    out = story_out(s, case_summary(db, s.id))
    out["ambiguities_open"] = open_ambiguity_count(db, s.id)
    return out


def ambiguity_out(a):
    return {"id": a.id, "story_id": a.story_id, "story_ref": a.story.ref,
            "story_title": a.story.title, "criterion_text": a.criterion_text,
            "category": a.category, "question": a.question, "status": a.status,
            "answer": a.answer, "created_at": a.created_at,
            "resolved_at": a.resolved_at}


def leak_out(db, leak):
    story = db.get(models.Story, leak.story_id) if leak.story_id else None
    sprint = db.get(models.Sprint, leak.sprint_id) if leak.sprint_id else None
    return {"id": leak.id, "project_id": leak.project_id, "story_id": leak.story_id,
            "story_ref": story.ref if story else None,
            "sprint_id": leak.sprint_id,
            "sprint_name": sprint.name if sprint else None,
            "title": leak.title, "severity": leak.severity,
            "escape_phase": leak.escape_phase, "root_cause": leak.root_cause,
            "created_at": leak.created_at}


def get_project_or_404(db, project_id):
    p = db.get(models.Project, project_id)
    if p is None:
        raise HTTPException(404, "Project not found")
    return p


def get_story_or_404(db, story_id):
    s = db.get(models.Story, story_id)
    if s is None:
        raise HTTPException(404, "Story not found")
    return s


def next_story_ref(db, project):
    count = db.query(models.Story).filter_by(project_id=project.id).count()
    return f"{project.key}-{101 + count}"


# ---------- auth ----------

@router.post("/auth/register", status_code=201)
def register(body: schemas.RegisterIn, db: Session = Depends(get_db)):
    if db.query(models.User).filter_by(email=body.email).first():
        raise HTTPException(409, "Email already registered")
    violation = password_policy_error(body.password)
    if violation:
        raise HTTPException(400, violation)
    user = models.User(email=body.email, name=body.name,
                       password_hash=hash_password(body.password), role=body.role)
    db.add(user)
    db.commit()
    db.refresh(user)
    return {"user": user_out(user), "access_token": create_access_token(user.id, user.role)}


@router.post("/auth/login")
def login(body: schemas.LoginIn, db: Session = Depends(get_db)):
    email = body.email.lower()
    # Rate limit first (Build 6): a locked email is refused even with the
    # correct password until the failure window passes.
    if rate_limit.is_locked(email):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many failed login attempts for this email. "
            "Please wait a few minutes and try again.")
    user = db.query(models.User).filter_by(email=email).first()
    if user is None or not verify_password(body.password, user.password_hash):
        if rate_limit.record_failure(email):
            # This failure tripped the lockout: one audit event per lockout.
            record_audit(db, user, "login_lockout", email,
                         f"{rate_limit.MAX_FAILURES} failed login attempts "
                         f"within {rate_limit.WINDOW_SECONDS // 60} minutes; "
                         "further attempts are refused until the window passes",
                         actor_label=email)
            db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")
    if not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "This account has been deactivated")
    rate_limit.record_success(email)
    return {"user": user_out(user), "access_token": create_access_token(user.id, user.role)}


@router.get("/auth/me")
def me(user: models.User = Depends(current_user)):
    return user_out(user)


# ---------- projects ----------

@router.post("/projects", status_code=201)
def create_project(body: schemas.ProjectIn, db: Session = Depends(get_db),
                   user: models.User = Depends(require_write)):
    if db.query(models.Project).filter_by(key=body.key).first():
        raise HTTPException(409, "Project key already exists")
    p = models.Project(key=body.key, name=body.name, description=body.description,
                       github_repo=body.github_repo.strip(), owner_id=user.id)
    db.add(p)
    db.commit()
    db.refresh(p)
    return project_out(p)


@router.patch("/projects/{project_id}")
def update_project(project_id: int, body: schemas.ProjectUpdate, db: Session = Depends(get_db),
                   user: models.User = Depends(require_write)):
    p = get_project_or_404(db, project_id)
    data = body.model_dump(exclude_unset=True)
    if "github_repo" in data and data["github_repo"] is not None:
        data["github_repo"] = data["github_repo"].strip()
    for field, value in data.items():
        if value is not None:
            setattr(p, field, value)
    db.commit()
    db.refresh(p)
    return project_out(p)


@router.get("/projects")
def list_projects(db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    return [project_out(p) for p in db.query(models.Project).order_by(models.Project.id).all()]


# ---------- sprints ----------

@router.post("/projects/{project_id}/sprints", status_code=201)
def create_sprint(project_id: int, body: schemas.SprintIn, db: Session = Depends(get_db),
                  user: models.User = Depends(require_write)):
    get_project_or_404(db, project_id)
    s = models.Sprint(project_id=project_id, name=body.name, goal=body.goal)
    db.add(s)
    db.commit()
    db.refresh(s)
    return sprint_out(s)


@router.get("/projects/{project_id}/sprints")
def list_sprints(project_id: int, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    get_project_or_404(db, project_id)
    return [sprint_out(s) for s in db.query(models.Sprint).filter_by(project_id=project_id).order_by(models.Sprint.id).all()]


@router.post("/sprints/{sprint_id}/start")
def start_sprint(sprint_id: int, db: Session = Depends(get_db), user: models.User = Depends(require_write)):
    """Starting a sprint is the STLC Engine trigger: every story in the sprint
    gets draft test cases generated into the review queue (PRD Sec. 5/FR-19)."""
    sprint = db.get(models.Sprint, sprint_id)
    if sprint is None:
        raise HTTPException(404, "Sprint not found")
    if sprint.status == "active":
        raise HTTPException(409, "Sprint already active")
    if db.query(models.Sprint).filter_by(project_id=sprint.project_id, status="active").first():
        raise HTTPException(409, "Another sprint is already active in this project")
    sprint.status = "active"
    sprint.start_date = models.utcnow()
    provider = get_provider()
    generated = {}
    flagged = {}
    for story in sprint.stories:
        if db.query(models.TestCase).filter_by(story_id=story.id).first():
            generated[story.ref] = generated.get(story.ref, 0)  # engine is idempotent per story
        else:
            drafts = provider.generate(story)
            for i, draft in enumerate(drafts, start=1):
                db.add(models.TestCase(
                    story_id=story.id,
                    ref=f"TC-{story.ref}-{i}",
                    title=draft.title,
                    preconditions=draft.preconditions,
                    steps="\n".join(f"{n}. {s}" for n, s in enumerate(draft.steps, 1)),
                    expected_results="\n".join(f"{n}. {s}" for n, s in enumerate(draft.expected_results, 1)),
                    test_data=draft.test_data,
                    priority=draft.priority,
                    source="engine",
                    review_status="pending",
                ))
            generated[story.ref] = generated.get(story.ref, 0) + len(drafts)
            if drafts:
                record_activity(db, story.id, None, "cases_generated",
                                f"{len(drafts)} test case(s) generated by "
                                f"{provider.provider_used or provider.name} "
                                f"when {sprint.name} started")
        if db.query(models.AmbiguityItem).filter_by(story_id=story.id).first():
            flagged[story.ref] = flagged.get(story.ref, 0)  # ambiguity analysis is idempotent per story
        else:
            flags = provider.find_ambiguities(story)
            for flag in flags:
                db.add(models.AmbiguityItem(
                    story_id=story.id, criterion_text=flag.criterion_text,
                    category=flag.category, question=flag.question, status="open"))
            flagged[story.ref] = flagged.get(story.ref, 0) + len(flags)
    db.commit()
    db.refresh(sprint)
    return {"sprint": sprint_out(sprint),
            "engine": {"provider": provider.name,
                       "provider_used": provider.provider_used,
                       "chain": list(provider.chain_ids),
                       "cases_generated": generated,
                       "ambiguities_flagged": flagged}}


@router.post("/sprints/{sprint_id}/complete")
def complete_sprint(sprint_id: int, db: Session = Depends(get_db), user: models.User = Depends(require_write)):
    sprint = db.get(models.Sprint, sprint_id)
    if sprint is None:
        raise HTTPException(404, "Sprint not found")
    sprint.status = "completed"
    sprint.end_date = models.utcnow()
    db.commit()
    db.refresh(sprint)
    return sprint_out(sprint)


# ---------- stories / board / backlog ----------

@router.post("/projects/{project_id}/stories", status_code=201)
def create_story(project_id: int, body: schemas.StoryIn, db: Session = Depends(get_db),
                 user: models.User = Depends(require_write)):
    project = get_project_or_404(db, project_id)
    if body.sprint_id is not None:
        sp = db.get(models.Sprint, body.sprint_id)
        if sp is None or sp.project_id != project_id:
            raise HTTPException(400, "Sprint does not belong to this project")
    story = models.Story(project_id=project_id, sprint_id=body.sprint_id,
                         ref=next_story_ref(db, project), title=body.title,
                         description=body.description, acceptance_criteria=body.acceptance_criteria,
                         priority=body.priority, points=body.points)
    db.add(story)
    db.flush()
    record_activity(db, story.id, user.id, "created",
                    f"Story created{' in sprint' if body.sprint_id else ' in the backlog'}")
    db.commit()
    db.refresh(story)
    return story_full(db, story)


@router.get("/projects/{project_id}/stories")
def list_stories(project_id: int, sprint_id: int | None = None, db: Session = Depends(get_db),
                 user: models.User = Depends(current_user)):
    get_project_or_404(db, project_id)
    q = db.query(models.Story).filter_by(project_id=project_id)
    if sprint_id is not None:
        q = q.filter_by(sprint_id=sprint_id)
    return [story_full(db, s) for s in q.order_by(models.Story.id).all()]


@router.get("/projects/{project_id}/backlog")
def backlog(project_id: int, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    get_project_or_404(db, project_id)
    stories = db.query(models.Story).filter_by(project_id=project_id, sprint_id=None).order_by(models.Story.id).all()
    return [story_full(db, s) for s in stories]


@router.get("/projects/{project_id}/board")
def board(project_id: int, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    project = get_project_or_404(db, project_id)
    active = db.query(models.Sprint).filter_by(project_id=project_id, status="active").first()
    q = db.query(models.Story).filter_by(project_id=project_id)
    if active:
        q = q.filter_by(sprint_id=active.id)
    columns = {"todo": [], "in_progress": [], "in_review": [], "done": []}
    for s in q.order_by(models.Story.id).all():
        columns.setdefault(s.status, []).append(story_full(db, s))
    return {"project": project_out(project), "active_sprint": sprint_out(active) if active else None,
            "columns": columns}


@router.patch("/stories/{story_id}")
def update_story(story_id: int, body: schemas.StoryUpdate, db: Session = Depends(get_db),
                 user: models.User = Depends(require_write)):
    story = get_story_or_404(db, story_id)
    data = body.model_dump(exclude_unset=True)
    if "status" in data and data["status"] not in ("todo", "in_progress", "in_review", "done"):
        raise HTTPException(400, "Invalid status")
    old_status, old_sprint_id = story.status, story.sprint_id
    for field, value in data.items():
        setattr(story, field, value)
    if "status" in data and data["status"] != old_status:
        record_activity(db, story.id, user.id, "status_changed",
                        f"Status changed: {old_status} → {data['status']}")
    if "sprint_id" in data and data["sprint_id"] != old_sprint_id:
        target = db.get(models.Sprint, data["sprint_id"]) if data["sprint_id"] else None
        record_activity(db, story.id, user.id, "sprint_changed",
                        f"Moved to {target.name if target else 'the backlog'}")
    db.commit()
    db.refresh(story)
    return story_full(db, story)


@router.delete("/stories/{story_id}", status_code=204)
def delete_story(story_id: int, db: Session = Depends(get_db), user: models.User = Depends(require_write)):
    story = get_story_or_404(db, story_id)
    db.query(models.TestCase).filter_by(story_id=story.id).delete()
    db.query(models.AmbiguityItem).filter_by(story_id=story.id).delete()
    db.query(models.StoryComment).filter_by(story_id=story.id).delete()
    db.query(models.StoryActivity).filter_by(story_id=story.id).delete()
    db.query(models.Leak).filter_by(story_id=story.id).update({"story_id": None})
    db.delete(story)
    db.commit()
    return None


# ---------- test cases + review flow ----------

@router.get("/stories/{story_id}/cases")
def list_cases(story_id: int, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    get_story_or_404(db, story_id)
    return [case_out(c) for c in db.query(models.TestCase).filter_by(story_id=story_id).order_by(models.TestCase.id).all()]


@router.post("/stories/{story_id}/cases", status_code=201)
def create_case(story_id: int, body: schemas.CaseIn, db: Session = Depends(get_db),
                user: models.User = Depends(require_write)):
    story = get_story_or_404(db, story_id)
    count = db.query(models.TestCase).filter_by(story_id=story_id).count()
    c = models.TestCase(story_id=story_id, ref=f"TC-{story.ref}-{count + 1}", title=body.title,
                        preconditions=body.preconditions, steps=body.steps,
                        expected_results=body.expected_results, test_data=body.test_data,
                        priority=body.priority, source="manual", review_status="accepted")
    db.add(c)
    db.commit()
    db.refresh(c)
    return case_out(c)


@router.patch("/cases/{case_id}")
def update_case(case_id: int, body: schemas.CaseUpdate, db: Session = Depends(get_db),
                user: models.User = Depends(require_write)):
    c = db.get(models.TestCase, case_id)
    if c is None:
        raise HTTPException(404, "Test case not found")
    data = body.model_dump(exclude_unset=True)
    if "review_status" in data and data["review_status"] not in ("accepted", "rejected", "pending"):
        raise HTTPException(400, "Invalid review_status")
    old_review = c.review_status
    for field, value in data.items():
        setattr(c, field, value)
    if "review_status" in data and data["review_status"] != old_review:
        record_activity(db, c.story_id, user.id, "case_reviewed",
                        f"{c.ref} {data['review_status']}")
    db.commit()
    db.refresh(c)
    return case_out(c)


@router.get("/projects/{project_id}/review-queue")
def review_queue(project_id: int, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    get_project_or_404(db, project_id)
    cases = (db.query(models.TestCase)
             .join(models.Story, models.TestCase.story_id == models.Story.id)
             .filter(models.Story.project_id == project_id, models.TestCase.review_status == "pending")
             .order_by(models.TestCase.id).all())
    out = []
    for c in cases:
        item = case_out(c)
        item["story_ref"] = c.story.ref
        item["story_title"] = c.story.title
        out.append(item)
    return out


# ---------- execution ----------

@router.post("/sprints/{sprint_id}/runs", status_code=201)
def create_run(sprint_id: int, body: schemas.RunIn, db: Session = Depends(get_db),
               user: models.User = Depends(require_write)):
    sprint = db.get(models.Sprint, sprint_id)
    if sprint is None:
        raise HTTPException(404, "Sprint not found")
    run = models.TestRun(sprint_id=sprint_id, name=body.name, created_by=user.id)
    db.add(run)
    db.flush()
    story_ids = [s.id for s in sprint.stories]
    accepted = (db.query(models.TestCase)
                .filter(models.TestCase.story_id.in_(story_ids), models.TestCase.review_status == "accepted")
                .all()) if story_ids else []
    for c in accepted:
        db.add(models.TestResult(run_id=run.id, test_case_id=c.id))
    db.commit()
    db.refresh(run)
    return {"id": run.id, "sprint_id": run.sprint_id, "name": run.name, "cases": len(accepted)}


@router.get("/runs/{run_id}")
def get_run(run_id: int, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    run = db.get(models.TestRun, run_id)
    if run is None:
        raise HTTPException(404, "Run not found")
    results = []
    for r in run.results:
        results.append({"id": r.id, "test_case_id": r.test_case_id, "case_ref": r.test_case.ref,
                        "case_title": r.test_case.title, "story_ref": r.test_case.story.ref,
                        "status": r.status, "notes": r.notes})
    return {"id": run.id, "sprint_id": run.sprint_id, "name": run.name, "results": results}


@router.post("/runs/{run_id}/results")
def record_result(run_id: int, body: schemas.ResultIn, db: Session = Depends(get_db),
                  user: models.User = Depends(require_write)):
    if body.status not in ("pass", "fail", "blocked", "not_run"):
        raise HTTPException(400, "Invalid status")
    result = db.query(models.TestResult).filter_by(run_id=run_id, test_case_id=body.test_case_id).first()
    if result is None:
        raise HTTPException(404, "Case is not part of this run (only accepted cases are executable)")
    result.status = body.status
    result.notes = body.notes
    result.executed_by = user.id
    result.executed_at = models.utcnow()
    db.commit()
    return {"id": result.id, "test_case_id": result.test_case_id, "status": result.status}


# ---------- traceability + release gate ----------

@router.get("/projects/{project_id}/traceability")
def traceability(project_id: int, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    get_project_or_404(db, project_id)
    rows = []
    stories = db.query(models.Story).filter_by(project_id=project_id).order_by(models.Story.id).all()
    for s in stories:
        cases = []
        for c in s.test_cases:
            latest = None
            if c.results:
                latest = sorted(c.results, key=lambda r: r.id)[-1].status
            cases.append({"ref": c.ref, "title": c.title, "review_status": c.review_status,
                          "latest_result": latest})
        rows.append({"story_ref": s.ref, "story_title": s.title, "story_status": s.status,
                     "priority": s.priority, "cases": cases,
                     "covered": any(c["review_status"] == "accepted" for c in cases)})
    return {"project_id": project_id, "stories": rows}


@router.get("/projects/{project_id}/gate")
def release_gate(project_id: int, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    """Release gate (PRD Sec. 5 exit gate): critical/high stories must have at
    least one accepted case, no accepted case may be failing in its latest run,
    and no engine case may still be waiting for review."""
    get_project_or_404(db, project_id)
    return _gate_data(db, project_id)


def _gate_data(db, project_id):
    stories = db.query(models.Story).filter_by(project_id=project_id).all()
    blockers, warnings = [], []
    stats = {"stories": len(stories), "cases_total": 0, "cases_accepted": 0,
             "cases_pending_review": 0, "passed": 0, "failed": 0, "not_run": 0}
    for s in stories:
        accepted = [c for c in s.test_cases if c.review_status == "accepted"]
        stats["cases_total"] += len(s.test_cases)
        stats["cases_accepted"] += len(accepted)
        stats["cases_pending_review"] += sum(1 for c in s.test_cases if c.review_status == "pending")
        if s.priority in ("critical", "high") and not accepted:
            blockers.append(f"{s.ref} ({s.priority}) has no accepted test cases")
        for c in accepted:
            if not c.results:
                stats["not_run"] += 1
                continue
            latest = sorted(c.results, key=lambda r: r.id)[-1]
            if latest.status == "fail":
                stats["failed"] += 1
                blockers.append(f"{c.ref} is FAILING in run {latest.run_id}")
            elif latest.status == "pass":
                stats["passed"] += 1
            else:
                stats["not_run"] += 1
    if stats["cases_pending_review"]:
        warnings.append(f"{stats['cases_pending_review']} engine case(s) still pending review")
    if stats["not_run"]:
        warnings.append(f"{stats['not_run']} accepted case(s) not executed yet")
    return {"project_id": project_id, "gate": "BLOCKED" if blockers else "READY",
            "blockers": blockers, "warnings": warnings, "stats": stats}


# ---------- ambiguity inbox (PRD FR-03) ----------

@router.get("/projects/{project_id}/ambiguities")
def list_ambiguities(project_id: int, status_filter: str | None = None,
                     db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    get_project_or_404(db, project_id)
    q = (db.query(models.AmbiguityItem)
         .join(models.Story, models.AmbiguityItem.story_id == models.Story.id)
         .filter(models.Story.project_id == project_id))
    if status_filter in ("open", "answered", "dismissed"):
        q = q.filter(models.AmbiguityItem.status == status_filter)
    items = q.order_by(models.AmbiguityItem.id).all()
    return [ambiguity_out(a) for a in items]


@router.patch("/ambiguities/{item_id}")
def resolve_ambiguity(item_id: int, body: schemas.AmbiguityUpdateIn,
                      db: Session = Depends(get_db), user: models.User = Depends(require_write)):
    """A human resolves an engine flag: 'answer' stores the clarification
    note on the flagged criterion; 'dismiss' closes it as not an issue.
    The engine never resolves its own flags."""
    item = db.get(models.AmbiguityItem, item_id)
    if item is None:
        raise HTTPException(404, "Ambiguity item not found")
    if item.status != "open":
        raise HTTPException(409, "Ambiguity item is already resolved")
    if body.action == "answer":
        if not body.answer.strip():
            raise HTTPException(400, "A clarification note is required to answer")
        item.status = "answered"
        item.answer = body.answer.strip()
    else:
        item.status = "dismissed"
        item.answer = body.answer.strip()
    item.resolved_by = user.id
    item.resolved_at = models.utcnow()
    db.commit()
    db.refresh(item)
    return ambiguity_out(item)


# ---------- leak log + leak analytics (PRD FR-11) ----------

@router.post("/projects/{project_id}/leaks", status_code=201)
def create_leak(project_id: int, body: schemas.LeakIn, db: Session = Depends(get_db),
                user: models.User = Depends(require_write)):
    get_project_or_404(db, project_id)
    story = None
    if body.story_id is not None:
        story = db.get(models.Story, body.story_id)
        if story is None or story.project_id != project_id:
            raise HTTPException(400, "Story does not belong to this project")
    sprint_id = body.sprint_id
    if sprint_id is not None:
        sp = db.get(models.Sprint, sprint_id)
        if sp is None or sp.project_id != project_id:
            raise HTTPException(400, "Sprint does not belong to this project")
    elif story is not None:
        sprint_id = story.sprint_id  # inherit the story's sprint for the trend
    leak = models.Leak(project_id=project_id, story_id=body.story_id, sprint_id=sprint_id,
                       title=body.title, severity=body.severity,
                       escape_phase=body.escape_phase, root_cause=body.root_cause,
                       created_by=user.id)
    db.add(leak)
    db.commit()
    db.refresh(leak)
    return leak_out(db, leak)


@router.get("/projects/{project_id}/leaks")
def list_leaks(project_id: int, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    get_project_or_404(db, project_id)
    leaks = (db.query(models.Leak).filter_by(project_id=project_id)
             .order_by(models.Leak.id.desc()).all())
    return [leak_out(db, leak) for leak in leaks]


@router.get("/projects/{project_id}/leak-analytics")
def leak_analytics(project_id: int, db: Session = Depends(get_db), user: models.User = Depends(current_user)):
    """Honest counts only: severity and escape-phase breakdowns come from the
    leak log; the per-sprint leakage rate compares leaks attributed to the
    sprint against defects caught in that sprint's test runs (failed
    results). A sprint with no defect data reports rate=null, never 0%."""
    get_project_or_404(db, project_id)
    leaks = db.query(models.Leak).filter_by(project_id=project_id).all()
    by_severity = {s: 0 for s in ("critical", "high", "medium", "low")}
    by_phase = {p: 0 for p in ("requirements", "design", "dev", "test")}
    for leak in leaks:
        by_severity[leak.severity] = by_severity.get(leak.severity, 0) + 1
        by_phase[leak.escape_phase] = by_phase.get(leak.escape_phase, 0) + 1
    per_sprint = []
    sprints = (db.query(models.Sprint).filter_by(project_id=project_id)
               .order_by(models.Sprint.id).all())
    for sprint in sprints:
        sprint_leaks = sum(1 for leak in leaks if leak.sprint_id == sprint.id)
        caught = (db.query(models.TestResult)
                  .join(models.TestRun, models.TestResult.run_id == models.TestRun.id)
                  .filter(models.TestRun.sprint_id == sprint.id,
                          models.TestResult.status == "fail").count())
        total = sprint_leaks + caught
        per_sprint.append({
            "sprint_id": sprint.id, "sprint_name": sprint.name,
            "sprint_status": sprint.status, "leaks": sprint_leaks,
            "caught_in_test": caught, "total_defects": total,
            "leakage_rate": round(100.0 * sprint_leaks / total, 1) if total else None,
        })
    return {"project_id": project_id, "total_leaks": len(leaks),
            "by_severity": by_severity, "by_escape_phase": by_phase,
            "per_sprint": per_sprint}


# ---------- engine + provider settings (PRD Sec. 14) ----------

@router.get("/settings/engine")
def engine_settings(db: Session = Depends(get_db),
                    user: models.User = Depends(require_roles("admin", "qa_lead"))):
    """Engine configuration as visible to leads: the configured failover
    chain and which provider served the last generation. API keys are never
    returned, only whether at least one is configured."""
    from ..engine.provider import get_provider, last_generation
    provider = get_provider()
    chain = ai_config.configured_chain()
    engine_cases = db.query(models.TestCase).filter_by(source="engine")
    total = engine_cases.count()
    accepted = engine_cases.filter_by(review_status="accepted").count()
    rejected = engine_cases.filter_by(review_status="rejected").count()
    reviewed = accepted + rejected
    return {
        "provider": provider.name,
        "provider_used": last_generation["provider_used"],
        "chain": [e["id"] for e in chain],
        "ai_enabled": ai_config.ai_enabled(),
        "api_key_configured": bool(chain),
        "model": chain[0]["model"] if chain else None,
        "stats": {
            "cases_generated": total,
            "cases_pending_review": engine_cases.filter_by(review_status="pending").count(),
            "cases_accepted": accepted,
            "cases_rejected": rejected,
            "acceptance_rate": round(100.0 * accepted / reviewed, 1) if reviewed else None,
            "ambiguities_open": db.query(models.AmbiguityItem).filter_by(status="open").count(),
            "ambiguities_total": db.query(models.AmbiguityItem).count(),
            "leaks_total": db.query(models.Leak).count(),
        },
    }


@router.get("/settings/providers")
def provider_settings(user: models.User = Depends(require_roles("admin", "qa_lead"))):
    """Provider registry state for the Settings screen: metadata and
    `configured` booleans only, never key values or fragments."""
    return ai_config.public_state()


@router.put("/settings/providers")
def update_provider_settings(body: schemas.ProvidersUpdateIn,
                             db: Session = Depends(get_db),
                             user: models.User = Depends(require_roles("admin", "qa_lead"))):
    """Save provider keys / models / chain order. Persists to the backend
    .env and hot-reloads: the next generation request uses the new config
    with no restart. Clearing the last remaining key is rejected."""
    before = {p["id"]: p["configured"] for p in ai_config.public_state()["providers"]}
    try:
        result = ai_config.save(keys=body.keys, models=body.models, chain=body.chain)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))
    # Audit the key changes the caller asked for (never the values).
    names = {p["id"]: p["name"] for p in result["providers"]}
    for pid, value in (body.keys or {}).items():
        if value is None:
            if before.get(pid):
                record_audit(db, user, "api_key_cleared", names.get(pid, pid),
                             f"API key for provider '{pid}' cleared from Settings")
        elif isinstance(value, str) and value.strip():
            record_audit(db, user, "api_key_saved", names.get(pid, pid),
                         f"API key for provider '{pid}' saved from Settings")
    db.commit()
    return result


@router.post("/settings/providers/test")
def test_provider(body: schemas.ProviderTestIn,
                  user: models.User = Depends(require_roles("admin", "qa_lead"))):
    """One tiny chat completion against a provider to prove the key works.
    The key (typed or stored) is never echoed back."""
    try:
        return ai_config.test_connection(body.provider, api_key=body.api_key,
                                         model=body.model)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))


# ---------- integrations status (PRD Sec. 12) ----------

@router.get("/integrations")
def integrations(user: models.User = Depends(current_user)):
    return [p.status() for p in PROVIDERS.values()]


# ---------- integration credentials in Settings (Build 4) ----------

def _secret_arg(body, field):
    """Translate a Settings field into integrations_config.save semantics:
    field absent -> ... (leave unchanged); explicit null -> None (clear);
    a string -> set (empty string is also treated as unchanged there)."""
    if field not in body.model_fields_set:
        return ...
    return getattr(body, field)


@router.get("/settings/integrations")
def integration_settings(user: models.User = Depends(require_roles("admin", "qa_lead"))):
    """Integration state for Settings: `configured` booleans and the
    non-secret Linear team id only, never a secret value."""
    return integrations_config.public_state()


@router.put("/settings/integrations")
def update_integration_settings(body: schemas.IntegrationsUpdateIn,
                                db: Session = Depends(get_db),
                                user: models.User = Depends(require_roles("admin", "qa_lead"))):
    """Save GitHub token / Linear API key / Linear team id to the backend
    .env; takes effect immediately (hot reload)."""
    before = integrations_config.public_state()
    result = integrations_config.save(
        github_token=_secret_arg(body, "github_token"),
        linear_api_key=_secret_arg(body, "linear_api_key"),
        linear_team_id=body.team_id if "team_id" in body.model_fields_set else None,
    )
    # Audit token saves/clears (never the values).
    for field, label, was in (
            ("github_token", "GitHub", before["github"]["configured"]),
            ("linear_api_key", "Linear", before["linear"]["configured"])):
        if field not in body.model_fields_set:
            continue
        value = getattr(body, field)
        if value is None:
            if was:
                record_audit(db, user, "integration_token_cleared", label,
                             f"{label} credential cleared from Settings")
        elif isinstance(value, str) and value.strip():
            record_audit(db, user, "integration_token_saved", label,
                         f"{label} credential saved from Settings")
    db.commit()
    return result


@router.post("/settings/integrations/github/test")
def test_github(body: schemas.IntegrationTestIn,
                user: models.User = Depends(require_roles("admin", "qa_lead"))):
    """GET api.github.com/user with the typed or stored token; reports the
    account login on success. The token is never echoed back."""
    token = (body.secret or "").strip() or integrations_config.github_token()
    if not token:
        raise HTTPException(400, "No GitHub token stored: paste one to test it.")
    return github_client.test_connection(token)


@router.post("/settings/integrations/linear/test")
def test_linear(body: schemas.IntegrationTestIn,
                user: models.User = Depends(require_roles("admin", "qa_lead"))):
    """Linear viewer query with the typed or stored API key. The key is
    never echoed back."""
    key = (body.secret or "").strip() or integrations_config.linear_api_key()
    if not key:
        raise HTTPException(400, "No Linear API key stored: paste one to test it.")
    return linear_client.test_connection(key)


# ---------- external issue import (Build 4) ----------

def _import_items(db, project, source: str, items: list[dict], user) -> dict:
    """Create backlog stories from mapped tracker items, skipping any
    whose external id this project already imported (dedup rule)."""
    existing = {
        s.external_id for s in db.query(models.Story)
        .filter_by(project_id=project.id, external_source=source).all()
        if s.external_id
    }
    imported, skipped = [], 0
    for item in items:
        if item["external_id"] in existing:
            skipped += 1
            continue
        story = models.Story(
            project_id=project.id, sprint_id=None,
            ref=next_story_ref(db, project), title=item["title"],
            description=item["description"], acceptance_criteria="",
            priority=item["priority"], points=0,
            external_source=source, external_id=item["external_id"],
            external_url=item["url"] or None)
        db.add(story)
        db.flush()
        record_activity(db, story.id, user.id, "created",
                        f"Imported from {source.capitalize()}")
        existing.add(item["external_id"])
        imported.append(story)
    db.commit()
    return {"source": source, "imported": len(imported), "skipped": skipped,
            "stories": [story_full(db, s) for s in imported]}


@router.post("/projects/{project_id}/integrations/github/import")
def import_github_issues(project_id: int, db: Session = Depends(get_db),
                         user: models.User = Depends(require_write)):
    project = get_project_or_404(db, project_id)
    token = integrations_config.github_token()
    if not token:
        raise HTTPException(400, "GitHub is not connected: add a token in Settings first.")
    if not (project.github_repo or "").strip():
        raise HTTPException(400, "Set this project's GitHub repository (owner/repo) first.")
    try:
        items = github_client.fetch_open_issues(token, project.github_repo)
    except IntegrationError as exc:
        raise HTTPException(502, str(exc))
    return _import_items(db, project, "github", items, user)


@router.post("/projects/{project_id}/integrations/linear/import")
def import_linear_issues(project_id: int, db: Session = Depends(get_db),
                         user: models.User = Depends(require_write)):
    project = get_project_or_404(db, project_id)
    key = integrations_config.linear_api_key()
    if not key:
        raise HTTPException(400, "Linear is not connected: add an API key in Settings first.")
    try:
        items = linear_client.fetch_issues(key, integrations_config.linear_team_id())
    except IntegrationError as exc:
        raise HTTPException(502, str(exc))
    return _import_items(db, project, "linear", items, user)


# ---------- GitHub pull-request linking (Build 4) ----------

@router.get("/stories/{story_id}/pull-requests")
def story_pull_requests(story_id: int, db: Session = Depends(get_db),
                        user: models.User = Depends(current_user)):
    """Live PR lookup for the story page: PRs whose title or branch names
    the story ref. Any GitHub failure degrades to an `error` note with an
    empty list; this endpoint never breaks the story page."""
    story = get_story_or_404(db, story_id)
    token = integrations_config.github_token()
    repo = (story.project.github_repo or "").strip()
    if not token or not repo:
        return {"configured": False, "linked": [], "error": None}
    try:
        linked = github_client.pull_requests_for_story(token, repo, story.ref)
    except IntegrationError:
        return {"configured": True, "linked": [], "error": "GitHub unreachable"}
    return {"configured": True, "linked": linked, "error": None}


# ---------- case export (Build 4) ----------

_EXPORT_COLUMNS = ("ref", "story_ref", "title", "preconditions", "steps",
                   "expected_results", "test_data", "priority", "status")


def _cases_csv(rows) -> Response:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(_EXPORT_COLUMNS)
    for story_ref, c in rows:
        writer.writerow([c.ref, story_ref, c.title, c.preconditions, c.steps,
                         c.expected_results, c.test_data, c.priority,
                         c.review_status])
    return Response(content=buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=stlc-cases.csv"})


@router.get("/projects/{project_id}/cases/export")
def export_project_cases(project_id: int, db: Session = Depends(get_db),
                         user: models.User = Depends(current_user)):
    """All ACCEPTED cases of the project as a CSV download."""
    get_project_or_404(db, project_id)
    cases = (db.query(models.TestCase)
             .join(models.Story, models.TestCase.story_id == models.Story.id)
             .filter(models.Story.project_id == project_id,
                     models.TestCase.review_status == "accepted")
             .order_by(models.TestCase.id).all())
    return _cases_csv([(c.story.ref, c) for c in cases])


@router.get("/stories/{story_id}/cases/export")
def export_story_cases(story_id: int, db: Session = Depends(get_db),
                       user: models.User = Depends(current_user)):
    """The story's ACCEPTED cases as a CSV download."""
    story = get_story_or_404(db, story_id)
    cases = (db.query(models.TestCase)
             .filter_by(story_id=story_id, review_status="accepted")
             .order_by(models.TestCase.id).all())
    return _cases_csv([(story.ref, c) for c in cases])


# ---------- dashboard (Build 5, PRD Sec. 9) ----------

@router.get("/projects/{project_id}/dashboard")
def project_dashboard(project_id: int, db: Session = Depends(get_db),
                      user: models.User = Depends(current_user)):
    """Aggregate for the Dashboard landing tab. Every number is computed
    from live project data; metrics without data are null (rendered as an
    honest empty state by the UI), never invented."""
    from ..engine.provider import get_provider, last_generation

    project = get_project_or_404(db, project_id)
    stories = (db.query(models.Story).filter_by(project_id=project_id)
               .order_by(models.Story.id).all())
    active = (db.query(models.Sprint)
              .filter_by(project_id=project_id, status="active").first())

    # --- sprint card: the active sprint's stories; without an active
    # sprint the card scopes to the whole project and says so.
    scoped = [s for s in stories if s.sprint_id == active.id] if active else stories
    by_status = {st: 0 for st in ("todo", "in_progress", "in_review", "done")}
    for s in scoped:
        by_status[s.status] = by_status.get(s.status, 0) + 1
    total = len(scoped)
    done = by_status.get("done", 0)
    sprint_card = {
        "scope": "sprint" if active else "project",
        "active_sprint": sprint_out(active) if active else None,
        "stories_by_status": by_status,
        "total_stories": total,
        "done_stories": done,
        "progress_percent": round(100.0 * done / total, 1) if total else None,
    }

    # --- engine card: this project's engine output and review state
    case_rows = (db.query(models.TestCase)
                 .join(models.Story, models.TestCase.story_id == models.Story.id)
                 .filter(models.Story.project_id == project_id).all())
    generated = sum(1 for c in case_rows if c.source == "engine")
    pending = sum(1 for c in case_rows if c.review_status == "pending")
    accepted = sum(1 for c in case_rows if c.review_status == "accepted")
    rejected = sum(1 for c in case_rows if c.review_status == "rejected")
    reviewed = accepted + rejected
    provider = get_provider()
    engine_card = {
        "provider": provider.name,
        "provider_used": last_generation["provider_used"],
        "ai_enabled": ai_config.ai_enabled(),
        "cases_generated": generated,
        "cases_total": len(case_rows),
        "pending_review": pending,
        "accepted": accepted,
        "rejected": rejected,
        "acceptance_rate": round(100.0 * accepted / reviewed, 1) if reviewed else None,
    }

    # --- quality card: gate verdict (same computation as the gate page)
    # plus traceability coverage (stories with at least one accepted case).
    gate = _gate_data(db, project_id)
    covered = sum(1 for s in stories
                  if any(c.review_status == "accepted" for c in s.test_cases))
    quality_card = {
        "gate": gate["gate"],
        "blocker_count": len(gate["blockers"]),
        "blockers": gate["blockers"],
        "warning_count": len(gate["warnings"]),
        "stories_total": len(stories),
        "stories_covered": covered,
        "coverage_percent": (round(100.0 * covered / len(stories), 1)
                             if stories else None),
    }

    # --- leaks card
    leaks = db.query(models.Leak).filter_by(project_id=project_id).all()
    by_phase: dict[str, int] = {}
    for leak in leaks:
        by_phase[leak.escape_phase] = by_phase.get(leak.escape_phase, 0) + 1
    top_phase = max(by_phase, key=by_phase.get) if by_phase else None
    leaks_card = {
        "total": len(leaks),
        "by_escape_phase": by_phase,
        "top_escape_phase": top_phase,
        "current_sprint": ({"sprint_id": active.id, "sprint_name": active.name,
                            "leaks": sum(1 for leak in leaks
                                         if leak.sprint_id == active.id)}
                           if active else None),
    }

    return {"project_id": project.id, "project_key": project.key,
            "project_name": project.name, "sprint": sprint_card,
            "engine": engine_card, "quality": quality_card, "leaks": leaks_card}


# ---------- team management (Build 5, admin only) ----------

def _active_admin_count(db, exclude_id=None):
    q = db.query(models.User).filter_by(role="admin", is_active=True)
    if exclude_id is not None:
        q = q.filter(models.User.id != exclude_id)
    return q.count()


def _guard_last_admin(db, target, *, new_role=None, new_active=None):
    """The workspace must always keep at least one active admin: refuse a
    role change or deactivation that would remove the last one."""
    if target.role != "admin" or not target.is_active:
        return
    demoting = new_role is not None and new_role != "admin"
    deactivating = new_active is False
    if (demoting or deactivating) and _active_admin_count(db, exclude_id=target.id) == 0:
        raise HTTPException(400, "Cannot remove the last active admin")


@router.get("/users")
def list_users(db: Session = Depends(get_db),
               user: models.User = Depends(require_roles("admin"))):
    users = db.query(models.User).order_by(models.User.id).all()
    return [user_admin_out(u) for u in users]


@router.post("/users", status_code=201)
def create_user(body: schemas.UserCreateIn, db: Session = Depends(get_db),
                user: models.User = Depends(require_roles("admin"))):
    if db.query(models.User).filter_by(email=body.email).first():
        raise HTTPException(409, "Email already registered")
    violation = password_policy_error(body.password)
    if violation:
        raise HTTPException(400, violation)
    new_user = models.User(email=body.email, name=body.name,
                           password_hash=hash_password(body.password),
                           role=body.role)
    db.add(new_user)
    db.flush()
    record_audit(db, user, "user_created", new_user.email,
                 f"User created with role '{body.role}'")
    db.commit()
    db.refresh(new_user)
    return user_admin_out(new_user)


@router.patch("/users/{user_id}")
def update_user(user_id: int, body: schemas.UserUpdateIn, db: Session = Depends(get_db),
                user: models.User = Depends(require_roles("admin"))):
    target = db.get(models.User, user_id)
    if target is None:
        raise HTTPException(404, "User not found")
    data = body.model_dump(exclude_unset=True)
    _guard_last_admin(db, target, new_role=data.get("role"),
                      new_active=data.get("is_active"))
    old_role, old_active = target.role, target.is_active
    for field, value in data.items():
        if value is not None:
            setattr(target, field, value)
    if data.get("role") is not None and data["role"] != old_role:
        record_audit(db, user, "user_role_changed", target.email,
                     f"Role changed: {old_role} → {data['role']}")
    if data.get("is_active") is not None and data["is_active"] != old_active:
        record_audit(db, user,
                     "user_reactivated" if data["is_active"] else "user_deactivated",
                     target.email,
                     "Account reactivated" if data["is_active"] else "Account deactivated")
    db.commit()
    db.refresh(target)
    return user_admin_out(target)


# ---------- story comments + activity trail (Build 5) ----------

@router.get("/stories/{story_id}/comments")
def list_comments(story_id: int, db: Session = Depends(get_db),
                  user: models.User = Depends(current_user)):
    get_story_or_404(db, story_id)
    comments = (db.query(models.StoryComment).filter_by(story_id=story_id)
                .order_by(models.StoryComment.id).all())
    return [comment_out(c) for c in comments]


@router.post("/stories/{story_id}/comments", status_code=201)
def add_comment(story_id: int, body: schemas.CommentIn, db: Session = Depends(get_db),
                user: models.User = Depends(require_write)):
    get_story_or_404(db, story_id)
    comment = models.StoryComment(story_id=story_id, author_id=user.id,
                                  body=body.body.strip())
    if not comment.body:
        raise HTTPException(400, "Comment cannot be empty")
    db.add(comment)
    db.commit()
    db.refresh(comment)
    return comment_out(comment)


@router.delete("/comments/{comment_id}", status_code=204)
def delete_comment(comment_id: int, db: Session = Depends(get_db),
                   user: models.User = Depends(current_user)):
    comment = db.get(models.StoryComment, comment_id)
    if comment is None:
        raise HTTPException(404, "Comment not found")
    if comment.author_id != user.id and user.role != "admin":
        raise HTTPException(403, "Only the author or an admin can delete this comment")
    db.delete(comment)
    db.commit()
    return None


@router.get("/stories/{story_id}/activity")
def list_activity(story_id: int, db: Session = Depends(get_db),
                  user: models.User = Depends(current_user)):
    get_story_or_404(db, story_id)
    rows = (db.query(models.StoryActivity).filter_by(story_id=story_id)
            .order_by(models.StoryActivity.created_at, models.StoryActivity.id).all())
    return [activity_out(a) for a in rows]


# ---------- audit trail (Build 6, admin only) ----------

@router.get("/audit")
def list_audit(limit: int = 100, db: Session = Depends(get_db),
               user: models.User = Depends(require_roles("admin"))):
    """Recent admin/security events, newest first. The trail records that
    a secret was saved or cleared, never the secret itself."""
    limit = max(1, min(limit, 500))
    rows = (db.query(models.AuditEvent)
            .order_by(models.AuditEvent.id.desc()).limit(limit).all())
    return [audit_out(a) for a in rows]


# ---------- project backup / restore (Build 6) ----------

BACKUP_FORMAT = "stlc-studio-project-backup"
BACKUP_VERSION = 1


def _dt(value):
    return value.isoformat() if value else None


def _parse_dt(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except (ValueError, TypeError):
        return None


def _email_of(db, user_id):
    u = db.get(models.User, user_id) if user_id else None
    return u.email if u else None


@router.get("/projects/{project_id}/backup")
def backup_project(project_id: int, db: Session = Depends(get_db),
                   user: models.User = Depends(current_user)):
    """Download the whole project as one JSON document: project, sprints,
    stories, cases, runs + results, ambiguities, leaks, comments and the
    activity trail. Cross-references use the ids inside the file. Users
    appear only as email addresses (for comment/activity attribution);
    password hashes and every kind of API secret are never included."""
    project = get_project_or_404(db, project_id)
    stories = (db.query(models.Story).filter_by(project_id=project_id)
               .order_by(models.Story.id).all())
    story_ids = [s.id for s in stories]
    sprints = (db.query(models.Sprint).filter_by(project_id=project_id)
               .order_by(models.Sprint.id).all())
    sprint_ids = [s.id for s in sprints]
    cases = (db.query(models.TestCase)
             .filter(models.TestCase.story_id.in_(story_ids))
             .order_by(models.TestCase.id).all()) if story_ids else []
    runs = (db.query(models.TestRun)
            .filter(models.TestRun.sprint_id.in_(sprint_ids))
            .order_by(models.TestRun.id).all()) if sprint_ids else []
    run_ids = [r.id for r in runs]
    results = (db.query(models.TestResult)
               .filter(models.TestResult.run_id.in_(run_ids))
               .order_by(models.TestResult.id).all()) if run_ids else []
    ambiguities = (db.query(models.AmbiguityItem)
                   .filter(models.AmbiguityItem.story_id.in_(story_ids))
                   .order_by(models.AmbiguityItem.id).all()) if story_ids else []
    leaks = (db.query(models.Leak).filter_by(project_id=project_id)
             .order_by(models.Leak.id).all())
    comments = (db.query(models.StoryComment)
                .filter(models.StoryComment.story_id.in_(story_ids))
                .order_by(models.StoryComment.id).all()) if story_ids else []
    activity = (db.query(models.StoryActivity)
                .filter(models.StoryActivity.story_id.in_(story_ids))
                .order_by(models.StoryActivity.id).all()) if story_ids else []

    payload = {
        "format": BACKUP_FORMAT,
        "version": BACKUP_VERSION,
        "exported_at": _dt(models.utcnow()),
        "project": {"key": project.key, "name": project.name,
                    "description": project.description,
                    "github_repo": project.github_repo or ""},
        "sprints": [{"id": s.id, "name": s.name, "goal": s.goal,
                     "status": s.status, "start_date": _dt(s.start_date),
                     "end_date": _dt(s.end_date), "created_at": _dt(s.created_at)}
                    for s in sprints],
        "stories": [{"id": s.id, "sprint_id": s.sprint_id, "title": s.title,
                     "description": s.description,
                     "acceptance_criteria": s.acceptance_criteria,
                     "status": s.status, "priority": s.priority,
                     "points": s.points, "external_source": s.external_source,
                     "external_id": s.external_id, "external_url": s.external_url,
                     "created_at": _dt(s.created_at)} for s in stories],
        "cases": [{"id": c.id, "story_id": c.story_id, "title": c.title,
                   "preconditions": c.preconditions, "steps": c.steps,
                   "expected_results": c.expected_results,
                   "test_data": c.test_data, "priority": c.priority,
                   "source": c.source, "review_status": c.review_status,
                   "created_at": _dt(c.created_at)} for c in cases],
        "runs": [{"id": r.id, "sprint_id": r.sprint_id, "name": r.name,
                  "created_by_email": _email_of(db, r.created_by),
                  "created_at": _dt(r.created_at)} for r in runs],
        "results": [{"id": r.id, "run_id": r.run_id, "test_case_id": r.test_case_id,
                     "status": r.status, "notes": r.notes,
                     "executed_by_email": _email_of(db, r.executed_by),
                     "executed_at": _dt(r.executed_at)} for r in results],
        "ambiguities": [{"id": a.id, "story_id": a.story_id,
                         "criterion_text": a.criterion_text,
                         "category": a.category, "question": a.question,
                         "status": a.status, "answer": a.answer,
                         "created_at": _dt(a.created_at)} for a in ambiguities],
        "leaks": [{"id": leak.id, "story_id": leak.story_id,
                   "sprint_id": leak.sprint_id, "title": leak.title,
                   "severity": leak.severity, "escape_phase": leak.escape_phase,
                   "root_cause": leak.root_cause,
                   "created_by_email": _email_of(db, leak.created_by),
                   "created_at": _dt(leak.created_at)} for leak in leaks],
        "comments": [{"id": c.id, "story_id": c.story_id,
                      "author_email": _email_of(db, c.author_id),
                      "body": c.body, "created_at": _dt(c.created_at)}
                     for c in comments],
        "activity": [{"id": a.id, "story_id": a.story_id,
                      "actor_email": _email_of(db, a.actor_id),
                      "event": a.event, "detail": a.detail,
                      "created_at": _dt(a.created_at)} for a in activity],
    }
    return Response(
        content=json.dumps(payload, indent=2), media_type="application/json",
        headers={"Content-Disposition":
                 f'attachment; filename={project.key}-backup.json'})


def _unique_project_key(db, base: str) -> str:
    """The backup's key, or the closest free variant (KEY2, KEY3, ...)
    when a project with that key already exists in this workspace."""
    base = (base or "PROJ").upper()[:10]
    if not db.query(models.Project).filter_by(key=base).first():
        return base
    n = 2
    while True:
        suffix = str(n)
        candidate = base[:10 - len(suffix)] + suffix
        if not db.query(models.Project).filter_by(key=candidate).first():
            return candidate
        n += 1


def _user_by_email(db, email, fallback_id):
    if email:
        found = db.query(models.User).filter_by(email=email).first()
        if found:
            return found.id
    return fallback_id


@router.post("/projects/import", status_code=201)
def import_project(body: dict = Body(...), db: Session = Depends(get_db),
                   user: models.User = Depends(require_write)):
    """Create a NEW project from a backup JSON produced by
    GET /projects/{id}/backup. Ids are remapped, story/case refs are
    regenerated from the (possibly adjusted) project key so they stay
    consistent, and imported cases keep their review status. People are
    matched by email where the backup names them; anything unmatched is
    attributed to the importing user (or to no one, for activity)."""
    if body.get("format") != BACKUP_FORMAT:
        raise HTTPException(400, "Not an STLC Studio project backup file.")
    if body.get("version") != BACKUP_VERSION:
        raise HTTPException(400, f"Unsupported backup version: {body.get('version')}")
    src = body.get("project") or {}
    key = _unique_project_key(db, src.get("key") or "PROJ")
    project = models.Project(key=key, name=src.get("name") or key,
                             description=src.get("description") or "",
                             github_repo=(src.get("github_repo") or "").strip(),
                             owner_id=user.id)
    db.add(project)
    db.flush()
    counts = {"sprints": 0, "stories": 0, "cases": 0, "runs": 0, "results": 0,
              "ambiguities": 0, "leaks": 0, "comments": 0, "activity": 0}

    sprint_map = {}
    for s in body.get("sprints") or []:
        sprint = models.Sprint(
            project_id=project.id, name=s.get("name") or "Sprint",
            goal=s.get("goal") or "", status=s.get("status") or "planned",
            start_date=_parse_dt(s.get("start_date")),
            end_date=_parse_dt(s.get("end_date")))
        if _parse_dt(s.get("created_at")):
            sprint.created_at = _parse_dt(s["created_at"])
        db.add(sprint)
        db.flush()
        sprint_map[s.get("id")] = sprint.id
        counts["sprints"] += 1

    story_map = {}
    for i, s in enumerate(body.get("stories") or []):
        story = models.Story(
            project_id=project.id,
            sprint_id=sprint_map.get(s.get("sprint_id")),
            ref=f"{key}-{101 + i}",
            title=s.get("title") or "Untitled story",
            description=s.get("description") or "",
            acceptance_criteria=s.get("acceptance_criteria") or "",
            status=s.get("status") or "todo",
            priority=s.get("priority") or "medium",
            points=s.get("points") or 0,
            external_source=s.get("external_source"),
            external_id=s.get("external_id"),
            external_url=s.get("external_url"))
        if _parse_dt(s.get("created_at")):
            story.created_at = _parse_dt(s["created_at"])
        db.add(story)
        db.flush()
        story_map[s.get("id")] = story
        counts["stories"] += 1

    case_map = {}
    per_story_seq: dict = {}
    for c in body.get("cases") or []:
        story = story_map.get(c.get("story_id"))
        if story is None:
            continue
        seq = per_story_seq.get(story.id, 0) + 1
        per_story_seq[story.id] = seq
        case = models.TestCase(
            story_id=story.id, ref=f"TC-{story.ref}-{seq}",
            title=c.get("title") or "Untitled case",
            preconditions=c.get("preconditions") or "",
            steps=c.get("steps") or "",
            expected_results=c.get("expected_results") or "",
            test_data=c.get("test_data") or "",
            priority=c.get("priority") or "medium",
            source=c.get("source") or "engine",
            review_status=c.get("review_status") or "pending")
        if _parse_dt(c.get("created_at")):
            case.created_at = _parse_dt(c["created_at"])
        db.add(case)
        db.flush()
        case_map[c.get("id")] = case.id
        counts["cases"] += 1

    run_map = {}
    for r in body.get("runs") or []:
        sprint_id = sprint_map.get(r.get("sprint_id"))
        if sprint_id is None:
            continue
        run = models.TestRun(
            sprint_id=sprint_id, name=r.get("name") or "Run",
            created_by=_user_by_email(db, r.get("created_by_email"), user.id))
        if _parse_dt(r.get("created_at")):
            run.created_at = _parse_dt(r["created_at"])
        db.add(run)
        db.flush()
        run_map[r.get("id")] = run.id
        counts["runs"] += 1

    for r in body.get("results") or []:
        run_id = run_map.get(r.get("run_id"))
        case_id = case_map.get(r.get("test_case_id"))
        if run_id is None or case_id is None:
            continue
        result = models.TestResult(
            run_id=run_id, test_case_id=case_id,
            status=r.get("status") or "not_run", notes=r.get("notes") or "",
            executed_by=_user_by_email(db, r.get("executed_by_email"), None)
            if r.get("status") not in (None, "not_run") else None,
            executed_at=_parse_dt(r.get("executed_at")))
        db.add(result)
        counts["results"] += 1

    for a in body.get("ambiguities") or []:
        story = story_map.get(a.get("story_id"))
        if story is None:
            continue
        item = models.AmbiguityItem(
            story_id=story.id, criterion_text=a.get("criterion_text") or "",
            category=a.get("category") or "vague_term",
            question=a.get("question") or "", status=a.get("status") or "open",
            answer=a.get("answer") or "")
        if _parse_dt(a.get("created_at")):
            item.created_at = _parse_dt(a["created_at"])
        db.add(item)
        counts["ambiguities"] += 1

    for leak in body.get("leaks") or []:
        story = story_map.get(leak.get("story_id"))
        item = models.Leak(
            project_id=project.id,
            story_id=story.id if story else None,
            sprint_id=sprint_map.get(leak.get("sprint_id")),
            title=leak.get("title") or "Untitled leak",
            severity=leak.get("severity") or "medium",
            escape_phase=leak.get("escape_phase") or "test",
            root_cause=leak.get("root_cause") or "",
            created_by=_user_by_email(db, leak.get("created_by_email"), user.id))
        if _parse_dt(leak.get("created_at")):
            item.created_at = _parse_dt(leak["created_at"])
        db.add(item)
        counts["leaks"] += 1

    for c in body.get("comments") or []:
        story = story_map.get(c.get("story_id"))
        if story is None:
            continue
        comment = models.StoryComment(
            story_id=story.id,
            author_id=_user_by_email(db, c.get("author_email"), user.id),
            body=c.get("body") or "")
        if _parse_dt(c.get("created_at")):
            comment.created_at = _parse_dt(c["created_at"])
        db.add(comment)
        counts["comments"] += 1

    for a in body.get("activity") or []:
        story = story_map.get(a.get("story_id"))
        if story is None:
            continue
        entry = models.StoryActivity(
            story_id=story.id,
            actor_id=_user_by_email(db, a.get("actor_email"), None),
            event=a.get("event") or "created", detail=a.get("detail") or "")
        if _parse_dt(a.get("created_at")):
            entry.created_at = _parse_dt(a["created_at"])
        db.add(entry)
        counts["activity"] += 1

    db.commit()
    db.refresh(project)
    return {"project": project_out(project), "counts": counts}


# ---------- global search (Build 6) ----------

@router.get("/projects/{project_id}/search")
def search_project(project_id: int, q: str = "", db: Session = Depends(get_db),
                   user: models.User = Depends(current_user)):
    """Substring search across this project's stories (title, ref,
    description) and test cases (title, ref). Results are grouped; each
    case result carries its story so the UI can open it directly. An
    empty query returns no results."""
    get_project_or_404(db, project_id)
    query = (q or "").strip()
    if not query:
        return {"query": query, "stories": [], "cases": []}
    like = f"%{query.lower()}%"
    stories = (db.query(models.Story)
               .filter(models.Story.project_id == project_id,
                       or_(func.lower(models.Story.title).like(like),
                           func.lower(models.Story.ref).like(like),
                           func.lower(models.Story.description).like(like)))
               .order_by(models.Story.id).limit(20).all())
    cases = (db.query(models.TestCase)
             .join(models.Story, models.TestCase.story_id == models.Story.id)
             .filter(models.Story.project_id == project_id,
                     or_(func.lower(models.TestCase.title).like(like),
                         func.lower(models.TestCase.ref).like(like)))
             .order_by(models.TestCase.id).limit(20).all())
    case_results = []
    for c in cases:
        item = case_out(c)
        item["story_ref"] = c.story.ref
        item["story_title"] = c.story.title
        item["story"] = story_full(db, c.story)
        case_results.append(item)
    return {"query": query,
            "stories": [story_full(db, s) for s in stories],
            "cases": case_results}
