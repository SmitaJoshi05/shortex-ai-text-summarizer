FROM python:3.12-slim-trixie

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HOME=/home/shortex HF_HOME=/tmp/hf XDG_CACHE_HOME=/tmp/cache
WORKDIR /app
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends libstdc++6 ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN groupadd --gid 10001 shortex \
    && useradd --uid 10001 --gid 10001 --create-home shortex \
    && mkdir -p /app/instance /app/model_cache \
    && chown -R shortex:shortex /app/instance /app/model_cache

COPY requirements-web.txt requirements-ai.txt requirements.txt requirements-production.txt ./
# Install the CPU-only wheel before resolving the remaining pinned dependencies.
RUN python -m pip install --no-cache-dir torch==2.16.0 --index-url https://download.pytorch.org/whl/cpu \
    && python -m pip install --no-cache-dir -r requirements-production.txt \
    && python -m pip check

# Copy only runtime source; never copy the host database, env or model cache.
COPY app.py auth.py config.py db.py errors.py migrations.py model.py routes.py security.py gunicorn.conf.py ./
COPY services/ ./services/
COPY templates/ ./templates/
COPY static/ ./static/

USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=15 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8000/healthz', timeout=5).close()"]
CMD ["gunicorn", "--config", "gunicorn.conf.py", "app:create_app()"]
