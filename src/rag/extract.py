"""Fetch and extract the readable text of user-supplied article URLs.

Uses Tavily's extract endpoint rather than a scraping stack of our own: the
Tavily key is already configured for search, it handles the boilerplate
stripping, and it avoids adding a JS-rendering dependency to a 512MB instance.

Every URL gets an individual outcome. A paywalled or 403-ing link must not fail
the whole run -- the user finds out which of their sources worked, and research
proceeds with the rest.
"""
from dataclasses import dataclass, field
from typing import List, Optional
from urllib.parse import urlparse

from src.core.config import settings


@dataclass
class Source:
    """One user-supplied article and what became of it."""
    url: str
    ok: bool
    text: str = ""
    title: str = ""
    error: str = ""
    chunks: int = 0

    @property
    def chars(self) -> int:
        return len(self.text)

    def to_dict(self) -> dict:
        return {
            "url": self.url,
            "ok": self.ok,
            "title": self.title,
            "chars": self.chars,
            "chunks": self.chunks,
            "error": self.error,
        }


@dataclass
class ExtractionResult:
    sources: List[Source] = field(default_factory=list)

    @property
    def usable(self) -> List[Source]:
        return [s for s in self.sources if s.ok and s.text.strip()]

    def to_list(self) -> List[dict]:
        return [s.to_dict() for s in self.sources]


def normalise_url(raw: str) -> Optional[str]:
    """Accept what a person actually pastes; reject what we cannot fetch."""
    candidate = (raw or "").strip()
    if not candidate:
        return None

    # People paste "example.com/article" as often as a full URL.
    if not candidate.startswith(("http://", "https://")):
        candidate = "https://" + candidate

    parsed = urlparse(candidate)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    # A bare hostname with no dot is a typo, not a site.
    if "." not in parsed.netloc:
        return None
    return candidate


def extract_sources(urls: List[str]) -> ExtractionResult:
    """Fetch each URL and return per-URL outcomes, never raising."""
    result = ExtractionResult()

    cleaned: List[str] = []
    for raw in urls[: settings.RAG_MAX_SOURCES]:
        url = normalise_url(raw)
        if url is None:
            result.sources.append(
                Source(url=raw.strip()[:200], ok=False, error="Not a valid URL")
            )
            continue
        if url in cleaned:
            continue  # silently drop duplicates
        cleaned.append(url)

    if not cleaned:
        return result

    key = (settings.TAVILY_API_KEY or "").strip()
    if not key:
        for url in cleaned:
            result.sources.append(
                Source(url=url, ok=False, error="TAVILY_API_KEY is not configured")
            )
        return result

    try:
        from tavily import TavilyClient

        response = TavilyClient(api_key=key).extract(
            urls=cleaned,
            format="markdown",
            extract_depth=settings.RAG_EXTRACT_DEPTH,
        )
    except Exception as exc:
        # A total extraction failure still yields per-URL rows, so the UI can
        # explain itself rather than showing an empty list.
        for url in cleaned:
            result.sources.append(Source(url=url, ok=False, error=str(exc)[:160]))
        return result

    succeeded = {}
    for item in response.get("results", []) or []:
        succeeded[item.get("url")] = item

    failed = {}
    for item in response.get("failed_results", []) or []:
        failed[item.get("url")] = item

    for url in cleaned:
        item = succeeded.get(url)
        if item:
            text = (item.get("raw_content") or "").strip()
            if text:
                result.sources.append(
                    Source(url=url, ok=True, text=text, title=item.get("title") or url)
                )
            else:
                result.sources.append(
                    Source(url=url, ok=False, error="No readable text found on the page")
                )
            continue

        problem = failed.get(url) or {}
        result.sources.append(
            Source(
                url=url,
                ok=False,
                error=str(problem.get("error") or "Could not fetch this page")[:160],
            )
        )

    return result
