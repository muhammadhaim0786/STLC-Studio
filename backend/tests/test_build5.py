"""Build 5 tests: dashboard aggregates, team management (admin only,
last-admin protection, deactivated login), story comments + activity trail.

Run: cd backend && DATABASE_URL=sqlite:///./test_golden.db pytest tests/ -q
"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_golden.db")

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


def _key(prefix):
    return f"{prefix}{int(time.time() * 1000) % 1000000}"


def _stamp():
    return int(time.time() * 1000)


def _login(client, email="demo@stlc.local", password="demo1234"):
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _register(client, role, name="Reg User"):
    email = f"{role}{_stamp()}@example.test"
    r = client.post("/api/auth/register", json={
        "email": email, "name": name, "password": "password123", "role": role})
    assert r.status_code == 201, r.text
    return email, {"Authorization": f"Bearer {r.json()['access_token']}"}


def _project(client, headers, key):
    r = client.post("/api/projects", headers=headers,
                    json={"key": key, "name": f"Project {key}", "description": ""})
    assert r.status_code == 201, r.text
    return r.json()["id"]


# ---------------------------------------------------------------------------
# 1. Dashboard aggregates match the actions seeded through the API
# ---------------------------------------------------------------------------

def test_dashboard_aggregates():
    with TestClient(app) as client:
        headers = _login(client)
        pid = _project(client, headers, _key("DSH"))

        # empty project: honest empty states, no invented numbers
        r = client.get(f"/api/projects/{pid}/dashboard", headers=headers)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["sprint"]["active_sprint"] is None
        assert d["sprint"]["scope"] == "project"
        assert d["sprint"]["total_stories"] == 0
        assert d["sprint"]["progress_percent"] is None
        assert d["engine"]["cases_generated"] == 0
        assert d["engine"]["pending_review"] == 0
        assert d["engine"]["acceptance_rate"] is None
        assert d["quality"]["stories_total"] == 0
        assert d["quality"]["coverage_percent"] is None
        assert d["leaks"]["total"] == 0
        assert d["leaks"]["top_escape_phase"] is None
        assert d["leaks"]["current_sprint"] is None

        # one high-priority story -> sprint -> start (engine writes cases)
        r = client.post(f"/api/projects/{pid}/stories", headers=headers, json={
            "title": "Checkout totals", "description": "probe",
            "acceptance_criteria": "Cart total includes tax\nReceipt shows the total paid",
            "priority": "high", "points": 3})
        story = r.json()
        r = client.post(f"/api/projects/{pid}/sprints", headers=headers,
                        json={"name": "Dash Sprint", "goal": "probe"})
        sprint_id = r.json()["id"]
        client.patch(f"/api/stories/{story['id']}", headers=headers,
                     json={"sprint_id": sprint_id})
        r = client.post(f"/api/sprints/{sprint_id}/start", headers=headers)
        total_cases = r.json()["engine"]["cases_generated"][story["ref"]]
        assert total_cases >= 3

        # review: accept one, reject one; move the story to done
        cases = client.get(f"/api/stories/{story['id']}/cases", headers=headers).json()
        client.patch(f"/api/cases/{cases[0]['id']}", headers=headers,
                     json={"review_status": "accepted"})
        client.patch(f"/api/cases/{cases[1]['id']}", headers=headers,
                     json={"review_status": "rejected"})
        client.patch(f"/api/stories/{story['id']}", headers=headers,
                     json={"status": "done"})

        # one escaped defect against the story (sprint inherited)
        r = client.post(f"/api/projects/{pid}/leaks", headers=headers, json={
            "title": "Tax missing on receipts in production",
            "severity": "high", "escape_phase": "requirements",
            "root_cause": "Criterion never mentioned tax on the receipt.",
            "story_id": story["id"]})
        assert r.status_code == 201, r.text

        r = client.get(f"/api/projects/{pid}/dashboard", headers=headers)
        d = r.json()
        # sprint card
        assert d["sprint"]["scope"] == "sprint"
        assert d["sprint"]["active_sprint"]["name"] == "Dash Sprint"
        assert d["sprint"]["stories_by_status"] == {
            "todo": 0, "in_progress": 0, "in_review": 0, "done": 1}
        assert d["sprint"]["total_stories"] == 1
        assert d["sprint"]["progress_percent"] == 100.0
        # engine card
        assert d["engine"]["cases_generated"] == total_cases
        assert d["engine"]["cases_total"] == total_cases
        assert d["engine"]["accepted"] == 1
        assert d["engine"]["rejected"] == 1
        assert d["engine"]["pending_review"] == total_cases - 2
        assert d["engine"]["acceptance_rate"] == 50.0
        assert d["engine"]["provider"] == "template"
        assert d["engine"]["provider_used"] == "template"
        # quality card: story has an accepted case, nothing failing -> READY
        assert d["quality"]["gate"] == "READY"
        assert d["quality"]["blocker_count"] == 0
        assert d["quality"]["stories_total"] == 1
        assert d["quality"]["stories_covered"] == 1
        assert d["quality"]["coverage_percent"] == 100.0
        # leaks card
        assert d["leaks"]["total"] == 1
        assert d["leaks"]["top_escape_phase"] == "requirements"
        assert d["leaks"]["current_sprint"]["sprint_name"] == "Dash Sprint"
        assert d["leaks"]["current_sprint"]["leaks"] == 1

        # dashboard requires auth
        assert client.get(f"/api/projects/{pid}/dashboard").status_code == 401


# ---------------------------------------------------------------------------
# 2. Team management: admin only, CRUD, last-admin guard, deactivated login
# ---------------------------------------------------------------------------

def test_team_management():
    with TestClient(app) as client:
        _, admin = _register(client, "admin", "Ada Admin")
        demo = _login(client)  # qa_lead: not an admin

        # non-admins cannot touch the team endpoints
        assert client.get("/api/users", headers=demo).status_code == 403
        assert client.post("/api/users", headers=demo, json={
            "name": "Nope", "email": f"nope{_stamp()}@example.test",
            "password": "password123", "role": "qa"}).status_code == 403

        # create a user; the response never carries password material
        email = f"teammate{_stamp()}@example.test"
        r = client.post("/api/users", headers=admin, json={
            "name": "Tess Teammate", "email": email,
            "password": "temppass123", "role": "qa"})
        assert r.status_code == 201, r.text
        created = r.json()
        assert created["email"] == email and created["role"] == "qa"
        assert created["is_active"] is True
        assert "password" not in r.text and "pbkdf2" not in r.text
        uid = created["id"]

        # duplicate email is a conflict; invalid role is a validation error
        r = client.post("/api/users", headers=admin, json={
            "name": "Dupe", "email": email, "password": "temppass123", "role": "qa"})
        assert r.status_code == 409
        r = client.post("/api/users", headers=admin, json={
            "name": "Bad", "email": f"bad{_stamp()}@example.test",
            "password": "temppass123", "role": "superuser"})
        assert r.status_code == 422

        # the new user can log in with the temporary password
        mate = _login(client, email, "temppass123")

        # list shows everyone, still without secrets
        r = client.get("/api/users", headers=admin)
        assert r.status_code == 200
        assert any(u["id"] == uid for u in r.json())
        assert "pbkdf2" not in r.text and "password_hash" not in r.text

        # role change works
        r = client.patch(f"/api/users/{uid}", headers=admin, json={"role": "qa_lead"})
        assert r.status_code == 200 and r.json()["role"] == "qa_lead"

        # deactivation blocks login AND invalidates the existing token
        r = client.patch(f"/api/users/{uid}", headers=admin, json={"is_active": False})
        assert r.status_code == 200 and r.json()["is_active"] is False
        r = client.post("/api/auth/login",
                        json={"email": email, "password": "temppass123"})
        assert r.status_code == 401
        assert client.get("/api/auth/me", headers=mate).status_code == 401

        # reactivation restores login
        r = client.patch(f"/api/users/{uid}", headers=admin, json={"is_active": True})
        assert r.status_code == 200
        _login(client, email, "temppass123")

        # last-admin protection: there may be other admins from other tests,
        # so deactivate/demote every OTHER active admin first, then the
        # remaining one must refuse both operations.
        users = client.get("/api/users", headers=admin).json()
        others = [u for u in users if u["role"] == "admin" and u["is_active"]
                  and u["email"] != _admin_email(admin, client)]
        for other in others:
            r = client.patch(f"/api/users/{other['id']}", headers=admin,
                             json={"is_active": False})
            assert r.status_code == 200, r.text
        me_id = client.get("/api/auth/me", headers=admin).json()["id"]
        r = client.patch(f"/api/users/{me_id}", headers=admin,
                         json={"is_active": False})
        assert r.status_code == 400, r.text
        r = client.patch(f"/api/users/{me_id}", headers=admin, json={"role": "qa"})
        assert r.status_code == 400, r.text
        # ...but with a second active admin in place, demotion is allowed
        r = client.post("/api/users", headers=admin, json={
            "name": "Second Admin", "email": f"admin2{_stamp()}@example.test",
            "password": "temppass123", "role": "admin"})
        assert r.status_code == 201, r.text
        r = client.patch(f"/api/users/{me_id}", headers=admin, json={"role": "qa"})
        assert r.status_code == 200, r.text


def _admin_email(headers, client):
    return client.get("/api/auth/me", headers=headers).json()["email"]


# ---------------------------------------------------------------------------
# 3. Comments CRUD + permissions, and the activity trail
# ---------------------------------------------------------------------------

def test_comments_and_activity():
    with TestClient(app) as client:
        headers = _login(client)
        pid = _project(client, headers, _key("CMT"))
        r = client.post(f"/api/projects/{pid}/stories", headers=headers, json={
            "title": "Commented story", "description": "probe",
            "acceptance_criteria": "User sees a confirmation after saving",
            "priority": "medium", "points": 2})
        story = r.json()
        sid = story["id"]

        # activity so far: just the creation event
        r = client.get(f"/api/stories/{sid}/activity", headers=headers)
        events = [a["event"] for a in r.json()]
        assert events == ["created"], events

        # move to a sprint, change status, start the sprint
        r = client.post(f"/api/projects/{pid}/sprints", headers=headers,
                        json={"name": "Collab Sprint", "goal": "probe"})
        sprint_id = r.json()["id"]
        client.patch(f"/api/stories/{sid}", headers=headers,
                     json={"sprint_id": sprint_id})
        client.patch(f"/api/stories/{sid}", headers=headers,
                     json={"status": "in_progress"})
        r = client.post(f"/api/sprints/{sprint_id}/start", headers=headers)
        assert r.status_code == 200, r.text

        # accept a case -> a review-decision event lands on the story
        cases = client.get(f"/api/stories/{sid}/cases", headers=headers).json()
        assert cases
        client.patch(f"/api/cases/{cases[0]['id']}", headers=headers,
                     json={"review_status": "accepted"})

        r = client.get(f"/api/stories/{sid}/activity", headers=headers)
        trail = r.json()
        events = [a["event"] for a in trail]
        assert events == ["created", "sprint_changed", "status_changed",
                          "cases_generated", "case_reviewed"], events
        gen = next(a for a in trail if a["event"] == "cases_generated")
        assert "generated" in gen["detail"] and gen["actor_name"] is None
        review = next(a for a in trail if a["event"] == "case_reviewed")
        assert "accepted" in review["detail"]
        assert review["actor_name"] == "Demo QA Lead"
        stamps = [a["created_at"] for a in trail]
        assert stamps == sorted(stamps)  # chronological

        # comments: the demo user posts, a second user replies
        r = client.post(f"/api/stories/{sid}/comments", headers=headers,
                        json={"body": "Kickoff note: watch the confirmation copy."})
        assert r.status_code == 201, r.text
        mine = r.json()
        assert mine["author_name"] == "Demo QA Lead"
        assert mine["body"].startswith("Kickoff note")

        qa_email, qa = _register(client, "qa", "Quinn Commenter")
        r = client.post(f"/api/stories/{sid}/comments", headers=qa,
                        json={"body": "Agreed, checking it today."})
        assert r.status_code == 201, r.text
        theirs = r.json()

        r = client.get(f"/api/stories/{sid}/comments", headers=headers)
        bodies = [c["body"] for c in r.json()]
        assert bodies == ["Kickoff note: watch the confirmation copy.",
                          "Agreed, checking it today."], bodies

        # empty comments are rejected
        r = client.post(f"/api/stories/{sid}/comments", headers=headers,
                        json={"body": "   "})
        assert r.status_code in (400, 422)

        # a viewer cannot comment at all
        _, viewer = _register(client, "viewer", "Vic Viewer")
        r = client.post(f"/api/stories/{sid}/comments", headers=viewer,
                        json={"body": "viewer attempting to write"})
        assert r.status_code == 403

        # delete permissions: a stranger cannot, the author can, an admin can
        r = client.delete(f"/api/comments/{mine['id']}", headers=qa)
        assert r.status_code == 403
        r = client.delete(f"/api/comments/{theirs['id']}", headers=qa)
        assert r.status_code == 204
        _, admin = _register(client, "admin", "Ada Admin")
        r = client.delete(f"/api/comments/{mine['id']}", headers=admin)
        assert r.status_code == 204
        r = client.get(f"/api/stories/{sid}/comments", headers=headers)
        assert r.json() == []
        # deleting a missing comment is a 404
        assert client.delete(f"/api/comments/{mine['id']}",
                             headers=admin).status_code == 404
