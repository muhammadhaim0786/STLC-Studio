"""Build 4 tests: chain timeout tuning, real GitHub/Linear integrations
(mocked transports, fake secrets only), and case export.

Run: cd backend && DATABASE_URL=sqlite:///./test_golden.db pytest tests/ -q
"""
import json
import os
import sys
import time
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_golden.db")

import httpx  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


def _key(prefix):
    return f"{prefix}{int(time.time() * 1000) % 1000000}"


def _login(client, email="demo@stlc.local", password="demo1234"):
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


# ---------------------------------------------------------------------------
# 1. Chain timeout tuning: transport failure skips the repair retry
# ---------------------------------------------------------------------------

_VALID_JSON = json.dumps({
    "cases": [{
        "title": "User can sign in with valid credentials",
        "preconditions": "A demo account exists",
        "steps": ["Open the sign-in page", "Enter valid credentials", "Submit"],
        "expected_results": ["The dashboard is shown"],
        "test_data": "demo.qa@example.test",
        "priority": "high",
    }],
    "ambiguities": [],
})


class _FakeResp:
    def __init__(self, content):
        self.status_code = 200
        self._content = content

    def raise_for_status(self):
        return None

    def json(self):
        return {"choices": [{"message": {"content": self._content}}]}


def _entry(pid, host):
    return {"id": pid, "name": pid, "base_url": f"https://{host}",
            "model": "fake-model", "api_key": "fake-key"}


def _story():
    return SimpleNamespace(
        id=987001, title="Sign in",
        description="Users sign in with email and password.",
        acceptance_criteria="User can sign in and sees the dashboard")


def test_chain_transport_failure_skips_repair(monkeypatch):
    from app.engine.provider import LLMProvider

    calls = []

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append((url, timeout))
        if "timeout.example" in url:
            raise httpx.ReadTimeout("timed out")
        if "refused.example" in url:
            raise httpx.ConnectError("connection refused")
        return _FakeResp(_VALID_JSON)

    monkeypatch.setattr(httpx, "post", fake_post)
    provider = LLMProvider(chain=[_entry("slow", "timeout.example"),
                                  _entry("down", "refused.example"),
                                  _entry("good", "good.example")])
    cases = provider.generate(_story())
    assert cases and cases[0].title.startswith("User can sign in")
    assert provider.provider_used == "good"
    # each dead provider was tried exactly once (no repair retry), the
    # healthy one once, and every attempt used the tuned 30s timeout
    assert [u for u, _ in calls] == ["https://timeout.example/chat/completions",
                                     "https://refused.example/chat/completions",
                                     "https://good.example/chat/completions"]
    assert all(t == 30 for _, t in calls), calls
    assert LLMProvider.ATTEMPT_TIMEOUT == 30


def test_chain_malformed_output_gets_one_repair(monkeypatch):
    from app.engine.provider import LLMProvider

    calls = []

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append(url)
        if "bad.example" in url:
            return _FakeResp("this is not json at all")
        return _FakeResp(_VALID_JSON)

    monkeypatch.setattr(httpx, "post", fake_post)
    provider = LLMProvider(chain=[_entry("bad", "bad.example"),
                                  _entry("good", "good.example")])
    cases = provider.generate(_story())
    assert cases and provider.provider_used == "good"
    bad_calls = [u for u in calls if "bad.example" in u]
    assert len(bad_calls) == 2, calls  # main attempt + exactly one repair


# ---------------------------------------------------------------------------
# Shared fake-transport helpers for the integration tests
# ---------------------------------------------------------------------------

class _JsonResp:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.text = json.dumps(payload)

    def json(self):
        return self._payload


@pytest.fixture()
def int_env(tmp_path, monkeypatch):
    """Point the integrations config at a throwaway .env and reset state."""
    from app.core import integrations_config

    env_path = tmp_path / ".env"
    monkeypatch.setenv("STLC_ENV_FILE", str(env_path))
    integrations_config.reload()
    yield env_path
    integrations_config.reload()


def _save_integrations(client, headers, **kwargs):
    r = client.put("/api/settings/integrations", headers=headers, json=kwargs)
    assert r.status_code == 200, r.text
    return r


