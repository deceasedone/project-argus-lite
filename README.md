
# 👁️ Project Argus Lite

[![CI](https://github.com/deceasedone/project-argus-lite/actions/workflows/ci.yml/badge.svg)](https://github.com/deceasedone/project-argus-lite/actions/workflows/ci.yml)

## 📖 Overview
**Project Argus Lite** is a multi-agent AI system that plans, executes, and synthesizes research and financial analysis.

Instead of relying on unpredictable AI loops, Argus uses **state-machine orchestration (LangGraph)** to route work deterministically between specialised agents — Planner, Researcher, Fact-Checker, Reviewer, Formatter. The graph pauses after planning so a **human approves or edits the plan** before the expensive research steps run, then streams each agent's progress to the browser over SSE. The backend is a containerised **FastAPI** service; the frontend is **Next.js**.

## 🏗️ Architecture & Tech Stack
* **Orchestration:** LangGraph (stateful, cyclic agent routing, checkpointed)
* **Backend API:** FastAPI (application factory, Pydantic validation, SSE streaming)
* **LLM Layer:** Gemini / NVIDIA NIM / OpenRouter / OpenAI, with **automatic cross-provider failover**
* **Data Tools:** Tavily (web search and page extraction), `yfinance` (market data)
* **Frontend:** Next.js 15 + Tailwind
* **Infrastructure:** Docker, GitHub Actions CI

## ✨ Features
1. **General Research Engine:** agents decompose a query, search the web, consolidate findings, and write a Markdown report.
2. **Financial Analyst Engine:** agents extract tickers, fetch live market data and news, and write an investment analysis.
3. **Human-in-the-loop planning:** the graph halts after the Planner (`interrupt_after`). The proposed searches (or tickers) come back to the UI, where they can be edited, removed or added to. Nothing is researched until the plan is approved.
4. **Live agent trace:** `POST /run` streams a Server-Sent Event per node with how long it took, so the UI shows real pipeline progress instead of a spinner.
5. **Concurrent research:** plan steps are independent, so the Researcher works on up to `RESEARCH_CONCURRENCY` of them at once. One failed step costs one section of the report, not the run.
6. **Fail-safe routing:** the Reviewer can send the graph back to the Planner. Both engines cap this at `MAX_REVISIONS` and then force a report.
7. **Article grounding (RAG):** paste up to five article URLs with your query. They are fetched, chunked and embedded, and the passages relevant to each research step are retrieved into the Researcher's prompt. The index is **per-run and in memory** and discarded when the run ends.
8. **Source attribution:** every page the agents consulted is tracked as it is used and listed under the report, rather than trusting citations to survive the reviewer and formatter rewrites.
9. **Cancellation:** cancelling (or closing the tab) stops the Researcher starting further steps, so an abandoned run stops spending quota.
10. **Provider failover + startup preflight:** providers are chained with `.with_fallbacks()`, and `preflight()` swaps in a working model at startup if a configured one has been retired.
11. **Reports you can keep:** copy or download any report as Markdown; reports are saved to your browser's history, and an example report is available without running anything.

## 🚀 Quick Start (Local Development)

**1. Configure environment variables**
```bash
git clone https://github.com/deceasedone/project-argus-lite.git
cd project-argus-lite
cp .env.example .env
```
Add your keys to `.env`. Configure **at least two** LLM providers so failover has somewhere to fall — Gemini, NVIDIA NIM and OpenRouter all have free tiers, and `.env.example` lists verified free model ids for each.

Then confirm they work against the real planner prompt:
```bash
python -m scripts.check_providers
```

**2. Run the backend** — natively:
```bash
pip install -r requirements.txt
RELOAD=1 python main.py   # RELOAD=1 restarts on code changes
```
or in Docker:
```bash
docker compose up --build
```

**3. Run the frontend**
```bash
cd ui/argus-lite-ui && npm install && npm run dev
```

**4. Open**
* **Frontend:** `http://localhost:3000`
* **Swagger docs:** `http://localhost:8000/docs`
* **Health:** `http://localhost:8000/api/v1/health`

## 🧪 Tests
Every model, search and embedding call is stubbed, so the suite runs offline and spends no API quota:
```bash
pip install -r requirements-dev.txt
pytest -q
```
Python dependencies are pinned in `requirements.txt`, which is generated from `requirements.in` (the command is at the top of that file).

CI runs the backend tests, the frontend typecheck, lint and production build, and a Docker image build on every push.

What the stubbed suite cannot catch — a retired model id, a provider whose structured output fails only for some prompts — is what `scripts/check_providers.py` and the startup preflight are for.

## 🔌 API
| Method | Path | Purpose |
| --- | --- | --- |
| `GET`  | `/api/v1/health`   | Provider chain, active vs configured model, limits, live session count |
| `POST` | `/api/v1/plan`     | Fetch any `source_urls`, run the Planner only; returns `thread_id`, plan and per-URL source status. Rate-limited. |
| `POST` | `/api/v1/run`      | Resume the paused run with an approved plan; streams SSE |
| `POST` | `/api/v1/cancel`   | Stop a run, or release a plan that won't be run |
| `POST` | `/api/v1/research` | One-shot research run (blocking, no streaming). Rate-limited. |
| `POST` | `/api/v1/finance`  | One-shot financial analysis (blocking, no streaming). Rate-limited. |

## ☁️ Deployment
The API and the frontend deploy separately.

**API (Render, or anything that runs a Docker image):** the image's `CMD` runs `python main.py`, which reads the platform's `$PORT`. Set the keys from `.env.example`, plus:

| Variable | Why |
| --- | --- |
| `CORS_ORIGINS` | The deployed frontend's origin, e.g. `https://argus-lite.vercel.app`. Defaults to `*`. |
| `LOG_FORMAT` | `json` for structured logs in a log viewer. |

**Frontend (Vercel):** set `NEXT_PUBLIC_API_URL` to the API's URL. Without it the build falls back to `http://localhost:8000` and the deployed UI cannot reach the API.

A free instance sleeps when idle and takes up to a minute to wake. The UI checks `/health` on load and tells the visitor the server is starting, rather than appearing broken.

**Example reports** on the idle screen are produced by real runs and checked in:
```bash
python -m scripts.make_example_reports            # both engines
python -m scripts.make_example_reports --engine finance
```

## 🛠️ Operations
* **Rate limiting.** `/plan` and the one-shot endpoints allow `RATE_LIMIT_PER_MINUTE` / `RATE_LIMIT_PER_HOUR` runs per client (sliding window, keyed on the first `X-Forwarded-For` hop). The check runs *after* request validation, so a malformed request does not use up a slot.
* **Session lifecycle.** A plan holds a graph checkpoint and possibly an article index. Both are released when the run completes, fails or is cancelled; plans that are never run expire after `PLAN_SESSION_TTL_SECONDS`.
* **Logging.** Every line carries the run's id, including lines from LangGraph's executor threads and the Researcher's thread pool, so concurrent runs can be told apart. `LOG_FORMAT=json` emits one JSON object per line.

## 🧠 Why this Architecture?
The LangGraph state schema and routing logic are agnostic to the task: `finance_graph.py` reuses the research graph's router, fact-checker and formatter verbatim, swapping only the planner, researcher and reviewer. Adding a capability means writing new tools and prompts, not touching the orchestration.

### Model rot is the default failure mode
A pinned model id is a dated bomb. This app has already been taken down once by two providers retiring their pinned ids in the same window, which left `.with_fallbacks()` correctly trying both links and finding both dead.

Two defences, both in `llm_factory.py`:
* **Prefer aliases.** `GEMINI_MODEL` defaults to `gemini-flash-lite-latest` and `OPENROUTER_MODEL` to `openrouter/free` — both are repointed by their providers rather than retired.
* **`preflight()` at startup** reads each pinned provider's live `/models` catalogue and substitutes a working id if the configured one is gone, logging loudly.

Structured output is also not portable across providers — some are unreliable at forced tool calling in a way that depends on the *prompt*, so it passes in testing and fails in production. `_STRUCTURED_METHOD` records the working method per provider, and `scripts/check_providers.py` verifies it against the real planner prompt.

### `AIMessage.content` is not a string
Current models (Gemini included) return `content` as a list of typed blocks, not text:

```python
[{'type': 'text', 'text': 'hello world', 'extras': {...}}]
```

The old idiom `result.content if hasattr(result, "content") else str(result)` hands that list straight to code expecting text. It fails late and confusingly — a log line reading "completed (1 chars)" for a page of output, a raw Python repr interpolated into the next agent's prompt, and finally `AttributeError: 'list' object has no attribute 'strip'` several nodes downstream. `src/core/messages.py:message_text()` is the single place that flattens it.

### Reports say what they don't know
With its news feed down, the finance analyst once wrote ~4,900 characters of confident analysis from ~500 characters of verified data. Every report-writing prompt now carries the same grounding rules — use only facts present in the data, say plainly when something was unavailable — and the formatter converts any LaTeX the model emits (`$9\times$`) to plain text, since the page does not render math.

### Article grounding is per-run on purpose
The obvious thing to build is a persistent store of everything the agents have produced, with a semantic cache over past queries. That was built, measured and removed. On a diverse query stream the cache almost never hits, so every request pays an embedding call for nothing — and a *live web research* engine that answers from a weeks-old cached report is not slow, it is wrong.

What survived is retrieval where it genuinely helps: over sources the user chose, for the question they are asking now. The index is a numpy matrix of a few dozen rows held in a thread-keyed registry. No database, no migrations, no staleness.

Two more details worth calling out:
* `research_data` uses an `operator.add` reducer so revision loops **accumulate** research. The Fact-Checker therefore writes to a separate `verified_facts` channel — a node cannot overwrite a reduced channel, only append to it.
* The interactive graphs are compiled with a checkpointer (`src/workflows/checkpointer.py`), which is what makes pausing for approval and resuming in a second HTTP request possible. `MemorySaver` keeps threads in process memory; swap in `SqliteSaver` or `PostgresSaver` to survive restarts or run more than one worker.

## 📁 Layout
```
src/
  agents/      planner, researcher, fact_checker, reviewer, formatter, finance_agents
  api/         FastAPI app, routes, rate limiting
  core/        config, LLM factory + preflight, logging, run lifecycle, text helpers
  rag/         article extraction, chunking, embeddings, per-run index
  state/       graph state schema
  tools/       web search, market data
  workflows/   research and finance graphs, checkpointer
scripts/       check_providers, make_example_reports
tests/         offline test suite
ui/argus-lite-ui/   Next.js frontend
```
