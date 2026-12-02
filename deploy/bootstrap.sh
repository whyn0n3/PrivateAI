#!/usr/bin/env bash
# Provisioning is opt-in. Run on a dedicated Ubuntu server, not the development PC.
set -euo pipefail
cd "$(dirname "$0")"
if [[ ${1:-} != --apply ]]; then
  printf '%s\n' 'План: Ubuntu 24.04 → NVIDIA-драйвер → Docker/Compose → NVIDIA runtime → проверка весов → внутренний llama.cpp → API → HTTPS.' 'Для применения: sudo bash bootstrap.sh --apply. Потребуются домен и подтверждение изменения firewall.'
  exit 0
fi
[[ $EUID == 0 ]] || { echo 'Нужны права root'; exit 1; }
repo=$(realpath ..)
# The timer executes files in this checkout as root. Never trust a writable checkout.
unsafe=$(find "$repo" -xdev \( ! -user root -o -perm /022 -o -type l \) -print -quit)
[[ -z $unsafe ]] || { printf 'Нужна отдельная root-owned копия без ссылок и групповой/общей записи. Проверьте: %s\n' "$unsafe"; exit 1; }
ancestor=$(dirname "$repo")
while [[ $ancestor != / ]]; do
  [[ $(stat -c '%u' "$ancestor") == 0 ]] && (( (8#$(stat -c '%a' "$ancestor") & 8#022) == 0 )) || { echo 'Незащищённый родительский каталог'; exit 1; }
  ancestor=$(dirname "$ancestor")
done
source /etc/os-release
[[ $ID == ubuntu && $VERSION_ID == 24.04 && $(uname -m) == x86_64 ]] || { echo 'Требуется Ubuntu 24.04 x86_64'; exit 1; }
umask 022
exec 9>/run/privateai-bootstrap.lock
flock -n 9 || { echo 'Установщик уже запущен'; exit 1; }
apt-get update
apt-get install -y ca-certificates curl gnupg pciutils ufw openssl
lspci -nn | grep -Ei 'VGA|3D controller' | grep -qi NVIDIA || { echo 'GPU NVIDIA не обнаружен'; exit 1; }
if ! nvidia-smi >/dev/null 2>&1; then
  apt-get install -y ubuntu-drivers-common
  ubuntu-drivers install --gpgpu
  echo 'Проверьте Secure Boot, перезагрузите сервер и повторите установку.'; exit 2
fi
vram=$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits)
[[ $vram =~ ^[0-9]+$ ]] && (( vram >= 23000 )) || { echo 'Профиль требует одну GPU с 24 ГБ'; exit 1; }
awk '/MemTotal/ {exit !($2 >= 29000000)}' /proc/meminfo || { echo 'Для профиля требуется 32 ГБ RAM'; exit 1; }
if ! command -v docker >/dev/null; then apt-get install -y docker.io; fi
if ! docker compose version >/dev/null 2>&1; then apt-get install -y docker-compose-v2; fi
systemctl enable --now docker
if ! command -v nvidia-ctk >/dev/null; then
  curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey -o /run/privateai-nvidia.asc
  fingerprint=$(gpg --show-keys --with-colons /run/privateai-nvidia.asc | awk -F: '$1=="fpr"{print $10;exit}')
  [[ $fingerprint == C95B321B61E88C1809C4F759DDCAE044F796ECB0 ]] || { echo 'Неизвестный ключ репозитория NVIDIA'; exit 1; }
  gpg --batch --yes --dearmor -o /usr/share/keyrings/privateai-nvidia.gpg /run/privateai-nvidia.asc
  printf '%s\n' 'deb [signed-by=/usr/share/keyrings/privateai-nvidia.gpg] https://nvidia.github.io/libnvidia-container/stable/deb/amd64 /' >/etc/apt/sources.list.d/privateai-nvidia.list
  apt-get update; apt-get install -y nvidia-container-toolkit
fi
if ! docker info --format '{{json .Runtimes}}' | grep -q '"nvidia"'; then
  nvidia-ctk runtime configure --runtime=docker
  systemctl restart docker
fi
install -d -m 0755 /srv/privateai/models
target=/srv/privateai/models/qwen.gguf
hash=1bce504dfecd84153666928a41d8a66706f0158d3a317bc5196b72819d7dc529
if [[ ! -e $target ]]; then
  available=$(df -PB1 /srv/privateai/models | awk 'END {print $4}')
  (( available >= 20000000000 )) || { echo 'Требуется 20 ГБ свободного места для весов'; exit 1; }
  curl --fail --location --retry 3 --continue-at - --output "$target.partial" 'https://huggingface.co/unsloth/Qwen3.8-27B-GGUF/resolve/4af51b3542f775b0a8e4b310bfb3f17e01c306c9/Qwen3.8-27B-UD-Q4_K_M.gguf'
  echo "$hash  $target.partial" | sha256sum -c -
  mv "$target.partial" "$target"
else
  echo "$hash  $target" | sha256sum -c -
fi
if [[ ! -e .env ]]; then
  read -rp 'Публичное DNS-имя: ' domain
  [[ $domain =~ ^[a-zA-Z0-9-]+(\.[a-zA-Z0-9-]+)+$ ]] || exit 1
  if docker volume inspect privateai_database >/dev/null 2>&1; then
    echo 'Найден прежний том SQLite без deploy/.env. Восстановите прежнюю конфигурацию или перенесите данные по docs/POSTGRES.md.' >&2; exit 1
  fi
  bash prepare_postgres.sh
  (umask 077; printf 'PRIVATEAI_DOMAIN=%s\nPRIVATEAI_ENGINE_URL=http://engine:8080\nPRIVATEAI_MODEL=chat\nCOMPOSE_FILE=docker-compose.yml:gpu.yml:postgres.yml\n' "$domain" >.env)
fi
compose=(docker compose)
"${compose[@]}" config --quiet
"${compose[@]}" up --build --wait -d engine api
for ((n=0;n<120;n++)); do
  if "${compose[@]}" exec -T api python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/ready',timeout=6)" >/dev/null 2>&1; then break; fi
  sleep 3
done
(( n < 120 )) || { echo 'Модель не готова. См. docker compose logs engine'; exit 1; }
if ! "${compose[@]}" exec -T api python -c "from server.store import database; import sys
with database() as db: sys.exit(0 if db.execute('select 1 from users where admin=1 and blocked=0').fetchone() else 1)"; then
  "${compose[@]}" exec api python -m server.store admin
fi
read -rp 'Разрешить HTTP/HTTPS и открыть Caddy? Введите YES: ' publish
[[ $publish == YES ]] || { echo 'API остаётся внутренним'; exit 0; }
# Never reset rules or guess the SSH port on a remote host.
read -rp 'Текущий SSH TCP-порт (проверьте SSH_CONNECTION): ' ssh_port
[[ $ssh_port =~ ^[1-9][0-9]{0,4}$ ]] && ((ssh_port <= 65535)) || exit 1
if [[ -n ${SSH_CONNECTION:-} && ${SSH_CONNECTION##* } != "$ssh_port" ]]; then echo 'SSH-порт не совпадает'; exit 1; fi
ufw allow "$ssh_port/tcp"; ufw allow 80/tcp; ufw allow 443/tcp
ufw --force enable
"${compose[@]}" up -d proxy
if [[ $(pwd) =~ ^/[a-zA-Z0-9_./-]+$ ]]; then
  cat >/etc/systemd/system/privateai-backup.service <<EOF
[Unit]
Description=Verified PrivateAI SQLite backup
After=docker.service
[Service]
Type=oneshot
WorkingDirectory=$(pwd)
ExecStart=/bin/sh $(pwd)/backup.sh
UMask=0077
EOF
  cat >/etc/systemd/system/privateai-backup.timer <<'EOF'
[Unit]
Description=Daily PrivateAI backup
[Timer]
OnCalendar=daily
Persistent=true
[Install]
WantedBy=timers.target
EOF
  systemctl daemon-reload; systemctl enable --now privateai-backup.timer
else
  echo 'Путь содержит специальные символы: настройте ежедневный backup.sh вручную.'
fi
echo 'Проверьте HTTPS и внешний firewall; для диагностики: docker compose ps и docker compose logs --tail 80.'
