"""Plan length is enforced in code, because a prompt is only a request."""

import pytest
from langchain_core.runnables import RunnableLambda

import src.agents.finance_agents as finance
import src.agents.planner as planner
from src.agents.planner import ResearchPlan
from src.core.config import settings
from src.state.state import initial_state


def _stub_plan(monkeypatch, module, steps):
    monkeypatch.setattr(
        module, "get_structured_llm",
        lambda schema: RunnableLambda(lambda _prompt: ResearchPlan(steps=steps)),
    )


@pytest.mark.parametrize("feedback", ["", "Missing cost data"])
def test_overlong_plan_is_trimmed(monkeypatch, feedback):
    """Revision rounds have no human gate, so the cap must hold there too."""
    _stub_plan(monkeypatch, planner, [f"step {i}" for i in range(20)])
    state = {**initial_state("a question"), "feedback": feedback}

    plan = planner.planner_node(state)["plan"]
    assert plan == [f"step {i}" for i in range(settings.MAX_PLAN_STEPS)]


def test_plan_within_the_cap_is_untouched(monkeypatch):
    _stub_plan(monkeypatch, planner, ["a", "b", "c"])
    assert planner.planner_node(initial_state("a question"))["plan"] == ["a", "b", "c"]


def test_ticker_plan_never_exceeds_what_run_accepts(monkeypatch):
    """/run rejects more steps than this, so planning more would dead-end."""
    _stub_plan(monkeypatch, finance, [f"T{i}" for i in range(30)])
    plan = finance.finance_planner_node(initial_state("compare thirty companies"))["plan"]
    assert len(plan) == settings.MAX_APPROVED_STEPS


def test_ticker_cap_also_covers_the_regex_fallback(monkeypatch):
    def broken(schema):
        raise RuntimeError("all providers down")

    monkeypatch.setattr(finance, "get_structured_llm", broken)
    query = " ".join(f"{a}{b}X" for a in "BCDF" for b in "GHJKL")  # 20 symbols
    plan = finance.finance_planner_node(initial_state(query))["plan"]
    assert len(plan) == settings.MAX_APPROVED_STEPS
