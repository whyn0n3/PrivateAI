#!/bin/sh
set -eu
cd "$(dirname "$0")"
if docker compose config --services | grep -qx db; then
    umask 077
    mkdir -p backups
    dir=$(mktemp -d backups/run-XXXXXXXX)
    current=$(docker compose exec -T api python -c 'from server.store import database
with database() as db: print(db.execute("select current_database()").fetchone()[0])')
    case "$current" in ''|*[!a-zA-Z0-9_]*) echo 'Неожиданное имя базы' >&2; exit 1;; esac
    docker compose exec -T -u postgres db pg_dump -U privateai -d "$current" --format=custom --no-owner --no-acl >"$dir/database.partial"
    docker compose exec -T -u postgres db pg_restore --list <"$dir/database.partial" >/dev/null
    mv "$dir/database.partial" "$dir/database.pgdump"
    docker compose exec -T api python -m server.backup_status postgresql "$(wc -c < "$dir/database.pgdump")"
    printf '%s\n' "$dir/database.pgdump"
    exit 0
fi
name="backup-$(date -u +%Y%m%dT%H%M%SZ).sqlite3"
docker compose exec -T api sh -ec 'python -m server.backup "$PRIVATEAI_DB" "$1"' sh "/data/$name"
umask 077
mkdir -p backups
# cp to a fresh directory so a failed transfer is never mistaken for a complete snapshot.
dir=$(mktemp -d backups/run-XXXXXXXX)
docker compose cp "api:/data/$name" "$dir/copy.partial"
mv "$dir/copy.partial" "$dir/$name"
docker compose exec -T api python -m server.backup_status sqlite "$(wc -c < "$dir/$name")"
docker compose exec -T api rm "/data/$name"
printf '%s\n' "$dir/$name"
