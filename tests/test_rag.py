"""Article grounding: extraction, indexing, retrieval, and the per-run lifecycle.

A deterministic fake embedder stands in for Gemini, so the whole suite runs
offline and spends no quota. It is a hashing bag-of-words model: identical text
gives identical vectors and shared vocabulary lands nearby -- enough to exercise
ranking and thresholds without pretending to be a real semantic model.
"""

import hashlib
import math

import pytest

from src.core.config import settings
from src.rag import embeddings
from src.rag import index as article_index
from src.rag.chunking import chunk_text
from src.rag.extract import Source, extract_sources, normalise_url
from src.rag.index import ArticleIndex
from src.tools.search_tools import WebResult

DIM = 64


def fake_embed(texts, task=embeddings.TASK_DOCUMENT):
    vectors = []
    for text in texts:
        vector = [0.0] * DIM
        for token in text.lower().split():
            vector[hashlib.md5(token.encode()).digest()[0] % DIM] += 1.0
        norm = math.sqrt(sum(v * v for v in vector)) or 1.0
        vectors.append([v / norm for v in vector])
    return vectors


@pytest.fixture
def embedder(monkeypatch):
    monkeypatch.setattr(settings, "EMBEDDING_DIM", DIM)
    monkeypatch.setattr(settings, "RAG_MIN_SCORE", 0.0)
    monkeypatch.setattr(embeddings, "embed", fake_embed)
    article_index.clear()
    yield
    article_index.clear()


def make_source(url, text, title=""):
    return Source(url=url, ok=True, text=text, title=title or url)


# --------------------------------------------------------------------------- #
# URL handling
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("raw,expected", [
    ("https://example.com/a", "https://example.com/a"),
    ("http://example.com/a", "http://example.com/a"),
    ("  https://example.com/a  ", "https://example.com/a"),
    # People paste bare domains constantly.
    ("example.com/article", "https://example.com/article"),
])
def test_urls_people_actually_paste_are_accepted(raw, expected):
    assert normalise_url(raw) == expected


@pytest.mark.parametrize("raw", ["", "   ", "not a url", "ftp://example.com/x", "localhost"])
def test_unusable_urls_are_rejected(raw):
    assert normalise_url(raw) is None


def test_invalid_urls_are_reported_not_silently_dropped(monkeypatch):
    """The user must find out their typo was ignored."""
    monkeypatch.setattr(settings, "TAVILY_API_KEY", "")
    result = extract_sources(["not a url"])
    assert len(result.sources) == 1
    assert result.sources[0].ok is False
    assert "valid URL" in result.sources[0].error


def test_missing_tavily_key_reports_per_url(monkeypatch):
    monkeypatch.setattr(settings, "TAVILY_API_KEY", "")
    result = extract_sources(["https://example.com/a", "https://example.com/b"])
    assert len(result.sources) == 2
    assert all(not s.ok for s in result.sources)
    assert all("TAVILY_API_KEY" in s.error for s in result.sources)


def test_source_count_is_capped(monkeypatch):
    monkeypatch.setattr(settings, "TAVILY_API_KEY", "")
    monkeypatch.setattr(settings, "RAG_MAX_SOURCES", 2)
    result = extract_sources([f"https://example.com/{i}" for i in range(10)])
    assert len(result.sources) == 2


def test_duplicate_urls_are_collapsed(monkeypatch):
    monkeypatch.setattr(settings, "TAVILY_API_KEY", "")
    result = extract_sources(["https://example.com/a", "https://example.com/a"])
    assert len(result.sources) == 1


def test_partial_failure_still_yields_the_working_sources(monkeypatch):
    """One paywalled link must not sink the other four."""
    class FakeTavily:
        def __init__(self, api_key): pass
        def extract(self, urls, **kwargs):
            return {
                "results": [{"url": "https://good.com/a", "raw_content": "usable text", "title": "Good"}],
                "failed_results": [{"url": "https://bad.com/b", "error": "403 Forbidden"}],
            }

    import tavily
    monkeypatch.setattr(settings, "TAVILY_API_KEY", "key")
    monkeypatch.setattr(tavily, "TavilyClient", FakeTavily)

    result = extract_sources(["https://good.com/a", "https://bad.com/b"])
    assert len(result.usable) == 1
    assert result.usable[0].url == "https://good.com/a"
    failed = [s for s in result.sources if not s.ok]
    assert failed[0].error == "403 Forbidden"


