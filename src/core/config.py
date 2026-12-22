from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Optional

class Settings(BaseSettings):
    # Primary LLM provider and the model it uses.
    # Supported: "gemini", "nvidia", "openrouter", "openai".
    #
    # Groq was removed: its free tier ended. The code path is gone rather than
    # left dormant -- a provider you cannot test is a provider that rots.
    LLM_PROVIDER: str = "gemini"
    MODEL_NAME: str = "gemini-flash-lite-latest"

    # Models used when a provider is picked up as a FALLBACK rather than as the
    # primary. The primary provider always uses MODEL_NAME above.
    #
    # Gemini uses the "-latest" alias deliberately: Google repoints it as models
    # are superseded, so this link never rots. NVIDIA and OpenRouter pin ids,
    # so preflight() validates them against each provider's live catalogue at
    # startup and substitutes a working one if they have been retired.
    GEMINI_MODEL: str = "gemini-flash-lite-latest"
    NVIDIA_MODEL: str = "nvidia/nemotron-3.5-lightning-30b-a3b"
    # "openrouter/free" is an auto-router across OpenRouter's free pool rather
    # than a single model, which makes it the rot-resistant choice there.
    OPENROUTER_MODEL: str = "openrouter/free"
    OPENAI_MODEL: str = "gpt-4o-mini"

    # NVIDIA NIM and OpenRouter both speak the OpenAI wire format, so they run
    # through ChatOpenAI with a different base_url -- no extra dependency.
    NVIDIA_BASE_URL: str = "https://integrate.api.nvidia.com/v1"
    OPENROUTER_BASE_URL: str = "https://openrouter.ai/api/v1"

    # Optional OpenRouter attribution headers. Harmless if left blank.
    OPENROUTER_SITE_URL: Optional[str] = None
    OPENROUTER_APP_NAME: Optional[str] = "Project Argus Lite"

    # API Keys
    GEMINI_API_KEY: Optional[str] = None
    NVIDIA_API_KEY: Optional[str] = None
    OPENROUTER_API_KEY: Optional[str] = None
    OPENAI_API_KEY: Optional[str] = None
    TAVILY_API_KEY: Optional[str] = None

    # Cap on planner -> researcher -> reviewer loops. Shared by BOTH engines so
    # neither can spin until LangGraph's recursion limit trips.
    MAX_REVISIONS: int = 2

    # Most steps kept from a plan the Planner writes. The prompt asks for 3 to 5,
    # but a prompt is a request, not a guarantee, and plans written during a
    # revision round run without a human approving them.
    MAX_PLAN_STEPS: int = 5

    # Most steps /run accepts. Higher than the above because a user may add
    # steps of their own, and a finance plan has one step per ticker.
    MAX_APPROVED_STEPS: int = 12

    # Plan steps the Researcher works on at once. Each step is a web search plus
    # an LLM call, so running them concurrently cuts that node's wall-clock time
    # roughly by this factor. Kept low because every provider here is on a free
    # tier with a requests-per-minute cap; 1 restores sequential behaviour.
    RESEARCH_CONCURRENCY: int = 3

    # How long an approved-but-not-yet-run plan is kept. A plan holds a graph
    # checkpoint and possibly an embedded article index; one abandoned in a
    # closed tab would otherwise stay in memory until the process restarts.
    PLAN_SESSION_TTL_SECONDS: int = 1800

    # --- Operations -------------------------------------------------------- #
    LOG_LEVEL: str = "INFO"
    # "text" for local development, "json" for a log aggregator.
    LOG_FORMAT: str = "text"

    # Comma-separated origins allowed to call the API, or "*". In production set
    # this to the deployed frontend, e.g. https://argus-lite.vercel.app
    CORS_ORIGINS: str = "*"

    # Per-client limits on starting new runs. The API is public and every run
    # spends free-tier quota, so one visitor must not be able to drain it.
    # 0 disables a window.
    RATE_LIMIT_PER_MINUTE: int = 3
    RATE_LIMIT_PER_HOUR: int = 20

    # --- Article grounding (RAG over user-supplied URLs) ------------------- #
    # The user pastes article links alongside their query. Those pages are
    # fetched, chunked and embedded into a PER-RUN in-memory index, retrieved
    # into the Researcher's prompt, then discarded when the run ends.
    #
    # Per-run on purpose: a research engine's value is live information, so a
    # persistent corpus would go stale and start contradicting the product.
    RAG_ENABLED: bool = True
    RAG_MAX_SOURCES: int = 5
    RAG_CHUNK_WORDS: int = 250
    # Hard ceiling on chunks embedded per run. One Wikipedia article alone
    # produced 58 chunks in testing, and Gemini's free embedding tier limits
    # TOKENS per minute -- enough to 429 on a single large article. Sources are
    # sampled evenly so every article is represented rather than the first one
    # consuming the whole budget.
    RAG_MAX_CHUNKS: int = 24
    # Passages injected per research step. Higher means more grounding and a
    # bigger prompt; 4 x 250 words is a comfortable budget alongside search hits.
    RAG_TOP_K: int = 4
    # Cosine floor for a passage to be worth injecting. Gemini similarity is
    # compressed and high, so this rejects only clearly-unrelated chunks.
    RAG_MIN_SCORE: float = 0.55
    # "basic" is faster and cheaper; "advanced" digs harder on awkward pages.
    RAG_EXTRACT_DEPTH: str = "basic"

    EMBEDDING_MODEL: str = "gemini-embedding-001"
    # 768 rather than the model's native 3072: an eighth of the storage and
    # matmul cost, and the index re-normalises truncated vectors (Gemini only
    # normalises at full dimensionality).
    EMBEDDING_DIM: int = 768

    # Load from the .env file. `extra="ignore"` so an unrecognised key in .env
    # (or in a hosting dashboard) doesn't crash startup.
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

# Instantiate the settings object so it can be imported across the app
settings = Settings()
