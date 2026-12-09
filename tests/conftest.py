"""Shared test setup.

Rate limiting and the session registry are process-global. Every API test calls
/plan from the same TestClient address, so with limits on, the fourth test in a
minute would get a 429 for reasons unrelated to what it tests. Limits are
switched off by default here; tests that exercise them turn them back on.
"""

import pytest

from src.api.rate_limit import limiter
from src.core import runs
from src.core.config import settings


@pytest.fixture(autouse=True)
def isolate_global_state(monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_PER_MINUTE", 0)
    monkeypatch.setattr(settings, "RATE_LIMIT_PER_HOUR", 0)
    limiter.reset()
    runs.clear()
    yield
    limiter.reset()
    runs.clear()