def test_page_with_no_text_is_a_failure_not_an_empty_success(monkeypatch):
    class FakeTavily:
        def __init__(self, api_key): pass
        def extract(self, urls, **kwargs):
            return {"results": [{"url": "https://empty.com/a", "raw_content": "   "}], "failed_results": []}

    import tavily
    monkeypatch.setattr(settings, "TAVILY_API_KEY", "key")
    monkeypatch.setattr(tavily, "TavilyClient", FakeTavily)

    result = extract_sources(["https://empty.com/a"])
    assert result.usable == []
    assert "No readable text" in result.sources[0].error


def test_extraction_exception_does_not_propagate(monkeypatch):
    class Exploding:
        def __init__(self, api_key): pass
        def extract(self, urls, **kwargs):
            raise RuntimeError("tavily is down")

    import tavily
    monkeypatch.setattr(settings, "TAVILY_API_KEY", "key")
    monkeypatch.setattr(tavily, "TavilyClient", Exploding)

    result = extract_sources(["https://example.com/a"])
    assert result.usable == []
    assert "tavily is down" in result.sources[0].error


# --------------------------------------------------------------------------- #
# Chunking
# --------------------------------------------------------------------------- #

def test_short_text_is_one_chunk():
    chunks = chunk_text("a few words only", target_words=250)
    assert len(chunks) == 1


def test_long_text_is_split_with_overlap():
    text = " ".join(f"w{i}" for i in range(600))
    chunks = chunk_text(text, target_words=250, overlap_words=50)
    assert len(chunks) > 1
    first, second = chunks[0].text.split(), chunks[1].text.split()
    assert set(first) & set(second), "chunks must overlap so facts don't fall between them"


def test_empty_text_yields_no_chunks():
    assert chunk_text("") == []
    assert chunk_text("   ") == []


# --------------------------------------------------------------------------- #
# Index + retrieval
# --------------------------------------------------------------------------- #

def test_indexing_records_chunk_counts_on_the_source(embedder):
    source = make_source("https://a.com", " ".join(f"w{i}" for i in range(600)))
    index = ArticleIndex()
    added = index.add([source])
    assert added > 1
    assert source.chunks == added


def test_retrieval_returns_the_relevant_passage(embedder):
    index = ArticleIndex()
    index.add([
        make_source("https://a.com", "solid state batteries use ceramic electrolytes", "Batteries"),
        make_source("https://b.com", "microservices increase deployment independence", "Services"),
    ])

    passages = index.search("ceramic electrolytes", k=2)
    assert passages
    assert passages[0].url == "https://a.com"
    assert passages[0].title == "Batteries"


def test_passages_carry_provenance_for_citation(embedder):
    index = ArticleIndex()
    index.add([make_source("https://a.com/post", "unique content here", "The Title")])
    passage = index.search("unique content", k=1)[0]
    assert passage.url == "https://a.com/post"
    assert passage.title == "The Title"
    assert passage.score > 0


def test_min_score_filters_weak_matches(embedder, monkeypatch):
    monkeypatch.setattr(settings, "RAG_MIN_SCORE", 0.99)
    index = ArticleIndex()
    index.add([make_source("https://a.com", "completely unrelated vocabulary")])
    assert index.search("nothing in common whatsoever", k=3) == []


def test_vectors_are_normalised(embedder):
    index = ArticleIndex()
    index.add([make_source("https://a.com", "some text about things")])
    for row in index._matrix:
        assert pytest.approx(1.0, abs=1e-5) == float((row * row).sum())


