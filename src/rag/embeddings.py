"""Gemini text embeddings for article retrieval.

Local sentence-transformers is deliberately not an option: torch is well over a
gigabyte installed and would not fit in the 512MB free-tier instance this app
shares with LangGraph and three LLM SDKs.

Task types matter. Gemini embeds documents and queries into deliberately
asymmetric spaces -- RETRIEVAL_DOCUMENT for stored text, RETRIEVAL_QUERY for the
thing being matched against it. Using one type for both measurably degrades
ranking.
"""
import time
from typing import List, Optional

from src.core.config import settings
from src.core.log import get_logger

log = get_logger(__name__)

TASK_DOCUMENT = "RETRIEVAL_DOCUMENT"
TASK_QUERY = "RETRIEVAL_QUERY"

# The free tier limits TOKENS per minute, not just requests, so batch size is
# about staying under that budget rather than about the API's hard cap. 16
# chunks of ~250 words is roughly 5k tokens per call.
_BATCH_SIZE = 16

# A 429 here is a rolling per-minute window, so one short wait usually clears
# it. One retry only: a research run should not stall for a minute, and the
# caller degrades gracefully to using the article text verbatim.
_RETRY_WAIT_SECONDS = 5

_client = None
_resolved = False


def _get_client():
    global _client, _resolved
    if _resolved:
        return _client

    _resolved = True
    key = (settings.GEMINI_API_KEY or "").strip()
    if not settings.RAG_ENABLED or not key:
        return None

    try:
        from google import genai

        _client = genai.Client(api_key=key)
    except Exception as exc:
        log.warning(f"Article retrieval unavailable: {exc}")
        _client = None
    return _client


def is_available() -> bool:
    return _get_client() is not None


def embed(texts: List[str], task: str = TASK_DOCUMENT) -> Optional[List[List[float]]]:
    """Embed texts, or None if embeddings are unavailable.

    Returning None rather than raising keeps article grounding optional: the
    research pipeline must still run when it cannot be used.
    """
    client = _get_client()
    if client is None or not texts:
        return None

    from google.genai.types import EmbedContentConfig

    config = EmbedContentConfig(task_type=task, output_dimensionality=settings.EMBEDDING_DIM)

    vectors: List[List[float]] = []
    for start in range(0, len(texts), _BATCH_SIZE):
        batch = texts[start : start + _BATCH_SIZE]
        try:
            response = _embed_batch(client, batch, config)
        except Exception as exc:
            log.warning(f"Embedding failed: {str(exc)[:160]}")
            return None
        vectors.extend(response)

    return vectors if len(vectors) == len(texts) else None


def _embed_batch(client, batch: List[str], config) -> List[List[float]]:
    """One batch, with a single backoff retry on a rate-limit response."""
    try:
        response = client.models.embed_content(
            model=settings.EMBEDDING_MODEL, contents=batch, config=config
        )
        return [e.values for e in response.embeddings]
    except Exception as exc:
        if "429" not in str(exc) and "RESOURCE_EXHAUSTED" not in str(exc):
            raise
        log.warning(f"Embedding rate-limited, retrying in {_RETRY_WAIT_SECONDS}s")
        time.sleep(_RETRY_WAIT_SECONDS)
        response = client.models.embed_content(
            model=settings.EMBEDDING_MODEL, contents=batch, config=config
        )
        return [e.values for e in response.embeddings]


def reset() -> None:
    """Test hook."""
    global _client, _resolved
    _client = None
    _resolved = False
