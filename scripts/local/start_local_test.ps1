param([ValidateSet('Fast','Reasoning')]$Profile='Fast',[ValidateSet('9B','4B','Qwen4')]$Model='4B',[int]$Context=4096,[int]$Layers=99,[switch]$TextOnly,[switch]$NoPrompt)
$flags = @(if ($TextOnly) { '--text-only' })
& "$PSScriptRoot/../../.venv/Scripts/python.exe" "$PSScriptRoot/profile.py" start --model $Model --profile $Profile --context $Context --layers $Layers @flags
if ($LASTEXITCODE) { exit $LASTEXITCODE }
Write-Host 'PrivateAI http://127.0.0.1:8000 | Admin http://127.0.0.1:8000/admin/ | llama.cpp http://127.0.0.1:8080/'
if (!$NoPrompt -and (Read-Host 'Open PrivateAI TUI? [y/N]') -eq 'y') {
    & "$PSScriptRoot/../../.venv/Scripts/python.exe" "$PSScriptRoot/open_client.py"
}