def test_index_without_embeddings_keeps_the_text(monkeypatch):
    """If embeddings are down, the user's articles must not be discarded."""
    monkeypatch.setattr(embeddings, "embed", lambda texts, task=None: None)
    index = ArticleIndex()
    added = index.add([make_source("https://a.com", "important article text", "T")])

    assert added == 1
    assert index.is_searchable is False
    assert index.search("anything", k=3) is None  # could not search, not "no match"
    assert "important article text" in index.all_text()


def test_all_text_respects_its_budget(monkeypatch):
    monkeypatch.setattr(embeddings, "embed", lambda texts, task=None: None)
    index = ArticleIndex()
    index.add([make_source("https://a.com", " ".join(f"w{i}" for i in range(5000)))])
    assert len(index.all_text(limit_chars=500)) <= 600  # plus per-block header


def test_empty_index_searches_safely(embedder):
    assert ArticleIndex().search("anything", k=3) == []


# --------------------------------------------------------------------------- #
# Per-run lifecycle -- the point of the whole design
# --------------------------------------------------------------------------- #

def test_index_is_scoped_to_its_thread(embedder):
    index = ArticleIndex()
    index.add([make_source("https://a.com", "text")])
    article_index.put("thread-1", index)

    assert article_index.get("thread-1") is index
    assert article_index.get("thread-2") is None
    assert article_index.get(None) is None


def test_discard_releases_the_index(embedder):
    article_index.put("thread-1", ArticleIndex())
    assert article_index.active_count() == 1

    article_index.discard("thread-1")
    assert article_index.active_count() == 0
    assert article_index.get("thread-1") is None


def test_discarding_an_unknown_thread_is_harmless(embedder):
    article_index.discard("never-existed")
    article_index.discard(None)
    assert article_index.active_count() == 0


# --------------------------------------------------------------------------- #
# The researcher node actually uses the index
# --------------------------------------------------------------------------- #

def _capture_researcher(monkeypatch, search_result="WEB RESULTS HERE"):
    """Run researcher_node with stubbed LLM + web search; return the prompts."""
    import src.agents.researcher as researcher_mod

    seen = {}

    class FakeChain:
        def __or__(self, other):
            return self

        def invoke(self, payload):
            seen.update(payload)
            return "summary text"

    monkeypatch.setattr(researcher_mod, "get_llm", lambda: FakeChain())
    # The prompt is built once at import, so swap the module attribute itself.
    monkeypatch.setattr(researcher_mod, "_SUMMARIZE_PROMPT", FakeChain())
    monkeypatch.setattr(researcher_mod, "message_text", lambda r: str(r))

    calls = []

    def fake_search(query, **kwargs):
        calls.append(query)
        # perform_web_search returns (prompt text, results for attribution).
        return search_result, [WebResult(title="Example", url="https://example.com/x")]

    monkeypatch.setattr(researcher_mod, "perform_web_search", fake_search)
    return seen, calls


def test_researcher_injects_retrieved_passages(embedder, monkeypatch):
    from src.agents.researcher import researcher_node
    from src.state.state import initial_state

    index = ArticleIndex()
    index.add([make_source("https://a.com", "ceramic electrolytes conduct lithium ions", "Batt")])
    article_index.put("t1", index)

    seen, calls = _capture_researcher(monkeypatch)

    state = initial_state("q")
    state["plan"] = ["ceramic electrolytes"]
    researcher_node(state, {"configurable": {"thread_id": "t1"}})

    assert "ceramic electrolytes conduct lithium ions" in seen["articles"]
    assert "https://a.com" in seen["articles"], "citation provenance must reach the prompt"
    assert calls == ["ceramic electrolytes"], "web search should still run by default"


def test_sources_only_skips_web_search(embedder, monkeypatch):
    from src.agents.researcher import researcher_node
    from src.state.state import initial_state

    index = ArticleIndex()
    index.add([make_source("https://a.com", "the only source that matters", "Only")])
    article_index.put("t2", index)

    seen, calls = _capture_researcher(monkeypatch)

    state = initial_state("q")
    state["plan"] = ["the only source"]
    state["sources_only"] = True
    researcher_node(state, {"configurable": {"thread_id": "t2"}})

    assert calls == [], "sources_only must not hit the search API"
    assert "web search disabled" in seen["raw_data"]


