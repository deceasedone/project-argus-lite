from typing import Dict, Any
from langchain_core.prompts import ChatPromptTemplate
from src.core.llm_factory import get_llm
from src.core.messages import message_text
from src.state.state import ResearchState

def fact_checker_node(state: ResearchState) -> Dict[str, Any]:
    print("--- FACT CHECKER AGENT: Verifying Raw Data ---")
    
    research_data = state.get("research_data",[])
    
    # If no data yet, just pass
    if not research_data:
        print("-> No research data to fact-check")
        return {"verified_facts": ""}

    llm = get_llm()
    raw = "\n\n".join(research_data)
    print(f"-> Fact-checking {len(research_data)} research items ({len(raw)} chars)")
    
    prompt = ChatPromptTemplate.from_messages([
        ("system", "You are a strict Fact-Checker. Read the raw research data. "
                   "Remove any fluff, opinions, or irrelevant web-scraping artifacts. "
                   "Output ONLY a clean, consolidated list of verified facts, statistics, and highly relevant points."),
        ("human", "Raw Research:\n{raw}")
    ])
    
    try:
        result = (prompt | llm).invoke({"raw": raw})
        checked_content = message_text(result)
        print(f"-> Fact-checking completed ({len(checked_content)} chars)")
        
        # Written to `verified_facts`, NOT `research_data`. The latter has an
        # operator.add reducer, so returning it here would append the cleaned
        # text to the messy text rather than replacing it - which is exactly
        # the bug this split fixes.
        return {"verified_facts": checked_content}
    except Exception as e:
        print(f"-> ERROR during fact-checking: {e}")
        print(f"-> Downstream nodes will fall back to the raw research data")
        return {"verified_facts": ""}
