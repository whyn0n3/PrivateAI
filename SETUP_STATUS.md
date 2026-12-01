# PrivateAI — передача окружения

**1 декабря 2026 года. Окружение готово к разработке PrivateAI.** Linux-контейнер и сервис Docker Compose, Python 3.12 в новом `venv`, тестовый Android APK и нативный Windows x64 EXE прошли проверку. APK также был установлен и запущен через ADB на Android Emulator.

- Git настроен. `main` отслеживает `origin/main`. Подтверждены чтение приватного репозитория `PrivateAI` и права на запись. Вход GitHub CLI и SSH проверены. Для следующего сеанса Codex используйте тот же профиль Windows, чтобы воспользоваться существующими учётными данными GitHub.
- Python 3.12.15 запускается командой `python3.12`. Node.js 26.14.0 LTS, npm 11.21.3, Docker Desktop 4.101.0 и Compose 5.8.1 уже доступны.
- Ubuntu 24.04 LTS работает на WSL 2. Вход из Windows — `wsl -d Ubuntu-24.04`.
- Android Studio и SDK проверены. Использованы API 37.0, Build Tools 36.0.0, Platform Tools 37.0.3, Command-line Tools 22.0, Gradle 9.4.0 и Temurin 17.0.21.1. Для сборок заданы пользовательские `ANDROID_HOME`, `JAVA_HOME` и `PATH`. Для Java вне Gradle используйте `& "$env:JAVA_HOME\bin\java.exe"`.
- GitHub, Hugging Face, PyPI, npm, Maven Central и Google Maven доступны. Виртуализация включена. Установлено 32 ГиБ ОЗУ, на системном диске около 378 ГиБ свободно.

После смены аккаунта ChatGPT полностью перезапустите Codex, чтобы он подхватил постоянный `PATH`. Запустите проверку из корня проекта в PowerShell 7.

```powershell
pwsh -NoProfile -File .\scripts\check_environment.ps1 -Smoke
```

Подготовка ограничена окружением и проверками на временных примерах. Подробный инвентарный отчёт хранится локально в `ENVIRONMENT.local.md`.
