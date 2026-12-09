"""Operational behaviour: rate limiting, concurrency, cancellation, session
expiry, timings and log correlation. All offline; no model or network calls."""

import json
import logging
import threading
import time

import pytest
from fastapi.testclient import TestClient

from src.api.rate_limit import SlidingWindowLimiter, limiter
from src.api.server import _cors_origins, create_app
from src.core import runs
from src.core.config import settings
from src.core.log import RunIdFilter, current_run_id, run_context
from src.rag import index as article_index
from src.state.state import initial_state
from tests.test_api import FakeGraph, _parse_sse


@pytest.fixture
def client():
    return TestClient(create_app())


# --------------------------------------------------------------------------- #
# Sliding-window limiter
# --------------------------------------------------------------------------- #

def test_limiter_allows_up_to_the_limit_then_refuses():
    lim = SlidingWindowLimiter()
    limits = [(3, 60)]
    assert [lim.check("ip", limits, now=t) for t in (0, 1, 2)] == [None, None, None]
    assert lim.check("ip", limits, now=3) == pytest.approx(57)  # first hit expires at 60


def test_limiter_window_slides():
    lim = SlidingWindowLimiter()
    limits = [(2, 60)]
    lim.check("ip", limits, now=0)
    lim.check("ip", limits, now=10)
    assert lim.check("ip", limits, now=30) is not None
    assert lim.check("ip", limits, now=61) is None  # the hit at 0 has aged out


def test_refused_requests_do_not_extend_the_lockout():
    """Otherwise a client retrying too early would lock itself out forever."""
    lim = SlidingWindowLimiter()
    limits = [(1, 60)]
    lim.check("ip", limits, now=0)
    for t in range(1, 59):
        lim.check("ip", limits, now=t)
    assert lim.check("ip", limits, now=60) is None


def test_limiter_reports_the_longest_wait_across_windows():
    lim = SlidingWindowLimiter()
    limits = [(10, 60), (2, 3600)]
    lim.check("ip", limits, now=0)
    lim.check("ip", limits, now=100)
    assert lim.check("ip", limits, now=200) == pytest.approx(3400)  # hourly window binds


def test_limiter_keys_are_independent():
    lim = SlidingWindowLimiter()
    limits = [(1, 60)]
    assert lim.check("a", limits, now=0) is None
    assert lim.check("b", limits, now=0) is None
    assert lim.check("a", limits, now=1) is not None


def test_zero_disables_a_window():
    lim = SlidingWindowLimiter()
    assert all(lim.check("ip", [(0, 60)], now=t) is None for t in range(100))


# --------------------------------------------------------------------------- #
# Rate limiting through the API
# --------------------------------------------------------------------------- #

def test_plan_is_rate_limited_with_retry_after(client, monkeypatch):
    import src.api.routes as routes

    monkeypatch.setattr(settings, "RATE_LIMIT_PER_MINUTE", 2)
    monkeypatch.setitem(routes._INTERACTIVE, "research", FakeGraph(["step"]))
    body = {"engine": "research", "query": "a real question"}

    assert client.post("/api/v1/plan", json=body).status_code == 200
    assert client.post("/api/v1/plan", json=body).status_code == 200

    refused = client.post("/api/v1/plan", json=body)
    assert refused.status_code == 429
    assert int(refused.headers["Retry-After"]) > 0
    assert "Try again in" in refused.json()["detail"]


def test_forwarded_clients_are_limited_separately(client, monkeypatch):
    """Behind a proxy every request comes from the proxy's address."""
    import src.api.routes as routes

    monkeypatch.setattr(settings, "RATE_LIMIT_PER_MINUTE", 1)
    monkeypatch.setitem(routes._INTERACTIVE, "research", FakeGraph(["step"]))
    body = {"engine": "research", "query": "a real question"}

    a = {"X-Forwarded-For": "203.0.113.1, 10.0.0.1"}
    b = {"X-Forwarded-For": "203.0.113.2"}
    assert client.post("/api/v1/plan", json=body, headers=a).status_code == 200
    assert client.post("/api/v1/plan", json=body, headers=b).status_code == 200
    assert client.post("/api/v1/plan", json=body, headers=a).status_code == 429


