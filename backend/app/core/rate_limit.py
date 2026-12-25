"""In-memory login rate limiting (Build 6, PRD Sec. 14).

After MAX_FAILURES failed login attempts for one email inside the sliding
WINDOW, further attempts are refused with HTTP 429 until the window
passes; a successful login clears the counter for that email.

The store is deliberately in-memory: STLC Studio is a local, single-
process product, so a process-local dict is the right size for the job.
A future multi-instance deployment would move these counters to a shared
store (Redis or the database) without changing the call sites.
"""
import threading
import time

MAX_FAILURES = 5
WINDOW_SECONDS = 15 * 60

_lock = threading.Lock()
_failures: dict[str, list[float]] = {}


def _recent(email: str, now: float) -> list[float]:
    kept = [t for t in _failures.get(email, []) if now - t < WINDOW_SECONDS]
    if kept:
        _failures[email] = kept
    else:
        _failures.pop(email, None)
    return kept


def is_locked(email: str) -> bool:
    """True while `email` has MAX_FAILURES or more failures in the window."""
    with _lock:
        return len(_recent(email.lower(), time.monotonic())) >= MAX_FAILURES


def record_failure(email: str) -> bool:
    """Record one failed attempt. Returns True exactly once: when this
    failure reaches the threshold and the lockout begins (so the caller
    can write a single audit event per lockout)."""
    email = email.lower()
    with _lock:
        now = time.monotonic()
        recent = _recent(email, now)
        recent.append(now)
        _failures[email] = recent
        return len(recent) == MAX_FAILURES


def record_success(email: str) -> None:
    """A successful login resets the counter for that email."""
    with _lock:
        _failures.pop(email.lower(), None)
