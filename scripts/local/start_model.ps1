param([ValidateSet('Fast','Reasoning')]$Profile='Fast',[ValidateSet('9B','4B','Qwen4')]$Model='4B',[int]$Context=4096,[int]$Layers=99,[switch]$TextOnly)
$flags = @(if ($TextOnly) { '--text-only' })
& "$PSScriptRoot/../../.venv/Scripts/python.exe" "$PSScriptRoot/profile.py" model --model $Model --profile $Profile --context $Context --layers $Layers @flags
exit $LASTEXITCODE