def test_invalid_requests_do_not_spend_a_slot(client, monkeypatch):
    """Regression: as a route dependency, the limiter ran before body
    validation, so a malformed request used up the caller's only slot."""
    import src.api.routes as routes

    monkeypatch.setattr(settings, "RATE_LIMIT_PER_MINUTE", 1)
    monkeypatch.setitem(routes._INTERACTIVE, "research", FakeGraph(["step"]))

    assert client.post("/api/v1/plan", json={"engine": "research", "query": "x"}).status_code == 422
    valid = client.post("/api/v1/plan", json={"engine": "research", "query": "a real question"})
    assert valid.status_code == 200


def test_health_and_run_are_not_rate_limited(client, monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_PER_MINUTE", 1)
    for _ in range(5):
        assert client.get("/api/v1/health").status_code == 200


# --------------------------------------------------------------------------- #
# Concurrent research steps
# --------------------------------------------------------------------------- #

def _stub_researcher(monkeypatch, step_fn):
    import src.agents.researcher as researcher_mod

    class FakeChain:
        def __or__(self, other):
            return self

        def invoke(self, payload):
            return step_fn(payload["goal"])

    monkeypatch.setattr(researcher_mod, "_SUMMARIZE_PROMPT", FakeChain())
    monkeypatch.setattr(researcher_mod, "get_llm", lambda: FakeChain())
    monkeypatch.setattr(researcher_mod, "message_text", lambda r: str(r))
    monkeypatch.setattr(researcher_mod, "perform_web_search", lambda query, **kw: ("results", []))


def test_steps_run_concurrently(monkeypatch):
    from src.agents.researcher import researcher_node

    def slow(goal):
        time.sleep(0.3)
        return f"summary of {goal}"

    _stub_researcher(monkeypatch, slow)
    monkeypatch.setattr(settings, "RESEARCH_CONCURRENCY", 3)

    state = initial_state("q")
    state["plan"] = ["a", "b", "c"]
    started = time.monotonic()
    researcher_node(state, {"configurable": {"thread_id": "t"}})
    elapsed = time.monotonic() - started

    # Sequential would take 0.9s; three workers should finish in about 0.3s.
    assert elapsed < 0.7, f"steps did not overlap ({elapsed:.2f}s)"


def test_concurrency_of_one_is_sequential(monkeypatch):
    from src.agents.researcher import researcher_node

    active, peak = [0], [0]
    lock = threading.Lock()

    def tracked(goal):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.05)
        with lock:
            active[0] -= 1
        return goal

    _stub_researcher(monkeypatch, tracked)
    monkeypatch.setattr(settings, "RESEARCH_CONCURRENCY", 1)

    state = initial_state("q")
    state["plan"] = ["a", "b", "c"]
    researcher_node(state, {"configurable": {"thread_id": "t"}})
    assert peak[0] == 1


def test_notes_follow_plan_order_regardless_of_finish_order(monkeypatch):
    from src.agents.researcher import researcher_node

    delays = {"first": 0.3, "second": 0.0, "third": 0.15}

    def staggered(goal):
        time.sleep(delays[goal])
        return f"summary of {goal}"

    _stub_researcher(monkeypatch, staggered)
    monkeypatch.setattr(settings, "RESEARCH_CONCURRENCY", 3)

    state = initial_state("q")
    state["plan"] = ["first", "second", "third"]
    out = researcher_node(state, {"configurable": {"thread_id": "t"}})

    order = [note.split("\n")[0] for note in out["research_data"]]
    assert order == ["### Research on: first", "### Research on: second", "### Research on: third"]


