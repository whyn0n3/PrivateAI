# Disposable Windows CI runner only: exercise real Authenticode and atomic rollback.
$ErrorActionPreference = 'Stop'
if ($env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or $env:RUNNER_OS -ne 'Windows') {
    throw 'Use a disposable GitHub-hosted Windows runner.'
}
$dir = New-Item -ItemType Directory (Join-Path $env:RUNNER_TEMP ([guid]::NewGuid().ToString()))
$old = Join-Path $dir 'old.exe'
$new = Join-Path $dir 'new.exe'
$target = Join-Path $dir 'PrivateAI.exe'
$ps = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
$cert = New-SelfSignedCertificate -Type CodeSigningCert -Subject "CN=PrivateAI CI $([guid]::NewGuid())" -CertStoreLocation Cert:\CurrentUser\My
try {
    $pub = Export-Certificate -Cert $cert -FilePath (Join-Path $dir 'fixture.cer')
    # CurrentUser\Root can open an interactive trust prompt. Hosted runners are disposable administrators.
    Import-Certificate -FilePath $pub.FullName -CertStoreLocation Cert:\LocalMachine\Root | Out-Null
    foreach ($fixture in @(@($old,'0.1.0'), @($new,'0.1.1'))) {
        $src = Join-Path $dir 'fixture.cs'
        "class Fixture { static void Main() { System.Console.WriteLine(`"PrivateAI $($fixture[1])`"); } }" | Set-Content $src -Encoding ascii
        & "$env:SystemRoot\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo "/out:$($fixture[0])" $src
        if ($LASTEXITCODE) { throw 'Fixture compile failed' }
        $signature = Set-AuthenticodeSignature -FilePath $fixture[0] -Certificate $cert -HashAlgorithm SHA256
        if ($signature.Status -ne 'Valid') { throw $signature.StatusMessage }
    }
    Copy-Item $old $target
    foreach ($version in '0.1.2','0.1.1') {
        $helper = Join-Path $dir 'replace.ps1'
        $stage = Join-Path $dir 'stage.exe'
        Copy-Item cli/replace.ps1 $helper
        Copy-Item $new $stage
        $hash = (Get-FileHash $stage).Hash.ToLower()
        & $ps -NoProfile -NonInteractive -File $helper -Target $target -Staged $stage -Hash $hash -Version $version -ParentId 0
        $result = $LASTEXITCODE
        if ($version -eq '0.1.2') {
            if ($result -eq 0 -or (Get-FileHash $target).Hash -ne (Get-FileHash $old).Hash) { throw 'Rollback failed' }
        } elseif ($result -ne 0 -or (Get-FileHash $target).Hash -ne $hash) { throw 'Install failed' }
    }
} finally {
    Remove-Item "Cert:\LocalMachine\Root\$($cert.Thumbprint)" -ErrorAction SilentlyContinue
    Remove-Item "Cert:\CurrentUser\My\$($cert.Thumbprint)" -DeleteKey
    Remove-Item -LiteralPath $dir.FullName -Recurse -Force
}
exit 0
