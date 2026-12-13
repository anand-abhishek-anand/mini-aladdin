FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Install dependencies first so Docker caches this layer when only code changes.
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# Run as an unprivileged user.
RUN useradd --create-home --uid 10001 appuser && chown -R appuser /app
USER appuser

EXPOSE 8000
# Apply migrations, load the reference instrument list (idempotent), then start the API.
CMD ["sh", "-c", "alembic upgrade head && python -m app.cli seed-reference && python -m app.cli load-notes && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