# ---------------------------------------------------------------------------
# 2. GitHub import with a mocked transport + dedup
# ---------------------------------------------------------------------------

FAKE_GH_TOKEN = "FAKEGITHUBTOKEN123"
FAKE_LINEAR_KEY = "FAKELINEARKEY456"

_GH_ISSUES = [
    {"id": 1001, "number": 7, "title": "Checkout total ignores discount",
     "body": "Steps: apply code, pay, total is wrong.",
     "labels": [{"name": "bug"}, {"name": "priority: high"}],
     "html_url": "https://github.com/acme/shop/issues/7"},
    {"id": 1002, "number": 8, "title": "Add wishlist",
     "body": "Users want a wishlist.", "labels": [],
     "html_url": "https://github.com/acme/shop/issues/8"},
    # the issues endpoint also returns PRs; they must be filtered out
    {"id": 1003, "number": 9, "title": "Fix totals PR",
     "body": "", "labels": [], "pull_request": {"url": "https://api.github.com/x"},
     "html_url": "https://github.com/acme/shop/pull/9"},
]


def test_github_import_and_dedup(int_env, monkeypatch):
    from app.integrations import github as gh

    def fake_get(url, headers=None, params=None, timeout=None):
        assert headers["Authorization"] == f"Bearer {FAKE_GH_TOKEN}"
        if url.endswith("/user"):
            return _JsonResp({"login": "octocat", "name": "Octo Cat"})
        if url.endswith("/issues"):
            return _JsonResp(_GH_ISSUES)
        raise AssertionError(f"unexpected GET {url}")

    monkeypatch.setattr(gh.httpx, "get", fake_get)

    with TestClient(app) as client:
        headers = _login(client)
        r = _save_integrations(client, headers, github_token=FAKE_GH_TOKEN)
        assert FAKE_GH_TOKEN not in r.text
        assert r.json()["github"]["configured"] is True
        saved = int_env.read_text()
        assert f"GITHUB_TOKEN={FAKE_GH_TOKEN}" in saved
        assert (os.stat(int_env).st_mode & 0o777) == 0o600

        # test endpoint reports the login, never the token
        r = client.post("/api/settings/integrations/github/test",
                        headers=headers, json={})
        assert r.status_code == 200 and r.json()["ok"] is True
        assert r.json()["login"] == "octocat"
        assert FAKE_GH_TOKEN not in r.text

        # project + repo, then import twice: second run is all duplicates
        key = _key("GH")
        r = client.post("/api/projects", headers=headers,
                        json={"key": key, "name": "GH import", "github_repo": "acme/shop"})
        assert r.status_code == 201, r.text
        pid = r.json()["id"]
        assert r.json()["github_repo"] == "acme/shop"

        r = client.post(f"/api/projects/{pid}/integrations/github/import", headers=headers)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["imported"] == 2 and body["skipped"] == 0, body
        titles = {s["title"] for s in body["stories"]}
        assert titles == {"Checkout total ignores discount", "Add wishlist"}
        first = next(s for s in body["stories"] if s["title"].startswith("Checkout"))
        assert first["priority"] == "high"  # from the "priority: high" label
        assert first["external_source"] == "github"
        assert first["external_id"] == "1001"

        r = client.post(f"/api/projects/{pid}/integrations/github/import", headers=headers)
        body = r.json()
        assert body["imported"] == 0 and body["skipped"] == 2, body

        backlog = client.get(f"/api/projects/{pid}/backlog", headers=headers).json()
        assert len(backlog) == 2

        # a viewer may not write integration settings
        r = client.post("/api/auth/register", json={
            "email": f"viewer{int(time.time() * 1000)}@example.test",
            "name": "Vic Viewer", "password": "viewerpass1", "role": "viewer"})
        vheaders = {"Authorization": f"Bearer {r.json()['access_token']}"}
        assert client.get("/api/settings/integrations", headers=vheaders).status_code == 403
        assert client.put("/api/settings/integrations", headers=vheaders,
                          json={"github_token": "x"}).status_code == 403
        assert client.post("/api/settings/integrations/github/test", headers=vheaders,
                           json={}).status_code == 403


