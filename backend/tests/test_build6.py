"""Build 6 tests: login rate limiting + lockout audit, password policy,
audit trail (key save, user create, admin-only listing), project
backup -> import round trip, and global search.

Run: cd backend && DATABASE_URL=sqlite:///./test_golden.db pytest tests/ -q
"""
import json
import os
import sys
import tempfile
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


def _register(client, role, name="Reg User", password="password123"):
    email = f"{role}{_stamp()}{os.getpid() % 997}@example.test"
    r = client.post("/api/auth/register", json={
        "email": email, "name": name, "password": password, "role": role})
    assert r.status_code == 201, r.text
    return email, {"Authorization": f"Bearer {r.json()['access_token']}"}


def _project(client, headers, key):
    r = client.post("/api/projects", headers=headers,
                    json={"key": key, "name": f"Project {key}", "description": ""})
    assert r.status_code == 201, r.text
    return r.json()["id"]


# ---------------------------------------------------------------------------
# 1. Login rate limiting: lockout after 5 failures, reset on success
# ---------------------------------------------------------------------------

def test_login_lockout_and_reset():
    with TestClient(app) as client:
        # --- lockout: 5 failures lock the email, even the correct
        # password is then refused with 429
        email, _ = _register(client, "qa", "Larry Lockout", password="correctpass1")
        for i in range(5):
            r = client.post("/api/auth/login",
                            json={"email": email, "password": f"wrongpass{i}"})
            assert r.status_code == 401, (i, r.text)
        r = client.post("/api/auth/login",
                        json={"email": email, "password": "correctpass1"})
        assert r.status_code == 429, r.text
        assert "Too many failed login attempts" in r.json()["detail"]
        r = client.post("/api/auth/login",
                        json={"email": email, "password": "wrongpass"})
        assert r.status_code == 429, r.text

        # the lockout wrote exactly one audit event naming the email
        _, admin = _register(client, "admin", "Ada Audit")
        r = client.get("/api/audit", headers=admin)
        assert r.status_code == 200, r.text
        lockouts = [e for e in r.json()
                    if e["action"] == "login_lockout" and e["target"] == email]
        assert len(lockouts) == 1, lockouts
        assert lockouts[0]["actor"] == email

        # --- reset on success: 4 failures, a success, 4 more failures,
        # still not locked (the success cleared the counter)
        email2, _ = _register(client, "qa", "Rita Reset", password="correctpass2")
        for i in range(4):
            r = client.post("/api/auth/login",
                            json={"email": email2, "password": f"wrongpass{i}"})
            assert r.status_code == 401
        _login(client, email2, "correctpass2")  # success resets
        for i in range(4):
            r = client.post("/api/auth/login",
                            json={"email": email2, "password": f"wrongpass{i}"})
            assert r.status_code == 401
        _login(client, email2, "correctpass2")  # still not locked


# ---------------------------------------------------------------------------
# 2. Password policy on user creation and registration
# ---------------------------------------------------------------------------

def test_password_policy():
    with TestClient(app) as client:
        _, admin = _register(client, "admin", "Ada Policy")

        def create(password):
            return client.post("/api/users", headers=admin, json={
                "name": "Policy Probe", "email": f"pol{_stamp()}{password[:4]}@example.test",
                "password": password, "role": "qa"})

        r = create("Ab1")
        assert r.status_code == 400, r.text
        assert "at least 10 characters" in r.json()["detail"]

        r = create("onlyletters")  # 11 letters, no digit
        assert r.status_code == 400, r.text
        assert "digit" in r.json()["detail"]

        r = create("12345678901")  # 11 digits, no letter
        assert r.status_code == 400, r.text
        assert "letter" in r.json()["detail"]

        r = create("goodpass123")
        assert r.status_code == 201, r.text

        # registration enforces the same policy
        r = client.post("/api/auth/register", json={
            "email": f"weak{_stamp()}@example.test", "name": "Weak",
            "password": "onlyletters", "role": "qa"})
        assert r.status_code == 400, r.text
        r = client.post("/api/auth/register", json={
            "email": f"strong{_stamp()}@example.test", "name": "Strong",
            "password": "goodpass123", "role": "qa"})
        assert r.status_code == 201, r.text


# ---------------------------------------------------------------------------
# 3. Audit trail: key save, integration token save, user create; admin only
# ---------------------------------------------------------------------------

