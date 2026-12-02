# Установка PrivateAI в Windows
1. Скачайте `PrivateAI-Windows-x64-unsigned.exe` и `SHA256SUMS` со страницы [Obsidian beta.2](https://github.com/whyn0n3/PrivateAI/releases/tag/v0.1.0-beta.2) в отдельную пользовательскую папку.
2. Откройте в ней PowerShell. Сверьте SHA-256 именно для этого EXE и переименуйте проверенный файл для команд ниже:
   ```powershell
   $line = @(Select-String -Path .\SHA256SUMS -Pattern '^([0-9a-f]{64})  PrivateAI-Windows-x64-unsigned\.exe$')
   if ($line.Count -ne 1 -or (Get-FileHash .\PrivateAI-Windows-x64-unsigned.exe).Hash -ne $line[0].Matches[0].Groups[1].Value) { throw 'Контрольная сумма не совпала' }
   Rename-Item .\PrivateAI-Windows-x64-unsigned.exe PrivateAI-Windows-x64.exe
   .\PrivateAI-Windows-x64.exe --help
   ```
   SHA из архива проверяет целостность. Происхождение проверяйте по репозиторию, SHA коммита и успешному run. Артефакт PR не имеет подписи владельца. Для подписанного выпуска дополнительно проверьте `Get-AuthenticodeSignature .\PrivateAI-Windows-x64.exe` и издателя. Программа не требует установки Python и прав администратора.
3. Получите у администратора адрес `https://…` и одноразовое приглашение. В этом PowerShell:
   ```powershell
   $env:PRIVATEAI_SERVER='https://ваш-домен'
   .\PrivateAI-Windows-x64.exe register имя
   .\PrivateAI-Windows-x64.exe login имя --device Ноутбук
   .\PrivateAI-Windows-x64.exe status
   .\PrivateAI-Windows-x64.exe tui
   ```
   Пароль и приглашение вводятся в скрытом приглашении, не как аргументы. Переменная сервера действует в текущем процессе PowerShell. Если уже есть аккаунт, пропустите `register`. При работе с локальным Mock используйте `http://127.0.0.1:8000`. Код 401 означает необходимость нового входа; при ошибке TLS проверьте домен и сертификат без отключения проверки.
4. Чтобы выйти и отозвать сессию, выполните `.\PrivateAI-Windows-x64.exe logout` для того же адреса. Удаление одного EXE не отзывает сессию. Для обновления сначала завершите клиент и проверьте новый артефакт; автоматической установки обновлений нет.
