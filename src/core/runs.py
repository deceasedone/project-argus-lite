"""Lifecycle of planning sessions: expiry, and cooperative cancellation.

Two jobs, both about not leaking work or memory on a 512 MB instance.

**Expiry.** Every /plan creates a LangGraph checkpoint and, when article URLs
were given, an embedded article index. Those are released when the run ends.
But a user who plans and then closes the tab never starts a run, so nothing
would ever release them. Sessions are therefore registered here with a
timestamp, and anything older than PLAN_SESSION_TTL_SECONDS is swept.

**Cancellation.** When a user cancels or closes the tab mid-run, the request
handler stops the graph scheduling further nodes. But the node already running
keeps going in its executor thread -- Python cannot kill a thread -- and the
Researcher is the expensive one: a web search plus an LLM call per plan step.
So the run is marked cancelled here, and the Researcher checks before starting
each step. Work already in flight completes; nothing new starts. The mark is
kept for a while rather than cleared when the request ends, because the
researcher thread can outlive the request that started it.
"""

import threading
import time
from typing import Dict, List, Optional

_CANCEL_TTL_SECONDS = 3600

_sessions: Dict[str, float] = {}
_cancelled: Dict[str, float] = {}
_lock = threading.Lock()


# --------------------------------------------------------------------------- #
# Sessions
# --------------------------------------------------------------------------- #

def register(thread_id: str, now: Optional[float] = None) -> None:
    with _lock:
        _sessions[thread_id] = time.monotonic() if now is None else now


def forget(thread_id: Optional[str]) -> None:
    if not thread_id:
        return
    with _lock:
        _sessions.pop(thread_id, None)


def expired(ttl_seconds: float, now: Optional[float] = None) -> List[str]:
    """Sessions older than the TTL. Removed from the registry as returned."""
    now = time.monotonic() if now is None else now
    with _lock:
        stale = [tid for tid, started in _sessions.items() if now - started > ttl_seconds]
        for tid in stale:
            del _sessions[tid]
    return stale


def active_sessions() -> int:
    with _lock:
        return len(_sessions)


# --------------------------------------------------------------------------- #
# Cancellation
# --------------------------------------------------------------------------- #

def cancel(thread_id: Optional[str]) -> None:
    if not thread_id:
        return
    now = time.monotonic()
    with _lock:
        _cancelled[thread_id] = now
        for key in [k for k, t in _cancelled.items() if now - t > _CANCEL_TTL_SECONDS]:
            del _cancelled[key]


def is_cancelled(thread_id: Optional[str]) -> bool:
    if not thread_id:
        return False
    with _lock:
        return thread_id in _cancelled


def clear() -> None:
    """Test hook."""
    with _lock:
        _sessions.clear()
        _cancelled.clear()
