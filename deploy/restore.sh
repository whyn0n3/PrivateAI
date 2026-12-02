#!/bin/sh
set -eu
cd "$(dirname "$0")"
source=$(realpath "${1:?Укажите путь к резервной копии}")
[ -f "$source" ] || exit 1
name="restored-$(date -u +%Y%m%dT%H%M%SZ).sqlite3"
# Do not replace the live database. Copy through a disposable container with a read-only input.
# Stream from the owner's private backup rather than granting UID 10001 access to host files.
docker compose run --rm -T --no-deps api python -c 'import os,sys,shutil,tempfile; from pathlib import Path; from server.backup import copy_database; p=Path("/data")/sys.argv[1]; f=tempfile.NamedTemporaryFile(dir="/data",delete=False); tmp=Path(f.name)
try:
 with f: shutil.copyfileobj(sys.stdin.buffer,f)
 copy_database(tmp,p)
finally: tmp.unlink(missing_ok=True)' "$name" < "$source"
printf 'Проверенная БД: /data/%s. Для переключения см. docs/SERVER_SETUP.md.\n' "$name"
