"""Linear integration (Build 4): API-key based, via the GraphQL API.

The API key lives in the backend .env (LINEAR_API_KEY, managed from
Settings via app.core.integrations_config) and is sent only to
api.linear.app. Linear personal API keys are passed raw in the
Authorization header (no Bearer prefix). Import source: the issues of the
team configured in Settings (LINEAR_TEAM_ID), or, when no team is set, the
issues assigned to the key's owner.
"""
import httpx

from .common import IntegrationError, priority_from_labels

API = "https://api.linear.app/graphql"
TIMEOUT = 15

# Linear's numeric priority: 0 none, 1 urgent, 2 high, 3 medium, 4 low.
_PRIORITY_BY_NUMBER = {1: "critical", 2: "high", 3: "medium", 4: "low"}

_VIEWER_QUERY = "query { viewer { id name email } }"

_ISSUES_QUERY = """
query($filter: IssueFilter) {
  issues(filter: $filter, first: 100) {
    nodes {
      id identifier title description priority url
      state { type }
      labels { nodes { name } }
    }
  }
}
"""


def _post(api_key: str, query: str, variables: dict | None = None):
    try:
        resp = httpx.post(API, headers={"Authorization": api_key,
                                        "Content-Type": "application/json"},
                          json={"query": query, "variables": variables or {}},
                          timeout=TIMEOUT)
    except Exception as exc:
        raise IntegrationError(f"Linear unreachable: {exc}") from exc
    if resp.status_code == 401:
        raise IntegrationError("Linear rejected the API key (401). Check the key in Settings.")
    if resp.status_code >= 400:
        raise IntegrationError(f"Linear returned HTTP {resp.status_code}.")
    data = resp.json()
    if data.get("errors"):
        message = data["errors"][0].get("message", "unknown GraphQL error")
        raise IntegrationError(f"Linear error: {message}")
    return data.get("data") or {}


def test_connection(api_key: str) -> dict:
    """Viewer query: proves the key works and reports whose key it is.
    The key itself is never included in the result."""
    try:
        data = _post(api_key, _VIEWER_QUERY)
    except IntegrationError as exc:
        return {"ok": False, "error": str(exc)}
    viewer = data.get("viewer") or {}
    return {"ok": True, "name": viewer.get("name"), "email": viewer.get("email")}


def fetch_issues(api_key: str, team_id: str = "") -> list[dict]:
    """Importable issues: the configured team's issues, or the key owner's
    assigned issues when no team is set. Completed/cancelled issues are
    skipped; the rest map to story-shaped dicts."""
    if (team_id or "").strip():
        issue_filter = {"team": {"id": {"eq": team_id.strip()}}}
    else:
        issue_filter = {"assignee": {"isMe": {"eq": True}}}
    data = _post(api_key, _ISSUES_QUERY, {"filter": issue_filter})
    nodes = ((data.get("issues") or {}).get("nodes")) or []
    issues = []
    for node in nodes:
        state_type = ((node.get("state") or {}).get("type")) or ""
        if state_type in ("completed", "canceled"):
            continue
        labels = [lbl.get("name", "")
                  for lbl in ((node.get("labels") or {}).get("nodes") or [])]
        priority = _PRIORITY_BY_NUMBER.get(node.get("priority") or 0)
        issues.append({
            "external_id": str(node["id"]),
            "title": (node.get("title") or "Untitled issue")[:300],
            "description": node.get("description") or "",
            "priority": priority or priority_from_labels(labels),
            "url": node.get("url") or "",
        })
    return issues