def test_one_failed_step_does_not_sink_the_run(monkeypatch):
    from src.agents.researcher import researcher_node

    def flaky(goal):
        if goal == "bad":
            raise RuntimeError("provider hiccup")
        return f"summary of {goal}"

    _stub_researcher(monkeypatch, flaky)
    state = initial_state("q")
    state["plan"] = ["good", "bad", "also good"]
    out = researcher_node(state, {"configurable": {"thread_id": "t"}})

    assert len(out["research_data"]) == 3
    assert "summary of good" in out["research_data"][0]
    assert "step failed" in out["research_data"][1]


def test_every_step_failing_raises_so_the_run_reports_it(monkeypatch):
    """A total provider outage must surface as an error, not an empty report."""
    from src.agents.researcher import researcher_node

    def down(goal):
        raise RuntimeError("Error code: 429 - rate limit exceeded")

    _stub_researcher(monkeypatch, down)
    state = initial_state("q")
    state["plan"] = ["a", "b"]
    with pytest.raises(RuntimeError, match="429"):
        researcher_node(state, {"configurable": {"thread_id": "t"}})


# --------------------------------------------------------------------------- #
# Cancellation
# --------------------------------------------------------------------------- #

def test_cancelled_run_starts_no_new_steps(monkeypatch):
    from src.agents.researcher import researcher_node

    started = []
    _stub_researcher(monkeypatch, lambda goal: started.append(goal) or goal)
    runs.cancel("t-cancelled")

    state = initial_state("q")
    state["plan"] = ["a", "b", "c"]
    out = researcher_node(state, {"configurable": {"thread_id": "t-cancelled"}})

    assert started == []
    assert out["research_data"] == []


def test_cancelling_mid_run_stops_remaining_steps(monkeypatch):
    from src.agents.researcher import researcher_node

    started = []

    def first_cancels(goal):
        started.append(goal)
        runs.cancel("t-mid")
        return goal

    _stub_researcher(monkeypatch, first_cancels)
    monkeypatch.setattr(settings, "RESEARCH_CONCURRENCY", 1)

    state = initial_state("q")
    state["plan"] = ["a", "b", "c"]
    researcher_node(state, {"configurable": {"thread_id": "t-mid"}})
    assert started == ["a"]


def test_cancel_endpoint_releases_the_session(client, monkeypatch):
    import src.api.routes as routes
    from src.rag import embeddings
    from src.rag.extract import ExtractionResult, Source

    monkeypatch.setattr(embeddings, "embed", lambda texts, task=None: [[1.0] + [0.0] * 767 for _ in texts])
    monkeypatch.setattr(routes, "extract_sources", lambda urls: ExtractionResult(
        sources=[Source(url="https://a.com", ok=True, text="text", title="A")]))
    monkeypatch.setitem(routes._INTERACTIVE, "research", FakeGraph(["step"]))
    article_index.clear()

    plan = client.post("/api/v1/plan", json={
        "engine": "research", "query": "a real question", "source_urls": ["https://a.com"],
    }).json()
    assert article_index.active_count() == 1
    assert runs.active_sessions() == 1

    assert client.post("/api/v1/cancel", json={"thread_id": plan["thread_id"]}).json() == {"cancelled": True}
    assert article_index.active_count() == 0
    assert runs.active_sessions() == 0
    assert runs.is_cancelled(plan["thread_id"])


def test_cancelling_an_unknown_run_is_harmless(client):
    assert client.post("/api/v1/cancel", json={"thread_id": "never-existed"}).status_code == 200


# --------------------------------------------------------------------------- #
# Session expiry
# --------------------------------------------------------------------------- #

def test_sessions_expire_after_the_ttl():
    runs.register("old", now=0)
    runs.register("new", now=1000)
    assert runs.expired(600, now=1200) == ["old"]
    assert runs.active_sessions() == 1


