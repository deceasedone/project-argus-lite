from typing import Any, Dict

from langchain_core.prompts import ChatPromptTemplate

from src.core.llm_factory import get_llm
from src.core.log import get_logger
from src.core.messages import message_text
from src.core.report_text import clean_math
from src.state.state import ResearchState

log = get_logger(__name__)

_PROMPT = ChatPromptTemplate.from_messages([
    ("system",
     "You are an expert editor. Take the draft report and format it as clear, readable Markdown.\n"
     "REQUIREMENTS:\n"
     "- Start with an 'Executive Summary' section.\n"
     "- Use H2 (##) and H3 (###) headings.\n"
     "- Bold key terms, companies and metrics.\n"
     "- Write numbers and units as plain text (e.g. 250-800 Wh/kg, 9x, ~30%). "
     "Never use LaTeX or $...$ math notation: the page does not render it.\n"
     "- Do NOT change the factual meaning, add facts, or remove caveats. Change formatting only."),
    ("human", "Draft Report:\n{final_report}")
])


def formatter_node(state: ResearchState) -> Dict[str, Any]:
    """The last node of every run, so the one place to normalise report text."""
    log.info("FORMATTER AGENT: applying Markdown formatting")

    final_report = state.get("final_report", "")
    if not final_report:
        log.warning("No final report to format")
        return {"final_report": ""}

    log.info(f"Report length: {len(final_report)} characters")

    try:
        result = (_PROMPT | get_llm()).invoke({"final_report": final_report})
        formatted = message_text(result)
        log.info("Formatting completed")
    except Exception as exc:
        log.warning(f"Formatting failed, returning the unformatted report: {exc}")
        formatted = final_report

    # Applied on both paths: the unformatted draft can contain LaTeX too.
    return {"final_report": clean_math(formatted)}
