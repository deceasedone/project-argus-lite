import asyncio
import json
import traceback
import uuid
from typing import Any, AsyncGenerator, Dict, List, Literal, Optional, Tuple

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from src.core.config import settings
from src.core.llm_factory import active_models, provider_chain
from src.rag import embeddings as rag_embeddings
from src.rag import index as article_index
from src.rag.extract import extract_sources
from src.state.state import initial_state, unique_sources
from src.workflows.research_graph import research_graph_app, research_graph_interactive
from src.workflows.finance_graph import finance_graph_app, finance_graph_interactive

router = APIRouter()

Engine = Literal["research", "finance"]

# One-shot graphs back the legacy endpoints; the interactive ones back the
# plan-approval flow.
_ONE_SHOT = {"research": research_graph_app, "finance": finance_graph_app}
_INTERACTIVE = {"research": research_graph_interactive, "finance": finance_graph_interactive}

# Human-readable labels for the live trace. The finance engine reuses the same
# node names with different meanings, hence the per-engine table.
_NODE_LABELS = {
    "research": {
        "planner": "Planning research",
        "researcher": "Searching the web",
        "fact_checker": "Verifying facts",
        "reviewer": "Reviewing findings",
        "formatter": "Formatting report",
    },
    "finance": {
        "planner": "Extracting tickers",
        "researcher": "Fetching market data",
        "fact_checker": "Verifying figures",
        "reviewer": "Writing analysis",
        "formatter": "Formatting report",
    },
}


# --------------------------------------------------------------------------- #
# Schemas
# --------------------------------------------------------------------------- #

class ResearchRequest(BaseModel):
    # Bounded on purpose: this string is forwarded to a rate-limited LLM and to
    # the search API, from an endpoint that has no authentication.
    query: str = Field(min_length=3, max_length=2000)


class ResearchResponse(BaseModel):
    final_report: str
    iterations: int
    sources: List[Dict[str, Any]] = Field(default_factory=list)


class PlanRequest(BaseModel):
    engine: Engine = "research"
    query: str = Field(min_length=3, max_length=2000)
    # Article URLs the user wants the research grounded in. Fetched at plan
    # time so failures are visible before anything is approved.
    source_urls: List[str] = Field(default_factory=list, max_length=10)
    # True = answer from the user's articles alone, no web search.
    sources_only: bool = False


class SourceStatus(BaseModel):
    url: str
    ok: bool
    title: str = ""
    chars: int = 0
    chunks: int = 0
    error: str = ""


class PlanResponse(BaseModel):
    thread_id: str
    engine: Engine
    query: str
    plan: List[str]
    sources: List[SourceStatus] = Field(default_factory=list)
    sources_only: bool = False
    # False when article URLs were given but none could be indexed.
    grounding_active: bool = False


class RunRequest(BaseModel):
    thread_id: str
    engine: Engine = "research"
    # The plan as the user approved it, possibly edited or trimmed.
    plan: List[str] = Field(min_length=1, max_length=12)
    sources_only: bool = False


# --------------------------------------------------------------------------- #
# Error handling
# --------------------------------------------------------------------------- #

def _describe_error(exc: Exception) -> Tuple[int, str]:
    """Log the real traceback, return something safe for the browser.

    Previously the full traceback went back in the 500 body, leaking file paths
    and internal stack frames straight into the UI.
    """
    print("ERROR in agent workflow:")
    print(traceback.format_exc())

    text = str(exc).lower()
    if "quota" in text or "rate limit" in text or "429" in text:
        tried = ", ".join(provider_chain()) or "none"
        return 429, (
            "All configured LLM providers are rate-limited right now. "
            "Tried: " + tried + ". Add a second provider key to .env for "
            "automatic failover, or retry shortly."
        )
    if "recursion" in text:
        return 500, "The agents could not converge on an answer. Try a more specific query."
    if "api key" in text or "no llm provider" in text:
        return 503, "No LLM provider is configured on the server."
    return 500, "The agent workflow failed. Check the server logs for details."


# --------------------------------------------------------------------------- #
# Health
# --------------------------------------------------------------------------- #

@router.get("/health")
def health() -> Dict[str, Any]:
    """Shows what the server can actually do right now, not just that it is up."""
    chain = provider_chain()
    tavily = settings.TAVILY_API_KEY or ""
    return {
        "status": "ok" if chain else "degraded",
        "primary_provider": settings.LLM_PROVIDER,
        "provider_chain": chain,
        "configured_model": settings.MODEL_NAME,
        # What each provider will actually call -- differs from the configured
        # id when preflight substituted a live model for a retired one.
        "active_models": active_models(),
        "web_search": bool(tavily.strip()),
        "max_revisions": settings.MAX_REVISIONS,
        "article_grounding": {
            "enabled": settings.RAG_ENABLED,
            "embeddings_available": rag_embeddings.is_available(),
            "max_sources": settings.RAG_MAX_SOURCES,
            "active_indexes": article_index.active_count(),
        },
    }


