#!/bin/sh
set -eu
cd "$(dirname "$0")"
revision=${1:?Укажите полный проверенный SHA рабочего релиза}
case "$revision" in *[!0-9a-f]*|'') exit 1;; esac
[ "${#revision}" -eq 40 ] || exit 1
[ -z "$(git status --porcelain --untracked-files=normal)" ] || { echo 'Сохраните локальные изменения'; exit 1; }
old=$(git rev-parse HEAD)
git fetch origin
git merge-base --is-ancestor "$old" "$revision" || { echo 'Нужна последующая ревизия'; exit 1; }
git for-each-ref --format='%(refname)' --contains="$revision" refs/remotes/origin | grep -q . || { echo 'SHA не найден в origin'; exit 1; }
output=$(sh backup.sh)
backup=$(printf '%s\n' "$output" | tail -n 1)
[ -s "$backup" ] || { echo 'Не удалось подтвердить резервную копию'; exit 1; }
git merge --ff-only "$revision"
if docker compose up --build -d --wait api && docker compose exec -T api python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/ready',timeout=8)"; then
    docker compose up -d proxy
    echo "Обновлено до $revision; копия: $backup"
else
    docker compose stop proxy
    echo "Обновление не принято. Proxy остановлен. Предыдущий SHA: $old. Копия: $backup. См. docs/SERVER_SETUP.md." >&2
    exit 1
fi
