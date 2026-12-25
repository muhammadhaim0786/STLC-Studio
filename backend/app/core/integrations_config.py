"""Runtime configuration for the GitHub and Linear integrations (Build 4).

Managed exactly like the AI provider keys (app.core.ai_config): secrets live
only in the backend .env file (or process env, which wins at load time),
saves rewrite just the managed lines and preserve everything else in the
file, state is held in memory so a save hot-reloads with no restart, and
public_state() exposes only `configured` booleans plus the non-secret
Linear team id. Secret values are never returned to any API caller.
"""
import os
import threading

from .ai_config import env_file_path

# Env vars this module owns inside .env; everything else is preserved.
_MANAGED_VARS = {"GITHUB_TOKEN", "LINEAR_API_KEY", "LINEAR_TEAM_ID"}

_lock = threading.Lock()
_state: dict | None = None


def _read_env_file() -> dict[str, str]:
    path = env_file_path()
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _load() -> dict:
    merged = _read_env_file()
    for var in _MANAGED_VARS:
        if os.environ.get(var):
            merged[var] = os.environ[var]
    return {
        "github_token": (merged.get("GITHUB_TOKEN") or "").strip(),
        "linear_api_key": (merged.get("LINEAR_API_KEY") or "").strip(),
        "linear_team_id": (merged.get("LINEAR_TEAM_ID") or "").strip(),
    }


def _ensure_loaded() -> dict:
    global _state
    if _state is None:
        with _lock:
            if _state is None:
                _state = _load()
    return _state


def reload() -> None:
    """Drop the cached state and re-read from env/.env (used by tests)."""
    global _state
    with _lock:
        _state = _load()


# ---------------------------------------------------------------------------
# Accessors (internal use: full secret values; API layers use public_state)
# ---------------------------------------------------------------------------

def github_token() -> str:
    return _ensure_loaded()["github_token"]


def linear_api_key() -> str:
    return _ensure_loaded()["linear_api_key"]


def linear_team_id() -> str:
    return _ensure_loaded()["linear_team_id"]


def public_state() -> dict:
    state = _ensure_loaded()
    return {
        "github": {"configured": bool(state["github_token"])},
        "linear": {"configured": bool(state["linear_api_key"]),
                   "team_id": state["linear_team_id"]},
    }


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

def _persist(state: dict) -> None:
    path = env_file_path()
    preserved: list[str] = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and "=" in stripped:
                if stripped.split("=", 1)[0].strip() in _MANAGED_VARS:
                    continue  # managed lines are rewritten below
            preserved.append(line)
    while preserved and not preserved[-1].strip():
        preserved.pop()

    lines = list(preserved)
    if lines:
        lines.append("")
    lines.append("# --- Integration credentials (managed by STLC Studio Settings) ---")
    if state["github_token"]:
        lines.append(f"GITHUB_TOKEN={state['github_token']}")
    if state["linear_api_key"]:
        lines.append(f"LINEAR_API_KEY={state['linear_api_key']}")
    if state["linear_team_id"]:
        lines.append(f"LINEAR_TEAM_ID={state['linear_team_id']}")

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(path, 0o600)


def save(github_token: str | None = ..., linear_api_key: str | None = ...,
         linear_team_id: str | None = None) -> dict:
    """Apply a Settings save and hot-reload. For the two secrets, the
    semantics match ai_config.save: a string sets, an explicit None clears,
    an empty string (or the ... default) leaves the stored value unchanged.
    linear_team_id is not a secret: any string sets it ("" clears it)."""
    global _state
    with _lock:
        state = dict(_ensure_loaded())
        if github_token is None:
            state["github_token"] = ""
        elif github_token is not ... and github_token.strip():
            state["github_token"] = github_token.strip()
        if linear_api_key is None:
            state["linear_api_key"] = ""
        elif linear_api_key is not ... and linear_api_key.strip():
            state["linear_api_key"] = linear_api_key.strip()
        if linear_team_id is not None:
            state["linear_team_id"] = linear_team_id.strip()
        _persist(state)
        _state = state  # hot reload
        return public_state()