def test_audit_trail():
    from app.core import ai_config, integrations_config

    tmpdir = tempfile.mkdtemp()
    env_path = os.path.join(tmpdir, ".env")
    old_override = os.environ.get("STLC_ENV_FILE")
    os.environ["STLC_ENV_FILE"] = env_path
    ai_config.reload()
    integrations_config.reload()
    FAKE_GROQ = "FAKEGROQKEYAUDIT999"
    FAKE_GH = "FAKEGITHUBTOKENAUDIT999"
    try:
        with TestClient(app) as client:
            admin_email, admin = _register(client, "admin", "Ada Trail")
            demo = _login(client)  # qa_lead: not an admin

            # save a fake Groq key (Settings route, qa_lead+admin allowed)
            r = client.put("/api/settings/providers", headers=admin,
                           json={"keys": {"groq": FAKE_GROQ}})
            assert r.status_code == 200, r.text
            assert FAKE_GROQ not in r.text

            # save a fake GitHub token
            r = client.put("/api/settings/integrations", headers=admin,
                           json={"github_token": FAKE_GH})
            assert r.status_code == 200, r.text
            assert FAKE_GH not in r.text

            # create a user as the admin
            mate_email = f"audited{_stamp()}@example.test"
            r = client.post("/api/users", headers=admin, json={
                "name": "Audited User", "email": mate_email,
                "password": "temppass123", "role": "qa"})
            assert r.status_code == 201, r.text

            # the trail, as the admin: all three events, secrets nowhere
            r = client.get("/api/audit", headers=admin)
            assert r.status_code == 200, r.text
            assert FAKE_GROQ not in r.text and FAKE_GH not in r.text
            events = [e for e in r.json() if e["actor"] == admin_email]
            by_action = {}
            for e in events:
                by_action.setdefault(e["action"], []).append(e)
            assert any(e["target"] == "Groq" for e in by_action.get("api_key_saved", [])), events
            assert any(e["target"] == "GitHub" for e in by_action.get("integration_token_saved", [])), events
            assert any(e["target"] == mate_email for e in by_action.get("user_created", [])), events
            # newest first
            ids = [e["id"] for e in r.json()]
            assert ids == sorted(ids, reverse=True)

            # admin-only: qa_lead and anonymous callers are refused
            assert client.get("/api/audit", headers=demo).status_code == 403
            assert client.get("/api/audit").status_code == 401
    finally:
        if old_override is None:
            os.environ.pop("STLC_ENV_FILE", None)
        else:
            os.environ["STLC_ENV_FILE"] = old_override
        ai_config.reload()
        integrations_config.reload()


# ---------------------------------------------------------------------------
# 4. Backup -> import round trip: lossless counts, no secret fields
# ---------------------------------------------------------------------------

_SECRET_WORDS = ("password", "api_key", "apikey", "secret", "token")


