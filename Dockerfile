# Backend API image. The Next.js frontend deploys separately (Vercel).
FROM python:3.11-slim

# No .pyc files in the image; logs flushed immediately so they reach the
# platform's log viewer instead of sitting in a buffer.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dependencies first, in their own layer, so a code change does not reinstall
# every package on rebuild.
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY src/ ./src/
COPY main.py .

# Don't run as root: a compromised process should not own the container.
RUN useradd --create-home --uid 1000 app && chown -R app:app /app
USER app

# Render and most PaaS inject $PORT; main.py reads it and defaults to 8000.
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", 8000)}/api/v1/health', timeout=4)"

CMD ["python", "main.py"]
