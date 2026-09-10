"""Content-block flattening.

Regression suite for a real production failure: Gemini returns
`AIMessage.content` as a LIST of typed blocks, not a string. Code written
against the old string-only shape passed every stubbed test and then broke
three nodes downstream with
`AttributeError: 'list' object has no attribute 'strip'`.

The stubs here return the block shape a current model actually produces, which
is the thing the rest of the suite deliberately abstracts away.
"""

import pytest

from src.core.messages import message_text
from src.state.state import compiled_research, initial_state


class BlockMessage:
    """What a current model returns: content is a list of typed blocks."""

    def __init__(self, blocks, text=None):
        self.content = blocks
        if text is not None:
            self.text = text


class StringMessage:
    """What older models returned."""

    def __init__(self, content):
        self.content = content


# --------------------------------------------------------------------------- #
# message_text
# --------------------------------------------------------------------------- #

def test_plain_string_passes_through():
    assert message_text("already text") == "already text"


def test_string_content_still_works():
    assert message_text(StringMessage("hello world")) == "hello world"


def test_gemini_style_block_list_is_flattened():
    """The exact shape observed from gemini-flash-lite-latest."""
    message = BlockMessage([
        {"type": "text", "text": "hello world", "extras": {"signature": "El4KXAER..."}}
    ])
    assert message_text(message) == "hello world"


def test_multiple_text_blocks_are_joined():
    message = BlockMessage([
        {"type": "text", "text": "first part"},
        {"type": "text", "text": "second part"},
    ])
    assert message_text(message) == "first part\nsecond part"


def test_reasoning_blocks_are_dropped():
    """Thinking traces must never reach the next agent's prompt."""
    message = BlockMessage([
        {"type": "thinking", "thinking": "let me consider the options"},
        {"type": "text", "text": "the actual answer"},
    ])
    assert message_text(message) == "the actual answer"


def test_text_accessor_is_preferred_when_present():
    message = BlockMessage([{"type": "text", "text": "from blocks"}], text="from accessor")
    assert message_text(message) == "from accessor"


def test_callable_text_accessor_is_invoked():
    """Some langchain-core versions expose .text as a method, not a property."""
    class MethodText:
        content = [{"type": "text", "text": "from blocks"}]

        def text(self):
            return "from method"

    assert message_text(MethodText()) == "from method"


def test_broken_text_accessor_falls_back_to_blocks():
    class ExplodingText:
        content = [{"type": "text", "text": "recovered from blocks"}]

        def text(self):
            raise RuntimeError("accessor unavailable")

    assert message_text(ExplodingText()) == "recovered from blocks"


def test_empty_text_accessor_falls_back_to_blocks():
    message = BlockMessage([{"type": "text", "text": "real content"}], text="   ")
    assert message_text(message) == "real content"


def test_bare_strings_in_the_block_list():
    assert message_text(BlockMessage(["raw string block"])) == "raw string block"


def test_none_becomes_empty_string():
    assert message_text(None) == ""


def test_result_is_never_a_list():
    """The whole point: downstream code calls .strip() on this."""
    for value in [
        BlockMessage([{"type": "text", "text": "a"}]),
        BlockMessage([]),
        StringMessage("b"),
        "c",
        None,
    ]:
        assert isinstance(message_text(value), str)


# --------------------------------------------------------------------------- #
# compiled_research must survive a node that wrote the wrong shape
# --------------------------------------------------------------------------- #

def test_compiled_research_coerces_block_list_in_verified_facts():
    """The exact crash: verified_facts held a list, .strip() blew up."""
    state = initial_state("q")
    state["verified_facts"] = [{"type": "text", "text": "clean verified facts"}]
    assert compiled_research(state) == "clean verified facts"


def test_compiled_research_coerces_block_lists_inside_research_data():
    state = initial_state("q")
    state["research_data"] = [
        "plain note",
        [{"type": "text", "text": "block note"}],
    ]
    result = compiled_research(state)
    assert "plain note" in result
    assert "block note" in result
    # No Python repr leaking into the next prompt.
    assert "'type'" not in result


def test_compiled_research_skips_blank_entries():
    state = initial_state("q")
    state["research_data"] = ["real note", "", "   "]
    assert compiled_research(state) == "real note"


def test_compiled_research_falls_back_when_verified_facts_is_an_empty_list():
    state = initial_state("q")
    state["verified_facts"] = []
    state["research_data"] = ["the raw note"]
    assert compiled_research(state) == "the raw note"
