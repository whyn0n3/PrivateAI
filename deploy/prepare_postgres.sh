#!/usr/bin/env bash
# Run inside deploy/, before the first PostgreSQL boot. Publish both credentials together.
set -euo pipefail
cd "$(dirname "$0")"
if [[ -e .secrets ]]; then
  [[ -s .secrets/pg_password && -s .secrets/database_url ]] || { echo 'Неполный набор секретов. Восстановите из защищённой копии.' >&2; exit 1; }
  exit 0
fi
umask 077
dir=$(mktemp -d .pg-init-XXXXXXXX)
trap 'rm -f "$dir/pg_password" "$dir/database_url"; rmdir "$dir" 2>/dev/null || true' EXIT
password=$(openssl rand -hex 32)
printf '%s' "$password" > "$dir/pg_password"
printf 'postgresql://privateai:%s@db:5432/privateai' "$password" > "$dir/database_url"
# Compose file-based secrets use bind mounts: API is UID 10001 and must read its file.
# On the host, the containing directory remains mode 0700.
chmod 0444 "$dir/pg_password" "$dir/database_url"
mv -T "$dir" .secrets
