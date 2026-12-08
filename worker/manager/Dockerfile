FROM python:3.11-slim-bookworm
LABEL org.opencontainers.image.source=https://github.com/kiwix/mirrors-qa/worker/manager

# install Python dependencies first (since they change more rarely than src code)
COPY pyproject.toml README.md /app/
COPY src/mirrors_qa_manager/__about__.py /app/src/mirrors_qa_manager/__about__.py
RUN pip install --no-cache-dir /app

COPY src /app/src

RUN pip install --no-cache-dir /app \
    && rm -rf /app/src \
    && rm /app/pyproject.toml \
    && rm /app/README.md


RUN mkdir /data

ENV WIREGUARD_IMAGE lscr.io/linuxserver/wireguard:1.0.20260223

CMD ["mirrors-qa-manager", "--help"]
