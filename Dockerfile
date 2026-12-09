FROM python:3.11-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates libgomp1 libstdc++6 openssl \
    && rm -rf /var/lib/apt/lists/* \
    && openssl ts -help >/dev/null 2>&1 \
    && openssl cms -help >/dev/null 2>&1

WORKDIR /app
COPY pyproject.toml README.md SPEC.md ./
COPY requirements/constraints.txt ./requirements/constraints.txt
COPY engine ./engine
COPY api ./api
COPY cli ./cli
COPY assets ./assets
RUN python -m pip install -c requirements/constraints.txt . \
    && useradd --create-home --uid 10001 aerialproof

USER aerialproof
EXPOSE 8000
CMD ["aerialproof", "serve", "--host", "0.0.0.0", "--port", "8000"]
