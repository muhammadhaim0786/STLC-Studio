"""Runtime AI provider configuration: registry, failover chain, persistence.

The engine no longer uses a single provider. Every provider that has a saved
API key joins an ordered failover chain: a generation request tries the
first configured provider, then the next on any error, timeout or unusable
output, and only falls back to the deterministic template provider when the
whole chain fails.

Configuration lives in the backend .env file (the same file pydantic
Settings reads) plus process environment variables, which win at load time.
The Settings screen may rewrite the managed keys in .env; the in-memory
state in this module is the runtime source of truth, so a save takes effect
on the very next request with no server restart (hot reload).

Key values are NEVER returned by any function here that feeds an API
response: public_state() exposes only `configured` booleans.
"""
import os
import threading
from pathlib import Path

# ---------------------------------------------------------------------------
# Provider registry (all OpenAI-compatible chat endpoints)
# ---------------------------------------------------------------------------

PROVIDERS: dict[str, dict] = {
    "gemini": {
        "name": "Google Gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "default_model": "gemini-2.0-flash",
        "env_var": "GEMINI_API_KEY",
    },
    "groq": {
        "name": "Groq",
        "base_url": "https://api.groq.com/openai/v1",
        # Live-verified on the owner's account; Llama models were not
        # available there, gpt-oss-120b was.
        "default_model": "openai/gpt-oss-120b",
        "env_var": "GROQ_API_KEY",
    },
    "openrouter": {
        "name": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "default_model": "openai/gpt-oss-120b",
        "env_var": "OPENROUTER_API_KEY",
    },
    "mistral": {
        "name": "Mistral AI",
        "base_url": "https://api.mistral.ai/v1",
        "default_model": "mistral-large-latest",
        "env_var": "MISTRAL_API_KEY",
    },
    "sambanova": {
        "name": "SambaNova",
        "base_url": "https://api.sambanova.ai/v1",
        "default_model": "Meta-Llama-3.3-70B-Instruct",
        "env_var": "SAMBANOVA_API_KEY",
    },
    "cohere": {
        "name": "Cohere",
        "base_url": "https://api.cohere.ai/compatibility/v1",
        "default_model": "command-r-plus",
        "env_var": "COHERE_API_KEY",
    },
    "nvidia": {
        "name": "NVIDIA NIM",
        "base_url": "https://integrate.api.nvidia.com/v1",
        "default_model": "meta/llama-3.3-70b-instruct",
        "env_var": "NVIDIA_API_KEY",
    },
    "openai": {
        "name": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o-mini",
        "env_var": "OPENAI_API_KEY",
    },
}

DEFAULT_CHAIN: list[str] = list(PROVIDERS.keys())
CUSTOM_ID = "custom"

# Env vars this module owns inside .env; everything else is preserved.
_MANAGED_VARS = (
    {p["env_var"] for p in PROVIDERS.values()}
    | {f"AI_MODEL_{pid.upper()}" for pid in PROVIDERS}
    | {"AI_PROVIDER", "AI_MODEL", "AI_BASE_URL", "AI_API_KEY", "AI_CHAIN"}
)

_lock = threading.Lock()
_state: dict | None = None


def env_file_path() -> Path:
    """The .env file Settings reads: backend/.env, overridable for tests."""
    override = os.environ.get("STLC_ENV_FILE")
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[2] / ".env"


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
    """Build runtime state from .env file values overlaid by process env."""
    merged = _read_env_file()
    for var in _MANAGED_VARS:
        if os.environ.get(var):
            merged[var] = os.environ[var]

    keys: dict[str, str] = {}
    models: dict[str, str] = {}
    for pid, info in PROVIDERS.items():
        key = (merged.get(info["env_var"]) or "").strip()
        if key:
            keys[pid] = key
        model = (merged.get(f"AI_MODEL_{pid.upper()}") or "").strip()
        if model:
            models[pid] = model

    # --- legacy single-provider config (AI_PROVIDER / AI_API_KEY / ...) ---
    legacy_key = (merged.get("AI_API_KEY") or "").strip()
    legacy_base = (merged.get("AI_BASE_URL") or "").strip()
    legacy_provider = (merged.get("AI_PROVIDER") or "").strip().lower()
    legacy_model = (merged.get("AI_MODEL") or "").strip()
    custom = None
    if legacy_provider in PROVIDERS:
        # The legacy key belonged to the named provider, unless a different
        # base URL was configured, in which case the working config was the
        # custom endpoint all along (e.g. Groq reached via AI_BASE_URL).
        if legacy_base and legacy_base.rstrip("/") != PROVIDERS[legacy_provider]["base_url"].rstrip("/"):
            if legacy_key:
                custom = {"base_url": legacy_base, "key": legacy_key, "model": legacy_model}
        else:
            if legacy_key and legacy_provider not in keys:
                keys[legacy_provider] = legacy_key
            if legacy_model and legacy_provider not in models:
                models[legacy_provider] = legacy_model
    elif legacy_key:
        custom = {"base_url": legacy_base or PROVIDERS["openai"]["base_url"],
                  "key": legacy_key, "model": legacy_model}

    # --- chain order ---
    chain: list[str] = []
    raw_chain = (merged.get("AI_CHAIN") or "").strip()
    if raw_chain:
        for pid in raw_chain.split(","):
            pid = pid.strip().lower()
            if (pid in PROVIDERS or (pid == CUSTOM_ID and custom)) and pid not in chain:
                chain.append(pid)
    if custom and CUSTOM_ID not in chain:
        chain.insert(0, CUSTOM_ID)  # the historically working config goes first
    for pid in DEFAULT_CHAIN:
        if pid not in chain:
            chain.append(pid)

    return {"keys": keys, "models": models, "chain": chain, "custom": custom}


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
# Resolution
# ---------------------------------------------------------------------------

