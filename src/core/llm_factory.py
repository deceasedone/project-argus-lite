"""LLM factory with automatic cross-provider failover.

Every free tier eventually says no: it rate-limits you, retires the model id you
hardcoded months ago, or 503s under load. Rather than let that take the whole
app down, we build one chat model per provider that has a key configured and
chain them with LangChain's `.with_fallbacks()`. If the primary raises, the next
provider transparently serves the same request.

Providers: Gemini (native SDK), NVIDIA NIM and OpenRouter (both OpenAI-wire
compatible, so they run through ChatOpenAI with a different base_url and need
no extra dependency), and OpenAI itself.

Three things learned the hard way, all from a live outage where the app 500'd
on every request:

1. **Failover only helps if one link survives.** Two pinned model ids were
   retired at the same time, so the chain dutifully tried both and re-raised.
   `preflight()` now checks each provider's live catalogue at startup and
   substitutes a working model rather than waiting to fail on a user's query.

2. **Prefer aliases over pinned ids.** `gemini-flash-lite-latest` and
   `openrouter/free` are repointed by their providers as models are superseded.
   A pinned id is a dated bomb; an alias is not.

3. **Structured output is not portable.** Providers differ on whether forced
   tool calling, json_schema, or json_mode actually works, and it can even be
   prompt-dependent -- passing in testing and failing in production. Hence the
   per-provider method table below. Verify with `python -m scripts.check_providers`
   whenever you add or change a provider.
"""

from typing import Any, Dict, List, Optional, Tuple, Type

from langchain_core.language_models import BaseChatModel
from langchain_core.runnables import Runnable
from pydantic import BaseModel

from src.core.config import settings
from src.core.log import get_logger

log = get_logger(__name__)

_KNOWN_PROVIDERS = ("gemini", "nvidia", "openrouter", "openai")

# How to ask each provider for structured output. None means "use the
# provider's default", which is tool/function calling.
#
# Verified: gemini works on the default path.
# NVIDIA and OpenRouter are set to the default because OpenRouter's catalogue
# advertises tool support across its free pool -- but run
# `python -m scripts.check_providers` after adding a key and change the entry
# to "json_schema" if the tool-calling path proves flaky for your model.
_STRUCTURED_METHOD: Dict[str, Optional[str]] = {
    "gemini": None,
    "nvidia": None,
    "openrouter": None,
    "openai": None,
}

# Chat model instances are cached: building a client per node call was pure
# overhead, and every node in the graph calls get_llm().
_model_cache: Dict[str, BaseChatModel] = {}

# Model ids resolved by preflight(), which win over the configured ones.
_resolved_models: Dict[str, str] = {}

# Preferred substitutes, best first, used when a configured id is no longer in
# the provider's live catalogue.
_PREFERENCES: Dict[str, Tuple[str, ...]] = {
    "nvidia": (
        "nvidia/nemotron-3.5-lightning-30b-a3b",
        "nvidia/nemotron-3-super-120b-a12b",
        "moonshotai/kimi-k3",
        "deepseek-ai/deepseek-v4-pro-0813",
        "openai/gpt-oss-20b",
    ),
    "openrouter": (
        "openrouter/free",
        "nvidia/nemotron-3-super-120b-a12b:free",
        "nex-agi/nex-n2.5-pro:free",
        "dots-studio/dots-3-note-preview:free",
    ),
}

# Non-chat models in a catalogue: speech, moderation, embeddings, reranking.
_NON_CHAT_HINTS = ("whisper", "guard", "tts", "orpheus", "embed", "rerank", "parse", "reward", "safety")


def _clean(value: Optional[str]) -> Optional[str]:
    """Treat blank/whitespace env values as missing.

    `NVIDIA_API_KEY=` in a .env file parses as "" not None, which would
    otherwise look like a configured provider and fail at request time.
    """
    if value is None:
        return None
    value = value.strip()
    return value or None


def _key_for(provider: str) -> Optional[str]:
    return _clean({
        "gemini": settings.GEMINI_API_KEY,
        "nvidia": settings.NVIDIA_API_KEY,
        "openrouter": settings.OPENROUTER_API_KEY,
        "openai": settings.OPENAI_API_KEY,
    }.get(provider))


