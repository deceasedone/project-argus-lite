"""Per-client rate limiting for the endpoints that start a run.

The API is public and unauthenticated, and every run spends free-tier quota: a
dozen LLM calls and several web searches. Without a limit, one visitor -- or one
script -- can exhaust the day's budget and break the demo for everyone else.

Sliding-window log: each client keeps the timestamps of its recent runs, and a
request is refused if any configured window is already full. Kept in process
memory, which is right for a single instance; with several workers each would
enforce its own limit, and this would move to Redis.
"""

import math
import threading
import time
from collections import deque
from typing import Deque, Dict, List, Optional, Tuple

from fastapi import HTTPException, Request

from src.core.config import settings
from src.core.log import get_logger

log = get_logger(__name__)

# (max requests, window seconds)
Limit = Tuple[int, float]


class SlidingWindowLimiter:
    def __init__(self) -> None:
        self._hits: Dict[str, Deque[float]] = {}
        self._lock = threading.Lock()
        self._checks = 0

    def check(self, key: str, limits: List[Limit], now: Optional[float] = None) -> Optional[float]:
        """Record a hit for `key`, or return seconds until it would be allowed.

        A refused request is not recorded, so retrying after the returned delay
        succeeds rather than extending the lockout.
        """
        limits = [(n, w) for n, w in limits if n > 0 and w > 0]
        if not limits:
            return None

        now = time.monotonic() if now is None else now
        longest = max(w for _, w in limits)

        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and now - hits[0] >= longest:
                hits.popleft()

            retry_after = 0.0
            for max_hits, window in limits:
                in_window = [t for t in hits if now - t < window]
                if len(in_window) >= max_hits:
                    # The oldest hit in this window is the one that must expire.
                    retry_after = max(retry_after, in_window[0] + window - now)

            if retry_after > 0:
                return retry_after

            hits.append(now)
            self._prune(now, longest)
            return None

    def _prune(self, now: float, longest: float) -> None:
        """Drop idle clients now and then, so memory tracks active users only."""
        self._checks += 1
        if self._checks % 200:
            return
        for key in [k for k, h in self._hits.items() if not h or now - h[-1] >= longest]:
            del self._hits[key]

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = SlidingWindowLimiter()


def client_key(request: Request) -> str:
    """Best available identity for the caller.

    Behind Render's (or any) reverse proxy, request.client is the proxy, so the
    first X-Forwarded-For entry is the real client. That header is
    client-controlled when there is no proxy in front, so this is a speed bump
    for a demo, not an authentication boundary.
    """
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def enforce_run_limit(request: Request) -> None:
    """Refuse the request if its client has started too many runs recently.

    Called from inside the endpoints rather than attached as a route
    dependency: FastAPI resolves dependencies BEFORE validating the request
    body, so as a dependency a malformed request -- which spends no quota --
    would still use up one of the caller's slots.
    """
    key = client_key(request)
    retry_after = limiter.check(key, [
        (settings.RATE_LIMIT_PER_MINUTE, 60),
        (settings.RATE_LIMIT_PER_HOUR, 3600),
    ])
    if retry_after is None:
        return

    seconds = max(1, math.ceil(retry_after))
    log.warning(f"Rate limit hit for {key}; retry in {seconds}s")
    raise HTTPException(
        status_code=429,
        detail=f"Too many runs started from your address. Try again in {seconds} seconds.",
        headers={"Retry-After": str(seconds)},
    )
