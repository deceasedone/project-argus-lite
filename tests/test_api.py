"""API contract tests. The graphs are monkeypatched, so nothing hits a network."""

import json

import pytest
from fastapi.testclient import TestClient

from src.api.server import create_app
from src.state.state import initial_state


@pytest.fixture
def client():
    return TestClient(create_app())


# --------------------------------------------------------------------------- #
# Health + validation
# --------------------------------------------------------------------------- #

def test_root_health(client):
    response = client.get("/")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_detailed_health_reports_the_provider_chain(client):
    body = client.get("/api/v1/health").json()
    assert "provider_chain" in body
    assert isinstance(body["provider_chain"], list)
    assert "max_revisions" in body


@pytest.mark.parametrize("query", ["", "ab", "x" * 2001])
def test_query_length_is_bounded(client, query):
    """Unauthenticated endpoint forwarding to a rate-limited LLM: bound the input."""
    assert client.post("/api/v1/research", json={"query": query}).status_code == 422


def test_run_rejects_an_empty_plan(client):
    response = client.post(
        "/api/v1/run", json={"thread_id": "x", "engine": "research", "plan": []}
    )
    assert response.status_code == 422


def test_unknown_engine_is_rejected(client):
    response = client.post("/api/v1/plan", json={"engine": "astrology", "query": "mercury retrograde"})
    assert response.status_code == 422


# --------------------------------------------------------------------------- #
# Error handling
# --------------------------------------------------------------------------- #

def test_internal_errors_do_not_leak_tracebacks(client, monkeypatch):
    """Regression: the 500 body used to contain the full stack trace."""
    import src.api.routes as routes

    class Boom:
        def invoke(self, *args, **kwargs):
            raise RuntimeError("secret internal detail at C:/Users/somebody/file.py")

    monkeypatch.setitem(routes._ONE_SHOT, "research", Boom())
    response = client.post("/api/v1/research", json={"query": "a real question"})

    assert response.status_code == 500
    detail = response.json()["detail"]
    assert "secret internal detail" not in detail
    assert "Traceback" not in detail
    assert "C:/Users" not in detail


def test_rate_limit_errors_map_to_429(client, monkeypatch):
    import src.api.routes as routes

    class RateLimited:
        def invoke(self, *args, **kwargs):
            raise RuntimeError("Error code: 429 - rate limit exceeded")

    monkeypatch.setitem(routes._ONE_SHOT, "research", RateLimited())
    response = client.post("/api/v1/research", json={"query": "a real question"})
    assert response.status_code == 429
    assert "rate-limited" in response.json()["detail"]


# --------------------------------------------------------------------------- #
# Plan -> approve -> stream
# --------------------------------------------------------------------------- #

class FakeSnapshot:
    def __init__(self, values, next_nodes=("researcher",)):
        self.values = values
        # `next` is how the real graph distinguishes "paused at an interrupt"
        # from "reached END". Hardcoding it to a pending node made the fixture
        # look permanently paused, which is not a state the real graph ever
        # ends in.
        self.next = next_nodes


class FakeGraph:
    """Stands in for a compiled LangGraph with a checkpointer."""

    def __init__(self, plan):
        self._plan = plan
        self._state = {}
        self.updated_with = None
        self._finished = False

    def invoke(self, state, config=None):
        self._state = dict(state or {})
        self._state["plan"] = self._plan
        return self._state

    def get_state(self, config):
        return FakeSnapshot(dict(self._state), () if self._finished else ("researcher",))

    def update_state(self, config, values, as_node=None):
        self.updated_with = values
        self._state.update(values)

    async def astream(self, _input, config, stream_mode=None):
        yield {"researcher": {"research_data": ["a", "b"]}}
        yield {"fact_checker": {"verified_facts": "clean facts"}}
        yield {"reviewer": {"final_report": "raw report", "revision_count": 1}}
        yield {"formatter": {"final_report": "## formatted"}}
        self._state.update({"final_report": "## formatted", "revision_count": 1})
        self._finished = True


def test_plan_returns_steps_without_researching(client, monkeypatch):
    import src.api.routes as routes

    fake = FakeGraph(["query one", "query two"])
    monkeypatch.setitem(routes._INTERACTIVE, "research", fake)

    body = client.post("/api/v1/plan", json={"engine": "research", "query": "solid state batteries"}).json()
    assert body["plan"] == ["query one", "query two"]
    assert body["thread_id"]
    assert body["engine"] == "research"


