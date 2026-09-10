"""Graph mechanics and API contract tests.

Every node is stubbed, so the whole suite runs offline: no LLM calls, no Tavily,
no yfinance, no API quota consumed. That is the point -- these have to be
runnable on a laptop with an exhausted free tier.
"""

import asyncio

import pytest
from langgraph.graph import END, StateGraph
from langgraph.checkpoint.memory import MemorySaver

from src.state.state import ResearchState, compiled_research, initial_state
from src.workflows.research_graph import route_after_reviewer


# --------------------------------------------------------------------------- #
# State helpers
# --------------------------------------------------------------------------- #

def test_initial_state_has_every_channel():
    state = initial_state("why is the sky blue")
    assert state["query"] == "why is the sky blue"
    assert state["research_data"] == []
    assert state["verified_facts"] == ""
    assert state["revision_count"] == 0
    assert state["final_report"] == ""


def test_compiled_research_prefers_verified_facts():
    state = initial_state("q")
    state["research_data"] = ["messy raw note"]
    state["verified_facts"] = "clean fact"
    assert compiled_research(state) == "clean fact"


def test_compiled_research_falls_back_to_raw_when_fact_check_failed():
    """The fact checker returns "" on error; the reviewer must still see data."""
    state = initial_state("q")
    state["research_data"] = ["raw a", "raw b"]
    state["verified_facts"] = ""
    assert compiled_research(state) == "raw a\n\nraw b"


def test_compiled_research_handles_no_data():
    assert compiled_research(initial_state("q")) == "No research data available."


# --------------------------------------------------------------------------- #
# Router
# --------------------------------------------------------------------------- #

def test_router_goes_to_formatter_once_a_report_exists():
    state = initial_state("q")
    state["final_report"] = "# Done"
    assert route_after_reviewer(state) == "formatter"


def test_router_loops_back_to_planner_without_a_report():
    assert route_after_reviewer(initial_state("q")) == "planner"


# --------------------------------------------------------------------------- #
# Graph wiring, with stubbed nodes
# --------------------------------------------------------------------------- #

def _build(reviewer, *, checkpointer=None, interrupt_after=None):
    """The real topology, with cheap deterministic nodes."""
    calls = {"researcher": 0, "planner": 0}

    def planner(state):
        calls["planner"] += 1
        return {"plan": ["step-1", "step-2"], "feedback": ""}

    def researcher(state):
        calls["researcher"] += 1
        return {"research_data": ["note:" + s for s in state["plan"]]}

    def fact_checker(state):
        return {"verified_facts": "clean:" + "|".join(state["research_data"])}

    def formatter(state):
        return {"final_report": "## " + state["final_report"]}

    workflow = StateGraph(ResearchState)
    workflow.add_node("planner", planner)
    workflow.add_node("researcher", researcher)
    workflow.add_node("fact_checker", fact_checker)
    workflow.add_node("reviewer", reviewer)
    workflow.add_node("formatter", formatter)
    workflow.set_entry_point("planner")
    workflow.add_edge("planner", "researcher")
    workflow.add_edge("researcher", "fact_checker")
    workflow.add_edge("fact_checker", "reviewer")
    workflow.add_conditional_edges(
        "reviewer", route_after_reviewer, {"formatter": "formatter", "planner": "planner"}
    )
    workflow.add_edge("formatter", END)
    graph = workflow.compile(checkpointer=checkpointer, interrupt_after=interrupt_after or [])
    return graph, calls


def test_happy_path_reaches_formatter():
    def reviewer(state):
        return {"final_report": "REPORT<" + state["verified_facts"] + ">",
                "revision_count": state.get("revision_count", 0) + 1}

    graph, _calls = _build(reviewer)
    final = graph.invoke(initial_state("q"))
    assert final["final_report"].startswith("## REPORT<")
    assert "clean:" in final["final_report"]


