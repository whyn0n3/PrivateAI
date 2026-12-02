#!/bin/sh
set -eu
cd "$(dirname "$0")"
name="backup-$(date -u +%Y%m%dT%H%M%SZ).sqlite3"
docker compose exec -T api python -m server.backup "/data/${PRIVATEAI_DB_FILENAME:-privateai.sqlite3}" "/data/$name"
umask 077
mkdir -p backups
# cp to a fresh directory so a failed transfer is never mistaken for a complete snapshot.
dir=$(mktemp -d backups/run-XXXXXXXX)
docker compose cp "api:/data/$name" "$dir/copy.partial"
mv "$dir/copy.partial" "$dir/$name"
docker compose exec -T api rm "/data/$name"
printf '%s\n' "$dir/$name"
