FROM python:3.12-slim

# Apply Debian security updates that may be newer than the base image.
RUN apt-get update \
    && apt-get upgrade -y \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# Upgrade OS packages at build time: the python:3.12-slim base is rebuilt only
# occasionally, and Debian security updates for glibc/openssl/zstd land in the
# Debian repos sooner than in a new base image tag.
USER 0
RUN apt-get update \
    && apt-get -y upgrade \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

ARG PIP_INDEX_URL
COPY requirements.txt requirements.lock ./
RUN if [ -n "$PIP_INDEX_URL" ]; then \
      pip install --no-cache-dir --index-url "$PIP_INDEX_URL" --require-hashes -r requirements.lock; \
    else \
      pip install --no-cache-dir --require-hashes -r requirements.lock; \
    fi

COPY alembic.ini .
COPY migrations ./migrations
COPY src ./src
COPY tests ./tests
ENV PYTHONPATH=/app/src

RUN groupadd --gid 101 beework 2>/dev/null || true \
    && useradd --uid 101 --gid 101 --create-home --shell /usr/sbin/nologin beework 2>/dev/null || true \
    && mkdir -p /data/uploads \
    && chown -R 101:101 /data/uploads /app

USER 101

EXPOSE 8000

CMD ["uvicorn", "zhideck.main:app", "--host", "0.0.0.0", "--port", "8000"]
