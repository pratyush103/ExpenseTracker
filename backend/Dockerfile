# Single slim container image shared by expense-api, expense-reconciler-job, and expense-gmail-poller-job
FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

COPY --from=ghcr.io/astral-sh/uv:0.5.14 /uv /usr/local/bin/uv

WORKDIR /app
COPY pyproject.toml ./
RUN uv sync --no-dev --no-install-project

COPY app ./app

FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

RUN useradd --create-home --shell /usr/sbin/nologin appuser
WORKDIR /app

COPY --from=builder /app/.venv /app/.venv
COPY --from=builder /app/app /app/app

USER appuser
EXPOSE 8080

# Default entrypoint runs FastAPI service.
# Cloud Run Jobs override command:
#   ["python", "-m", "app.jobs.reconciler_job"]
#   ["python", "-m", "app.jobs.gmail_poller_job"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
