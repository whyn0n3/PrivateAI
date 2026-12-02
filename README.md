![PrivateAI — свой сервер, терминал и Android](design/logos/banner.svg)

# PrivateAI

PrivateAI соединяет Windows-терминал и Android с вашим сервером `llama.cpp`. Один аккаунт видит свои диалоги на обоих устройствах. Доступ к рабочему столу и файлам подтверждается на компьютере: сервер не может запустить локальный инструмент сам.

**Предварительная версия `v0.1.0-beta.1`** · [Состав и ограничения](docs/releases/v0.1.0-beta.1.md) · [Релизы](https://github.com/whyn0n3/PrivateAI/releases) · [Матрица готовности](docs/COMPLIANCE.md). Тестовая поставка содержит EXE без Authenticode и устанавливаемый debug APK. Испытания целевой модели на A5000 ещё не выполнены.

| Хочу… | С чего начать |
|---|---|
| Подключиться к существующему серверу | [Первый диалог](docs/USER_GUIDE.md) · [Windows EXE](docs/INSTALL_WINDOWS.md) · [Android APK](docs/INSTALL_ANDROID.md) |
| Работать с проектом или приложением | [Команды TUI](docs/CLI_SETUP.md) · [Агент и восстановление](docs/AGENT_GUIDE.md) · [Computer Use и разрешения](docs/COMPUTER_USE.md) |
| Развернуть свой сервер | [До аренды](docs/RENTAL_CHECKLIST.md) · [Первый запуск](docs/FIRST_SERVER.md) · [Сеть и TLS](docs/NETWORK_SETUP.md) · [Приёмка GPU](docs/SERVER_ACCEPTANCE.md) |
| Обслуживать установку | [Консоль](docs/ADMIN_GUIDE.md) · [База и восстановление](docs/POSTGRES.md) · [Диагностика](docs/TROUBLESHOOTING.md) |
| Проверить код и сборку | [Разработка](docs/DEVELOPMENT.md) · [API](docs/API.md) · [Лицензии](docs/DEPENDENCIES.md) · [Процедура выпуска](docs/RELEASE.md) |

### Клиенты в работе
<img src="docs/screenshots/android-chat.png" height="300" alt="Чат на эмуляторе Android с тестовым ответом"> <img src="docs/screenshots/computer-panel.png" width="440" alt="Реальная панель разрешений Windows на тестовой форме">

<details><summary>Анимации веб-консоли — открыть демонстрации</summary>

Кадры сняты в Edge на локальном тестовом API. Первая запись показывает открытие палитры с клавиатуры, вторая — диалог создания аккаунта. Записи замедлены, чтобы был виден переход.

![Открытие палитры команд](docs/screenshots/command-palette.gif)
![Открытие формы создания аккаунта](docs/screenshots/create-account.gif)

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

![Терминал PrivateAI: проверка на синтетическом диалоге](docs/screenshots/tui.svg)

[Веб-консоль](docs/ADMIN_GUIDE.md) доступна у запущенного API по `/admin/`. [Управление устройствами, ключами и экспорт из CLI](docs/CLI_SETUP.md).

![Панель PrivateAI: тестовые аккаунты, Mock Inference](docs/screenshots/admin.png)

Если EXE ещё не собран, замените `.\dist\PrivateAI-Windows-x64.exe` на `.\.venv\Scripts\python.exe -m cli.main`. Для сборки установите `pyinstaller==6.22.3` в `.venv` и выполните `pwsh -File cli/build.ps1`. В Linux используйте `.venv/bin/python`; для сохранения входа нужен рабочий системный keyring.

**Проверка:** `.\.venv\Scripts\python.exe -m pip install pytest==9.2.0`, затем `.\.venv\Scripts\python.exe -m pytest -q`. Ошибка подключения обычно означает, что первое окно закрыто; проверьте `Invoke-RestMethod http://127.0.0.1:8000/ready`.

[API](docs/API.md) · [Модели](docs/MODEL_SELECTION.md) · [Подключение движка](docs/MODEL_SETUP.md) · [Состояние](PROJECT_STATUS.md) · [Продолжение разработки](HANDOFF.md)
