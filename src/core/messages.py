"""Getting plain text out of a chat model response.

`AIMessage.content` is NOT reliably a string. Older models return `str`; current
ones (Gemini among them) return a list of typed content blocks:

    [{'type': 'text', 'text': 'hello world', 'extras': {...}}]

The idiom `result.content if hasattr(result, "content") else str(result)` was
written when content was always a string. Against a block-returning model it
hands a *list* to code expecting text, and the failure is delayed and confusing:

  * `len(content)` reports 1 -- the number of blocks, not characters, so a log
    line reads "completed (1 chars)" for a full page of output
  * an f-string embeds the raw Python repr of the block list into the prompt of
    the next agent, quietly poisoning the research notes
  * `.strip()` on it raises `AttributeError: 'list' object has no attribute
    'strip'` several nodes later, far from the cause

`message_text()` is the single place that knows how to flatten this. Use it
anywhere a model response becomes text.
"""

from typing import Any, List


def _blocks_to_text(blocks: List[Any]) -> str:
    """Concatenate the text blocks, ignoring reasoning/tool/image blocks."""
    parts: List[str] = []
    for block in blocks:
        if isinstance(block, str):
            parts.append(block)
        elif isinstance(block, dict):
            # Text blocks look like {"type": "text", "text": "..."}. Reasoning
            # and tool-call blocks are deliberately dropped: they are not part
            # of the answer and must not reach a downstream prompt.
            if block.get("type") in (None, "text") and isinstance(block.get("text"), str):
                parts.append(block["text"])
    return "\n".join(part for part in parts if part)


def message_text(result: Any) -> str:
    """Best-effort plain text for a model response, whatever shape it arrives in.

    Accepts an AIMessage, a raw string, or anything else, and always returns a
    string -- never a list.
    """
    if result is None:
        return ""
    if isinstance(result, str):
        return result

    # LangChain v1 exposes `.text`, which already concatenates text blocks.
    # Check isinstance(str) BEFORE callable(): current langchain-core returns a
    # str subclass that is also callable, as a shim for old code that wrote
    # `.text()`. Calling it works but emits a deprecation warning, so read it
    # as a property whenever it already is one.
    text = getattr(result, "text", None)
    if isinstance(text, str):
        if text.strip():
            return text
    elif callable(text):
        try:
            called = text()
        except Exception:
            called = None
        if isinstance(called, str) and called.strip():
            return called

    content = getattr(result, "content", result)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        # Return the flattened text even when it is empty. Falling through to
        # str() here would turn an empty block list into the literal "[]",
        # which reads as content to every caller downstream.
        return _blocks_to_text(content)

    return str(content)