def test_github_pull_request_linking(int_env, monkeypatch):
    from app.integrations import github as gh

    with TestClient(app) as client:
        headers = _login(client)
        _save_integrations(client, headers, github_token=FAKE_GH_TOKEN)
        key = _key("GH")
        r = client.post("/api/projects", headers=headers,
                        json={"key": key, "name": "PR link", "github_repo": "acme/shop"})
        pid = r.json()["id"]
        r = client.post(f"/api/projects/{pid}/stories", headers=headers,
                        json={"title": "Discount totals", "description": "",
                              "acceptance_criteria": "", "priority": "high", "points": 3})
        story = r.json()
        assert story["ref"].endswith("-101")
        ref = story["ref"]

        prs = [
            {"number": 21, "title": f"{ref}: fix discount totals", "state": "closed",
             "merged_at": "2026-12-01T10:00:00Z",
             "head": {"ref": f"fix/{ref.lower()}-discount"},
             "html_url": "https://github.com/acme/shop/pull/21"},
            {"number": 22, "title": "Unrelated cleanup", "state": "open",
             "merged_at": None, "head": {"ref": "chore/cleanup"},
             "html_url": "https://github.com/acme/shop/pull/22"},
            {"number": 23, "title": "Wishlist backend", "state": "open",
             "merged_at": None, "head": {"ref": "feature/other-102-wishlist"},
             "html_url": "https://github.com/acme/shop/pull/23"},
        ]

        def fake_get(url, headers=None, params=None, timeout=None):
            if url.endswith("/pulls"):
                return _JsonResp(prs)
            raise AssertionError(f"unexpected GET {url}")

        monkeypatch.setattr(gh.httpx, "get", fake_get)

        r = client.get(f"/api/stories/{story['id']}/pull-requests", headers=headers)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["configured"] is True and body["error"] is None
        assert len(body["linked"]) == 1, body
        assert body["linked"][0]["number"] == 21
        assert body["linked"][0]["state"] == "merged"

        # GitHub down: graceful payload, still HTTP 200
        def dead_get(url, headers=None, params=None, timeout=None):
            raise httpx.ConnectError("no route")

        monkeypatch.setattr(gh.httpx, "get", dead_get)
        r = client.get(f"/api/stories/{story['id']}/pull-requests", headers=headers)
        assert r.status_code == 200
        assert r.json() == {"configured": True, "linked": [], "error": "GitHub unreachable"}


# ---------------------------------------------------------------------------
# 3. Linear import with a mocked transport + dedup
# ---------------------------------------------------------------------------

_LINEAR_PAYLOAD = {
    "data": {"issues": {"nodes": [
        {"id": "lin-uuid-1", "identifier": "ENG-1", "title": "SSO login broken",
         "description": "SAML redirect loops.", "priority": 1,
         "url": "https://linear.app/acme/issue/ENG-1",
         "state": {"type": "started"}, "labels": {"nodes": [{"name": "bug"}]}},
        {"id": "lin-uuid-2", "identifier": "ENG-2", "title": "Old done ticket",
         "description": "", "priority": 0, "url": "https://linear.app/acme/issue/ENG-2",
         "state": {"type": "completed"}, "labels": {"nodes": []}},
        {"id": "lin-uuid-3", "identifier": "ENG-3", "title": "Export to PDF",
         "description": "Reports need PDF export.", "priority": 4,
         "url": "https://linear.app/acme/issue/ENG-3",
         "state": {"type": "unstarted"}, "labels": {"nodes": []}},
    ]}}
}


