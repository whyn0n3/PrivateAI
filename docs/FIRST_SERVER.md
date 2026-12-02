# Развёртывание PrivateAI Obsidian v0.1.0-beta.2 на RTX A5000
## До входа на сервер
Используйте [чек-лист покупки](RENTAL_CHECKLIST.md). Запросите у провайдера IP, имя Linux-пользователя, **фактический** SSH-порт, fingerprint ключа хоста и адрес аварийной консоли. На своём Windows-компьютере выполните `ssh -p ПОРТ ПОЛЬЗОВАТЕЛЬ@IP`. При первом входе сравните SHA256 fingerprint с панелью провайдера; при несовпадении отмените подключение. `Connection timed out` обычно означает ошибку IP, порта или внешнего firewall; `Permission denied (publickey)` — ключ пользователя не добавлен у провайдера.

Создайте DNS-запись A, например `ai` → IPv4 сервера. В PowerShell проверьте `Resolve-DnsName ai.ваш-домен -Type A`. Запись AAAA нужна только при исправном IPv6. На сервере проверьте `lspci | grep -i nvidia` и `nvidia-smi`; отсутствие второго до установки драйвера допустимо. После установки ожидается одна RTX A5000, а не Mock или встроенная графика.

Репозиторий и [файлы выпуска](https://github.com/whyn0n3/PrivateAI/releases/tag/v0.1.0-beta.2) доступны публично. Для получения серверного кода не нужны токен GitHub или ключ подписи. Веса скачиваются отдельно во время установки. Нужен доступ сервера к Ubuntu, NVIDIA, реестру контейнеров и хранилищу весов. Проверьте свободное место под веса, образы, базу и независимые резервные копии.

## Установка и первый вход
Перед покупкой используйте [проверку условий хостинга](RENTAL_CHECKLIST.md), после загрузки — [протокол приёмки сервера](SERVER_ACCEPTANCE.md). На новом сервере bootstrap использует PostgreSQL 17 и Alembic; без GPU можно проверить перенос и HTTP-сценарии на обычном Docker. Старую SQLite не переключайте вручную без [процедуры переноса](POSTGRES.md).

1. Арендуйте выделенный Ubuntu 24.04 x86_64 с одной A5000 24 ГБ и 32 ГБ RAM. Направьте DNS A (и AAAA только при рабочем IPv6) на его адрес. В правилах провайдера разрешите свой SSH-порт и TCP 80/443. Не открывайте 8000/8080.
2. На **новом** сервере получите код именно тега beta.2. Каталог должен принадлежать root и не быть доступен на запись другим пользователям. Если `/opt/privateai` уже существует, остановитесь и используйте процедуру обновления с резервной копией.
   ```sh
   sudo -i
   git clone --branch v0.1.0-beta.2 https://github.com/whyn0n3/PrivateAI.git /opt/privateai
   cd /opt/privateai
   git describe --tags --exact-match HEAD   # ожидается v0.1.0-beta.2
   bash deploy/bootstrap.sh
   bash deploy/bootstrap.sh --apply
   ```
3. Если установлен драйвер и запрошена перезагрузка, выполните `reboot`, войдите снова и повторите `sudo bash /opt/privateai/deploy/bootstrap.sh --apply`. Установщик проверяет хеш Q4 и предлагает опциональный Vision-проектор (`YES` или Enter). Введите домен, пароль первого администратора, подтверждение открытия proxy и фактический SSH-порт. Не закрывайте текущий SSH-сеанс, пока второй вход не проверен. При отказе открыть proxy API остаётся внутренним.
4. Проверьте внутри сервера: `cd /opt/privateai/deploy && docker compose ps`; ожидаются `engine`, `api`, `proxy`. С отдельного устройства выполните `curl --fail https://ВАШ_ДОМЕН/ready`. Ожидаются `ready:true` и `llama.cpp`, а не `mock`. Откройте `https://ВАШ_ДОМЕН/admin/`, войдите и создайте одноразовое приглашение.
5. На ПК: `PrivateAI-Windows-x64.exe --server https://ВАШ_ДОМЕН register имя`, затем с тем же адресом `login имя` и `ask "Проверка связи"`. На Android введите тот же HTTPS-адрес. Проверьте, что оба клиента видят диалог одного аккаунта, а другой пользователь — нет.
6. В `/opt/privateai` выполните `sudo sh deploy/backup.sh`, перенесите копию за пределы сервера и проверьте `systemctl list-timers privateai-backup.timer`. Не публикуйте файлы БД. При 503 проверьте `docker compose logs --tail 80 engine api` из `deploy/`. При ошибке TLS проверьте DNS, 80/443 и `docker compose logs --tail 80 proxy`. Откат и восстановление описаны в [SERVER_SETUP.md](SERVER_SETUP.md).

После первого входа установите [Windows EXE](INSTALL_WINDOWS.md) или [Android APK](INSTALL_ANDROID.md) и выполните [приёмку по шагам](SERVER_ACCEPTANCE.md). Для обновления — `sh deploy/update.sh ПОЛНЫЙ_ПРОВЕРЕННЫЙ_SHA` из корня. Для новой PostgreSQL используйте [переключение восстановленной базы](POSTGRES.md), не SQLite-инструкцию. После любой смены DSN заново проверьте историю, авторизацию и `/ready`.

Это процедура для нового хоста. Конфигурация и компоненты проверены локально; фактическая установка драйвера, выдача публичного сертификата, доступность SSH после изменения правил и производительность A5000 ожидают отдельного стенда.

### Альтернатива Git: серверный архив

Из root-сеанса на новом хосте выполните блок ниже. `PrivateAI-Install.sh` — копия `deploy/bootstrap.sh`, а не самостоятельный загрузчик. Запускайте скрипт из распакованного дерева. Для установки из архива Git-обновление через `deploy/update.sh` неприменимо; сохраняйте архив версии, `.env`, секреты и отдельную копию БД для восстановления.

```bash
(
  set -eu
  test ! -e /opt/privateai
  work=$(mktemp -d /root/privateai-release.XXXXXX)
  cd "$work"
  base=https://github.com/whyn0n3/PrivateAI/releases/download/v0.1.0-beta.2
  for f in PrivateAI-Server.tar.gz PrivateAI-Install.sh SHA256SUMS; do curl -fL "$base/$f" -o "$f"; done
  for f in PrivateAI-Server.tar.gz PrivateAI-Install.sh; do
    awk -v f="$f" '$2==f {print}' SHA256SUMS | sha256sum --check --strict -
  done
  mkdir /opt/privateai
  tar -xzf PrivateAI-Server.tar.gz --strip-components=1 --no-same-owner -C /opt/privateai
  cmp PrivateAI-Install.sh /opt/privateai/deploy/bootstrap.sh
  cd /opt/privateai
  bash deploy/bootstrap.sh
  bash deploy/bootstrap.sh --apply
)
```

После установки выполните шаги 3–6 выше. Для архивной установки при заполнении протокола приёмки вместо `git rev-parse HEAD` запишите тег и SHA-256 скачанного архива.

## Что проверять после аренды
Именно **A5000 24 ГБ** нужна для сравнения Q4/Q5/Q6, выбора контекста/KV, измерения TTFT, токенов/с, пика VRAM, нагрузки при одном/двух слотах и качества/скорости tool calling и Vision в целевой конфигурации. Сохраните результаты отдельно от Mock. Для production-приёмки дополнительно нужны реальный DNS, внешний SSH-сеанс и чистая Ubuntu с драйвером: испытайте `--apply` дважды, перезагрузку, публичный сертификат, внешнюю доступность только разрешённых портов и восстановление из копии. DNS, физический телефон, несколько мониторов и сертификаты подписи — отдельные зависимости, а не свойства A5000.
