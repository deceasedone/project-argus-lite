"""Shared checkpointer for the interactive (human-in-the-loop) graphs.

A checkpointer is what lets LangGraph pause mid-run and resume later: the
planner's output is persisted against a thread_id, the graph stops, and a
second HTTP request picks the run back up exactly where it left off.

MemorySaver keeps threads in process memory, which is the right trade for a
free-tier single instance: no extra dependency, no disk. The cost is that a
restart (or a Render cold start) drops in-flight threads - a user who leaves a
pending plan open for 20 minutes will have to re-run it. Swap this for
SqliteSaver from `langgraph-checkpoint-sqlite` if you want threads to survive
restarts and back a /report/{id} permalink.
"""

try:
    from langgraph.checkpoint.memory import MemorySaver
except ImportError:  # older langgraph layout
    from langgraph.checkpoint import MemorySaver  # type: ignore

# One saver shared by both engines so a thread_id means the same thing
# regardless of which graph created it.
CHECKPOINTER = MemorySaver()
