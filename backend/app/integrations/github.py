"""GitHub integration (Build 4): token-based, no OAuth.

The personal access token lives in the backend .env (GITHUB_TOKEN, managed
from Settings via app.core.integrations_config) and is sent only to
api.github.com. Features: connection test (GET /user), open-issue import
into the backlog, and live pull-request linking by story ref.
"""
import httpx

from .common import IntegrationError, priority_from_labels

API = "https://api.github.com"
TIMEOUT = 15


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28"}


def _split_repo(repo: str) -> tuple[str, str]:
    parts = (repo or "").strip().strip("/").split("/")
    if len(parts) != 2 or not all(parts):
        raise IntegrationError("Repository must be in owner/repo form.")
    return parts[0], parts[1]


def _get(token: str, path: str, params: dict | None = None):
    try:
        resp = httpx.get(f"{API}{path}", headers=_headers(token),
                         params=params or {}, timeout=TIMEOUT)
    except Exception as exc:
        raise IntegrationError(f"GitHub unreachable: {exc}") from exc
    if resp.status_code == 401:
        raise IntegrationError("GitHub rejected the token (401). Check the token in Settings.")
    if resp.status_code == 404:
        raise IntegrationError("GitHub resource not found (404): check the owner/repo name and token access.")
    if resp.status_code >= 400:
        raise IntegrationError(f"GitHub returned HTTP {resp.status_code}.")
    return resp.json()


def test_connection(token: str) -> dict:
    """GET /user: proves the token works and reports the account login.
    The token itself is never included in the result."""
    try:
        data = _get(token, "/user")
    except IntegrationError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "login": data.get("login"), "name": data.get("name")}


def fetch_open_issues(token: str, repo: str) -> list[dict]:
    """Open issues of the repo, mapped to story-shaped dicts. The issues
    endpoint also returns pull requests; those are filtered out."""
    owner, name = _split_repo(repo)
    raw = _get(token, f"/repos/{owner}/{name}/issues",
               params={"state": "open", "per_page": 100})
    issues = []
    for item in raw:
        if "pull_request" in item:
            continue
        labels = [lbl.get("name", "") for lbl in item.get("labels", [])
                  if isinstance(lbl, dict)]
        issues.append({
            "external_id": str(item["id"]),
            "title": (item.get("title") or "Untitled issue")[:300],
            "description": item.get("body") or "",
            "priority": priority_from_labels(labels),
            "url": item.get("html_url") or "",
        })
    return issues


def fetch_pull_requests(token: str, repo: str) -> list[dict]:
    """All pull requests (open + closed) of the repo, with a derived state
    of open | merged | closed for story linking."""
    owner, name = _split_repo(repo)
    raw = _get(token, f"/repos/{owner}/{name}/pulls",
               params={"state": "all", "per_page": 100})
    prs = []
    for item in raw:
        if item.get("state") == "open":
            state = "open"
        elif item.get("merged_at"):
            state = "merged"
        else:
            state = "closed"
        prs.append({
            "number": item.get("number"),
            "title": item.get("title") or "",
            "branch": (item.get("head") or {}).get("ref") or "",
            "state": state,
            "url": item.get("html_url") or "",
        })
    return prs


def pull_requests_for_story(token: str, repo: str, story_ref: str) -> list[dict]:
    """PRs whose title or branch names the story ref (e.g. AI3-101)."""
    ref = (story_ref or "").lower()
    if not ref:
        return []
    return [pr for pr in fetch_pull_requests(token, repo)
            if ref in pr["title"].lower() or ref in pr["branch"].lower()]
