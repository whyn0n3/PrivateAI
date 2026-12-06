param([Parameter(Mandatory)][string]$Target,[Parameter(Mandatory)][string]$Staged,
      [Parameter(Mandatory)][ValidatePattern('^[a-f0-9]{64}$')][string]$Hash,
      [Parameter(Mandatory)][ValidatePattern('^(?:0\.1\.0-beta\.[123]|\d+\.\d+\.\d+)$')][string]$Version,[int]$ParentId)
$ErrorActionPreference='Stop'
try {
    if ($ParentId -gt 0 -and (Get-Process -Id $ParentId -ErrorAction SilentlyContinue)) { Wait-Process -Id $ParentId -Timeout 60 }
    $old=Get-AuthenticodeSignature -LiteralPath $Target
    $new=Get-AuthenticodeSignature -LiteralPath $Staged
    if ($old.Status -ne 'Valid' -or $new.Status -ne 'Valid' -or
        $new.SignerCertificate.Thumbprint -ne $old.SignerCertificate.Thumbprint) { throw 'Неверная подпись или смена издателя. Обновление отклонено.' }
    if ((Get-FileHash -LiteralPath $Staged).Hash -ne $Hash) { throw 'Контрольная сумма не совпала.' }
    $backup=$Target+'.'+[guid]::NewGuid().ToString('N')+'.previous'
    for ($i=0;;$i++) {
        try { [IO.File]::Replace($Staged,$Target,$backup); break }
        catch [IO.IOException] { if ($i -ge 20) { throw }; Start-Sleep -Milliseconds 250 }
    }
    try {
        $info = New-Object Diagnostics.ProcessStartInfo
        $info.FileName = $Target
        $info.Arguments = '--version'
        $info.UseShellExecute = $false
        $info.EnvironmentVariables['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
        $info.RedirectStandardOutput = $true
        $probe = [Diagnostics.Process]::Start($info)
        try {
            $output = $probe.StandardOutput.ReadToEndAsync()
            if (-not $probe.WaitForExit(30000)) {
                & "$env:SystemRoot\System32\taskkill.exe" /PID $probe.Id /T /F | Out-Null
                throw 'Проверка запуска превысила время ожидания.'
            }
            if ($probe.ExitCode -ne 0 -or $output.Result.Trim() -cne "PrivateAI $Version") {
                throw 'Проверка версии EXE не пройдена.'
            }
        } finally { $probe.Dispose() }
    } catch {
        [IO.File]::Replace($backup,$Target,$Staged)
        throw
    }
    Write-Output "Обновление применено. Предыдущий EXE: $backup"
} finally {
    if (Test-Path -LiteralPath $Staged) { Remove-Item -LiteralPath $Staged }
    Remove-Item -LiteralPath $PSCommandPath
}
