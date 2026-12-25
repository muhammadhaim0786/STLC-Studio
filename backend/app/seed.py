"""Seed data: FICTIONAL demo data only (PRD Sec. 14: no real company data).
Demo login: demo@stlc.local / demo1234
"""
from sqlalchemy.orm import Session

from . import models
from .core.security import hash_password

DEMO_EMAIL = "demo@stlc.local"
DEMO_PASSWORD = "demo1234"


def seed(db: Session) -> None:
    if db.query(models.User).filter_by(email=DEMO_EMAIL).first():
        return
    user = models.User(email=DEMO_EMAIL, name="Demo QA Lead",
                       password_hash=hash_password(DEMO_PASSWORD), role="qa_lead")
    db.add(user)
    db.flush()
    project = models.Project(key="DEMO", name="Demo Shop (fictional)",
                             description="Fictional demo project used to explore STLC Studio.",
                             owner_id=user.id)
    db.add(project)
    db.flush()
    sprint = models.Sprint(project_id=project.id, name="Sprint 1",
                           goal="Checkout basics work end to end", status="planned")
    db.add(sprint)
    db.flush()
    stories = [
        ("Guest checkout", "As a guest I can buy without creating an account.",
         "Guest can complete checkout without signing up\nOrder confirmation number is shown after payment\nCart items survive until checkout completes",
         "high", 5),
        ("Promo codes", "As a shopper I can apply a promo code to my cart.",
         "A valid code reduces the total by the stated percentage\nAn expired code shows a clear message\nOnly one code can be applied per order\nPromo page loads fast and discounts are applied properly",
         "medium", 3),
    ]
    for title, desc, criteria, priority, points in stories:
        count = db.query(models.Story).filter_by(project_id=project.id).count()
        db.add(models.Story(project_id=project.id, sprint_id=sprint.id,
                            ref=f"DEMO-{101 + count}", title=title, description=desc,
                            acceptance_criteria=criteria, priority=priority, points=points))
        db.flush()  # SessionLocal runs with autoflush=False; flush so the
        # next iteration's count sees this story and refs stay unique.
    db.commit()