def _assert_no_secrets(node, path="$"):
    if isinstance(node, dict):
        for k, v in node.items():
            lowered = str(k).lower()
            assert not any(w in lowered for w in _SECRET_WORDS), \
                f"secret-looking key at {path}.{k}"
            _assert_no_secrets(v, f"{path}.{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            _assert_no_secrets(v, f"{path}[{i}]")


def test_backup_import_round_trip():
    with TestClient(app) as client:
        headers = _login(client)
        pid = _project(client, headers, _key("BKP"))

        r = client.post(f"/api/projects/{pid}/stories", headers=headers, json={
            "title": "Refund flow", "description": "Shoppers can request a refund.",
            "acceptance_criteria": "Refund is issued within 5 days\nThe refund page loads fast and works properly",
            "priority": "high", "points": 5})
        story = r.json()
        sid = story["id"]
        r = client.post(f"/api/projects/{pid}/sprints", headers=headers,
                        json={"name": "Backup Sprint", "goal": "probe"})
        sprint_id = r.json()["id"]
        client.patch(f"/api/stories/{sid}", headers=headers,
                     json={"sprint_id": sprint_id})
        r = client.post(f"/api/sprints/{sprint_id}/start", headers=headers)
        assert r.status_code == 200, r.text

        cases = client.get(f"/api/stories/{sid}/cases", headers=headers).json()
        assert len(cases) >= 2
        client.patch(f"/api/cases/{cases[0]['id']}", headers=headers,
                     json={"review_status": "accepted"})
        r = client.post(f"/api/sprints/{sprint_id}/runs", headers=headers,
                        json={"name": "Backup run"})
        run = r.json()
        r = client.post(f"/api/runs/{run['id']}/results", headers=headers,
                        json={"test_case_id": cases[0]["id"], "status": "pass",
                              "notes": "ok"})
        assert r.status_code == 200, r.text
        r = client.post(f"/api/projects/{pid}/leaks", headers=headers, json={
            "title": "Refund email never sent", "severity": "medium",
            "escape_phase": "test", "root_cause": "No case covered the email.",
            "story_id": sid})
        assert r.status_code == 201, r.text
        r = client.post(f"/api/stories/{sid}/comments", headers=headers,
                        json={"body": "Backup probe comment."})
        assert r.status_code == 201, r.text

        # --- backup
        r = client.get(f"/api/projects/{pid}/backup", headers=headers)
        assert r.status_code == 200, r.text
        assert "attachment" in r.headers.get("content-disposition", "")
        backup = r.json()
        assert backup["format"] == "stlc-studio-project-backup"
        assert backup["version"] == 1
        _assert_no_secrets(backup)
        assert "pbkdf2" not in r.text and "password_hash" not in r.text
        counts = {name: len(backup[name]) for name in
                  ("sprints", "stories", "cases", "runs", "results",
                   "ambiguities", "leaks", "comments", "activity")}
        assert counts["stories"] == 1 and counts["sprints"] == 1
        assert counts["cases"] == len(cases) and counts["runs"] == 1
        assert counts["results"] == 1 and counts["leaks"] == 1
        assert counts["comments"] == 1 and counts["ambiguities"] >= 1
        assert counts["activity"] >= 3  # created, sprint move, generation...

        # --- import creates a NEW project with the same entity counts
        r = client.post("/api/projects/import", headers=headers, json=backup)
        assert r.status_code == 201, r.text
        imported = r.json()
        new_pid = imported["project"]["id"]
        assert new_pid != pid
        assert imported["counts"] == counts, (imported["counts"], counts)

        # imported cases keep their review status; titles survive
        stories = client.get(f"/api/projects/{new_pid}/stories",
                             headers=headers).json()
        assert [s["title"] for s in stories] == ["Refund flow"]
        new_cases = client.get(f"/api/stories/{stories[0]['id']}/cases",
                               headers=headers).json()
        assert len(new_cases) == counts["cases"]
        assert sum(1 for c in new_cases if c["review_status"] == "accepted") == 1
        # refs were regenerated from the new project's key, consistently
        assert stories[0]["ref"].startswith(imported["project"]["key"] + "-")
        assert all(c["ref"].startswith(f"TC-{stories[0]['ref']}-")
                   for c in new_cases)

        # --- backing up the import reproduces the same counts (lossless)
        r = client.get(f"/api/projects/{new_pid}/backup", headers=headers)
        backup2 = r.json()
        counts2 = {name: len(backup2[name]) for name in counts}
        assert counts2 == counts, (counts2, counts)

        # a non-backup payload is refused
        r = client.post("/api/projects/import", headers=headers,
                        json={"format": "something-else", "version": 1})
        assert r.status_code == 400


# ---------------------------------------------------------------------------
# 5. Global search: stories and cases, by ref and by text
# ---------------------------------------------------------------------------

def test_search():
    with TestClient(app) as client:
        headers = _login(client)
        pid = _project(client, headers, _key("SRH"))
        other_pid = _project(client, headers, _key("OTH"))

        r = client.post(f"/api/projects/{pid}/stories", headers=headers, json={
            "title": "Zebra payment refund flow",
            "description": "A quixotic tale of striped refunds.",
            "acceptance_criteria": "Refund is issued within 5 days",
            "priority": "medium", "points": 2})
        story = r.json()
        r = client.post(f"/api/projects/{pid}/sprints", headers=headers,
                        json={"name": "Search Sprint", "goal": "probe"})
        sprint_id = r.json()["id"]
        client.patch(f"/api/stories/{story['id']}", headers=headers,
                     json={"sprint_id": sprint_id})
        client.post(f"/api/sprints/{sprint_id}/start", headers=headers)
        cases = client.get(f"/api/stories/{story['id']}/cases",
                           headers=headers).json()
        assert cases

        def search(project_id, q):
            r = client.get(f"/api/projects/{project_id}/search",
                           headers=headers, params={"q": q})
            assert r.status_code == 200, r.text
            return r.json()

        # story by ref, by title text (any case), by description text
        res = search(pid, story["ref"])
        assert [s["id"] for s in res["stories"]] == [story["id"]]
        res = search(pid, "ZEBRA")
        assert [s["id"] for s in res["stories"]] == [story["id"]]
        res = search(pid, "quixotic")
        assert [s["id"] for s in res["stories"]] == [story["id"]]

        # case by ref and by title text; the result carries its story
        res = search(pid, cases[0]["ref"])
        assert [c["id"] for c in res["cases"]] == [cases[0]["id"]]
        assert res["cases"][0]["story"]["id"] == story["id"]
        res = search(pid, "Refund is issued")
        assert any(c["story_id"] == story["id"] for c in res["cases"])

        # scoped to the project: the other project sees none of it
        res = search(other_pid, "ZEBRA")
        assert res["stories"] == [] and res["cases"] == []

        # empty query returns nothing; auth is required
        res = search(pid, "   ")
        assert res["stories"] == [] and res["cases"] == []
        assert client.get(f"/api/projects/{pid}/search",
                          params={"q": "zebra"}).status_code == 401
