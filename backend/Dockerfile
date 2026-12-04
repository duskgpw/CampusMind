FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

ARG PIP_INDEX_URL=https://pypi.org/simple
ARG INSTALL_DEV=false

COPY pyproject.toml ./
COPY app/__init__.py ./app/__init__.py
RUN if [ "$INSTALL_DEV" = "true" ]; then \
      pip install --no-cache-dir --default-timeout=120 --retries 5 -i "$PIP_INDEX_URL" ".[dev]"; \
    else \
      pip install --no-cache-dir --default-timeout=120 --retries 5 -i "$PIP_INDEX_URL" .; \
    fi

COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]