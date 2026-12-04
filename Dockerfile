# Pinned base image for reproducible builds
FROM python:3.12.8-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/src

WORKDIR /app

COPY requirements-dev.txt pyproject.toml ./
RUN pip install --no-deps -r requirements-dev.txt

COPY src ./src
COPY tests ./tests
COPY data ./data
COPY scripts ./scripts

# Default: run the test suite, then the engine end-to-end on sample data
CMD ["sh", "scripts/run_all.sh"]
