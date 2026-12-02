# Проверка NVIDIA на сервере
На целевой Ubuntu 24.04 выполните `lspci -nn | grep -Ei 'VGA|3D controller'`, затем `nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv`. Ожидается одна RTX A5000 с 24 ГБ. Если карта не видна даже в `lspci`, проверьте выделение GPU у провайдера до установки драйвера.

Из корня проверенного checkout `bash deploy/bootstrap.sh` печатает план. Установку драйвера и NVIDIA Container Toolkit на новом сервере выполняйте по [FIRST_SERVER.md](FIRST_SERVER.md). Если установщик попросил перезагрузку, вернитесь через консоль провайдера, перепроверьте `nvidia-smi` и продолжите. Если `nvidia-smi` на хосте работает, но engine не видит GPU, проверьте `docker info --format '{{json .Runtimes}}'` и `docker compose logs --tail 40 engine` из `deploy/`.

Перед выбором профиля измерьте свободную память, прогрев и скорость по [протоколу](SERVER_ACCEPTANCE.md). Локальный зелёный `/ready` в Mock не проверяет драйвер или веса.
