$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    $versionArgs = @()
    New-Item -ItemType Directory -Force build | Out-Null
    & .venv/Scripts/python.exe build-scripts/python-notices.py build/THIRD-PARTY-NOTICES.txt cli/requirements.txt
    if ($LASTEXITCODE) { throw 'Не удалось собрать лицензии клиентских зависимостей' }
    if ($env:PRIVATEAI_BUILD_TAG) {
        if ($env:PRIVATEAI_BUILD_TAG -cnotmatch '^v(0\.1\.0-beta\.[123]|(?:0|[1-9][0-9]{0,2})(?:\.(?:0|[1-9][0-9]{0,2})){2})$') { throw 'Неверная версия тега' }
        New-Item -ItemType Directory -Force build | Out-Null
        $Matches[1] | Set-Content -Encoding ascii build/release-version.txt
        $versionArgs = @('--add-data', 'build/release-version.txt:shared')
    }
    & .venv/Scripts/python.exe -m PyInstaller --clean --noconfirm --onefile --paths . --collect-all textual --add-data 'design/tokens/theme.json:design/tokens' --add-data 'cli/replace.ps1:cli' --add-data 'cli/ocr.ps1:cli' --add-data 'build/THIRD-PARTY-NOTICES.txt:cli' @versionArgs --icon design/icons/privateai.ico --name PrivateAI-Windows-x64 --hidden-import keyring.backends.Windows cli/main.py
    if ($LASTEXITCODE) { throw 'Ошибка сборки EXE' }
    & ./dist/PrivateAI-Windows-x64.exe --help
    if ($LASTEXITCODE) { throw 'EXE не запускается' }
} finally { Pop-Location }
