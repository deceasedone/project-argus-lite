"""Logging with a per-run correlation id.

A single research run fans out across an async request handler, a background
producer task, LangGraph's executor threads, and (in the researcher) a thread
pool of its own. With print() there was no way to tell which lines belonged to
which run once two people used the app at once.

`run_context(run_id)` stores the id in a contextvar. Python copies contextvars
into tasks created with asyncio.create_task and into asyncio.to_thread, and
LangChain copies them into the executor threads it runs sync nodes on, so the
id follows the run across all of those boundaries. RunIdFilter then stamps it
onto every record. A thread pool started by our own code does NOT copy context
on its own: use `contextvars.copy_context().run` when submitting work to one.

LOG_FORMAT=json emits one JSON object per line for a log aggregator; the
default is readable text for local development.
"""

import contextvars
import json
import logging
import sys
from contextlib import contextmanager
from typing import Iterator, Optional

_run_id: contextvars.ContextVar[str] = contextvars.ContextVar("run_id", default="-")

_configured = False


class RunIdFilter(logging.Filter):
    """Attach the current run id to every record as `record.run_id`."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.run_id = _run_id.get()
        return True


class JsonFormatter(logging.Formatter):
    """One JSON object per line: the shape log aggregators ingest directly."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "logger": record.name,
            "run_id": getattr(record, "run_id", "-"),
            "msg": record.getMessage(),
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def setup_logging(level: str = "INFO", fmt: str = "text") -> None:
    """Configure the root logger once. Safe to call more than once."""
    global _configured
    if _configured:
        return
    _configured = True

    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(RunIdFilter())
    if fmt.lower() == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)-7s [%(run_id)s] %(name)s: %(message)s",
            datefmt="%H:%M:%S",
        ))

    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level.upper())

    # Third-party clients log every HTTP request at INFO, which buries the
    # agents' own output. Keep their warnings, drop the chatter.
    for noisy in ("httpx", "httpcore", "urllib3", "google_genai", "openai", "yfinance"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)


def current_run_id() -> str:
    return _run_id.get()


@contextmanager
def run_context(run_id: Optional[str]) -> Iterator[None]:
    """Tag every log line emitted inside this block with `run_id`.

    Thread ids are UUIDs; the first 8 characters are plenty to tell concurrent
    runs apart in a log and keep lines readable.
    """
    token = _run_id.set((run_id or "-")[:8])
    try:
        yield
    finally:
        _run_id.reset(token)
