"""Web search via Tavily.

Returns the URLs it used as structured data alongside the prompt text. The old
version returned only a formatted string, so every source the agents consulted
existed solely as text inside a prompt -- which meant the app could not tell the
user where an answer came from, and any citation surviving to the final report
did so only because the LLM happened to copy it through three rewrites.
"""
from dataclasses import dataclass
from typing import List, Tuple

from src.core.config import settings


@dataclass
class WebResult:
    title: str
    url: str

    def to_dict(self) -> dict:
        return {"title": self.title, "url": self.url, "kind": "web"}


def perform_web_search(query: str, max_results: int = 3) -> Tuple[str, List[WebResult]]:
    """Search the web. Returns (text for the prompt, results for attribution).

    Never raises: a failed search degrades to an explanatory string so one bad
    step cannot take down a whole research run.
    """
    key = (settings.TAVILY_API_KEY or "").strip()
    if not key:
        return (
            f"Web search unavailable for '{query}': TAVILY_API_KEY is not configured.",
            [],
        )

    try:
        from tavily import TavilyClient

        response = TavilyClient(api_key=key).search(
            query=query,
            search_depth="advanced",  # deeper scrape than 'basic'
            max_results=max_results,
        )
    except Exception as exc:
        return f"Error performing search for '{query}': {exc}", []

    results: List[WebResult] = []
    text = f"Search Results for '{query}':\n\n"

    for item in response.get("results", []) or []:
        url = item.get("url") or ""
        title = item.get("title") or url
        content = item.get("content") or ""
        if not url:
            continue

        results.append(WebResult(title=title, url=url))
        text += f"Title: {title}\n"
        text += f"URL: {url}\n"
        text += f"Content: {content}\n"
        text += "-" * 50 + "\n"

    if not results:
        text += "(no results returned)\n"

    return text, results
