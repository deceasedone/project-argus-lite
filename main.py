"""Entry point for the API server, locally and in the container.

    python main.py              # production-style, no reload
    RELOAD=1 python main.py     # local development: restart on code changes
"""

import os
import sys

import uvicorn

# Windows consoles default to cp1252, which raises UnicodeEncodeError the
# moment an agent prints a non-Latin character -- and plan steps, article text
# and report content all come from an LLM. That would crash a graph node during
# a run, on the developer's machine only, for a reason that looks unrelated.
for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="replace")

if __name__ == "__main__":
    # Render and most PaaS assign the port through $PORT.
    port = int(os.environ.get("PORT", 8000))

    # Off by default: the reloader watches the filesystem, which costs memory a
    # 512 MB instance does not have. Without it, editing code under a running
    # server leaves the old code executing -- restart, or set RELOAD=1.
    reload = os.environ.get("RELOAD") == "1"

    uvicorn.run("src.api.server:app", host="0.0.0.0", port=port, reload=reload)