def test_sources_only_falls_back_when_no_articles_exist(embedder, monkeypatch):
    """Asked for articles-only with no usable articles: search rather than fail."""
    from src.agents.researcher import researcher_node
    from src.state.state import initial_state

    seen, calls = _capture_researcher(monkeypatch)

    state = initial_state("q")
    state["plan"] = ["some step"]
    state["sources_only"] = True
    researcher_node(state, {"configurable": {"thread_id": "no-index"}})

    assert calls == ["some step"]


def test_researcher_runs_normally_without_any_index(embedder, monkeypatch):
    from src.agents.researcher import researcher_node
    from src.state.state import initial_state

    seen, calls = _capture_researcher(monkeypatch)

    state = initial_state("q")
    state["plan"] = ["plain step"]
    out = researcher_node(state, {"configurable": {"thread_id": "none"}})

    assert seen["articles"] == "(none provided)"
    assert calls == ["plain step"]
    assert len(out["research_data"]) == 1


def test_chunk_budget_is_shared_across_sources(embedder, monkeypatch):
    """One long article must not consume the whole embedding budget."""
    monkeypatch.setattr(settings, "RAG_MAX_CHUNKS", 10)
    long_text = " ".join(f"w{i}" for i in range(20000))

    index = ArticleIndex()
    sources = [make_source(f"https://a{i}.com", long_text, f"A{i}") for i in range(2)]
    added = index.add(sources)

    assert added <= 10
    assert all(s.chunks > 0 for s in sources), "every source must be represented"
    assert len(index.sources) == 2


def test_chunk_budget_never_starves_a_source(embedder, monkeypatch):
    monkeypatch.setattr(settings, "RAG_MAX_CHUNKS", 1)
    index = ArticleIndex()
    sources = [make_source(f"https://a{i}.com", "some text here", f"A{i}") for i in range(4)]
    index.add(sources)
    assert all(s.chunks >= 1 for s in sources)


def test_sources_with_no_text_are_skipped(embedder):
    index = ArticleIndex()
    assert index.add([Source(url="https://a.com", ok=True, text="   ")]) == 0


def test_rate_limited_batch_is_retried_once(monkeypatch):
    """A 429 is a rolling window; one short wait usually clears it."""
    from src.rag import embeddings as emb

    monkeypatch.setattr(emb.time, "sleep", lambda s: None)
    attempts = {"n": 0}

    class FakeModels:
        def embed_content(self, model, contents, config):
            attempts["n"] += 1
            if attempts["n"] == 1:
                raise RuntimeError("429 RESOURCE_EXHAUSTED")
            return type("R", (), {"embeddings": [type("E", (), {"values": [0.1] * 8})() for _ in contents]})()

    class FakeClient:
        models = FakeModels()

    monkeypatch.setattr(emb, "_get_client", lambda: FakeClient())
    monkeypatch.setattr(emb, "_resolved", True)

    result = emb.embed(["one chunk"])
    assert attempts["n"] == 2
    assert result is not None


def test_non_rate_limit_errors_are_not_retried(monkeypatch):
    from src.rag import embeddings as emb

    attempts = {"n": 0}

    class FakeModels:
        def embed_content(self, model, contents, config):
            attempts["n"] += 1
            raise RuntimeError("400 invalid request")

    class FakeClient:
        models = FakeModels()

    monkeypatch.setattr(emb, "_get_client", lambda: FakeClient())
    assert emb.embed(["chunk"]) is None
    assert attempts["n"] == 1


# --------------------------------------------------------------------------- #
# Source attribution
# --------------------------------------------------------------------------- #

def test_web_results_are_recorded_for_attribution(embedder, monkeypatch):
    from src.agents.researcher import researcher_node
    from src.state.state import initial_state

    _capture_researcher(monkeypatch)
    state = initial_state("q")
    state["plan"] = ["a step"]
    out = researcher_node(state, {"configurable": {"thread_id": "none"}})

    web = [s for s in out["used_sources"] if s["kind"] == "web"]
    assert web and web[0]["url"] == "https://example.com/x"