def test_linear_import_and_dedup(int_env, monkeypatch):
    from app.integrations import linear as lin

    def fake_post(url, headers=None, json=None, timeout=None):
        assert headers["Authorization"] == FAKE_LINEAR_KEY
        if "viewer" in json["query"]:
            return _JsonResp({"data": {"viewer": {"id": "u1", "name": "Lin User",
                                                   "email": "lin@example.test"}}})
        return _JsonResp(_LINEAR_PAYLOAD)

    monkeypatch.setattr(lin.httpx, "post", fake_post)

    with TestClient(app) as client:
        headers = _login(client)
        r = _save_integrations(client, headers, linear_api_key=FAKE_LINEAR_KEY,
                               team_id="team-42")
        assert FAKE_LINEAR_KEY not in r.text
        state = r.json()
        assert state["linear"]["configured"] is True
        assert state["linear"]["team_id"] == "team-42"
        assert f"LINEAR_API_KEY={FAKE_LINEAR_KEY}" in int_env.read_text()

        r = client.post("/api/settings/integrations/linear/test",
                        headers=headers, json={})
        assert r.status_code == 200 and r.json()["ok"] is True
        assert r.json()["name"] == "Lin User"
        assert FAKE_LINEAR_KEY not in r.text

        key = _key("LN")
        r = client.post("/api/projects", headers=headers,
                        json={"key": key, "name": "Linear import"})
        pid = r.json()["id"]

        r = client.post(f"/api/projects/{pid}/integrations/linear/import", headers=headers)
        assert r.status_code == 200, r.text
        body = r.json()
        # the completed issue is skipped by the client, so 2 import
        assert body["imported"] == 2 and body["skipped"] == 0, body
        by_title = {s["title"]: s for s in body["stories"]}
        assert by_title["SSO login broken"]["priority"] == "critical"  # Linear priority 1
        assert by_title["Export to PDF"]["priority"] == "low"          # Linear priority 4
        assert by_title["SSO login broken"]["external_source"] == "linear"
        assert by_title["SSO login broken"]["external_id"] == "lin-uuid-1"

        r = client.post(f"/api/projects/{pid}/integrations/linear/import", headers=headers)
        body = r.json()
        assert body["imported"] == 0 and body["skipped"] == 2, body


# ---------------------------------------------------------------------------
# 4. Case export
# ---------------------------------------------------------------------------

def test_case_export():
    with TestClient(app) as client:
        headers = _login(client)
        key = _key("EXP")
        r = client.post("/api/projects", headers=headers,
                        json={"key": key, "name": "Export project"})
        pid = r.json()["id"]
        r = client.post(f"/api/projects/{pid}/stories", headers=headers, json={
            "title": "Export story", "description": "d",
            "acceptance_criteria": "User sees a confirmation message",
            "priority": "high", "points": 2})
        story = r.json()
        r = client.post(f"/api/projects/{pid}/sprints", headers=headers,
                        json={"name": "S1", "goal": ""})
        sprint_id = r.json()["id"]
        client.patch(f"/api/stories/{story['id']}", headers=headers,
                     json={"sprint_id": sprint_id})
        r = client.post(f"/api/sprints/{sprint_id}/start", headers=headers)
        assert r.status_code == 200, r.text

        cases = client.get(f"/api/stories/{story['id']}/cases", headers=headers).json()
        assert cases
        accepted = cases[0]
        client.patch(f"/api/cases/{accepted['id']}", headers=headers,
                     json={"review_status": "accepted"})

        # export requires auth
        assert client.get(f"/api/projects/{pid}/cases/export").status_code == 401
        assert client.get(f"/api/stories/{story['id']}/cases/export").status_code == 401

        r = client.get(f"/api/projects/{pid}/cases/export", headers=headers)
        assert r.status_code == 200, r.text
        assert r.headers["content-type"].startswith("text/csv")
        assert "attachment" in r.headers["content-disposition"]
        import csv as csv_module
        import io as io_module
        rows = list(csv_module.reader(io_module.StringIO(r.text)))
        assert rows[0] == ["ref", "story_ref", "title", "preconditions", "steps",
                           "expected_results", "test_data", "priority", "status"]
        assert len(rows) == 2, rows  # header + the one accepted case
        assert rows[1][0] == accepted["ref"] and rows[1][1] == story["ref"]
        assert rows[1][8] == "accepted"
        pending_ref = cases[1]["ref"] if len(cases) > 1 else None
        if pending_ref:
            assert all(row[0] != pending_ref for row in rows[1:])

        r = client.get(f"/api/stories/{story['id']}/cases/export", headers=headers)
        assert r.status_code == 200
        assert accepted["ref"] in r.text