def _entry(state: dict, pid: str) -> dict | None:
    """Resolved connection entry for one provider id, or None if keyless."""
    if pid == CUSTOM_ID:
        custom = state["custom"]
        if not custom or not custom["key"]:
            return None
        return {"id": CUSTOM_ID, "name": "Custom endpoint",
                "base_url": custom["base_url"], "model": custom["model"] or "gpt-4o-mini",
                "api_key": custom["key"]}
    info = PROVIDERS.get(pid)
    if info is None:
        return None
    key = state["keys"].get(pid, "")
    if not key:
        return None
    return {"id": pid, "name": info["name"], "base_url": info["base_url"],
            "model": state["models"].get(pid) or info["default_model"],
            "api_key": key}


def configured_chain() -> list[dict]:
    """Chain entries (with keys, internal use only) in failover order."""
    state = _ensure_loaded()
    entries = []
    for pid in state["chain"]:
        entry = _entry(state, pid)
        if entry is not None:
            entries.append(entry)
    return entries


def ai_enabled() -> bool:
    """True when at least one provider has a key (the banner condition)."""
    state = _ensure_loaded()
    if state["keys"]:
        return True
    return bool(state["custom"] and state["custom"]["key"])


def public_state() -> dict:
    """Everything the API may show: provider metadata and booleans only."""
    state = _ensure_loaded()
    providers = []
    for pid, info in PROVIDERS.items():
        providers.append({
            "id": pid,
            "name": info["name"],
            "base_url": info["base_url"],
            "default_model": info["default_model"],
            "model": state["models"].get(pid) or info["default_model"],
            "model_is_default": pid not in state["models"],
            "configured": pid in state["keys"],
        })
    if state["custom"]:
        providers.append({
            "id": CUSTOM_ID, "name": "Custom endpoint",
            "base_url": state["custom"]["base_url"],
            "default_model": state["custom"]["model"] or "gpt-4o-mini",
            "model": state["custom"]["model"] or "gpt-4o-mini",
            "model_is_default": not state["custom"]["model"],
            "configured": bool(state["custom"]["key"]),
        })
    return {
        "providers": providers,
        "chain": list(state["chain"]),
        "active_chain": [e["id"] for e in configured_chain()],
        "ai_enabled": ai_enabled(),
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
    lines.append("# --- AI provider configuration (managed by STLC Studio Settings) ---")
    for pid, info in PROVIDERS.items():
        if pid in state["keys"]:
            lines.append(f"{info['env_var']}={state['keys'][pid]}")
        if pid in state["models"]:
            lines.append(f"AI_MODEL_{pid.upper()}={state['models'][pid]}")
    custom = state["custom"]
    if custom:
        lines.append(f"AI_BASE_URL={custom['base_url']}")
        lines.append(f"AI_API_KEY={custom['key']}")
        if custom["model"]:
            lines.append(f"AI_MODEL={custom['model']}")
        lines.append("AI_PROVIDER=custom")
    else:
        configured = [pid for pid in state["chain"] if _entry(state, pid) is not None]
        # Keep the legacy singleton roughly in sync for anything still
        # reading AI_PROVIDER / AI_MODEL directly.
        lines.append(f"AI_PROVIDER={configured[0] if configured else 'template'}")
        if configured:
            first = _entry(state, configured[0])
            if first:
                lines.append(f"AI_MODEL={first['model']}")
    lines.append("AI_CHAIN=" + ",".join(state["chain"]))

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(path, 0o600)


def save(keys: dict | None = None, models: dict | None = None,
         chain: list | None = None) -> dict:
    """Apply a Settings save: update keys/models/chain, persist, hot-reload.

    keys: {provider_id: new_key} sets, {provider_id: None} clears,
    {provider_id: ""} or a missing id leaves the stored key unchanged.
    Raises ValueError with a user-facing message on a rejected save.
    """
    global _state
    with _lock:
        state = _ensure_loaded()
        new_keys = dict(state["keys"])
        new_models = dict(state["models"])
        new_custom = dict(state["custom"]) if state["custom"] else None
        cleared_any = False

        for pid, value in (keys or {}).items():
            if pid == CUSTOM_ID:
                if value is None:
                    if new_custom and new_custom["key"]:
                        cleared_any = True
                    new_custom = None
                elif value:
                    base = new_custom["base_url"] if new_custom else PROVIDERS["openai"]["base_url"]
                    model = new_custom["model"] if new_custom else ""
                    new_custom = {"base_url": base, "key": value.strip(), "model": model}
                continue
            if pid not in PROVIDERS:
                raise ValueError(f"Unknown provider: {pid}")
            if value is None:
                if pid in new_keys:
                    cleared_any = True
                new_keys.pop(pid, None)
            elif value.strip():
                new_keys[pid] = value.strip()

        total_after = len(new_keys) + (1 if new_custom and new_custom["key"] else 0)
        if cleared_any and total_after == 0:
            raise ValueError(
                "At least one API key is required: the last remaining key cannot be removed.")

        for pid, value in (models or {}).items():
            if pid == CUSTOM_ID:
                if new_custom is not None:
                    new_custom["model"] = (value or "").strip()
                continue
            if pid not in PROVIDERS:
                raise ValueError(f"Unknown provider: {pid}")
            if value and value.strip():
                new_models[pid] = value.strip()
            else:
                new_models.pop(pid, None)

        new_chain = list(state["chain"])
        if chain is not None:
            seen: list[str] = []
            for pid in chain:
                pid = str(pid).strip().lower()
                if pid == CUSTOM_ID and not new_custom:
                    continue
                if pid not in PROVIDERS and pid != CUSTOM_ID:
                    raise ValueError(f"Unknown provider in chain: {pid}")
                if pid not in seen:
                    seen.append(pid)
            for pid in new_chain:
                if pid not in seen:
                    seen.append(pid)
            new_chain = seen

        new_state = {"keys": new_keys, "models": new_models,
                     "chain": new_chain, "custom": new_custom}
        _persist(new_state)
        _state = new_state  # hot reload: the next request sees this state
        return public_state()


# ---------------------------------------------------------------------------
# Connection test (Settings "Test" button)
# ---------------------------------------------------------------------------

def test_connection(provider_id: str, api_key: str | None = None,
                    model: str | None = None) -> dict:
    """One tiny chat completion against a provider. Never echoes the key."""
    import httpx

    state = _ensure_loaded()
    pid = (provider_id or "").strip().lower()
    if pid == CUSTOM_ID:
        if not state["custom"]:
            raise ValueError("No custom endpoint is configured.")
        base_url = state["custom"]["base_url"]
        name = "Custom endpoint"
        key = (api_key or "").strip() or state["custom"]["key"]
        use_model = (model or "").strip() or state["custom"]["model"] or "gpt-4o-mini"
    elif pid in PROVIDERS:
        info = PROVIDERS[pid]
        base_url = info["base_url"]
        name = info["name"]
        key = (api_key or "").strip() or state["keys"].get(pid, "")
        use_model = (model or "").strip() or state["models"].get(pid) or info["default_model"]
    else:
        raise ValueError(f"Unknown provider: {provider_id}")
    if not key:
        raise ValueError(f"No API key stored for {name}: paste one to test it.")

    payload = {
        "model": use_model,
        "messages": [{"role": "user", "content": "Reply with the single word: OK"}],
        "temperature": 0,
        "max_tokens": 512,  # reasoning models need headroom even for one word
    }
    if "gpt-oss" in use_model:
        payload["reasoning_effort"] = "low"
    try:
        resp = httpx.post(
            f"{base_url.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json=payload,
            timeout=30,
        )
        resp.raise_for_status()
    except httpx.HTTPStatusError as exc:
        snippet = exc.response.text[:200].replace("\n", " ").strip()
        return {"ok": False, "provider": pid, "model": use_model,
                "status": exc.response.status_code,
                "error": f"{name} returned HTTP {exc.response.status_code}: {snippet}"}
    except Exception as exc:  # network, timeout, DNS, proxy...
        return {"ok": False, "provider": pid, "model": use_model,
                "status": None, "error": f"Could not reach {name}: {exc}"}
    return {"ok": True, "provider": pid, "model": use_model, "status": 200}