def test_article_passages_are_recorded_for_attribution(embedder, monkeypatch):
    from src.agents.researcher import researcher_node
    from src.state.state import initial_state

    index = ArticleIndex()
    index.add([make_source("https://mine.com/post", "ceramic electrolytes conduct ions", "Mine")])
    article_index.put("t9", index)

    _capture_researcher(monkeypatch)
    state = initial_state("q")
    state["plan"] = ["ceramic electrolytes"]
    out = researcher_node(state, {"configurable": {"thread_id": "t9"}})

    articles = [s for s in out["used_sources"] if s["kind"] == "article"]
    assert articles and articles[0]["url"] == "https://mine.com/post"
    assert articles[0]["title"] == "Mine"


def test_unique_sources_dedupes_and_orders(embedder):
    from src.state.state import initial_state, unique_sources

    state = initial_state("q")
    state["used_sources"] = [
        {"title": "W1", "url": "https://w.com/1", "kind": "web"},
        {"title": "A1", "url": "https://a.com/1", "kind": "article"},
        # Same page hit by a second research step, and again on a revision.
        {"title": "W1", "url": "https://w.com/1", "kind": "web"},
        {"title": "A1", "url": "https://a.com/1", "kind": "article"},
        {"title": "W2", "url": "https://w.com/2", "kind": "web"},
    ]
    result = unique_sources(state)

    assert [s["url"] for s in result] == [
        "https://a.com/1",   # user articles first
        "https://w.com/1",
        "https://w.com/2",
    ]


def test_unique_sources_ignores_malformed_entries(embedder):
    from src.state.state import initial_state, unique_sources

    state = initial_state("q")
    state["used_sources"] = [{"title": "no url"}, None, {"url": "", "kind": "web"}]
    assert unique_sources(state) == []


def test_sources_only_records_no_web_sources(embedder, monkeypatch):
    from src.agents.researcher import researcher_node
    from src.state.state import initial_state

    index = ArticleIndex()
    index.add([make_source("https://mine.com", "only source text", "Mine")])
    article_index.put("t10", index)

    _capture_researcher(monkeypatch)
    state = initial_state("q")
    state["plan"] = ["only source"]
    state["sources_only"] = True
    out = researcher_node(state, {"configurable": {"thread_id": "t10"}})

    assert all(s["kind"] == "article" for s in out["used_sources"])


# --------------------------------------------------------------------------- #
# Finance sources
# --------------------------------------------------------------------------- #

def test_finance_tools_return_text_and_sources(monkeypatch):
    """Both tools return a (text, sources) tuple; the researcher unpacks it."""
    import src.tools.finance_tools as ft

    class FakeTicker:
        def __init__(self, symbol): pass
        info = {"symbol": "AAA", "shortName": "Alpha Corp", "currentPrice": 10}
        news = [{
            "id": "1",
            "content": {
                "title": "Alpha beats estimates",
                "canonicalUrl": {"url": "https://news.example.com/alpha"},
                "provider": {"displayName": "Example Wire"},
                "summary": "A summary.",
            },
        }]
        @property
        def quarterly_income_stmt(self):
            raise RuntimeError("not needed")

    monkeypatch.setattr(ft.yf, "Ticker", FakeTicker)

    info_text, info_sources = ft.get_stock_info("AAA")
    assert isinstance(info_text, str)
    assert info_sources[0]["url"] == "https://finance.yahoo.com/quote/AAA"
    assert info_sources[0]["kind"] == "web"

    news_text, news_sources = ft.get_stock_news("AAA")
    assert news_sources[0]["url"] == "https://news.example.com/alpha"
    assert news_sources[0]["title"] == "Alpha beats estimates"


