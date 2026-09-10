from typing import Any, Dict, List, Optional

from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableConfig

from src.core.config import settings
from src.core.llm_factory import get_llm
from src.core.messages import message_text
from src.rag import index as article_index
from src.rag.index import Passage
from src.state.state import ResearchState
from src.tools.search_tools import perform_web_search


def _thread_id(config: Optional[RunnableConfig]) -> Optional[str]:
    """The run's thread id, which is how we find its article index.

    The index is registered against this at plan time. It is not carried in
    graph state because state gets checkpointed and a numpy matrix does not
    belong in a checkpoint.
    """
    if not config:
        return None
    return (config.get("configurable") or {}).get("thread_id")


def _format_passages(passages: List[Passage]) -> str:
    blocks = []
    for passage in passages:
        blocks.append(
            f"[Source: {passage.title} - {passage.url}]\n{passage.text}"
        )
    return "\n\n".join(blocks)


def researcher_node(state: ResearchState, config: RunnableConfig = None) -> Dict[str, Any]:
    """
    The Researcher Agent: executes the research plan against the web and, when
    the user supplied article links, against those articles too.

    User articles are retrieved per plan step rather than dumped in wholesale:
    a handful of pages is far more text than a prompt should carry, and only
    the passages relevant to the current step are worth the tokens.
    """
    print("--- RESEARCHER AGENT: Executing Search Plan ---")

    plan = state.get("plan", [])
    sources_only = bool(state.get("sources_only"))
    articles = article_index.get(_thread_id(config))

    if articles and len(articles):
        mode = "user articles only" if sources_only else "user articles + web"
        print(f"-> Grounding on {len(articles)} passages from "
              f"{len(articles.sources)} article(s) [{mode}]")
    elif sources_only:
        # Asked to use only the user's sources, but there are none usable.
        print("-> WARNING: 'sources only' requested but no article text is available; "
              "falling back to web search")
        sources_only = False

    llm = get_llm()
    new_research_data: List[str] = []
    # Everything actually consulted, so the UI can show the reader where the
    # report came from instead of trusting the LLM to carry citations through
    # three rewrites.
    used_sources: List[Dict[str, Any]] = []

    summarize_prompt = ChatPromptTemplate.from_messages([
        ("system",
         "You are an expert Research Analyst. Extract and summarise the most factual, "
         "relevant and important information that answers the research goal.\n"
         "You may be given two kinds of material:\n"
         "- REFERENCE ARTICLES: sources the user explicitly provided. Treat these as "
         "primary and prefer them where they conflict with web results.\n"
         "- WEB SEARCH RESULTS: general results retrieved automatically.\n"
         "Cite the URL beside each claim. If the material does not answer the goal, "
         "say so plainly rather than inventing detail."),
        ("human",
         "Research Goal: {goal}\n\n"
         "REFERENCE ARTICLES:\n{articles}\n\n"
         "WEB SEARCH RESULTS:\n{raw_data}")
    ])

    summarize_chain = summarize_prompt | llm

    for step in plan:
        print(f"-> Researching: {step}")

        passages: List[Passage] = []
        if articles:
            if articles.is_searchable:
                passages = articles.search(step, k=settings.RAG_TOP_K)
                if passages:
                    print(f"   {len(passages)} passage(s) from user articles "
                          f"(top score {passages[0].score:.3f})")
                else:
                    print("   no relevant passage in user articles for this step")
            else:
                # Embeddings unavailable: use the article text verbatim rather
                # than silently ignoring what the user provided.
                print("   embeddings unavailable, using article text as-is")

        if passages:
            article_block = _format_passages(passages)
            for passage in passages:
                used_sources.append({
                    "title": passage.title,
                    "url": passage.url,
                    "kind": "article",
                })
        elif articles and not articles.is_searchable:
            article_block = articles.all_text()
            for url in articles.sources:
                used_sources.append({"title": url, "url": url, "kind": "article"})
        else:
            article_block = "(none provided)"

        if sources_only:
            raw_search_results = "(web search disabled: answering from the user's articles only)"
        else:
            raw_search_results, web_results = perform_web_search(query=step)
            used_sources.extend(result.to_dict() for result in web_results)

        summary_response = summarize_chain.invoke({
            "goal": step,
            "articles": article_block,
            "raw_data": raw_search_results,
        })

        # message_text() rather than .content: current models return a list of
        # content blocks, and interpolating that into an f-string embeds a raw
        # Python repr into the next agent's prompt.
        new_research_data.append(f"### Research on: {step}\n{message_text(summary_response)}")

    # Both channels use `Annotated[List[...], operator.add]`, so LangGraph
    # APPENDS these to what is already there rather than replacing it.
    return {"research_data": new_research_data, "used_sources": used_sources}
