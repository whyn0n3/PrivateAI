param([string]$Serial)
$devices = @(adb devices -l | Where-Object { $_ -match '^\S+\s+device\s' -and $_ -notmatch '^emulator-' } | ForEach-Object { ($_ -split '\s+')[0] })
if (!$Serial -and $devices.Count -eq 1) { $Serial=$devices[0] }
if (!$Serial -or $Serial -notin $devices) { throw 'Connect and authorize a physical USB device. If multiple devices exist, specify -Serial.' }
adb -s $Serial reverse tcp:8000 tcp:8000
if ($LASTEXITCODE) { exit $LASTEXITCODE }
Write-Host 'PrivateAI Android: http://127.0.0.1:8000. APK installation is a separate confirmation.'
