[CmdletBinding()]
param([string]$Directory = 'C:\AI\models\qwen4')

$ErrorActionPreference = 'Stop'
$revision = 'cad1f6be6a0dfaf5fa1fbdd47b2f7a18dd547681'
$base = "https://huggingface.co/AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF/resolve/$revision"
$files = [ordered]@{
    'Qwen4-35B-A3B-Uncensored-AD-IQ3_S.gguf' = '1c18a64d3ed618692cd98a254294b570e67575808a6ccba82ec774bde3cb96b5'
    'mmproj-Qwen4-35B-A3B-F16.gguf' = '2cbab98319622627295d8bc182e79e504e5417c868633119fe1c0037561f1855'
}
New-Item -ItemType Directory -Force $Directory | Out-Null
foreach ($name in $files.Keys) {
    $target = Join-Path $Directory $name
    $path = if (Test-Path -LiteralPath $target) { $target } else { "$target.partial" }
    if ($name.StartsWith("mmproj-") -and (Test-Path -LiteralPath $target) -and (Get-FileHash -LiteralPath $target).Hash -eq "96366d806953a079b225b2357bda77c5bed90712d0147e2815f6747667c7bbad") { continue }
    if ($path -ne $target) {
        curl.exe --fail --location --retry 4 --speed-time 90 --speed-limit 1024 --continue-at - --output $path "$base/$name"
        if ($LASTEXITCODE) { throw "Download interrupted ($name). Run again to resume." }
    }
    if ((Get-FileHash -LiteralPath $path).Hash -ne $files[$name]) { throw "SHA-256 mismatch ($name)" }
    if ($path -ne $target) { Move-Item -LiteralPath $path -Destination $target }
}
