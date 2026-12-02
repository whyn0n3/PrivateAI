# PrivateAI
[До аренды](docs/RENTAL_CHECKLIST.md) · [Приёмка RTX A5000](docs/SERVER_ACCEPTANCE.md) · [PostgreSQL, Alembic и миграция](docs/POSTGRES.md)

Предарендный статус по строгому критерию ТЗ: **NOT READY**. Основной серверный путь с PostgreSQL и offline-просмотр Android испытаны без GPU. Непринятые программные требования перечислены в [матрице](docs/COMPLIANCE.md); они не заменены пометкой «нужен GPU».
[Установка EXE](docs/INSTALL_WINDOWS.md) · [Установка APK](docs/INSTALL_ANDROID.md) · [Первый GPU-сервер](docs/FIRST_SERVER.md) · [Диагностика](docs/TROUBLESHOOTING.md)
[Таблица соответствия всем 36 разделам ТЗ и незавершённые критерии](docs/COMPLIANCE.md).
Для выделенного GPU-хоста подготовлен [установщик Ubuntu](docs/SERVER_SETUP.md); применение на арендованной A5000 ещё предстоит проверить. [Черновой PR и проверки GitHub Actions](https://github.com/whyn0n3/PrivateAI/pull/1).

**Новые клиенты:** [Android APK и подключение](docs/ANDROID_BUILD.md) · [редактирование проектов и тесты](docs/AGENT_GUIDE.md) · [локальная панель Computer Use](docs/COMPUTER_USE.md). [Снимок Android-чата на эмуляторе](docs/screenshots/android-chat.png).

<img src="design/logos/privateai.svg" width="64" alt="Знак PrivateAI">

Многопользовательский чат для собственного сервера. В текущем срезе работают терминальный клиент Windows, потоковый API, приглашения и персональная история. Для разработки не нужны GPU или коммерческий API: ответ тестового движка явно помечен `[Mock Inference]`.

## Локальный запуск в Windows PowerShell
Из `C:\Projects\PrivateAI` (первую команду пропустите, если `.venv` уже существует):

```powershell
python3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r server/requirements.txt -r cli/requirements.txt
$env:PRIVATEAI_ENV='development'
$env:PRIVATEAI_INFERENCE='mock'
.\.venv\Scripts\python.exe -m server.store admin
.\.venv\Scripts\python.exe -m uvicorn server.app:app --host 127.0.0.1 --port 8000 --workers 1
```

`server.store admin` нужен один раз. Введите пароль длиной 12–128 символов. В новом окне из той же папки:

```powershell
.\dist\PrivateAI-Windows-x64.exe login admin
.\dist\PrivateAI-Windows-x64.exe ask 'Проверка связи'
.\dist\PrivateAI-Windows-x64.exe history
.\dist\PrivateAI-Windows-x64.exe chat
```

В `chat` команда `/new` начинает отдельный диалог, `/exit` завершает клиент. `invite` выдаёт код для нового пользователя: передайте его приватно, затем пользователь выполняет `register имя` и `login имя`. Для адреса вне этого ПК укажите `--server https://ваш-домен` перед командой. Эта локальная конфигурация не предназначена для публичного развёртывания.

Полноэкранный интерфейс: `.\dist\PrivateAI-Windows-x64.exe tui`. `F2` переключает историю, `F3` — светлую и тёмную темы, `Ctrl+N` создаёт новый диалог, `Ctrl+S` прерывает поток, `Ctrl+Q` выходит. Для терминалов с ограниченной графикой используйте `tui --motion disabled` либо команду `ask`.

![Терминал PrivateAI: проверка на синтетическом диалоге](docs/screenshots/tui.svg)

[Веб-консоль](docs/ADMIN_GUIDE.md) доступна у запущенного API по `/admin/`. [Управление устройствами, ключами и экспорт из CLI](docs/CLI_SETUP.md).

![Панель PrivateAI: тестовые аккаунты, Mock Inference](docs/screenshots/admin.png)

Если EXE ещё не собран, замените `.\dist\PrivateAI-Windows-x64.exe` на `.\.venv\Scripts\python.exe -m cli.main`. Для сборки установите `pyinstaller==6.22.3` в `.venv` и выполните `pwsh -File cli/build.ps1`. В Linux используйте `.venv/bin/python`; для сохранения входа нужен рабочий системный keyring.

**Проверка:** `.\.venv\Scripts\python.exe -m pip install pytest==9.2.0`, затем `.\.venv\Scripts\python.exe -m pytest -q`. Ошибка подключения обычно означает, что первое окно закрыто; проверьте `Invoke-RestMethod http://127.0.0.1:8000/ready`.

[API](docs/API.md) · [Модели](docs/MODEL_SELECTION.md) · [Подключение движка](docs/MODEL_SETUP.md) · [Состояние](PROJECT_STATUS.md) · [Продолжение разработки](HANDOFF.md)
