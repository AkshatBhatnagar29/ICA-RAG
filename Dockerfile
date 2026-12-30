FROM python:3.12-slim-bookworm

COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    PATH="/app/.venv/bin:$PATH"

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

# Bake the embedding model into the image: hosts with a temporary disk would
# otherwise download it again on every start.
ARG EMBEDDING_PROVIDER=fastembed
ARG EMBEDDING_MODEL_FILE=onnx/model.onnx
ENV EMBEDDING_PROVIDER=$EMBEDDING_PROVIDER HF_HUB_DISABLE_XET=1
ENV EMBEDDING_MODEL_FILE=$EMBEDDING_MODEL_FILE EMBEDDING_CACHE_PATH=/app/model-cache
COPY app/__init__.py app/__init__.py
COPY app/core app/core
COPY app/services/__init__.py app/services/__init__.py
COPY app/services/indexing app/services/indexing
COPY app/services/ingestion app/services/ingestion
COPY app/models app/models
COPY app/db app/db
COPY app/observability app/observability
COPY scripts/download_models.py scripts/download_models.py
RUN python scripts/download_models.py

COPY . .
RUN useradd --create-home icia && mkdir -p /app/data/storage && chown -R icia /app/data /app/model-cache
USER icia

EXPOSE 8000
CMD ["sh", "scripts/start.sh"]
