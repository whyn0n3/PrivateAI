# Сборка EXE из исходников
В проверенном checkout на Windows x64, из корневого каталога:
```powershell
python3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r cli/requirements.txt -r server/requirements.txt pyinstaller==6.22.3 pytest==9.2.0
pwsh -NoProfile -File cli/build.ps1
$env:PRIVATEAI_TEST_EXE='dist/PrivateAI-Windows-x64.exe'
.\.venv\Scripts\python.exe -m pytest -q tests/test_cli_http.py
Get-FileHash .\dist\PrivateAI-Windows-x64.exe
```
Если `.venv` уже подготовлена, создание окружения пропускается. Скрипт включает design tokens, Textual и иконку и проверяет запуск `--help`. Тест запускает временный сервер и проверяет запрос именно из EXE. Итоговый файл — `dist/PrivateAI-Windows-x64.exe`. При занятом EXE закройте свои работающие экземпляры и повторите сборку. Для подписи настоящего выпуска см. [RELEASE.md](RELEASE.md).
