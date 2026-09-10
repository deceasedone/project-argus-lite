# main.py

import sys

import uvicorn
import os

# Windows consoles default to cp1252, which raises UnicodeEncodeError the
# moment an agent prints a non-Latin character -- and plan steps, article text
# and report content all come from an LLM. That would crash a graph node during
# a run, on the developer's machine only, for a reason that looks unrelated.
for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="replace")

if __name__ == "__main__":
    # Render assigns a dynamic port via the PORT environment variable.
    # Default to 8000 for local development if PORT is not set.
    port = int(os.environ.get("PORT", 8000))
    
    # We remove reload=True for production safety!
    uvicorn.run("src.api.server:app", host="0.0.0.0", port=port)