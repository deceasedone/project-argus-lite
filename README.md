
# 👁️ Project Argus Lite

## 📖 Overview
**Project Argus Lite** is a multi-agent AI system that plans, executes, and synthesizes complex research and financial analysis.

Instead of relying on unpredictable AI loops, Argus uses **State-Machine orchestration (LangGraph)** to deterministically route tasks between specialized AI personas (Planner, Researcher, Fact-Checker, Reviewer, Formatter). The graph pauses after planning so a **human approves or edits the plan** before any tokens are spent, then streams each agent's progress back to the browser over SSE. The backend is a containerized **FastAPI** service; the frontend is **Next.js**.

## 🏗️ Architecture & Tech Stack
* **Orchestration:** LangGraph (stateful, cyclic agent routing, checkpointed)
* **Backend API:** FastAPI (application factory, Pydantic validation, SSE streaming)
* **LLM Layer:** Gemini / NVIDIA NIM / OpenRouter / OpenAI, with **automatic cross-provider failover**
* **Data Tools:** Tavily Search API (web), `yfinance` (market data)
* **Frontend:** Next.js 14 + Tailwind
* **Infrastructure:** Docker

## ✨ Features
1. **General Research Engine:** agents decompose a query, search the web, consolidate findings, and compile a Markdown report.
2. **Financial Analyst Engine:** agents extract tickers, fetch live market data and news, and write an investment recommendation.
3. **Human-in-the-loop planning:** the graph halts after the Planner (`interrupt_after`). The proposed search queries (or tickers) are returned to the UI, where they can be edited, removed, or added to. Nothing is researched until the plan is approved.
4. **Live agent trace:** `POST /run` streams a Server-Sent Event per node, so the UI shows real pipeline position instead of a spinner.
5. **Fail-safe routing:** the Reviewer evaluates quality and can send the graph back to the Planner. **Both** engines cap this at `MAX_REVISIONS` and then force a report.
6. **Article grounding (RAG):** paste up to five article URLs with your query. They are fetched via Tavily, chunked, embedded, and the passages relevant to each research step are retrieved into the Researcher's prompt and cited. The index is **per-run and in memory** — built at plan time, discarded when the run ends. A live-web research engine should not answer from a stale private corpus, so nothing persists between queries.
7. **Provider failover + startup preflight:** every provider with a key is chained via `.with_fallbacks()`. On startup, `preflight()` checks the configured model against the provider's live catalogue and substitutes a working one if it has been retired — failover only saves you while at least one link is alive, and model ids rot on the provider's schedule, not yours.

## 🚀 Quick Start (Local Development)

**1. Configure environment variables**
```bash
git clone https://github.com/deceasedone/project-argus-lite.git
cd project-argus-lite
cp .env.example .env
```
Add your keys to `.env`. Configure **at least two** providers so failover has somewhere to fall — Gemini, NVIDIA NIM and OpenRouter all have free tiers, and `.env.example` lists verified free model ids for each.

Then confirm they actually work:
```bash
python -m scripts.check_providers
```

**2. Run the backend** — either natively:
```bash
pip install -r requirements.txt && python main.py
```
or in Docker:
```bash
docker compose up --build
```

**3. Run the frontend**
```bash
cd ui/argus-lite-ui && npm install && npm run dev
```

**4. Access**
* **Frontend UI:** `http://localhost:3000`
* **Swagger docs:** `http://localhost:8000/docs`
* **Health / provider chain:** `http://localhost:8000/api/v1/health`

## 🧪 Tests
Every node is stubbed, so the suite runs offline and consumes no API quota:
```bash
pytest -q
```

## 🔌 API
| Method | Path | Purpose |
| --- | --- | --- |
| `GET`  | `/api/v1/health`   | Provider chain, **active vs configured model**, search availability |
| `POST` | `/api/v1/plan`     | Fetch any `source_urls`, run the Planner only; returns `thread_id`, plan and per-URL source status |
| `POST` | `/api/v1/run`      | Resume the paused run with an approved plan; streams SSE |
| `POST` | `/api/v1/research` | One-shot research run (blocking, no streaming) |
| `POST` | `/api/v1/finance`  | One-shot financial analysis (blocking, no streaming) |

## 🧠 Why this Architecture?
The LangGraph state schema and routing logic are agnostic to the task: `finance_graph.py` reuses the research graph's router, fact-checker, and formatter verbatim, swapping only the planner, researcher, and reviewer. Adding a capability means writing new tools and prompts, not touching the orchestration.

### Model rot is the default failure mode

A pinned model id is a dated bomb. This app has already been taken down once by two providers retiring their pinned ids in the same window, which left `.with_fallbacks()` correctly trying both links and finding both dead.

Two defences, both in `llm_factory.py`:

* **Prefer aliases.** `GEMINI_MODEL` defaults to `gemini-flash-lite-latest` and `OPENROUTER_MODEL` to `openrouter/free` — both are repointed by their providers rather than retired.
* **`preflight()` at startup** reads each pinned provider's live `/models` catalogue and substitutes a working id if the configured one is gone, logging loudly. NVIDIA needs this; Gemini does not.

Structured output is also not portable across providers — some are unreliable at forced tool calling in a way that depends on the *prompt*, so it passes in testing and fails in production. `_STRUCTURED_METHOD` records the working method per provider, and `scripts/check_providers.py` verifies it against the real planner prompt.

### `AIMessage.content` is not a string

Current models (Gemini included) return `content` as a list of typed blocks, not text:

```python
[{'type': 'text', 'text': 'hello world', 'extras': {...}}]
```

The old idiom `result.content if hasattr(result, "content") else str(result)` hands that list straight to code expecting text. It fails late and confusingly — a log line reading "completed (1 chars)" for a page of output, a raw Python repr interpolated into the next agent's prompt, and finally `AttributeError: 'list' object has no attribute 'strip'` several nodes downstream. `src/core/messages.py:message_text()` is the single place that flattens it; use it anywhere a model response becomes text.

### Article grounding is per-run on purpose

The obvious thing to build is a persistent store of everything the agents have produced, with a semantic cache over past queries. That was built, measured, and removed. Two reasons: on a diverse query stream the cache almost never hits, so every request pays an embedding call for nothing — and more fundamentally, a *live web research* engine that answers from a weeks-old cached report is not slow, it is wrong.

What survived is retrieval where it genuinely helps: over sources the user chose, for the question they are asking now. The index is a numpy matrix of a few dozen rows held in a thread-keyed registry, released in a `finally` block on every exit path. No database, no migrations, no staleness.

Two more details worth calling out:
* `research_data` uses an `operator.add` reducer so revision loops **accumulate** research. The Fact-Checker therefore writes to a separate `verified_facts` channel — a node cannot overwrite a reduced channel, only append to it.
* The interactive graphs are compiled with a checkpointer, which is what makes pausing for human approval and resuming in a second HTTP request possible. `MemorySaver` keeps threads in process memory; swap in `SqliteSaver` if they need to survive restarts.