def test_plan_with_no_steps_is_a_422(client, monkeypatch):
    import src.api.routes as routes

    monkeypatch.setitem(routes._INTERACTIVE, "research", FakeGraph([]))
    response = client.post("/api/v1/plan", json={"engine": "research", "query": "asdfgh qwerty"})
    assert response.status_code == 422


def test_expired_thread_returns_404(client, monkeypatch):
    import src.api.routes as routes

    fake = FakeGraph(["step"])  # never invoked, so get_state has empty values
    monkeypatch.setitem(routes._INTERACTIVE, "research", fake)

    response = client.post(
        "/api/v1/run", json={"thread_id": "stale", "engine": "research", "plan": ["step"]}
    )
    assert response.status_code == 404


def _parse_sse(text):
    return [json.loads(line[len("data: "):]) for line in text.splitlines() if line.startswith("data: ")]


def test_run_streams_node_events_then_completes(client, monkeypatch):
    import src.api.routes as routes

    fake = FakeGraph(["step one"])
    monkeypatch.setitem(routes._INTERACTIVE, "research", fake)
    client.post("/api/v1/plan", json={"engine": "research", "query": "a real question"})

    response = client.post(
        "/api/v1/run",
        json={"thread_id": "t", "engine": "research", "plan": ["user approved step"]},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")

    events = _parse_sse(response.text)
    kinds = [e["type"] for e in events]
    assert kinds[0] == "start"
    assert kinds[-1] == "complete"

    nodes = [e["node"] for e in events if e["type"] == "node"]
    assert nodes == ["researcher", "fact_checker", "reviewer", "formatter"]

    # Labels are what the live trace renders.
    labels = [e["label"] for e in events if e["type"] == "node"]
    assert "Searching the web" in labels

    assert events[-1]["final_report"] == "## formatted"
    assert events[-1]["iterations"] == 1


def test_run_sends_the_users_edited_plan_into_the_graph(client, monkeypatch):
    """The edit has to reach the checkpoint, not just the request body."""
    import src.api.routes as routes

    fake = FakeGraph(["auto generated"])
    monkeypatch.setitem(routes._INTERACTIVE, "research", fake)
    client.post("/api/v1/plan", json={"engine": "research", "query": "a real question"})

    client.post(
        "/api/v1/run",
        json={"thread_id": "t", "engine": "research", "plan": ["MY OWN STEP"]},
    )
    assert fake.updated_with == {"plan": ["MY OWN STEP"]}


def test_stream_reports_errors_as_an_event_not_a_dead_connection(client, monkeypatch):
    """Headers are already sent by then, so failures must arrive in-band."""
    import src.api.routes as routes

    class Exploding(FakeGraph):
        async def astream(self, _input, config, stream_mode=None):
            raise RuntimeError("provider exploded")
            yield  # pragma: no cover

    fake = Exploding(["step"])
    monkeypatch.setitem(routes._INTERACTIVE, "research", fake)
    client.post("/api/v1/plan", json={"engine": "research", "query": "a real question"})

    response = client.post(
        "/api/v1/run", json={"thread_id": "t", "engine": "research", "plan": ["step"]}
    )
    assert response.status_code == 200
    events = _parse_sse(response.text)
    assert events[-1]["type"] == "error"
    assert "provider exploded" not in events[-1]["message"]


# --------------------------------------------------------------------------- #
# Revision loop over the stream
# --------------------------------------------------------------------------- #

class RevisingGraph(FakeGraph):
    """A graph that pauses AGAIN when the reviewer sends it back.

    `interrupt_after=["planner"]` fires on every visit to the planner, so a
    revision loop trips the approval gate a second time and astream returns
    while the run is still unfinished. The original FakeGraph only ever paused
    once, which is why the empty-report bug reached production.
    """

    def __init__(self, plan, pauses=1):
        super().__init__(plan)
        self.remaining_pauses = pauses
        self.astream_calls = 0
        self._next = ("researcher",)

    def get_state(self, config):
        return FakeSnapshot(dict(self._state), self._next)

    async def astream(self, _input, config, stream_mode=None):
        self.astream_calls += 1
        yield {"researcher": {"research_data": ["a"]}}
        yield {"fact_checker": {"verified_facts": "clean"}}

        if self.remaining_pauses > 0:
            self.remaining_pauses -= 1
            # Reviewer found gaps -> back to the planner, which reruns and
            # then trips the interrupt.
            yield {"reviewer": {"revision_count": 1}}
            yield {"planner": {"plan": ["revised step"]}}
            self._state.update({"revision_count": 1, "plan": ["revised step"]})
            self._next = ("researcher",)   # paused, not finished
            return

        yield {"reviewer": {"final_report": "raw", "revision_count": 2}}
        yield {"formatter": {"final_report": "## final report"}}
        self._state.update({"final_report": "## final report", "revision_count": 2})
        self._next = ()                    # reached END


def test_revision_loop_does_not_end_the_stream_early(client, monkeypatch):
    """Regression: a mid-run pause was streamed as `complete` with no report."""
    import src.api.routes as routes

    fake = RevisingGraph(["step"], pauses=1)
    monkeypatch.setitem(routes._INTERACTIVE, "research", fake)
    client.post("/api/v1/plan", json={"engine": "research", "query": "a real question"})

    response = client.post(
        "/api/v1/run", json={"thread_id": "t", "engine": "research", "plan": ["step"]}
    )
    events = _parse_sse(response.text)

    assert fake.astream_calls == 2, "the graph should have been resumed after pausing"

    completes = [e for e in events if e["type"] == "complete"]
    assert len(completes) == 1
    assert completes[0]["final_report"] == "## final report"
    assert completes[0]["iterations"] == 2
    assert not [e for e in events if e["type"] == "error"]


def test_revision_is_surfaced_in_the_trace(client, monkeypatch):
    import src.api.routes as routes

    fake = RevisingGraph(["step"], pauses=1)
    monkeypatch.setitem(routes._INTERACTIVE, "research", fake)
    client.post("/api/v1/plan", json={"engine": "research", "query": "a real question"})

    response = client.post(
        "/api/v1/run", json={"thread_id": "t", "engine": "research", "plan": ["step"]}
    )
    events = _parse_sse(response.text)

    revising = [e for e in events if e["type"] == "node" and e.get("revising")]
    assert revising, "the UI needs to know a revision happened"

    auto = [e for e in events if e.get("detail") == "revised plan approved automatically"]
    assert auto and auto[0]["plan"] == ["revised step"]


def test_endless_revisions_end_as_an_error_not_a_blank_report(client, monkeypatch):
    """If the graph never reaches END, say so rather than showing an empty card."""
    import src.api.routes as routes

    fake = RevisingGraph(["step"], pauses=99)
    monkeypatch.setitem(routes._INTERACTIVE, "research", fake)
    client.post("/api/v1/plan", json={"engine": "research", "query": "a real question"})

    response = client.post(
        "/api/v1/run", json={"thread_id": "t", "engine": "research", "plan": ["step"]}
    )
    events = _parse_sse(response.text)

    assert events[-1]["type"] == "error"
    assert not [e for e in events if e["type"] == "complete"]


def test_empty_report_is_an_error_not_a_success(client, monkeypatch):
    """The exact symptom: 'Analysis complete' over a blank report card."""
    import src.api.routes as routes

    class BlankGraph(FakeGraph):
        async def astream(self, _input, config, stream_mode=None):
            yield {"reviewer": {"revision_count": 1}}
            self._state.update({"final_report": "   ", "revision_count": 1})

        def get_state(self, config):
            return FakeSnapshot(dict(self._state), ())

    monkeypatch.setitem(routes._INTERACTIVE, "research", BlankGraph(["step"]))
    client.post("/api/v1/plan", json={"engine": "research", "query": "a real question"})

    response = client.post(
        "/api/v1/run", json={"thread_id": "t", "engine": "research", "plan": ["step"]}
    )
    events = _parse_sse(response.text)

    assert events[-1]["type"] == "error"
    assert "without producing a report" in events[-1]["message"]


def test_internal_channels_are_not_rendered_as_agents(client, monkeypatch):
    """LangGraph emits __interrupt__ alongside node updates; it is not an agent."""
    import src.api.routes as routes

    class NoisyGraph(FakeGraph):
        async def astream(self, _input, config, stream_mode=None):
            yield {"researcher": {"research_data": ["a"]}}
            yield {"__interrupt__": {"anything": True}}
            yield {"formatter": {"final_report": "## done"}}
            self._state.update({"final_report": "## done", "revision_count": 1})
            self._finished = True

    monkeypatch.setitem(routes._INTERACTIVE, "research", NoisyGraph(["step"]))
    client.post("/api/v1/plan", json={"engine": "research", "query": "a real question"})

    response = client.post(
        "/api/v1/run", json={"thread_id": "t", "engine": "research", "plan": ["step"]}
    )
    events = _parse_sse(response.text)
    nodes = [e["node"] for e in events if e["type"] == "node"]
    assert nodes == ["researcher", "formatter"]


# --------------------------------------------------------------------------- #
# Article grounding
# --------------------------------------------------------------------------- #

def _stub_extraction(monkeypatch, sources):
    """Replace Tavily extraction with a fixed set of outcomes."""
    import src.api.routes as routes
    from src.rag.extract import ExtractionResult

    def fake(urls):
        return ExtractionResult(sources=list(sources))

    monkeypatch.setattr(routes, "extract_sources", fake)


def test_plan_reports_per_url_outcomes(client, monkeypatch):
    """A paywalled link must be visible BEFORE the user approves the plan."""
    import src.api.routes as routes
    from src.rag.extract import Source

    _stub_extraction(monkeypatch, [
        Source(url="https://good.com/a", ok=True, text="usable article text", title="Good"),
        Source(url="https://bad.com/b", ok=False, error="403 Forbidden"),
    ])
    monkeypatch.setitem(routes._INTERACTIVE, "research", FakeGraph(["step"]))

    body = client.post("/api/v1/plan", json={
        "engine": "research",
        "query": "a real question",
        "source_urls": ["https://good.com/a", "https://bad.com/b"],
    }).json()

    assert [s["ok"] for s in body["sources"]] == [True, False]
    assert body["sources"][1]["error"] == "403 Forbidden"


def test_plan_without_urls_does_no_extraction(client, monkeypatch):
    import src.api.routes as routes

    def explode(urls):
        raise AssertionError("extraction ran with no URLs supplied")

    monkeypatch.setattr(routes, "extract_sources", explode)
    monkeypatch.setitem(routes._INTERACTIVE, "research", FakeGraph(["step"]))

    body = client.post(
        "/api/v1/plan", json={"engine": "research", "query": "a real question"}
    ).json()
    assert body["sources"] == []
    assert body["grounding_active"] is False


def test_all_sources_failing_leaves_grounding_off(client, monkeypatch):
    """Research should fall back to web search, not refuse to run."""
    import src.api.routes as routes
    from src.rag.extract import Source

    _stub_extraction(monkeypatch, [Source(url="https://bad.com/b", ok=False, error="404")])
    monkeypatch.setitem(routes._INTERACTIVE, "research", FakeGraph(["step"]))

    body = client.post("/api/v1/plan", json={
        "engine": "research", "query": "a real question",
        "source_urls": ["https://bad.com/b"], "sources_only": True,
    }).json()

    assert body["grounding_active"] is False
    # sources_only cannot stand when there are no usable sources.
    assert body["sources_only"] is False
    assert body["plan"] == ["step"]


def test_sources_only_survives_when_grounding_worked(client, monkeypatch):
    import src.api.routes as routes
    from src.rag import embeddings
    from src.rag.extract import Source

    monkeypatch.setattr(embeddings, "embed", lambda texts, task=None: [[1.0] + [0.0] * 767 for _ in texts])
    _stub_extraction(monkeypatch, [Source(url="https://a.com", ok=True, text="text", title="A")])
    monkeypatch.setitem(routes._INTERACTIVE, "research", FakeGraph(["step"]))

    body = client.post("/api/v1/plan", json={
        "engine": "research", "query": "a real question",
        "source_urls": ["https://a.com"], "sources_only": True,
    }).json()

    assert body["grounding_active"] is True
    assert body["sources_only"] is True


def test_index_is_released_when_the_run_finishes(client, monkeypatch):
    """Per-run means per-run: nothing may survive the request."""
    import src.api.routes as routes
    from src.rag import embeddings, index as article_index
    from src.rag.extract import Source

    article_index.clear()
    monkeypatch.setattr(embeddings, "embed", lambda texts, task=None: [[1.0] + [0.0] * 767 for _ in texts])
    _stub_extraction(monkeypatch, [Source(url="https://a.com", ok=True, text="text", title="A")])
    monkeypatch.setitem(routes._INTERACTIVE, "research", FakeGraph(["step"]))

    plan = client.post("/api/v1/plan", json={
        "engine": "research", "query": "a real question", "source_urls": ["https://a.com"],
    }).json()
    assert article_index.active_count() == 1

    client.post("/api/v1/run", json={
        "thread_id": plan["thread_id"], "engine": "research", "plan": ["step"],
    })
    assert article_index.active_count() == 0, "the article index outlived its run"


def test_index_is_released_when_the_run_errors(client, monkeypatch):
    import src.api.routes as routes
    from src.rag import embeddings, index as article_index
    from src.rag.extract import Source

    article_index.clear()
    monkeypatch.setattr(embeddings, "embed", lambda texts, task=None: [[1.0] + [0.0] * 767 for _ in texts])
    _stub_extraction(monkeypatch, [Source(url="https://a.com", ok=True, text="text", title="A")])

    class Exploding(FakeGraph):
        async def astream(self, _input, config, stream_mode=None):
            raise RuntimeError("boom")
            yield  # pragma: no cover

    monkeypatch.setitem(routes._INTERACTIVE, "research", Exploding(["step"]))

    plan = client.post("/api/v1/plan", json={
        "engine": "research", "query": "a real question", "source_urls": ["https://a.com"],
    }).json()
    client.post("/api/v1/run", json={
        "thread_id": plan["thread_id"], "engine": "research", "plan": ["step"],
    })
    assert article_index.active_count() == 0


def test_index_is_released_when_planning_fails(client, monkeypatch):
    import src.api.routes as routes
    from src.rag import embeddings, index as article_index
    from src.rag.extract import Source

    article_index.clear()
    monkeypatch.setattr(embeddings, "embed", lambda texts, task=None: [[1.0] + [0.0] * 767 for _ in texts])
    _stub_extraction(monkeypatch, [Source(url="https://a.com", ok=True, text="text", title="A")])
    monkeypatch.setitem(routes._INTERACTIVE, "research", FakeGraph([]))  # planner yields nothing

    response = client.post("/api/v1/plan", json={
        "engine": "research", "query": "a real question", "source_urls": ["https://a.com"],
    })
    assert response.status_code == 422
    assert article_index.active_count() == 0


def test_source_urls_are_bounded(client):
    response = client.post("/api/v1/plan", json={
        "engine": "research", "query": "a real question",
        "source_urls": [f"https://example.com/{i}" for i in range(20)],
    })
    assert response.status_code == 422


def test_health_reports_grounding_availability(client):
    body = client.get("/api/v1/health").json()
    assert "article_grounding" in body
    assert "embeddings_available" in body["article_grounding"]


# --------------------------------------------------------------------------- #
# Source attribution reaches the client
# --------------------------------------------------------------------------- #

class SourcedGraph(FakeGraph):
    """A graph whose research recorded which pages it consulted."""

    async def astream(self, _input, config, stream_mode=None):
        yield {"researcher": {"research_data": ["a"]}}
        yield {"formatter": {"final_report": "## report"}}
        self._state.update({
            "final_report": "## report",
            "revision_count": 1,
            "used_sources": [
                {"title": "My Article", "url": "https://mine.com/a", "kind": "article"},
                {"title": "Web One", "url": "https://web.com/1", "kind": "web"},
                # Duplicate from a second research step.
                {"title": "Web One", "url": "https://web.com/1", "kind": "web"},
            ],
        })
        self._finished = True


def test_complete_event_carries_the_sources(client, monkeypatch):
    import src.api.routes as routes

    monkeypatch.setitem(routes._INTERACTIVE, "research", SourcedGraph(["step"]))
    client.post("/api/v1/plan", json={"engine": "research", "query": "a real question"})

    response = client.post(
        "/api/v1/run", json={"thread_id": "t", "engine": "research", "plan": ["step"]}
    )
    complete = _parse_sse(response.text)[-1]

    assert complete["type"] == "complete"
    urls = [s["url"] for s in complete["sources"]]
    assert urls == ["https://mine.com/a", "https://web.com/1"], "deduped, articles first"
    assert complete["sources"][0]["kind"] == "article"


def test_sources_are_absent_not_broken_when_nothing_was_recorded(client, monkeypatch):
    import src.api.routes as routes

    monkeypatch.setitem(routes._INTERACTIVE, "research", FakeGraph(["step"]))
    client.post("/api/v1/plan", json={"engine": "research", "query": "a real question"})

    response = client.post(
        "/api/v1/run", json={"thread_id": "t", "engine": "research", "plan": ["step"]}
    )
    complete = _parse_sse(response.text)[-1]
    assert complete["sources"] == []
