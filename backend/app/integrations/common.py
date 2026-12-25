"""Shared helpers for the external tracker integrations (Build 4)."""


class IntegrationError(Exception):
    """A plain, user-facing integration failure (bad token, repo not
    found, service unreachable). Routes catch this and degrade gracefully;
    the message never contains the credential."""


def priority_from_labels(label_names, default="medium"):
    """Map tracker labels to STLC priorities. Recognises explicit words
    (critical/high/medium/low) and the common P0-P3 scheme."""
    for name in label_names or []:
        low = str(name).lower()
        if "critical" in low or "p0" in low:
            return "critical"
        if "high" in low or "p1" in low:
            return "high"
        if "low" in low or "p3" in low:
            return "low"
        if "medium" in low or "p2" in low:
            return "medium"
    return default
