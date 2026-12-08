FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY pyproject.toml README.md SPEC.md ./
COPY engine ./engine
COPY api ./api
COPY cli ./cli
COPY assets ./assets
RUN pip install --no-cache-dir . \
    && useradd --create-home --uid 10001 aerialproof

USER aerialproof
EXPOSE 8000
CMD ["aerialproof", "serve", "--host", "0.0.0.0", "--port", "8000"]
