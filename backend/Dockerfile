FROM python:3.11-slim-bookworm
LABEL org.opencontainers.image.source=https://github.com/kiwix/mirrors-qa/backend

RUN apt-get update && apt-get install -y curl

# install Python dependencies first (since they change more rarely than src code)
COPY pyproject.toml README.md /app/
COPY src/mirrors_qa_backend/__about__.py /app/src/mirrors_qa_backend/__about__.py
RUN pip install --no-cache-dir /app

COPY src /app/src

RUN pip install --no-cache-dir /app \
    && rm -rf /app/src \
    && rm /app/pyproject.toml \
    && rm /app/README.md

EXPOSE 80

CMD ["uvicorn", "mirrors_qa_backend.main:app", "--host", "0.0.0.0", "--port", "80"]
