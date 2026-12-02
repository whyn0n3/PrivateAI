#!/bin/sh
set -eu
cd "$(dirname "$0")"
. /etc/os-release
[ "$ID:$VERSION_ID" = ubuntu:24.04 ] || { echo 'Нужна Ubuntu 24.04' >&2; exit 1; }
: "${PRIVATEAI_DOMAIN:?Укажите DNS-имя}" "${PRIVATEAI_ENGINE_URL:?Укажите приватный адрес движка}" "${PRIVATEAI_MODEL:?Укажите алиас модели}"
docker info >/dev/null
docker compose version >/dev/null
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv
df -h .
free -h
docker compose config --quiet
docker compose up --build --wait -d api
# Verify the model from inside the API network before exposing the reverse proxy.
docker compose exec -T api python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/ready', timeout=8).read().decode())"
docker compose up -d proxy
printf 'Консоль: https://%s/admin/\n' "$PRIVATEAI_DOMAIN"
