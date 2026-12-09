"""Shared checkpointer for the interactive (human-in-the-loop) graphs.

A checkpointer is what lets LangGraph pause mid-run and resume later: the
planner's output is persisted against a thread_id, the graph stops, and a
second HTTP request picks the run back up exactly where it left off.

MemorySaver keeps threads in process memory, which is the right trade for a
free-tier single instance: no extra dependency, no disk. Two costs:

* A restart drops in-flight threads; /run then answers 404 "session expired".
* Threads are never removed on their own, so finished and abandoned runs would
  accumulate for the life of the process. `release()` deletes a thread, and the
  API calls it whenever a run ends and when a plan session expires.

Swap MemorySaver for SqliteSaver or PostgresSaver to survive restarts and to
run more than one worker; nothing else in the app needs to change.
"""

from langgraph.checkpoint.memory import MemorySaver

from src.core.log import get_logger

log = get_logger(__name__)

# One saver shared by both engines so a thread_id means the same thing
# regardless of which graph created it.
CHECKPOINTER = MemorySaver()


def release(thread_id: str) -> None:
    """Delete a thread's checkpoints. Safe to call for an unknown thread."""
    try:
        CHECKPOINTER.delete_thread(thread_id)
    except Exception as exc:  # never let cleanup break a request
        log.warning(f"Could not release checkpoint for {thread_id[:8]}: {exc}")