# --------------------------------------------------------------------------- #
# Human-in-the-loop: plan first, then run
# --------------------------------------------------------------------------- #

@router.post("/plan", response_model=PlanResponse)
async def create_plan(request: PlanRequest):
    """Run ONLY the planner, then stop.

    The interactive graph is compiled with interrupt_after=["planner"], so
    invoking it here executes a single node and halts. State is checkpointed
    against thread_id; POST /run resumes it once the user approves the plan.
    """
    thread_id = str(uuid.uuid4())
    config = {"configurable": {"thread_id": thread_id}}
    graph = _INTERACTIVE[request.engine]

    # Fetch and index the user's articles FIRST, so the plan screen can show
    # which links worked. Finding out a source was paywalled after a four-minute
    # run is the wrong time to find out.
    sources: List[SourceStatus] = []
    grounding_active = False
    if request.source_urls and settings.RAG_ENABLED:
        extraction = await asyncio.to_thread(extract_sources, request.source_urls)
        usable = extraction.usable
        if usable:
            index = article_index.ArticleIndex()
            indexed = await asyncio.to_thread(index.add, usable)
            if indexed:
                article_index.put(thread_id, index)
                grounding_active = True
                print(f"-> Indexed {indexed} passage(s) from {len(usable)} article(s)")
        sources = [SourceStatus(**s) for s in extraction.to_list()]

    try:
        # to_thread because the graph nodes are synchronous: calling .invoke()
        # directly inside an async endpoint blocks the whole event loop.
        state = initial_state(request.query)
        state["sources"] = [s.model_dump() for s in sources]
        state["sources_only"] = bool(request.sources_only and grounding_active)

        await asyncio.to_thread(graph.invoke, state, config)
        snapshot = await asyncio.to_thread(graph.get_state, config)
        plan = snapshot.values.get("plan", [])

        if not plan:
            raise HTTPException(
                status_code=422,
                detail="The planner could not derive any steps from that query. Try rephrasing it.",
            )

        return PlanResponse(
            thread_id=thread_id,
            engine=request.engine,
            query=request.query,
            plan=plan,
            sources=sources,
            sources_only=bool(request.sources_only and grounding_active),
            grounding_active=grounding_active,
        )
    except HTTPException:
        article_index.discard(thread_id)
        raise
    except Exception as exc:
        # Nothing will resume this thread, so do not leak its index.
        article_index.discard(thread_id)
        status, message = _describe_error(exc)
        raise HTTPException(status_code=status, detail=message)


def _sse(payload: Dict[str, Any]) -> str:
    return "data: " + json.dumps(payload) + "\n\n"


def _node_event(engine: str, node: str, update: Dict[str, Any]) -> Dict[str, Any]:
    """Turn a raw LangGraph state update into something the UI can render."""
    event: Dict[str, Any] = {
        "type": "node",
        "node": node,
        "label": _NODE_LABELS[engine].get(node, node.replace("_", " ").title()),
    }

    if node == "planner":
        event["plan"] = update.get("plan", [])
    elif node == "researcher":
        event["detail"] = str(len(update.get("research_data", []))) + " findings gathered"
    elif node == "fact_checker":
        event["detail"] = str(len(update.get("verified_facts", ""))) + " chars verified"
    elif node == "reviewer":
        # No final_report on this update means the reviewer sent it back around.
        if update.get("final_report"):
            event["detail"] = "Research accepted"
        else:
            event["detail"] = "Gaps found, revising plan"
            event["revising"] = True
    elif node == "formatter":
        event["detail"] = "Applying final formatting"

    return event


