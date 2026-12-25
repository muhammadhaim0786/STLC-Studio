"""Integration interface for Linear and GitHub (PRD Sec. 12).

Build 4 makes both integrations real: GitHub works with a personal access
token (app.integrations.github) and Linear with an API key
(app.integrations.linear). Credentials are managed from Settings and live
only in the backend .env (app.core.integrations_config); this module only
reports connection status, it never touches a secret value.
"""
from ..core import integrations_config


class IntegrationProvider:
    name = "base"

    def status(self) -> dict:
        return {"provider": self.name, "connected": False, "mode": "not_connected"}


class LinearIntegration(IntegrationProvider):
    name = "linear"

    def status(self) -> dict:
        state = integrations_config.public_state()["linear"]
        return {"provider": self.name, "connected": state["configured"],
                "mode": "live" if state["configured"] else "not_connected",
                "team_configured": bool(state["team_id"])}


class GitHubIntegration(IntegrationProvider):
    name = "github"

    def status(self) -> dict:
        state = integrations_config.public_state()["github"]
        return {"provider": self.name, "connected": state["configured"],
                "mode": "live" if state["configured"] else "not_connected"}


PROVIDERS = {"linear": LinearIntegration(), "github": GitHubIntegration()}