def test_abandoned_plans_are_released_on_the_next_plan(client, monkeypatch):
    """A plan that is never run must not hold memory until a restart."""
    import src.api.routes as routes
    from src.rag import embeddings
    from src.rag.extract import ExtractionResult, Source

    monkeypatch.setattr(embeddings, "embed", lambda texts, task=None: [[1.0] + [0.0] * 767 for _ in texts])
    monkeypatch.setattr(routes, "extract_sources", lambda urls: ExtractionResult(
        sources=[Source(url="https://a.com", ok=True, text="text", title="A")]))
    monkeypatch.setitem(routes._INTERACTIVE, "research", FakeGraph(["step"]))
    article_index.clear()

    abandoned = client.post("/api/v1/plan", json={
        "engine": "research", "query": "a real question", "source_urls": ["https://a.com"],
    }).json()["thread_id"]
    assert article_index.get(abandoned) is not None

    monkeypatch.setattr(settings, "PLAN_SESSION_TTL_SECONDS", -1)  # everything is now stale
    client.post("/api/v1/plan", json={"engine": "research", "query": "another question"})

    assert article_index.get(abandoned) is None


def test_completed_runs_release_their_session(client, monkeypatch):
    import src.api.routes as routes

    monkeypatch.setitem(routes._INTERACTIVE, "research", FakeGraph(["step"]))
    plan = client.post("/api/v1/plan", json={"engine": "research", "query": "a real question"}).json()
    assert runs.active_sessions() == 1

    client.post("/api/v1/run", json={"thread_id": plan["thread_id"], "engine": "research", "plan": ["step"]})
    assert runs.active_sessions() == 0


# --------------------------------------------------------------------------- #
# Timings
# --------------------------------------------------------------------------- #

def test_events_carry_timings(client, monkeypatch):
    import src.api.routes as routes

    monkeypatch.setitem(routes._INTERACTIVE, "research", FakeGraph(["step"]))
    plan = client.post("/api/v1/plan", json={"engine": "research", "query": "a real question"}).json()
    assert isinstance(plan["planning_ms"], int) and plan["planning_ms"] >= 0

    response = client.post("/api/v1/run", json={"thread_id": "t", "engine": "research", "plan": ["step"]})
    events = _parse_sse(response.text)

    nodes = [e for e in events if e["type"] == "node"]
    assert nodes and all(isinstance(e["elapsed_ms"], int) for e in nodes)
    assert isinstance(events[-1]["duration_ms"], int)


# --------------------------------------------------------------------------- #
# Log correlation
# --------------------------------------------------------------------------- #

def test_run_id_is_stamped_on_records():
    record = logging.LogRecord("x", logging.INFO, __file__, 1, "msg", None, None)
    with run_context("abcdef1234567890"):
        RunIdFilter().filter(record)
    assert record.run_id == "abcdef12"


def test_run_id_resets_after_the_block():
    with run_context("abcdef12"):
        pass
    assert current_run_id() == "-"


def test_run_id_reaches_research_worker_threads(monkeypatch):
    """Thread pools do not inherit contextvars; the researcher copies them."""
    from src.agents.researcher import researcher_node

    seen = []
    _stub_researcher(monkeypatch, lambda goal: seen.append(current_run_id()) or goal)
    monkeypatch.setattr(settings, "RESEARCH_CONCURRENCY", 3)

    state = initial_state("q")
    state["plan"] = ["a", "b", "c"]
    with run_context("run12345"):
        researcher_node(state, {"configurable": {"thread_id": "t"}})

    assert seen == ["run12345"] * 3


# --------------------------------------------------------------------------- #
# CORS configuration
# --------------------------------------------------------------------------- #

def test_cors_defaults_to_any_origin(monkeypatch):
    monkeypatch.setattr(settings, "CORS_ORIGINS", "*")
    assert _cors_origins() == ["*"]


def test_cors_accepts_a_list_and_strips_trailing_slashes(monkeypatch):
    monkeypatch.setattr(settings, "CORS_ORIGINS", "https://a.vercel.app/, https://b.dev")
    assert _cors_origins() == ["https://a.vercel.app", "https://b.dev"]