def _configured_model(provider: str) -> str:
    """The primary provider uses MODEL_NAME; fallbacks use their own default."""
    if provider == settings.LLM_PROVIDER.strip().lower():
        return settings.MODEL_NAME
    return {
        "gemini": settings.GEMINI_MODEL,
        "nvidia": settings.NVIDIA_MODEL,
        "openrouter": settings.OPENROUTER_MODEL,
        "openai": settings.OPENAI_MODEL,
    }[provider]


def _model_for(provider: str) -> str:
    return _resolved_models.get(provider) or _configured_model(provider)


def _openrouter_headers() -> Dict[str, str]:
    """Optional attribution headers OpenRouter uses for its rankings."""
    headers = {}
    if _clean(settings.OPENROUTER_SITE_URL):
        headers["HTTP-Referer"] = settings.OPENROUTER_SITE_URL.strip()
    if _clean(settings.OPENROUTER_APP_NAME):
        headers["X-Title"] = settings.OPENROUTER_APP_NAME.strip()
    return headers


def _build(provider: str) -> Optional[BaseChatModel]:
    """Instantiate one provider, or return None if it isn't usable.

    Deliberately does no network I/O: construction must stay cheap and offline
    so importing the app (and running the test suite) never depends on a
    provider being reachable. Catalogue checks live in preflight().
    """
    cache_key = f"{provider}:{_model_for(provider)}"
    if cache_key in _model_cache:
        return _model_cache[cache_key]

    api_key = _key_for(provider)
    if not api_key:
        return None

    model = _model_for(provider)

    try:
        if provider == "gemini":
            from langchain_google_genai import ChatGoogleGenerativeAI
            llm: BaseChatModel = ChatGoogleGenerativeAI(
                model=model, temperature=0.1, api_key=api_key, max_retries=2
            )
        elif provider in ("nvidia", "openrouter", "openai"):
            from langchain_openai import ChatOpenAI

            kwargs: Dict[str, Any] = {
                "model": model,
                "temperature": 0.1,
                "api_key": api_key,
                "max_retries": 2,
            }
            if provider == "nvidia":
                kwargs["base_url"] = settings.NVIDIA_BASE_URL
            elif provider == "openrouter":
                kwargs["base_url"] = settings.OPENROUTER_BASE_URL
                headers = _openrouter_headers()
                if headers:
                    kwargs["default_headers"] = headers
            llm = ChatOpenAI(**kwargs)
        else:
            return None
    except ImportError as exc:
        log.warning(f"Provider '{provider}' unavailable (missing package): {exc}")
        return None
    except Exception as exc:
        log.warning(f"Provider '{provider}' failed to initialise: {exc}")
        return None

    _model_cache[cache_key] = llm
    return llm


_warned_unknown_primary = False


def provider_chain() -> List[str]:
    """Names of the usable providers, primary first. Handy for /health."""
    global _warned_unknown_primary

    primary = settings.LLM_PROVIDER.strip().lower()

    if primary not in _KNOWN_PROVIDERS:
        # Otherwise this fails silently: the unknown name is filtered out, some
        # other provider quietly becomes primary, and MODEL_NAME is ignored
        # because it only applies to whichever provider matches LLM_PROVIDER.
        if not _warned_unknown_primary:
            _warned_unknown_primary = True
            log.warning(
                f"LLM_PROVIDER='{settings.LLM_PROVIDER}' is not a supported "
                f"provider ({', '.join(_KNOWN_PROVIDERS)}). MODEL_NAME is being IGNORED; "
                f"each provider falls back to its own *_MODEL setting. Fix .env."
            )

    ordered = [primary] + [p for p in _KNOWN_PROVIDERS if p != primary]
    return [p for p in ordered if p in _KNOWN_PROVIDERS and _build(p) is not None]


def active_models() -> Dict[str, str]:
    """Which model id each usable provider will actually call."""
    return {provider: _model_for(provider) for provider in provider_chain()}


def _pairs() -> List[Tuple[str, BaseChatModel]]:
    pairs = [(p, _build(p)) for p in provider_chain()]
    pairs = [(p, m) for p, m in pairs if m is not None]
    if not pairs:
        raise ValueError(
            "No LLM provider is configured. Set at least one of GEMINI_API_KEY, "
            "NVIDIA_API_KEY, OPENROUTER_API_KEY or OPENAI_API_KEY in your .env file."
        )
    return pairs


