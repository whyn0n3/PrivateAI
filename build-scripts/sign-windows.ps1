$ErrorActionPreference = 'Stop'
$exe = (Resolve-Path 'dist/PrivateAI-Windows-x64.exe').Path
$pfxPath = Join-Path $env:RUNNER_TEMP ('privateai-' + [guid]::NewGuid() + '.pfx')
$certificate = $null
try {
    if (-not $env:PRIVATEAI_PFX -or -not $env:PRIVATEAI_PFX_PASSWORD) { throw 'Нет сертификата выпуска' }
    [IO.File]::WriteAllBytes($pfxPath, [Convert]::FromBase64String($env:PRIVATEAI_PFX))
    $password = ConvertTo-SecureString $env:PRIVATEAI_PFX_PASSWORD -AsPlainText -Force
    $certificate = Import-PfxCertificate -FilePath $pfxPath -Password $password -CertStoreLocation Cert:\CurrentUser\My |
        Where-Object HasPrivateKey | Select-Object -First 1
    if (-not $certificate) { throw 'В PFX нет закрытого ключа' }
    $sdk = Join-Path ${env:ProgramFiles(x86)} 'Windows Kits/10/bin'
    $signer = Get-ChildItem "$sdk/*/x64/signtool.exe" | Sort-Object FullName -Descending | Select-Object -First 1
    if (-not $signer) { throw 'Windows SDK signtool не найден' }
    & $signer.FullName sign /sha1 $certificate.Thumbprint /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 $exe
    if ($LASTEXITCODE) { throw 'Не удалось подписать EXE' }
    & $signer.FullName verify /pa /all $exe
    if ($LASTEXITCODE) { throw 'Подпись EXE не прошла проверку' }
} finally {
    if ($certificate) { Remove-Item "Cert:\CurrentUser\My\$($certificate.Thumbprint)" -DeleteKey }
    if (Test-Path $pfxPath) { Remove-Item -LiteralPath $pfxPath }
}
