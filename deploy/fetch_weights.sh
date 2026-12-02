#!/usr/bin/env bash
set -euo pipefail
profile=${1:-q4}; directory=${2:-/srv/privateai/models}
case "$profile" in
  q4) file=Qwen3.8-27B-UD-Q4_K_M.gguf; size=16564259744; hash=1bce504dfecd84153666928a41d8a66706f0158d3a317bc5196b72819d7dc529; name=qwen.gguf;;
  q5) file=Qwen3.8-27B-UD-Q5_K_M.gguf; size=19870878624; hash=e2771d4c10c6b77141552ea7a21631067271f17baf918f46a3cba78495f92e1e; name=qwen-q5.gguf;;
  q6) file=Qwen3.8-27B-UD-Q6_K.gguf; size=21980441504; hash=6cac55f876015d6d4b94b1656d23f79f424ac9b583652aedf0633dba116576a8; name=qwen-q6.gguf;;
  vision) file=mmproj-F16.gguf; size=927607488; hash=cbb841a9ee0636b2ec172f5bb8df2ea8dfeb01e90fe7c6126581d662a0b4e43e; name=mmproj-f16.gguf;;
  *) echo 'Профили: q4, q5, q6, vision'; exit 1;;
esac
if [[ ${3:-} == --describe ]]; then printf '%s %s bytes sha256:%s\n' "$file" "$size" "$hash"; exit 0; fi
mkdir -p "$directory"
exec 9>"$directory/.download.lock"; flock -n 9 || { echo 'Уже идёт загрузка весов'; exit 1; }
target="$directory/$name"
if [[ ! -f $target ]]; then
  available=$(df -PB1 "$directory" | awk 'END {print $4}')
  partial=0; if [[ -f $target.partial ]]; then partial=$(stat -c '%s' "$target.partial"); fi
  ((available >= size - partial + 2147483648 && partial <= size)) || { echo 'Проверьте доступное место и незавершённый файл'; exit 1; }
  curl --fail --location --retry 3 --continue-at - --output "$target.partial" "https://huggingface.co/unsloth/Qwen3.8-27B-GGUF/resolve/4af51b3542f775b0a8e4b310bfb3f17e01c306c9/$file"
  echo "$hash  $target.partial" | sha256sum -c -; mv "$target.partial" "$target"
else
  echo "$hash  $target" | sha256sum -c -
fi