def get_llm() -> Runnable:
    """Chat model for free-text chains, with the remaining providers as fallbacks."""
    models = [model for _provider, model in _pairs()]
    return models[0].with_fallbacks(models[1:]) if len(models) > 1 else models[0]


def get_structured_llm(schema: Type[BaseModel]) -> Runnable:
    """Structured-output runnable, with failover.

    `.with_fallbacks()` has to be applied AFTER `.with_structured_output()`:
    the fallback wrapper is a plain Runnable and has no structured-output
    method of its own. Each provider is bound using the method that actually
    works for it (see _STRUCTURED_METHOD).
    """
    bound: List[Runnable] = []
    for provider, model in _pairs():
        method = _STRUCTURED_METHOD.get(provider)
        try:
            bound.append(
                model.with_structured_output(schema, method=method)
                if method
                else model.with_structured_output(schema)
            )
        except Exception as exc:
            # A provider that cannot bind this schema is skipped rather than
            # taking down the chain.
            log.warning(f"Provider '{provider}' cannot bind structured output: {exc}")

    if not bound:
        raise ValueError("No provider could bind structured output for this schema.")
    return bound[0].with_fallbacks(bound[1:]) if len(bound) > 1 else bound[0]


# --------------------------------------------------------------------------- #
# Preflight
# --------------------------------------------------------------------------- #

def _catalogue(provider: str) -> List[str]:
    """Model ids a provider currently serves.

    Both NVIDIA NIM and OpenRouter expose an OpenAI-style /models endpoint that
    can be read without authentication.
    """
    import json
    import urllib.request

    url = {
        "nvidia": settings.NVIDIA_BASE_URL.rstrip("/") + "/models",
        "openrouter": settings.OPENROUTER_BASE_URL.rstrip("/") + "/models",
    }[provider]

    request = urllib.request.Request(url, headers={"User-Agent": "argus-lite/1.0"})
    with urllib.request.urlopen(request, timeout=20) as response:
        payload = json.load(response)
    return sorted(entry["id"] for entry in payload.get("data", []))


def _pick_model(provider: str, configured: str, catalogue: List[str]) -> Optional[str]:
    if configured in catalogue:
        return configured
    for candidate in _PREFERENCES.get(provider, ()):
        if candidate in catalogue:
            return candidate
    for candidate in catalogue:
        if not any(hint in candidate.lower() for hint in _NON_CHAT_HINTS):
            return candidate
    return None


def preflight() -> Dict[str, str]:
    """Verify configured models still exist; substitute a live one if not.

    Called once at application startup. Costs a single catalogue request per
    pinned provider, and converts "every request 500s until someone notices"
    into a loud line in the startup log plus a working app.

    Failures here are never fatal: if a catalogue can't be fetched we keep the
    configured id and let the normal failover chain deal with it.
    """
    notes: Dict[str, str] = {}

    for provider in ("nvidia", "openrouter"):
        if not _key_for(provider):
            continue
        configured = _configured_model(provider)
        try:
            catalogue = _catalogue(provider)
            chosen = _pick_model(provider, configured, catalogue)
            if chosen is None:
                notes[provider] = f"no usable chat model in catalogue of {len(catalogue)}"
            elif chosen != configured:
                _resolved_models[provider] = chosen
                notes[provider] = f"'{configured}' unavailable -> using '{chosen}'"
                log.warning(f"PREFLIGHT: {provider} model '{configured}' is unavailable. Using '{chosen}'.")
                log.info(f"Update the matching *_MODEL in .env to make this permanent.")
            else:
                notes[provider] = f"'{configured}' ok"
        except Exception as exc:
            notes[provider] = f"catalogue check skipped: {exc}"
            log.info(f"PREFLIGHT: could not list {provider} models ({exc}). Keeping '{configured}'.")

    # Gemini needs no catalogue lookup: the configured default is a "-latest"
    # alias, which Google repoints as models are superseded. That is the whole
    # reason to prefer an alias over a pinned id here.
    if _key_for("gemini"):
        notes["gemini"] = f"'{_configured_model('gemini')}' (alias, self-updating)"

    return notes


def reset_cache() -> None:
    """Test hook -- drop cached clients and any preflight resolution."""
    global _warned_unknown_primary
    _model_cache.clear()
    _resolved_models.clear()
    _warned_unknown_primary = False
