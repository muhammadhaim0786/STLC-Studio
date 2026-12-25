"""Golden-path smoke test: register -> project -> story -> sprint -> start
(engine generates cases) -> review accepts -> run -> execute pass ->
traceability shows the link -> gate report renders READY.
Run: cd backend && DATABASE_URL=sqlite:///./test.db pytest tests/ -q
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_golden.db")

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


def test_golden_path():
    with TestClient(app) as client:
        # health + security headers
        r = client.get("/health")
        assert r.status_code == 200
        assert r.headers["X-Frame-Options"] == "DENY"

        # auth: seeded demo login
        r = client.post("/api/auth/login", json={"email": "demo@stlc.local", "password": "demo1234"})
        assert r.status_code == 200, r.text
        headers = {"Authorization": f"Bearer {r.json()['access_token']}"}

        # unauthenticated access is refused
        assert client.get("/api/projects").status_code == 401

        # project
        r = client.post("/api/projects", headers=headers,
                        json={"key": "SHOP", "name": "Smoke Shop", "description": "smoke"})
        assert r.status_code == 201, r.text
        project_id = r.json()["id"]

        # story with acceptance criteria
        r = client.post(f"/api/projects/{project_id}/stories", headers=headers, json={
            "title": "Password reset by email",
            "description": "As a user I can reset my password from a link sent to my email.",
            "acceptance_criteria": "Reset link is emailed within one minute\nLink expires after 30 minutes\nOld password stops working after reset",
            "priority": "critical", "points": 5})
        assert r.status_code == 201, r.text
        story = r.json()
        assert story["ref"] == "SHOP-101"

        # sprint, add story, start sprint -> engine generates cases
        r = client.post(f"/api/projects/{project_id}/sprints", headers=headers,
                        json={"name": "Sprint 1", "goal": "Reset flow"})
        sprint_id = r.json()["id"]
        r = client.patch(f"/api/stories/{story['id']}", headers=headers, json={"sprint_id": sprint_id})
        assert r.status_code == 200, r.text
        r = client.post(f"/api/sprints/{sprint_id}/start", headers=headers)
        assert r.status_code == 200, r.text
        generated = r.json()["engine"]["cases_generated"]
        assert generated[story["ref"]] >= 4, generated  # 3 criteria + negative + boundary

        # board shows the story with case counts
        r = client.get(f"/api/projects/{project_id}/board", headers=headers)
        todo = r.json()["columns"]["todo"]
        assert todo and todo[0]["cases"]["pending"] >= 4

        # review flow: accept one case, reject none yet
        r = client.get(f"/api/stories/{story['id']}/cases", headers=headers)
        cases = r.json()
        assert all(c["review_status"] == "pending" for c in cases)
        assert all(c["steps"] and c["expected_results"] and c["preconditions"] for c in cases)
        case_id = cases[0]["id"]
        r = client.patch(f"/api/cases/{case_id}", headers=headers, json={"review_status": "accepted"})
        assert r.json()["review_status"] == "accepted"

        # gate is BLOCKED while other cases for a critical story are fine but
        # this story has an accepted case; pending review shows as warning only.
        # execute: create run, mark the accepted case pass
        r = client.post(f"/api/sprints/{sprint_id}/runs", headers=headers, json={"name": "Run 1"})
        assert r.status_code == 201, r.text
        run_id = r.json()["id"]
        assert r.json()["cases"] == 1
        r = client.post(f"/api/runs/{run_id}/results", headers=headers,
                        json={"test_case_id": case_id, "status": "pass", "notes": "ok"})
        assert r.json()["status"] == "pass"

        # traceability shows story -> case -> pass
        r = client.get(f"/api/projects/{project_id}/traceability", headers=headers)
        row = r.json()["stories"][0]
        assert row["story_ref"] == story["ref"] and row["covered"] is True
        assert row["cases"][0]["latest_result"] == "pass"

        # gate report renders and is READY (warnings allowed for pending review)
        r = client.get(f"/api/projects/{project_id}/gate", headers=headers)
        gate = r.json()
        assert gate["gate"] == "READY", gate
        assert gate["stats"]["passed"] == 1

        # complete the sprint
        r = client.post(f"/api/sprints/{sprint_id}/complete", headers=headers)
        assert r.json()["status"] == "completed"

        # integrations are present as stubs
        r = client.get("/api/integrations", headers=headers)
        names = {i["provider"] for i in r.json()}
        assert names == {"linear", "github"}


# ---------------------------------------------------------------------------
# Build 2: ambiguity inbox, leak log + analytics, engine settings
# ---------------------------------------------------------------------------

import time  # noqa: E402


def _key(prefix):
    return f"{prefix}{int(time.time() * 1000) % 1000000}"


def _login(client, email="demo@stlc.local", password="demo1234"):
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _project_with_started_sprint(client, headers, key, criteria):
    r = client.post("/api/projects", headers=headers,
                    json={"key": key, "name": f"Project {key}", "description": ""})
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    r = client.post(f"/api/projects/{pid}/stories", headers=headers, json={
        "title": "Build 2 probe story", "description": "probe",
        "acceptance_criteria": criteria, "priority": "high", "points": 3})
    assert r.status_code == 201, r.text
    story = r.json()
    r = client.post(f"/api/projects/{pid}/sprints", headers=headers,
                    json={"name": "Sprint 1", "goal": "probe"})
    sprint_id = r.json()["id"]
    r = client.patch(f"/api/stories/{story['id']}", headers=headers, json={"sprint_id": sprint_id})
    assert r.status_code == 200, r.text
    r = client.post(f"/api/sprints/{sprint_id}/start", headers=headers)
    assert r.status_code == 200, r.text
    return pid, story, sprint_id, r.json()["engine"]


def test_ambiguity_flow():
    with TestClient(app) as client:
        headers = _login(client)
        criteria = ("The dashboard loads fast and works properly\n"
                    "User can export the monthly report\n"
                    "Admin sees exactly 3 summary cards")
        pid, story, sprint_id, engine = _project_with_started_sprint(
            client, headers, _key("AMB"), criteria)

        # engine flagged ambiguities on sprint start
        assert engine["ambiguities_flagged"][story["ref"]] >= 2, engine
        r = client.get(f"/api/projects/{pid}/ambiguities", headers=headers)
        items = r.json()
        categories = {i["category"] for i in items}
        assert "vague_term" in categories, items
        assert "no_measurable_outcome" in categories, items
        assert all(i["status"] == "open" for i in items)
        assert all(i["criterion_text"] and i["question"] for i in items)

        # board payload carries the open count for the AMBIGUOUS badge
        r = client.get(f"/api/projects/{pid}/board", headers=headers)
        card = r.json()["columns"]["todo"][0]
        assert card["ambiguities_open"] >= 2, card

        # answer one with a clarification, dismiss another
        r = client.patch(f"/api/ambiguities/{items[0]['id']}", headers=headers,
                         json={"action": "answer", "answer": "Fast means under 2 seconds for 95% of loads."})
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "answered"
        assert "2 seconds" in r.json()["answer"]
        # resolving twice is a conflict
        r = client.patch(f"/api/ambiguities/{items[0]['id']}", headers=headers,
                         json={"action": "dismiss"})
        assert r.status_code == 409
        # answering without a note is rejected
        r = client.patch(f"/api/ambiguities/{items[1]['id']}", headers=headers,
                         json={"action": "answer", "answer": "  "})
        assert r.status_code == 400
        r = client.patch(f"/api/ambiguities/{items[1]['id']}", headers=headers,
                         json={"action": "dismiss", "answer": "Covered by the export story."})
        assert r.json()["status"] == "dismissed"

        # open filter now excludes resolved items
        r = client.get(f"/api/projects/{pid}/ambiguities?status_filter=open", headers=headers)
        assert all(i["status"] == "open" for i in r.json())

        # a viewer can read but cannot resolve
        r = client.post("/api/auth/register", json={
            "email": f"viewer{int(time.time() * 1000)}@example.test", "name": "Vic Viewer",
            "password": "viewerpass1", "role": "viewer"})
        vheaders = {"Authorization": f"Bearer {r.json()['access_token']}"}
        remaining = client.get(f"/api/projects/{pid}/ambiguities?status_filter=open",
                               headers=headers).json()
        if remaining:
            r = client.patch(f"/api/ambiguities/{remaining[0]['id']}", headers=vheaders,
                             json={"action": "dismiss"})
            assert r.status_code == 403


def test_leak_log_and_analytics():
    with TestClient(app) as client:
        headers = _login(client)
        pid, story, sprint_id, engine = _project_with_started_sprint(
            client, headers, _key("LEAK"),
            "User can save a draft and see a confirmation message")

        # one defect caught in test: accept a case, run it, fail it
        cases = client.get(f"/api/stories/{story['id']}/cases", headers=headers).json()
        case_id = cases[0]["id"]
        client.patch(f"/api/cases/{case_id}", headers=headers, json={"review_status": "accepted"})
        run = client.post(f"/api/sprints/{sprint_id}/runs", headers=headers,
                          json={"name": "Regression"}).json()
        client.post(f"/api/runs/{run['id']}/results", headers=headers,
                    json={"test_case_id": case_id, "status": "fail", "notes": "caught in test"})

        # log an escaped defect linked to the story (sprint inherited)
        r = client.post(f"/api/projects/{pid}/leaks", headers=headers, json={
            "title": "Draft autosave lost work in production",
            "severity": "high", "escape_phase": "test",
            "root_cause": "No case covered autosave during a network drop.",
            "story_id": story["id"]})
        assert r.status_code == 201, r.text
        leak = r.json()
        assert leak["sprint_id"] == sprint_id and leak["story_ref"] == story["ref"]

        # invalid severity is a validation error
        r = client.post(f"/api/projects/{pid}/leaks", headers=headers, json={
            "title": "bad", "severity": "blocker", "escape_phase": "test"})
        assert r.status_code == 422

        # list + analytics
        r = client.get(f"/api/projects/{pid}/leaks", headers=headers)
        assert len(r.json()) == 1
        r = client.get(f"/api/projects/{pid}/leak-analytics", headers=headers)
        data = r.json()
        assert data["total_leaks"] == 1
        assert data["by_severity"]["high"] == 1
        assert data["by_escape_phase"]["test"] == 1
        row = next(s for s in data["per_sprint"] if s["sprint_id"] == sprint_id)
        assert row["leaks"] == 1 and row["caught_in_test"] == 1
        assert row["total_defects"] == 2 and row["leakage_rate"] == 50.0


def test_engine_settings():
    with TestClient(app) as client:
        headers = _login(client)  # demo user is qa_lead
        r = client.get("/api/settings/engine", headers=headers)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["provider"] == "template"  # no key configured in tests
        assert body["api_key_configured"] is False
        assert "api_key" not in body  # the key value itself is never exposed
        assert body["stats"]["cases_generated"] >= 1
        assert "acceptance_rate" in body["stats"]

        # a plain qa user may not see engine settings
        r = client.post("/api/auth/register", json={
            "email": f"qa{int(time.time() * 1000)}@example.test", "name": "Quinn QA",
            "password": "qapassword1", "role": "qa"})
        qheaders = {"Authorization": f"Bearer {r.json()['access_token']}"}
        r = client.get("/api/settings/engine", headers=qheaders)
        assert r.status_code == 403


# ---------------------------------------------------------------------------
# Build 3: provider registry, failover chain, Settings-managed keys
# ---------------------------------------------------------------------------

def test_provider_chain_settings():
    import tempfile

    from app.core import ai_config

    FAKE_GEMINI = "FAKEGEMINIKEY123456"
    FAKE_GROQ = "FAKEGROQKEY789012"
    tmpdir = tempfile.mkdtemp()
    env_path = os.path.join(tmpdir, ".env")
    old_override = os.environ.get("STLC_ENV_FILE")
    os.environ["STLC_ENV_FILE"] = env_path
    ai_config.reload()
    try:
        with TestClient(app) as client:
            headers = _login(client)  # demo user is qa_lead

            # initial state: no keys anywhere, default chain order
            r = client.get("/api/settings/providers", headers=headers)
            assert r.status_code == 200, r.text
            body = r.json()
            assert body["ai_enabled"] is False
            assert body["active_chain"] == []
            assert [p["id"] for p in body["providers"]] == [
                "gemini", "groq", "openrouter", "mistral",
                "sambanova", "cohere", "nvidia", "openai"]
            assert all(p["configured"] is False for p in body["providers"])
            r = client.get("/api/settings/engine", headers=headers)
            assert r.json()["provider"] == "template"

            # save a fake Gemini key: persists to .env (0600), never echoed
            r = client.put("/api/settings/providers", headers=headers,
                           json={"keys": {"gemini": FAKE_GEMINI}})
            assert r.status_code == 200, r.text
            assert FAKE_GEMINI not in r.text
            saved = open(env_path).read()
            assert f"GEMINI_API_KEY={FAKE_GEMINI}" in saved
            assert (os.stat(env_path).st_mode & 0o777) == 0o600
            r = client.get("/api/settings/providers", headers=headers)
            assert FAKE_GEMINI not in r.text
            gem = next(p for p in r.json()["providers"] if p["id"] == "gemini")
            assert gem["configured"] is True and gem["model"] == "gemini-2.0-flash"
            assert r.json()["active_chain"] == ["gemini"]
            assert r.json()["ai_enabled"] is True

            # hot reload in the same process: engine now resolves the chain
            r = client.get("/api/settings/engine", headers=headers)
            eng = r.json()
            assert eng["provider"] == "llm" and eng["chain"] == ["gemini"], eng
            assert eng["ai_enabled"] is True and eng["api_key_configured"] is True

            # unknown provider ids are rejected
            r = client.put("/api/settings/providers", headers=headers,
                           json={"keys": {"nosuch": "x"}})
            assert r.status_code == 400

            # second key + chain reorder via PUT is reflected by GET
            new_chain = ["groq", "gemini", "openrouter", "mistral",
                         "sambanova", "cohere", "nvidia", "openai"]
            r = client.put("/api/settings/providers", headers=headers,
                           json={"keys": {"groq": FAKE_GROQ}, "chain": new_chain})
            assert r.status_code == 200, r.text
            assert FAKE_GROQ not in r.text
            assert r.json()["chain"] == new_chain
            assert r.json()["active_chain"] == ["groq", "gemini"]
            saved = open(env_path).read()
            assert "AI_CHAIN=groq,gemini" in saved

            # test endpoint with a stored fake key: fails cleanly, no echo
            r = client.post("/api/settings/providers/test", headers=headers,
                            json={"provider": "groq"})
            assert r.status_code == 200, r.text
            assert r.json()["ok"] is False
            assert FAKE_GROQ not in r.text

            # clearing one of two keys is fine; clearing the last is not
            r = client.put("/api/settings/providers", headers=headers,
                           json={"keys": {"gemini": None}})
            assert r.status_code == 200, r.text
            r = client.put("/api/settings/providers", headers=headers,
                           json={"keys": {"groq": None}})
            assert r.status_code == 400
            r = client.get("/api/settings/providers", headers=headers)
            assert r.json()["active_chain"] == ["groq"]

            # sprint start with two fake-key providers: both fail, the
            # template provider serves, and the summary says so
            r = client.put("/api/settings/providers", headers=headers,
                           json={"keys": {"gemini": FAKE_GEMINI}})
            assert r.status_code == 200, r.text
            pid, story, sprint_id, engine = _project_with_started_sprint(
                client, headers, _key("CHN"),
                "User can check out with a saved card and sees a confirmation")
            assert engine["provider"] == "llm", engine
            assert engine["chain"] == ["groq", "gemini"], engine
            assert engine["provider_used"] == "template", engine
            assert engine["cases_generated"][story["ref"]] >= 3, engine

            # a viewer is forbidden from all three provider endpoints
            r = client.post("/api/auth/register", json={
                "email": f"viewer{int(time.time() * 1000)}@example.test",
                "name": "Vic Viewer", "password": "viewerpass1", "role": "viewer"})
            vheaders = {"Authorization": f"Bearer {r.json()['access_token']}"}
            assert client.get("/api/settings/providers", headers=vheaders).status_code == 403
            assert client.put("/api/settings/providers", headers=vheaders,
                              json={"keys": {"groq": "x"}}).status_code == 403
            assert client.post("/api/settings/providers/test", headers=vheaders,
                               json={"provider": "groq"}).status_code == 403
    finally:
        if old_override is None:
            os.environ.pop("STLC_ENV_FILE", None)
        else:
            os.environ["STLC_ENV_FILE"] = old_override
        ai_config.reload()
