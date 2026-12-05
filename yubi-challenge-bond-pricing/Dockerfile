# Dependencies are hash-locked; the base image is pinned to a patch release.
FROM python:3.12.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src
WORKDIR /app

COPY requirements.lock requirements-dev.lock ./
RUN pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements-dev.lock

COPY pytest.ini ./
COPY src ./src
COPY tests ./tests
COPY data ./data
COPY scripts ./scripts

RUN useradd --create-home --uid 10001 app
USER app

EXPOSE 8000
CMD ["sh", "scripts/run_all.sh"]
