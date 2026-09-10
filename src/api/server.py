from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from src.api.routes import router
from src.core.llm_factory import active_models, preflight

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Check the world is as configured before serving the first request.

    Model ids get retired by providers on their own schedule. Without this the
    first symptom is a 500 on a real user's query; with it, it is a line in the
    startup log and a working fallback.
    """
    for provider, note in preflight().items():
        print(f"-> Preflight [{provider}]: {note}")
    print(f"-> Active models: {active_models()}")
    yield


def create_app() -> FastAPI:
    """Factory function to initialize and configure the FastAPI application."""
    app = FastAPI(
        title="Multi-Agent AI Engine",
        description="API for routing complex queries to specialized autonomous AI agents.",
        version="2.1.0",
        lifespan=lifespan,
    )

    # Add CORS middleware to handle cross-origin requests from the frontend
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],   # Allows any frontend (Vercel, localhost) to connect
        allow_credentials=False, # MUST BE FALSE when using "*" for origins
        allow_methods=["*"],   
        allow_headers=["*"],   
    )

    # Register our endpoints (/research and /finance)
    app.include_router(router, prefix="/api/v1")

    # A simple health check endpoint
    @app.get("/")
    def health_check():
        return {"status": "ok", "message": "Multi-Agent System is online."}

    return app

# Instantiate the app
app = create_app()