from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from src.core.config import settings
from src.core.log import get_logger, setup_logging

# Configure logging before anything else imports a logger and starts emitting.
setup_logging(settings.LOG_LEVEL, settings.LOG_FORMAT)

from src.api.routes import router  # noqa: E402  (must follow setup_logging)
from src.core.llm_factory import active_models, preflight  # noqa: E402

log = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Check the world is as configured before serving the first request.

    Model ids get retired by providers on their own schedule. Without this the
    first symptom is a 500 on a real user's query; with it, it is a line in the
    startup log and a working fallback.
    """
    for provider, note in preflight().items():
        log.info(f"Preflight [{provider}]: {note}")
    log.info(f"Active models: {active_models()}")
    yield


def _cors_origins() -> list:
    """CORS_ORIGINS is a comma-separated list; "*" allows any origin.

    Set it to the deployed frontend's origin in production so the API cannot be
    driven from someone else's page with your quota.
    """
    raw = (settings.CORS_ORIGINS or "*").strip()
    if raw == "*":
        return ["*"]
    return [origin.strip().rstrip("/") for origin in raw.split(",") if origin.strip()]


def create_app() -> FastAPI:
    """Factory function to initialize and configure the FastAPI application."""
    app = FastAPI(
        title="Argus Lite API",
        description=(
            "Multi-agent research engine. A planner drafts a research plan, a "
            "human approves it, and the remaining agents run while progress "
            "streams back over server-sent events."
        ),
        version="2.2.0",
        lifespan=lifespan,
    )

    origins = _cors_origins()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        # Credentials are never sent, and must be off when origins is "*".
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type"],
        # The frontend reads Retry-After from 429 responses.
        expose_headers=["Retry-After"],
    )

    app.include_router(router, prefix="/api/v1")

    @app.get("/")
    def root():
        return {"status": "ok", "docs": "/docs", "health": "/api/v1/health"}

    return app


app = create_app()
