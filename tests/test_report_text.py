"""Report text quality: math cleanup, grounding rules, source de-duplication.

Every case here comes from a real generated report.
"""

import pytest

from src.core.report_text import GROUNDING_RULES, clean_math
from src.state.state import initial_state, unique_sources


# --------------------------------------------------------------------------- #
# LaTeX cleanup
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("raw,expected", [
    # Verbatim from a generated research report.
    (r"energy density (**$250\text{--}800\text{ Wh/kg}$**)", "energy density (**250–800 Wh/kg**)"),
    (r"noted as **$9\times$ safer**", "noted as **9× safer**"),
    (r"costs (**$2\text{ to }3\times$** that of LIBs)", "costs (**2 to 3×** that of LIBs)"),
    (r"about $\approx 30\%$ cheaper", "about ≈ 30% cheaper"),
    (r"$\geq 500$ cycles", "≥ 500 cycles"),
])
def test_inline_latex_becomes_plain_text(raw, expected):
    assert clean_math(raw) == expected


@pytest.mark.parametrize("text", [
    # Currency must survive: finance reports are full of it.
    "Current price: $494.00, market cap $3.67T.",
    "Trading between $40 and $50 this quarter.",
    "A $5 billion buyback.",
    "Plain text with no maths at all.",
    "",
])
def test_currency_and_plain_text_are_untouched(text):
    assert clean_math(text) == text


def test_currency_beside_math_keeps_the_currency():
    text = r"Price $120 today; growth of $3\times$ since 2020."
    assert clean_math(text) == "Price $120 today; growth of 3× since 2020."


def test_unknown_commands_are_dropped_not_shown():
    assert clean_math(r"$\mathcal{X} 5$") == "X 5"


def test_formatter_cleans_math_even_when_formatting_fails(monkeypatch):
    """The unformatted fallback is returned to the user too."""
    import src.agents.formatter as formatter_mod

    class Broken:
        def __or__(self, other):
            return self

        def invoke(self, payload):
            raise RuntimeError("all providers down")

    monkeypatch.setattr(formatter_mod, "_PROMPT", Broken())
    monkeypatch.setattr(formatter_mod, "get_llm", lambda: Broken())

    state = initial_state("q")
    state["final_report"] = r"Density of $250\text{ Wh/kg}$."
    out = formatter_mod.formatter_node(state)
    assert out["final_report"] == "Density of 250 Wh/kg."


# --------------------------------------------------------------------------- #
# Grounding rules
# --------------------------------------------------------------------------- #

def test_grounding_rules_are_safe_inside_a_prompt_template():
    """Braces in a ChatPromptTemplate are variables; a stray one breaks the prompt."""
    assert "{" not in GROUNDING_RULES and "}" not in GROUNDING_RULES


def test_report_writing_prompts_carry_the_grounding_rules():
    import inspect

    import src.agents.finance_agents as finance
    import src.agents.reviewer as reviewer

    assert inspect.getsource(reviewer).count("GROUNDING_RULES") >= 3
    assert inspect.getsource(finance).count("GROUNDING_RULES") >= 3


# --------------------------------------------------------------------------- #
# Source de-duplication
# --------------------------------------------------------------------------- #

def _sources(*urls):
    state = initial_state("q")
    state["used_sources"] = [{"title": u, "url": u, "kind": "web"} for u in urls]
    return [s["url"] for s in unique_sources(state)]


def test_www_and_bare_host_are_the_same_page():
    """Verbatim from a generated report: listed twice before this fix."""
    assert _sources(
        "https://www.ossila.com/pages/solid-state-battery-vs-lithium-ion",
        "https://ossila.com/pages/solid-state-battery-vs-lithium-ion",
    ) == ["https://www.ossila.com/pages/solid-state-battery-vs-lithium-ion"]


@pytest.mark.parametrize("variant", [
    "https://example.com/post/",
    "https://example.com/post#section-2",
    "http://example.com/post",
    "https://EXAMPLE.com/post",
])
def test_trivial_url_variants_collapse(variant):
    assert len(_sources("https://example.com/post", variant)) == 1


def test_different_query_strings_are_different_pages():
    assert len(_sources("https://example.com/item?id=1", "https://example.com/item?id=2")) == 2


def test_different_paths_are_different_pages():
    assert len(_sources("https://example.com/a", "https://example.com/b")) == 2
