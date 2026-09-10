"""Verify every configured LLM provider actually works, before users find out.

The test suite stubs all model calls by design, so nothing in it talks to a
real provider. That leaves two failure modes it can never catch:

  * a model id retired out from under you (the app 500s on the first query)
  * a provider whose structured-output path fails only for some prompts

This script exercises both against the real APIs, using the actual planner
prompt and schema, and prints which structured-output method works per
provider. Run it after adding a key, changing a model, or when the deployed app
starts failing.

    python -m scripts.check_providers
    python -m scripts.check_providers --provider openrouter
"""
import argparse
import sys
from typing import Optional

from src.agents.planner import ResearchPlan
from src.core import llm_factory
from src.core.config import settings

# The real planner prompt. Using a toy prompt here would hide exactly the
# prompt-dependent tool-calling failures this script exists to find.
from langchain_core.prompts import ChatPromptTemplate

PROMPT = ChatPromptTemplate.from_messages([
    ("system", "You are an expert Research Director. Your goal is to take a complex user "
               "query and break it down into a list of 3 to 5 highly targeted, actionable "
               "search queries. These queries will be handed to a Web Researcher Agent."),
    ("human", "User Query: {query}"),
])

QUERY = "solid state battery breakthroughs"

# Tried in order; the first that works is what you should put in
# _STRUCTURED_METHOD for that provider.
METHODS = (None, "json_schema", "json_mode", "function_calling")

OK = "  OK  "
BAD = " FAIL "


def _text(message) -> str:
    """Newer models return content as a list of blocks rather than a string."""
    content = getattr(message, "content", message)
    if isinstance(content, list):
        parts = [b.get("text", "") if isinstance(b, dict) else str(b) for b in content]
        content = " ".join(p for p in parts if p)
    return str(content).strip().replace("\n", " ")[:60]


def check(provider: str) -> bool:
    model_id = llm_factory._model_for(provider)
    print(f"\n{provider}  ({model_id})")

    llm = llm_factory._build(provider)
    if llm is None:
        print(f"  {BAD} no API key configured, or client failed to construct")
        return False

    try:
        reply = llm.invoke("Reply with the single word OK.")
        print(f"  {OK} plain call        -> {_text(reply)!r}")
    except Exception as exc:
        print(f"  {BAD} plain call        -> {type(exc).__name__}: {str(exc)[:150]}")
        return False

    working: Optional[str] = None
    for method in METHODS:
        label = method or "default (tool calling)"
        try:
            bound = llm.with_structured_output(ResearchPlan, method=method) if method \
                else llm.with_structured_output(ResearchPlan)
            result = (PROMPT | bound).invoke({"query": QUERY})
            steps = getattr(result, "steps", None)
            if not steps:
                print(f"  {BAD} {label:<22} -> returned no steps")
                continue
            print(f"  {OK} {label:<22} -> {len(steps)} steps, e.g. {steps[0][:52]!r}")
            if working is None:
                working = method or "None"
        except Exception as exc:
            print(f"  {BAD} {label:<22} -> {type(exc).__name__}: {str(exc)[:110]}")

    if working is None:
        print(f"  !! No structured-output method works. This provider cannot run "
              f"the planner or reviewer.")
        return False

    current = llm_factory._STRUCTURED_METHOD.get(provider)
    current_label = current or "None"
    if current_label != working:
        print(f"  !! _STRUCTURED_METHOD['{provider}'] is {current_label!r} but "
              f"{working!r} is the first that works. Update llm_factory.py.")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Check LLM providers end to end.")
    parser.add_argument("--provider", help="Check only this provider.")
    parser.add_argument("--skip-preflight", action="store_true",
                        help="Do not resolve retired model ids first.")
    args = parser.parse_args()

    if not args.skip_preflight:
        print("Preflight:")
        for provider, note in llm_factory.preflight().items():
            print(f"  {provider}: {note}")

    providers = [args.provider] if args.provider else list(llm_factory._KNOWN_PROVIDERS)
    configured = [p for p in providers if llm_factory._key_for(p)]

    if not configured:
        print("\nNo providers have an API key configured. Add one to .env.")
        return 1

    print(f"\nPrimary provider: {settings.LLM_PROVIDER}")
    results = {provider: check(provider) for provider in configured}

    print("\n" + "-" * 62)
    healthy = [p for p, ok in results.items() if ok]
    for provider, ok in results.items():
        print(f"  {'ok  ' if ok else 'FAIL'}  {provider}")

    if not healthy:
        print("\nNothing works. The app cannot serve a request in this state.")
        return 1
    if len(healthy) == 1:
        print(f"\nOnly '{healthy[0]}' works -- failover has nowhere to fall. "
              f"Add a second provider key.")
    else:
        print(f"\n{len(healthy)} providers healthy; failover has somewhere to go.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
