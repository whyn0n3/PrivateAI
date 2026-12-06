# Qwen4 на RTX A5000

Профиль рассчитан на Ubuntu 24.04, 24 ГиБ VRAM и 32 ГиБ RAM. Физические замеры ожидают сервер. Первая конфигурация для приёмки — AD-IQ4_XS, контекст 8192, один слот. Размер GGUF 35,43 GB. Альтернатива AD-Q4_K_M занимает 38,58 GB. PLE читается по требованию с SSD. Пики VRAM и RAM требуют аппаратного измерения.

Разместите проверенный GGUF в /srv/privateai/models. Задайте PRIVATEAI_WEIGHTS (имя файла), PRIVATEAI_MODEL_ID (название с квантизацией), PRIVATEAI_ENGINE_URL=http://engine:8080, PRIVATEAI_MODEL=chat и домен согласно руководству развёртывания. Используйте один набор файлов как для проверки, так и для запуска.

```sh
docker compose -f deploy/docker-compose.yml -f deploy/gpu.yml -f deploy/qwen4-a5000.yml config --quiet
docker compose -f deploy/docker-compose.yml -f deploy/gpu.yml -f deploy/qwen4-a5000.yml up -d
```

Сверьте версию образа и вывод llama-server --help на сервере. Проверьте текстовую генерацию, затем подключите совместимый проектор. Повторите тест с фактически заполненными 16K и 32K, измеряя отдельно время обработки промпта, скорость декодирования, RAM и VRAM. Два слота и MTP требуют отдельной проверки.