async def _stream_run(
    engine: str, thread_id: str, plan: List[str], sources_only: bool = False
) -> AsyncGenerator[str, None]:
    """Resume a checkpointed run and emit node-by-node SSE events.

    A producer task pushes events onto a queue so the consumer can emit a
    keepalive during long nodes. The researcher can run for a minute or more,
    and an idle connection is exactly what intermediate proxies kill.
    """
    graph = _INTERACTIVE[engine]
    config = {"configurable": {"thread_id": thread_id}}
    queue: asyncio.Queue = asyncio.Queue()

    async def produce() -> None:
        try:
            # Write the user's approved (possibly edited) plan back into the
            # checkpoint as if the planner had produced it, then resume.
            await asyncio.to_thread(graph.update_state, config, {"plan": plan}, "planner")

            # `interrupt_after=["planner"]` fires on EVERY visit to the planner,
            # not just the first. When the Reviewer sends the graph back for a
            # revision, the planner reruns and the approval gate trips again --
            # astream returns even though the run is not finished. Streaming
            # `complete` at that point yields an empty report and a bogus
            # iteration count.
            #
            # The gate exists to let a human vet the plan before any tokens are
            # spent. That has already happened for this run; the Reviewer's
            # revision loop is internal machinery and is bounded by
            # MAX_REVISIONS, so subsequent pauses are resumed automatically.
            final = None
            # +2 covers the initial pass and the forced-report pass on top of
            # the revisions themselves.
            for _pass in range(settings.MAX_REVISIONS + 2):
                # None as input means "continue from the checkpoint".
                async for chunk in graph.astream(None, config, stream_mode="updates"):
                    for node, update in chunk.items():
                        # LangGraph emits bookkeeping channels like
                        # "__interrupt__" alongside real node updates. They are
                        # not agents and must not appear in the trace.
                        if node.startswith("__"):
                            continue
                        if isinstance(update, dict):
                            await queue.put(_node_event(engine, node, update))

                final = await asyncio.to_thread(graph.get_state, config)
                if not final.next:
                    break  # graph reached END

                # Paused again: auto-approve the revised plan and carry on.
                await queue.put({
                    "type": "node",
                    "node": "planner",
                    "label": _NODE_LABELS[engine]["planner"],
                    "detail": "revised plan approved automatically",
                    "plan": final.values.get("plan", []),
                })
            else:
                # Loop ran to exhaustion without the graph reaching END.
                await queue.put({
                    "type": "error",
                    "message": "The agents could not converge on an answer. Try a more specific query.",
                })
                return

            report = final.values.get("final_report", "") if final else ""
            iterations = final.values.get("revision_count", 0) if final else 0
            # Attribution comes from what the researcher actually consulted,
            # not from citations the LLM may or may not have carried through
            # the reviewer and formatter rewrites.
            consulted = unique_sources(final.values) if final else []

            if not report.strip():
                # Never present an empty report as a successful run.
                await queue.put({
                    "type": "error",
                    "message": "The agents finished without producing a report. Try rephrasing the query.",
                })
                return

            await queue.put({
                "type": "complete",
                "final_report": report,
                "iterations": iterations,
                "sources": consulted,
            })
        except Exception as exc:
            _status, message = _describe_error(exc)
            await queue.put({"type": "error", "message": message})
        finally:
            # Per-run means per-run: the index dies with the request, on the
            # success path and on every failure path alike.
            article_index.discard(thread_id)
            await queue.put(None)

    task = asyncio.create_task(produce())
    yield _sse({"type": "start", "engine": engine, "thread_id": thread_id})

    try:
        while True:
            try:
                item = await asyncio.wait_for(queue.get(), timeout=15)
            except asyncio.TimeoutError:
                # SSE comment line: keeps the socket warm, ignored by clients.
                yield ": keepalive\n\n"
                continue
            if item is None:
                break
            yield _sse(item)
    finally:
        task.cancel()


@router.post("/run")
async def run_approved_plan(request: RunRequest):
    """Resume a planned run over SSE, streaming each agent's progress."""
    graph = _INTERACTIVE[request.engine]
    config = {"configurable": {"thread_id": request.thread_id}}

    # A thread the checkpointer has never seen (server restarted, or a bad id)
    # would otherwise resume into an empty state and produce nonsense.
    snapshot = await asyncio.to_thread(graph.get_state, config)
    if not snapshot.values:
        raise HTTPException(
            status_code=404,
            detail="That planning session has expired. Please submit the query again.",
        )

    return StreamingResponse(
        _stream_run(request.engine, request.thread_id, request.plan, request.sources_only),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            # Disable proxy buffering, which would otherwise hold the whole
            # stream until completion and defeat the point.
            "X-Accel-Buffering": "no",
        },
    )


# --------------------------------------------------------------------------- #
# Legacy one-shot endpoints (kept so existing clients keep working)
# --------------------------------------------------------------------------- #

async def _run_one_shot(engine: str, query: str) -> ResearchResponse:
    graph = _ONE_SHOT[engine]
    print("--- API: Starting " + engine + " run for '" + query + "' ---")
    try:
        # to_thread keeps the synchronous graph off the event loop, so one long
        # run no longer blocks every other request to the server.
        final_state = await asyncio.to_thread(graph.invoke, initial_state(query))
        return ResearchResponse(
            final_report=final_state.get("final_report", "Error: No report generated."),
            iterations=final_state.get("revision_count", 0),
            sources=unique_sources(final_state),
        )
    except Exception as exc:
        status, message = _describe_error(exc)
        raise HTTPException(status_code=status, detail=message)


@router.post("/research", response_model=ResearchResponse)
async def conduct_research(request: ResearchRequest):
    """Blocking research run. Prefer /plan + /run for a responsive UI."""
    return await _run_one_shot("research", request.query)


@router.post("/finance", response_model=ResearchResponse)
async def conduct_financial_analysis(request: ResearchRequest):
    """Blocking financial analysis run. Prefer /plan + /run for a responsive UI."""
    return await _run_one_shot("finance", request.query)
