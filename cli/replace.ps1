param([Parameter(Mandatory)][string]$Target,[Parameter(Mandatory)][string]$Staged,
      [Parameter(Mandatory)][ValidatePattern('^[a-f0-9]{64}$')][string]$Hash,[int]$ParentId)
$ErrorActionPreference='Stop'
try {
    if (Get-Process -Id $ParentId -ErrorAction SilentlyContinue) { Wait-Process -Id $ParentId -Timeout 60 }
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
    Write-Output "Обновление применено. Предыдущий EXE: $backup"
} finally {
    if (Test-Path -LiteralPath $Staged) { Remove-Item -LiteralPath $Staged }
    Remove-Item -LiteralPath $PSCommandPath
}