def test_fact_checker_output_is_not_appended_to_raw_notes():
    """Regression: verified_facts must REPLACE, while research_data accumulates.

    research_data has an operator.add reducer, so a node writing cleaned text
    back into it would append to the mess instead of replacing it. The separate
    channel is what makes replacement possible.
    """
    def reviewer(state):
        return {"final_report": "done", "revision_count": 1}

    graph, _calls = _build(reviewer)
    final = graph.invoke(initial_state("q"))
    assert final["research_data"] == ["note:step-1", "note:step-2"]
    assert final["verified_facts"] == "clean:note:step-1|note:step-2"
    assert final["verified_facts"].count("clean:") == 1


def test_revision_cap_stops_the_loop():
    """A reviewer that never accepts must still terminate via the cap.

    Without a cap this recurses until LangGraph's recursion limit trips,
    burning a full round of API calls on every pass. This is the bug the
    finance engine had.
    """
    MAX = 2

    def stubborn_reviewer(state):
        revisions = state.get("revision_count", 0)
        if revisions >= MAX:
            return {"final_report": "FORCED", "revision_count": revisions + 1}
        return {"feedback": "not enough", "revision_count": revisions + 1}

    graph, calls = _build(stubborn_reviewer)
    final = graph.invoke(initial_state("q"))
    assert final["final_report"] == "## FORCED"
    # One initial pass plus MAX revisions, and no more.
    assert calls["researcher"] == MAX + 1


def test_planner_clears_feedback_so_it_does_not_leak_forward():
    def reviewer(state):
        return {"final_report": "done", "revision_count": 1}

    graph, _calls = _build(reviewer)
    state = initial_state("q")
    state["feedback"] = "stale feedback from a previous run"
    final = graph.invoke(state)
    assert final["feedback"] == ""


# --------------------------------------------------------------------------- #
# Human-in-the-loop
# --------------------------------------------------------------------------- #

def test_graph_pauses_after_planner_and_touches_nothing_else():
    def reviewer(state):
        return {"final_report": "done", "revision_count": 1}

    graph, calls = _build(reviewer, checkpointer=MemorySaver(), interrupt_after=["planner"])
    config = {"configurable": {"thread_id": "pause-test"}}
    graph.invoke(initial_state("q"), config)

    snapshot = graph.get_state(config)
    assert snapshot.next == ("researcher",)
    assert snapshot.values["plan"] == ["step-1", "step-2"]
    assert snapshot.values["final_report"] == ""
    # The whole point: no research happened before the human approved.
    assert calls["researcher"] == 0


def test_user_edited_plan_is_what_actually_gets_researched():
    def reviewer(state):
        return {"final_report": "REPORT<" + state["verified_facts"] + ">",
                "revision_count": state.get("revision_count", 0) + 1}

    graph, _calls = _build(reviewer, checkpointer=MemorySaver(), interrupt_after=["planner"])
    config = {"configurable": {"thread_id": "edit-test"}}
    graph.invoke(initial_state("q"), config)

    graph.update_state(config, {"plan": ["USER-EDITED"]}, "planner")
    graph.invoke(None, config)

    final = graph.get_state(config).values
    assert final["research_data"] == ["note:USER-EDITED"]
    assert "USER-EDITED" in final["final_report"]


def test_resume_streams_every_remaining_node_in_order():
    """What the SSE endpoint depends on: astream(None, config) emits updates."""
    def reviewer(state):
        return {"final_report": "done", "revision_count": 1}

    graph, _calls = _build(reviewer, checkpointer=MemorySaver(), interrupt_after=["planner"])
    config = {"configurable": {"thread_id": "stream-test"}}
    graph.invoke(initial_state("q"), config)

    async def collect():
        seen = []
        async for chunk in graph.astream(None, config, stream_mode="updates"):
            seen.extend(chunk.keys())
        return seen

    assert asyncio.run(collect()) == ["researcher", "fact_checker", "reviewer", "formatter"]


def test_unknown_thread_has_no_state_to_resume():
    """Backs the 404 in /run: an expired thread must not silently run empty."""
    def reviewer(state):
        return {"final_report": "done", "revision_count": 1}

    graph, _calls = _build(reviewer, checkpointer=MemorySaver(), interrupt_after=["planner"])
    snapshot = graph.get_state({"configurable": {"thread_id": "never-seen"}})
    assert not snapshot.values