def test_finance_researcher_records_every_source(monkeypatch):
    from src.agents.finance_agents import finance_researcher_node
    from src.state.state import initial_state
    import src.agents.finance_agents as fa

    monkeypatch.setattr(fa, "get_stock_info",
                        lambda t: (f"info {t}", [{"title": f"{t} quote", "url": f"https://q/{t}", "kind": "web"}]))
    monkeypatch.setattr(fa, "get_stock_news",
                        lambda t: (f"news {t}", [{"title": f"{t} story", "url": f"https://n/{t}", "kind": "web"}]))

    state = initial_state("q")
    state["plan"] = ["AAA", "BBB"]
    out = finance_researcher_node(state)

    urls = [s["url"] for s in out["used_sources"]]
    assert urls == ["https://q/AAA", "https://n/AAA", "https://q/BBB", "https://n/BBB"]


def test_finance_tools_degrade_without_raising(monkeypatch):
    import src.tools.finance_tools as ft

    class Exploding:
        def __init__(self, symbol):
            raise RuntimeError("yahoo is down")

    monkeypatch.setattr(ft.yf, "Ticker", Exploding)

    text, sources = ft.get_stock_info("AAA")
    assert "Error fetching stock info" in text and sources == []
    text, sources = ft.get_stock_news("AAA")
    assert "Error fetching news" in text and sources == []


# --------------------------------------------------------------------------- #
# Long articles, and embeddings failing part-way through a run
# --------------------------------------------------------------------------- #

def test_long_article_is_sampled_from_start_to_end(embedder, monkeypatch):
    """Taking the first N chunks would never index the end of a long article."""
    monkeypatch.setattr(settings, "RAG_MAX_CHUNKS", 6)
    index = ArticleIndex()
    index.add([make_source("https://a.com", " ".join(f"w{i}" for i in range(9000)))])

    starts = [int(text.split()[0][1:]) for text in index._texts]
    assert len(starts) == 6
    assert starts[0] == 0
    assert index._texts[-1].split()[-1] == "w8999"
    gaps = [b - a for a, b in zip(starts, starts[1:])]
    assert max(gaps) - min(gaps) <= 200, "samples should be evenly spaced"


def test_article_within_budget_keeps_every_chunk(embedder):
    text = " ".join(f"w{i}" for i in range(1000))
    index = ArticleIndex()
    index.add([make_source("https://a.com", text)])
    assert index._texts == [c.text for c in chunk_text(text)]


def test_failed_query_embedding_falls_back_to_article_text(embedder, monkeypatch):
    """Indexing worked, then embeddings went down before this step's query."""
    from src.agents.researcher import researcher_node

    seen, _calls = _capture_researcher(monkeypatch)
    index = ArticleIndex()
    index.add([make_source("https://a.com", "important article text", "T")])
    article_index.put("t-late", index)
    monkeypatch.setattr(embeddings, "embed", lambda texts, task=None: None)

    out = researcher_node(
        {"plan": ["step"], "sources_only": False},
        {"configurable": {"thread_id": "t-late"}},
    )

    assert "important article text" in seen["articles"]
    assert "https://a.com" in [s["url"] for s in out["used_sources"]]


def test_no_match_is_not_treated_as_a_failure(embedder, monkeypatch):
    """Searchable but nothing relevant: do not dump the whole article in."""
    from src.agents.researcher import researcher_node

    monkeypatch.setattr(settings, "RAG_MIN_SCORE", 0.99)
    seen, _calls = _capture_researcher(monkeypatch)
    index = ArticleIndex()
    index.add([make_source("https://a.com", "completely unrelated vocabulary")])
    article_index.put("t-nomatch", index)

    researcher_node({"plan": ["step"]}, {"configurable": {"thread_id": "t-nomatch"}})
    assert seen["articles"] == "(none provided)"


def test_all_text_includes_every_article(monkeypatch):
    """One long article must not push the others out of the fallback text."""
    monkeypatch.setattr(embeddings, "embed", lambda texts, task=None: None)
    long_text = " ".join(f"w{i}" for i in range(20000))
    index = ArticleIndex()
    index.add([make_source(f"https://a{i}.com", long_text, f"Title{i}") for i in range(5)])

    text = index.all_text()
    assert len(text) <= 12000
    assert all(f"[Title{i}]" in text for i in range(5))
