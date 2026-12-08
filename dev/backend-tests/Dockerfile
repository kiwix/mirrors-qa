FROM python:3.11-slim-bookworm
LABEL org.opencontainers.image.source=https://github.com/kiwix/mirrors-qa/backend

# install Python dependencies first (since they change more rarely than src code)
COPY pyproject.toml README.md /app/
COPY src/mirrors_qa_backend/__about__.py /app/src/mirrors_qa_backend/__about__.py
RUN pip install --no-cache-dir "/app[dev]"

COPY src /app/src
COPY tests /app/tests

ENV PYTHONPATH=/app/src

WORKDIR /app/
