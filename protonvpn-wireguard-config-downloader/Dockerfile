FROM python:3.11-slim-bookworm
LABEL org.opencontainers.image.source=https://github.com/kiwix/mirrors-qa

# We need gnupg2 for python-gnupg used in Proton libraries to work properly.
RUN apt-get update && apt-get install -y gnupg2

# install Python dependencies first (since they change more rarely than src code)
COPY pyproject.toml README.md /app/
COPY src/protonvpn_wireguard_config_downloader/__about__.py \
    /app/src/protonvpn_wireguard_config_downloader/__about__.py
RUN pip install --no-cache-dir /app

COPY src /app/src

RUN pip install --no-cache-dir /app \
    && rm -rf /app/src \
    && rm /app/pyproject.toml \
    && rm /app/README.md


RUN mkdir /data

CMD ["protonvpn-wireguard-configs", "--help"]
