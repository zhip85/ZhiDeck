FROM python:3.12-slim
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY pyproject.toml uv.lock ./
RUN pip install --no-cache-dir uv==0.9.17 && uv sync --locked --no-dev
COPY alembic.ini ./
COPY app ./app
COPY migrations ./migrations
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn toa_demo:create_demo_app --factory --host 0.0.0.0 --port 8080"]
