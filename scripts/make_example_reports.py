"""Generate the example reports shown on the idle screen.

Someone opening the demo link should be able to see what Argus produces
without waiting minutes for a run or spending the demo's free-tier quota. This
runs each engine once for real, end to end, and writes the reports -- with
their sources, timing and date -- to the frontend, where they are clearly
labelled as examples.

Spends real API quota: roughly a dozen LLM calls and a handful of web searches
per engine.

    python -m scripts.make_example_reports
    python -m scripts.make_example_reports --engine finance
"""
import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from src.core.config import settings
from src.core.llm_factory import preflight
from src.core.log import get_logger, run_context, setup_logging
from src.state.state import initial_state, unique_sources

OUTPUT = Path("ui/argus-lite-ui/lib/example-reports.json")

# Evergreen, answerable questions: an example that cites "this week's news"
# reads as stale a month later, and one the web cannot answer shows the
# reviewer looping rather than the system working.
QUERIES = {
    "research": "How do solid-state batteries differ from lithium-ion batteries?",
    "finance": "Compare NVDA and AMD: recent performance, valuation and outlook.",
}

log = get_logger("make_example_reports")


def run(engine: str, query: str) -> dict:
    if engine == "research":
        from src.workflows.research_graph import research_graph_app as graph
    else:
        from src.workflows.finance_graph import finance_graph_app as graph

    with run_context(f"ex-{engine[:3]}"):
        log.info(f"Running {engine}: {query}")
        started = time.monotonic()
        final = graph.invoke(initial_state(query))
        duration_ms = int((time.monotonic() - started) * 1000)

    report = (final.get("final_report") or "").strip()
    if not report:
        raise RuntimeError(f"{engine} produced no report")

    return {
        "engine": engine,
        "query": query,
        "final_report": report,
        "iterations": final.get("revision_count", 0),
        "sources": unique_sources(final),
        "duration_ms": duration_ms,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "origin": "example",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--engine", choices=sorted(QUERIES), help="Regenerate only this engine.")
    args = parser.parse_args()

    setup_logging(settings.LOG_LEVEL, settings.LOG_FORMAT)
    preflight()

    existing = json.loads(OUTPUT.read_text(encoding="utf-8")) if OUTPUT.exists() else {}
    engines = [args.engine] if args.engine else list(QUERIES)

    for engine in engines:
        example = run(engine, QUERIES[engine])
        existing[engine] = example
        log.info(f"{engine}: {len(example['final_report'])} chars, "
                 f"{len(example['sources'])} sources, {example['duration_ms'] / 1000:.0f}s")

    OUTPUT.write_text(json.dumps(existing, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    log.info(f"Wrote {OUTPUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
