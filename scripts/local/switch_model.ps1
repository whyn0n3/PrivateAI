param([Parameter(Mandatory)][ValidateSet('Qwen4','4B','9B')]$Model)
$ErrorActionPreference = 'Stop'
& "$PSScriptRoot/stop_local_test.ps1"
if ($LASTEXITCODE) { exit $LASTEXITCODE }
& "$PSScriptRoot/start_local_test.ps1" -Model $Model -NoPrompt
exit $LASTEXITCODE
