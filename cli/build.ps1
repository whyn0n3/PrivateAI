$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    & .venv/Scripts/python.exe -m PyInstaller --clean --noconfirm --onefile --name PrivateAI-Windows-x64 --hidden-import keyring.backends.Windows cli/main.py
    if ($LASTEXITCODE) { throw 'Ошибка сборки EXE' }
    & ./dist/PrivateAI-Windows-x64.exe --help
    if ($LASTEXITCODE) { throw 'EXE не запускается' }
} finally { Pop-Location }
