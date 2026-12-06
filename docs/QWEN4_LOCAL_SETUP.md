# Домашний профиль Qwen4

Движок Windows x64 CUDA 12.4 установлен в C:\AI\llama.cpp\b13028. Веса и F16-проектор хранятся в C:\AI\models\qwen4. Скрипт fetch_qwen4.ps1 докачивает файлы фиксированной ревизии и сверяет SHA-256.

```powershell
.\scripts\local\fetch_qwen4.ps1
.\scripts\local\stop_local_test.ps1
.\scripts\local\start_local_test.ps1 -Model Qwen4 -Context 4096 -TextOnly -NoPrompt
.\scripts\local\status_local_test.ps1
```

Для Vision остановите стенд и запустите тот же профиль без -TextOnly. Модель доступна на loopback:8080, приложение на loopback:8000. Для возврата к Qwen3.5 выполните stop_local_test.ps1 и start_local_test.ps1 -Model 4B -NoPrompt. Вариант 9B выбирается аналогично.

Профиль Qwen4 использует mmap, ленивое чтение PLE, экспертов на CPU, Flash Attention, KV q8_0, один слот, batch 256 и ubatch 128. Профиль Fast запрашивает off через параметры шаблона.
В текущем профиле первые 33 слоя MoE используют CPU, остальные допускают GPU offload. Число контрольных точек контекста ограничено двумя. Проверенный локальный проектор и его SHA-256 указаны в QWEN4_BENCHMARKS.md.
