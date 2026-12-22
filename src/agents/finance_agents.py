import re
from typing import Any, Dict, List
from langchain_core.prompts import ChatPromptTemplate
from src.core.config import settings
from src.core.llm_factory import get_llm, get_structured_llm
from src.core.messages import message_text
from src.core.report_text import GROUNDING_RULES
from src.state.state import ResearchState, compiled_research
from src.tools.finance_tools import get_stock_info, get_stock_news
from src.agents.planner import ResearchPlan
from src.agents.reviewer import ReviewerDecision
from src.core.log import get_logger

log = get_logger(__name__)

# Uppercase runs that look like tickers but aren't. Used only by the regex
# fallback, which runs when every provider fails at structured output.
_NOT_TICKERS = {
    "THE", "AND", "FOR", "ARE", "BUT", "NOT", "YOU", "ALL", "CAN", "HER", "WAS",
    "ONE", "OUR", "HAD", "HOT", "SOME", "WHAT", "THERE", "WHEN", "YOUR", "HOW",
    "EACH", "WHICH", "THEIR", "TIME", "WILL", "ABOUT", "WOULD", "COULD", "OTHER",
    "US", "USA", "UK", "EU", "CEO", "CFO", "IPO", "ETF", "GDP", "AI", "ML",
    "Q1", "Q2", "Q3", "Q4", "YOY", "EPS", "PE", "VS", "BUY", "SELL", "HOLD",
}


def _ticker_plan(tickers: List[str]) -> Dict[str, Any]:
    """One step per ticker, capped at what /run accepts: a longer plan could
    never be approved."""
    limit = settings.MAX_APPROVED_STEPS
    if len(tickers) > limit:
        log.warning(f"{len(tickers)} tickers requested; keeping the first {limit}")
    return {"plan": tickers[:limit], "feedback": ""}


def finance_planner_node(state: ResearchState) -> Dict[str, Any]:
    log.info("FINANCE PLANNER: Extracting Tickers")
    query = state.get("query") or "No query provided"

    # Structured output first. get_structured_llm already fails over across
    # providers, so reaching the except branch means all of them failed.
    try:
        prompt = ChatPromptTemplate.from_messages([
            ("system", "You are a Financial Planner. Extract the stock ticker symbols from the user's query. "
                       "Output a plan where each step is simply the uppercase TICKER symbol (e.g., 'AAPL', 'TSLA')."),
            ("human", "User Query: {query}")
        ])

        result = (prompt | get_structured_llm(ResearchPlan)).invoke({"query": query})
        tickers = [t.strip().upper() for t in result.steps if t and t.strip()]
        if tickers:
            log.info(f"Tickers from planner: {tickers}")
            return _ticker_plan(tickers)
        log.info("Planner returned no tickers, falling through to regex extraction")
    except Exception as e:
        log.warning(f"Structured ticker extraction failed, falling back to regex: {e}")

    # Fallback: pull uppercase runs straight out of the query.
    candidates = re.findall(r'\b[A-Z]{1,5}\b', query)
    tickers = [t for t in dict.fromkeys(candidates) if t not in _NOT_TICKERS]

    if tickers:
        log.info(f"Extracted tickers via regex: {tickers}")
        return _ticker_plan(tickers)

    # Last resort: plain-text LLM call, no structure required.
    fallback_prompt = ChatPromptTemplate.from_messages([
        ("system", "Extract stock ticker symbols from the user's query. Reply with ONLY comma-separated "
                   "uppercase symbols, e.g. 'AAPL, TSLA, MSFT'. If there are no clear tickers, reply with "
                   "the single most relevant ticker for the topic."),
        ("human", "User Query: {query}")
    ])
    result = (fallback_prompt | get_llm()).invoke({"query": query})
    text = message_text(result)
    tickers = [
        t.strip().upper() for t in text.replace("\n", ",").split(",")
        if t.strip() and 1 <= len(t.strip()) <= 5 and t.strip().isalpha()
    ]
    log.info(f"Extracted tickers via LLM: {tickers}")
    return _ticker_plan(tickers)


