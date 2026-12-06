![PrivateAI — свой сервер, терминал и Android](design/logos/banner.svg)

# PrivateAI

PrivateAI соединяет Windows-терминал и Android с вашим сервером `llama.cpp`. Один аккаунт видит свои диалоги на обоих устройствах. Доступ к рабочему столу и файлам подтверждается на компьютере: сервер не может запустить локальный инструмент сам.

**[PrivateAI Obsidian v0.1.0-beta.2](https://github.com/whyn0n3/PrivateAI/releases/tag/v0.1.0-beta.2)** · [Состав и ограничения](docs/releases/v0.1.0-beta.2.md) · [Развёртывание на A5000](docs/FIRST_SERVER.md) · [Матрица готовности](docs/COMPLIANCE.md). Предварительная поставка содержит EXE без Authenticode и устанавливаемый debug APK. Испытания целевой модели на A5000 ещё не выполнены.

| Хочу… | С чего начать |
|---|---|
| Подключиться к существующему серверу | [Первый диалог](docs/USER_GUIDE.md) · [Windows EXE](docs/INSTALL_WINDOWS.md) · [Android APK](docs/INSTALL_ANDROID.md) |
| Работать с проектом или приложением | [Команды TUI](docs/CLI_SETUP.md) · [Агент и восстановление](docs/AGENT_GUIDE.md) · [Computer Use и разрешения](docs/COMPUTER_USE.md) |
| Развернуть свой сервер | [До аренды](docs/RENTAL_CHECKLIST.md) · [Первый запуск](docs/FIRST_SERVER.md) · [Сеть и TLS](docs/NETWORK_SETUP.md) · [Приёмка GPU](docs/SERVER_ACCEPTANCE.md) |
| Обслуживать установку | [Консоль](docs/ADMIN_GUIDE.md) · [База и восстановление](docs/POSTGRES.md) · [Диагностика](docs/TROUBLESHOOTING.md) |
| Проверить код и сборку | [Разработка](docs/DEVELOPMENT.md) · [API](docs/API.md) · [Лицензии](docs/DEPENDENCIES.md) · [Процедура выпуска](docs/RELEASE.md) |

### PrivateAI Obsidian · beta.2

[Описание обновления](docs/releases/v0.1.0-beta.2.md) · [Дизайн-система](DESIGN_SYSTEM.md) · [PR №2](https://github.com/whyn0n3/PrivateAI/pull/2)

| Интерфейс | До | После |
|---|---|---|
| Android | [Исходный чат](docs/screenshots/redesign/android-before.png) | [Новый диалог](docs/screenshots/redesign/android-new.png) · [Ответ и редактор](docs/screenshots/redesign/android-after.png) |
| Терминал | [Исходная компоновка](docs/screenshots/redesign/tui-before.svg) | [Рабочее пространство](docs/screenshots/redesign/tui-after.svg) |
| Веб-консоль | [Единая страница](docs/screenshots/redesign/admin-before.png) | [Обзор сервера](docs/screenshots/redesign/admin-after.png) · [Светлая тема при 390 px](docs/screenshots/redesign/admin-mobile.png) |
| Computer Use | [Исходная панель](docs/screenshots/redesign/computer-before.png) | [Компактная панель](docs/screenshots/redesign/computer-after.png) · [Центр управления](docs/screenshots/redesign/computer-center.png) |

<img src="docs/screenshots/redesign/android-after.png" height="300" alt="Чат на Android с явно обозначенным Mock-ответом"> <img src="docs/screenshots/redesign/computer-after.png" width="360" alt="Компактная панель на синтетическом Windows-маршруте">

<details><summary>Анимации веб-консоли — открыть демонстрации</summary>

Кадры сняты в Edge на локальном тестовом API после финальной полировки. Первая запись показывает переход от обзора к палитре команд, вторая — открытие формы на странице пользователей. Записи замедлены, чтобы был виден переход.

![Открытие палитры команд](docs/screenshots/redesign/command-palette.gif)
![Открытие формы создания аккаунта](docs/screenshots/redesign/create-account.gif)

</details>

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

![Терминал PrivateAI: проверка на синтетическом диалоге](docs/screenshots/redesign/tui-after.svg)

[Веб-консоль](docs/ADMIN_GUIDE.md) доступна у запущенного API по `/admin/`. [Управление устройствами, ключами и экспорт из CLI](docs/CLI_SETUP.md).

![Панель PrivateAI: тестовые аккаунты, Mock Inference](docs/screenshots/redesign/admin-after.png)

Если EXE ещё не собран, замените `.\dist\PrivateAI-Windows-x64.exe` на `.\.venv\Scripts\python.exe -m cli.main`. Для сборки установите `pyinstaller==6.22.3` в `.venv` и выполните `pwsh -File cli/build.ps1`. В Linux используйте `.venv/bin/python`; для сохранения входа нужен рабочий системный keyring.

**Проверка:** `.\.venv\Scripts\python.exe -m pip install pytest==9.2.0`, затем `.\.venv\Scripts\python.exe -m pytest -q`. Ошибка подключения обычно означает, что первое окно закрыто; проверьте `Invoke-RestMethod http://127.0.0.1:8000/ready`.

[API](docs/API.md) · [Модели](docs/MODEL_SELECTION.md) · [Подключение движка](docs/MODEL_SETUP.md) · [Состояние](PROJECT_STATUS.md) · [Продолжение разработки](HANDOFF.md)

Экспериментальная миграция Qwen4 ведётся в feature/qwen4-migration. Кандидат, профили оборудования и результаты приёмки описаны в [QWEN4_MIGRATION.md](docs/QWEN4_MIGRATION.md). Рабочий профиль по умолчанию — Qwen3.5-4B Heretic.
