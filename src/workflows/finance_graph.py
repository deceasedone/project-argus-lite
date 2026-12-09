from typing import List, Optional

from langgraph.graph import StateGraph, END
from src.state.state import ResearchState
from src.workflows.research_graph import route_after_reviewer # Reusing our router!
from src.agents.finance_agents import finance_planner_node, finance_researcher_node, finance_reviewer_node
from src.agents.fact_checker import fact_checker_node
from src.agents.formatter import formatter_node
from src.workflows.checkpointer import CHECKPOINTER

def build_finance_graph(checkpointer=None, interrupt_after: Optional[List[str]] = None):
    workflow = StateGraph(ResearchState)
    
    # Add all 5 nodes (Reusing the general Fact Checker and Formatter!)
    workflow.add_node("planner", finance_planner_node)
    workflow.add_node("researcher", finance_researcher_node)
    workflow.add_node("fact_checker", fact_checker_node)
    workflow.add_node("reviewer", finance_reviewer_node)
    workflow.add_node("formatter", formatter_node)
    
    workflow.set_entry_point("planner")
    workflow.add_edge("planner", "researcher")
    workflow.add_edge("researcher", "fact_checker")
    workflow.add_edge("fact_checker", "reviewer")
    
    workflow.add_conditional_edges(
        "reviewer",
        route_after_reviewer, # Reusing the exact same routing logic!
        {
            "formatter": "formatter",
            "planner": "planner"
        }
    )
    
    workflow.add_edge("formatter", END)
    
    return workflow.compile(checkpointer=checkpointer, interrupt_after=interrupt_after or [])

finance_graph_app = build_finance_graph()

# Interactive variant: here the "plan" is the list of tickers, so approval lets
# the user correct a bad ticker extraction before any market data is fetched.
finance_graph_interactive = build_finance_graph(
    checkpointer=CHECKPOINTER,
    interrupt_after=["planner"],
)
