# syntax=docker/dockerfile:1
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Install system dependencies required for psycopg2 / healthcheck
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl libpq5 \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies (including psycopg2-binary for optional PostgreSQL)
COPY requirements.txt .
RUN pip install --upgrade pip \
    && pip install -r requirements.txt psycopg2-binary>=2.9.9

# Copy application source, static frontend, and bundled sample files
COPY app ./app
COPY static ./static
COPY samples ./samples

# Create persistent SQLite data directory and non-root runtime user
RUN useradd --create-home --shell /bin/bash appuser \
    && mkdir -p /app/data \
    && chown -R appuser:appuser /app

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -fsS http://localhost:8000/api/health || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
