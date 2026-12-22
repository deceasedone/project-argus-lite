"""Per-run, in-memory article index.

Deliberately not a database. The user's articles are relevant to exactly one
request, so the index is built at plan time, used by the researcher, and thrown
away when the run ends. Nothing accumulates, nothing goes stale, nothing needs
migrating -- which is the whole reason this shape was chosen over a persistent
report store.

Search is exact: one vectorised dot product against a matrix of a few dozen
rows. An ANN index would be slower at this size and vastly more machinery.
"""
import threading
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

import numpy as np

from src.core.config import settings
from src.rag import embeddings
from src.rag.chunking import Chunk, chunk_text
from src.rag.extract import Source


@dataclass
class Passage:
    """One retrieved chunk, with enough provenance to cite it."""
    text: str
    url: str
    title: str
    score: float


class ArticleIndex:
    """Embedded chunks of the articles a user supplied for one run."""

    def __init__(self) -> None:
        self._texts: List[str] = []
        self._urls: List[str] = []
        self._titles: List[str] = []
        self._matrix: Optional[np.ndarray] = None

    def __len__(self) -> int:
        return len(self._texts)

    @property
    def sources(self) -> List[str]:
        """Distinct article URLs held in the index, in insertion order."""
        return list(dict.fromkeys(self._urls))

    @property
    def is_searchable(self) -> bool:
        return self._matrix is not None and len(self._texts) > 0

    def add(self, sources: Sequence[Source]) -> int:
        """Chunk and embed the usable sources. Returns chunks indexed."""
        pending_text: List[str] = []
        pending_url: List[str] = []
        pending_title: List[str] = []

        # Budget shared evenly across sources. Without this, one long article
        # eats the whole embedding quota and the user's other links contribute
        # nothing -- the opposite of what they asked for.
        usable = [s for s in sources if (s.text or "").strip()]
        if not usable:
            return 0
        per_source = max(1, settings.RAG_MAX_CHUNKS // len(usable))

        for source in usable:
            chunks = chunk_text(source.text, target_words=settings.RAG_CHUNK_WORDS)
            chunks = _sample_evenly([c for c in chunks if c.text.strip()], per_source)
            source.chunks = len(chunks)
            for chunk in chunks:
                pending_text.append(chunk.text)
                pending_url.append(source.url)
                pending_title.append(source.title or source.url)

        if not pending_text:
            return 0

        vectors = embeddings.embed(pending_text, task=embeddings.TASK_DOCUMENT)
        if vectors is None:
            # Embeddings unavailable: the text is still held so callers can fall
            # back to using it verbatim rather than losing it entirely.
            self._texts.extend(pending_text)
            self._urls.extend(pending_url)
            self._titles.extend(pending_title)
            return len(pending_text)

        matrix = np.vstack([_normalise(v) for v in vectors])
        self._matrix = matrix if self._matrix is None else np.vstack([self._matrix, matrix])
        self._texts.extend(pending_text)
        self._urls.extend(pending_url)
        self._titles.extend(pending_title)
        return len(pending_text)

    def search(self, query: str, k: int = 4) -> Optional[List[Passage]]:
        """Top-k passages by cosine similarity.

        An empty list means nothing relevant was found. None means the search
        could not be done at all (embeddings unavailable), and the caller
        should fall back to all_text(). Conflating the two silently dropped the
        user's articles whenever embeddings failed after indexing.
        """
        if not self._texts:
            return []
        if not self.is_searchable:
            return None

        vectors = embeddings.embed([query], task=embeddings.TASK_QUERY)
        if not vectors:
            return None

        query_vector = _normalise(vectors[0])
        if query_vector.shape[0] != self._matrix.shape[1]:
            # EMBEDDING_DIM changed between indexing and querying.
            return None

        # Vectors are normalised on both sides, so the dot product IS cosine.
        scores = self._matrix @ query_vector
        top = np.argsort(-scores)[: max(k, 0)]
        return [
            Passage(
                text=self._texts[i],
                url=self._urls[i],
                title=self._titles[i],
                score=float(scores[i]),
            )
            for i in top
            if scores[i] >= settings.RAG_MIN_SCORE
        ]

    def all_text(self, limit_chars: int = 12000) -> str:
        """Article text, joined. The fallback when embeddings are unavailable.

        The limit is split evenly, so one long article cannot push the others
        out of the prompt.
        """
        by_url: Dict[str, List[str]] = {}
        titles: Dict[str, str] = {}
        for text, url, title in zip(self._texts, self._urls, self._titles):
            by_url.setdefault(url, []).append(text)
            titles[url] = title
        if not by_url:
            return ""

        separator = "\n\n"
        share = limit_chars // len(by_url) - len(separator)
        return separator.join(
            f"[{titles[url]}]\n{separator.join(texts)}"[: max(share, 0)]
            for url, texts in by_url.items()
        )


def _sample_evenly(chunks: List[Chunk], limit: int) -> List[Chunk]:
    """At most `limit` chunks, spread from the first to the last.

    Taking the first `limit` instead would mean the end of a long article,
    usually where its conclusions are, is never indexed.
    """
    if len(chunks) <= limit:
        return chunks
    if limit == 1:
        return chunks[:1]
    last = len(chunks) - 1
    return [chunks[i * last // (limit - 1)] for i in range(limit)]


def _normalise(vector: Sequence[float]) -> np.ndarray:
    array = np.asarray(vector, dtype=np.float32)
    norm = float(np.linalg.norm(array))
    # A zero vector would divide to NaN and poison every later dot product.
    return array if norm == 0.0 else array / norm


# --------------------------------------------------------------------------- #
# Per-run registry
# --------------------------------------------------------------------------- #
# The index cannot live in graph state: LangGraph checkpoints state, and a numpy
# matrix is not something to serialise into a checkpoint. Instead the graph
# carries only the thread_id, and the index is looked up here.

_registry: Dict[str, ArticleIndex] = {}
_lock = threading.Lock()


def put(thread_id: str, index: ArticleIndex) -> None:
    with _lock:
        _registry[thread_id] = index


def get(thread_id: Optional[str]) -> Optional[ArticleIndex]:
    if not thread_id:
        return None
    with _lock:
        return _registry.get(thread_id)


def discard(thread_id: Optional[str]) -> None:
    """Drop a run's index. Called when the run ends, however it ends."""
    if not thread_id:
        return
    with _lock:
        _registry.pop(thread_id, None)


def active_count() -> int:
    with _lock:
        return len(_registry)


def clear() -> None:
    """Test hook."""
    with _lock:
        _registry.clear()
