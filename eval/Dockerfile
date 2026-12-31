ARG PYTHON=python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76
FROM ${PYTHON} AS build
WORKDIR /app
RUN pip install --no-cache-dir uv==0.13.10
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-cache
COPY src/ src/
RUN uv sync --locked --no-dev --no-editable --no-cache && \
    .venv/bin/python -I -c "from paper_eval.playbooks import Subject, load_skill; list(map(load_skill, Subject))"

FROM ${PYTHON}
ENV PATH=/app/.venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    OPENBLAS_NUM_THREADS=1 OMP_THREAD_LIMIT=1
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates tesseract-ocr tesseract-ocr-eng tesseract-ocr-ind \
    && rm -rf /var/lib/apt/lists/* \
    && install -d -m 0700 -o 10001 -g 10001 /var/lib/kap-ka
COPY --from=build /app/.venv /app/.venv
WORKDIR /app
USER 10001:10001
CMD ["uvicorn", "paper_eval.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8010", "--no-access-log", "--no-proxy-headers", "--limit-concurrency", "32"]