def finance_researcher_node(state: ResearchState) -> Dict[str, Any]:
    log.info("FINANCE RESEARCHER: Fetching Market Data")
    plan = state.get("plan",[])

    if not plan:
        log.info("No tickers to fetch")
        return {"research_data": ["No stock tickers could be identified from the request."]}

    new_data = []
    # Every page the analysis actually rests on: the quote data plus each news
    # article read. Tracked here rather than parsed out of the report later,
    # because citations rarely survive the reviewer and formatter rewrites.
    used_sources: List[Dict[str, str]] = []

    for ticker in plan:
        log.info(f"Fetching data for: {ticker}")
        info, info_sources = get_stock_info(ticker)
        news, news_sources = get_stock_news(ticker)
        new_data.append(f"### Data for {ticker}\n{info}\n{news}")
        used_sources.extend(info_sources)
        used_sources.extend(news_sources)

    log.info(f"Collected {len(used_sources)} source(s) across {len(plan)} ticker(s)")
    return {"research_data": new_data, "used_sources": used_sources}


def finance_reviewer_node(state: ResearchState) -> Dict[str, Any]:
    log.info("FINANCE REVIEWER: Writing Investment Report")
    query = state.get("query")
    current_revisions = state.get("revision_count", 0)

    research = compiled_research(state)
    log.info(f"Compiled research length: {len(research)} characters")

    def write_report() -> Dict[str, Any]:
        """Unconditional report generation - no further looping."""
        fallback_prompt = ChatPromptTemplate.from_messages([
            ("system", "You are a Senior Wall Street Analyst. Write a comprehensive Investment Analysis Report "
                       "based ONLY on the market data provided. Use Markdown and include a Buy/Hold/Sell "
                       "recommendation for each stock. You cannot ask for more information. "
                       "If news or a metric is missing or shows a fetch error, say it was unavailable."
                       + GROUNDING_RULES),
            ("human", "Original Request: {query}\n\nMarket Data:\n{research}")
        ])
        result = (fallback_prompt | get_llm()).invoke({"query": query, "research": research})
        content = message_text(result)
        return {"final_report": content, "revision_count": current_revisions + 1}

    # Same revision cap the research engine enforces. Without this the finance
    # graph looped planner->researcher->reviewer until LangGraph's recursion
    # limit tripped, burning a full round of API calls each pass.
    if current_revisions >= settings.MAX_REVISIONS:
        log.info(f"Max revisions ({settings.MAX_REVISIONS}) reached. Forcing final report generation.")
        return write_report()

    try:
        prompt = ChatPromptTemplate.from_messages([
            ("system", "You are a Senior Wall Street Analyst. Review the financial data provided. "
                       "If the data is sufficient, set 'is_complete' to True and write a professional "
                       "Investment Analysis Report in 'final_report' using Markdown. Include a Buy/Hold/Sell recommendation. "
                       "If data is missing, set 'is_complete' to False and provide feedback. "
                       "If news or a metric shows a fetch error, report it as unavailable."
                       + GROUNDING_RULES),
            ("human", "Original Request: {query}\n\nMarket Data:\n{research}")
        ])

        decision = (prompt | get_structured_llm(ReviewerDecision)).invoke(
            {"query": query, "research": research}
        )
        log.info(f"Decision received. Is complete: {decision.is_complete}")

        if decision.is_complete:
            if not (decision.final_report or "").strip():
                log.info("Empty report despite is_complete. Forcing generation.")
                return write_report()
            return {"final_report": decision.final_report, "revision_count": current_revisions + 1}

        log.info(f"Data insufficient. Feedback: {decision.feedback}")
        return {"feedback": decision.feedback, "revision_count": current_revisions + 1}

    except Exception as e:
        log.warning(f"Structured review failed, writing the report directly: {e}")
        return write_report()
