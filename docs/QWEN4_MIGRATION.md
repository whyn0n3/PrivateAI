# Приёмка Qwen4

Выбран AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF, ревизия cad1f6be6a0dfaf5fa1fbdd47b2f7a18dd547681. Модификация уже включена в веса. Для RTX 4060 используется AD-IQ3_S. Ревизия llama.cpp c8abb2d84 включает изменения 72a780e6 из теста автора. [Карточка модели](https://huggingface.co/AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF/tree/cad1f6be6a0dfaf5fa1fbdd47b2f7a18dd547681)

| Файл | Байт | Ожидаемый SHA-256 |
|---|---:|---|
| Qwen4-35B-A3B-Uncensored-AD-IQ3_S.gguf | 31088349472 | 1c18a64d3ed618692cd98a254294b570e67575808a6ccba82ec774bde3cb96b5 |
| mmproj-Qwen4-35B-A3B-F16.gguf | 899283104 | 2cbab98319622627295d8bc182e79e504e5417c868633119fe1c0037561f1855 |

PLE входит в GGUF. Для домашнего профиля установлен официальный llama.cpp b13028, commit c8abb2d84, CUDA 12.4. Полный текстовый и мультимодальный прогон определяет статус кандидата. [Локальный запуск](QWEN4_LOCAL_SETUP.md) · [Результаты](QWEN4_BENCHMARKS.md) · [A5000](QWEN4_A5000_SETUP.md)
