from pydantic import BaseModel, Field
from typing import Dict, Any
from langchain_core.prompts import ChatPromptTemplate
from src.core.config import settings
from src.core.llm_factory import get_llm, get_structured_llm
from src.core.messages import message_text
from src.core.report_text import GROUNDING_RULES
from src.state.state import ResearchState, compiled_research
from src.core.log import get_logger

log = get_logger(__name__)

# 1. Structured Output Schema for the Reviewer's Decision
class ReviewerDecision(BaseModel):
    is_complete: bool = Field(
        description="True if the research is sufficient to answer the user's query fully. False if vital information is missing."
    )
    feedback: str = Field(
        description="If is_complete is False, provide specific feedback on what is missing so the Planner can create a new search plan."
    )
    final_report: str = Field(
        description="If is_complete is True, write the final, comprehensive, and well-formatted Markdown report. Leave empty if False."
    )


def _force_report(query: str, research: str, revisions: int) -> Dict[str, Any]:
    """Write the best report possible from what we have, no further looping."""
    force_prompt = ChatPromptTemplate.from_messages([
        ("system", "You are an Expert Editor. You must write a comprehensive final report in Markdown "
                   "based ONLY on the provided research. You cannot ask for more information." + GROUNDING_RULES),
        ("human", "Original Query: {query}\n\nResearch Data:\n{research}")
    ])
    result = (force_prompt | get_llm()).invoke({"query": query, "research": research})
    content = message_text(result)
    return {"final_report": content, "revision_count": revisions + 1}


def reviewer_node(state: ResearchState) -> Dict[str, Any]:
    """
    The Reviewer Agent: Evaluates the research. Either outputs a final report, 
    or sends feedback to trigger another research iteration.
    """
    log.info("REVIEWER AGENT: Evaluating Research")
    
    query = state.get("query")
    
    # Track how many times we've looped to prevent infinite LLM costs
    current_revisions = state.get("revision_count", 0)
    
    # 2. Prefer the Fact Checker's cleaned output, fall back to the raw notes
    research = compiled_research(state)
    log.info(f"Compiled research length: {len(research)} characters")
    
    # 3. If we hit the loop limit, FORCE the LLM to write the report with what it has.
    if current_revisions >= settings.MAX_REVISIONS:
        log.info(f"Max revisions ({settings.MAX_REVISIONS}) reached. Forcing final report generation.")
        return _force_report(query, research, current_revisions)
    
    # 4. Normal evaluation flow
    evaluation_prompt = ChatPromptTemplate.from_messages([
        ("system", "You are an Expert Editor and Fact Checker. Compare the Research Data against the Original Query. "
                   "If the research data fully answers the query, set 'is_complete' to True and write a detailed, "
                   "professional Markdown report in 'final_report'.\n"
                   "If critical information is missing, set 'is_complete' to False and write actionable "
                   "instructions in 'feedback' for the researcher to find the missing gaps." + GROUNDING_RULES),
        ("human", "Original Query: {query}\n\nResearch Data:\n{research}")
    ])
    
    eval_chain = evaluation_prompt | get_structured_llm(ReviewerDecision)
    try:
        decision: ReviewerDecision = eval_chain.invoke({"query": query, "research": research})
        log.info(f"Decision received. Is complete: {decision.is_complete}")
    except Exception as e:
        # Every provider in the chain failed to return parseable structure.
        # Rather than 500, fall back to plain-text report generation.
        log.warning(f"Could not parse the reviewer decision: {e}")
        log.info("Writing the report directly instead")
        return _force_report(query, research, current_revisions)
    
    # 5. Update State based on the LLM's decision
    if decision.is_complete:
        # A reviewer can claim completion but hand back an empty report. Treat
        # that as a failed round rather than routing "" to the formatter, which
        # would end the run with a blank page.
        if not (decision.final_report or "").strip():
            log.info("Reviewer claimed completion with an empty report. Forcing generation.")
            return _force_report(query, research, current_revisions)

        log.info("Research complete! Generating final report.")
        return {
            "final_report": decision.final_report,
            "revision_count": current_revisions + 1
        }

    log.info(f"Research incomplete. Feedback: {decision.feedback}")
    return {
        "feedback": decision.feedback,
        "revision_count": current_revisions + 1
    }
