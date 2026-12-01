#Requires -Version 7.0
<#
.SYNOPSIS
    Checks the Windows development environment for PrivateAI.
.DESCRIPTION
    Checks tools, persistent settings, services, and GitHub access. Use -Smoke
    to build and run temporary test programs and a Linux container.
    Returns exit code 1 if any check fails.
.EXAMPLE
    pwsh -NoProfile -File .\scripts\check_environment.ps1 -Smoke
#>
[CmdletBinding()]
param([switch]$Smoke)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$repo = Split-Path -Parent $PSScriptRoot
$script:failures = 0

function Find-Application {
    param([string]$Name, [string[]]$Fallbacks = @())

    $application = Get-Command $Name -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($application) { return $application.Source }
    foreach ($path in $Fallbacks) {
        if (Test-Path -LiteralPath $path -PathType Leaf) { return $path }
    }
}

function Invoke-Tool {
    param([string]$File, [string[]]$Arguments = @())

    if (-not $File) { throw 'Required executable is unavailable' }
    $lines = @(& $File @Arguments 2>&1 | ForEach-Object { "$_" -replace '\x00', '' })
    if ($LASTEXITCODE -ne 0) { throw ('{0} exit code {1}' -f (Split-Path $File -Leaf), $LASTEXITCODE) }
    return $lines
}

function Test-Check {
    param([string]$Name, [scriptblock]$Action)

    try {
        $details = @(& $Action) -join ', '
        Write-Output "[OK] $Name | $details"
    } catch {
        $script:failures++
        $reason = $_.Exception.Message
        if ($reason -notmatch '^(Required |Expected |Missing |HTTP [0-9]|[A-Za-z0-9_.-]+ exit code -?[0-9]+$)') {
            $reason = $_.Exception.GetType().Name
        }
        Write-Output "[FAIL] $Name | $reason"
    }
}

function Get-Revision {
    param([string]$Directory)

    $file = Join-Path $Directory 'source.properties'
    if (Test-Path -LiteralPath $file -PathType Leaf) {
        $match = Select-String -LiteralPath $file -Pattern '^Pkg\.Revision\s*=\s*([0-9.]+)$' | Select-Object -First 1
        if ($match) { return $match.Matches[0].Groups[1].Value }
    }
    throw 'Missing SDK package revision'
}

function Get-PersistentValue {
    param([string]$Name)

    $value = [Environment]::GetEnvironmentVariable($Name, 'User')
    if ($value) { return $value }
    return [Environment]::GetEnvironmentVariable($Name, 'Machine')
}

$windowsApps = Join-Path $env:LOCALAPPDATA 'Microsoft\WindowsApps'
$git = Find-Application 'git.exe'
$gh = Find-Application 'gh.exe' @((Join-Path $env:ProgramFiles 'GitHub CLI\gh.exe'))
$installedPwsh = @(
    (Join-Path $env:ProgramFiles 'PowerShell\7\pwsh.exe')
    (Join-Path $windowsApps 'pwsh.exe')
) | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
$wsl = Find-Application 'wsl.exe'
$docker = Find-Application 'docker.exe'
$gradle = Find-Application 'gradle.bat'
$node = Find-Application 'node.exe'
$npm = Find-Application 'npm.cmd'
$ssh = Find-Application 'ssh.exe'
$studio = Join-Path $env:ProgramFiles 'Android\Android Studio'
$vswhere = Join-Path ([Environment]::GetEnvironmentVariable('ProgramFiles(x86)')) 'Microsoft Visual Studio\Installer\vswhere.exe'
$vsLookup = @('-latest', '-products', '*', '-requires', 'Microsoft.VisualStudio.Component.VC.Tools.x86.x64')
$androidHome = Get-PersistentValue 'ANDROID_HOME'
$javaHome = Get-PersistentValue 'JAVA_HOME'
$sdk = $androidHome ?? (Join-Path $env:LOCALAPPDATA 'Android\Sdk')
$platformTools = Join-Path $sdk 'platform-tools'
$cliTools = Join-Path $sdk 'cmdline-tools\latest'
$adb = Join-Path $platformTools 'adb.exe'
$sdkmanager = Join-Path $cliTools 'bin\sdkmanager.bat'
$buildTools = Join-Path $sdk 'build-tools\36.0.0'
$ubuntu = 'Ubuntu-24.04'

$python = Find-Application 'python3.12.exe'
$pythonArgs = @()
if (-not $python) {
    $launcher = Find-Application 'py.exe'
    try {
        if ((Invoke-Tool $launcher @('-3.12', '--version')) -match '^Python 3\.12\.') {
            $python = $launcher
            $pythonArgs = @('-3.12')
        }
    } catch {
        $python = $null
    }
}
if (-not $python) {
    try {
        $candidate = Invoke-Tool (Find-Application 'uv.exe') @('python', 'find', '--no-python-downloads', '3.12') |
            Select-Object -Last 1
        if ($candidate -and (Test-Path -LiteralPath $candidate -PathType Leaf)) { $python = $candidate }
    } catch {
        $python = $null
    }
}

if ($javaHome) { $env:JAVA_HOME = $javaHome }
if ($androidHome) { $env:ANDROID_HOME = $androidHome }
$env:GH_PROMPT_DISABLED = '1'
$env:GIT_TERMINAL_PROMPT = '0'
$env:WSL_UTF8 = '1'

Write-Output '=== Windows and tools ==='
Test-Check 'Windows, RAM and disk' {
    $os = Get-CimInstance Win32_OperatingSystem
    $projectDisk = [IO.Path]::GetPathRoot($repo).TrimEnd('\')
    $drive = Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='$projectDisk'"
    '{0} build {1}; RAM {2:N1} GiB total, {3:N1} GiB free; {4} {5:N1} GiB free' -f
        $os.Caption, $os.BuildNumber, ($os.TotalVisibleMemorySize / 1MB),
        ($os.FreePhysicalMemory / 1MB), $drive.DeviceID, ($drive.FreeSpace / 1GB)
}
Test-Check 'Hardware virtualization' {
    $firmware = (Get-CimInstance Win32_Processor).VirtualizationFirmwareEnabled -contains $true
    $running = (Get-CimInstance Win32_ComputerSystem).HypervisorPresent
    if (-not ($firmware -or $running)) { throw 'Expected firmware virtualization or a running hypervisor' }
    "firmware virtualization=$firmware; hypervisor active=$running"
}
Test-Check 'PowerShell 7' {
    $version = Invoke-Tool $installedPwsh @('-NoProfile', '-Command', '$PSVersionTable.PSVersion.ToString()')
    if ($version -notmatch '^7\.') { throw 'Expected a standalone PowerShell 7' }
    "Windows installation $version; current shell $($PSVersionTable.PSVersion)"
}
Test-Check 'Windows Terminal' {
    $package = Get-AppxPackage Microsoft.WindowsTerminal | Select-Object -First 1
    if (-not $package -or $package.Status -ne 'Ok' -or
        -not (Test-Path -LiteralPath (Join-Path $windowsApps 'wt.exe'))) {
        throw 'Missing a healthy Windows Terminal package or launcher'
    }
    $package.Version
}
Test-Check 'Winget' { Invoke-Tool (Find-Application 'winget.exe') @('--version') | Select-Object -First 1 }
Test-Check 'Visual Studio Code' { Invoke-Tool (Find-Application 'code.cmd') @('--version') | Select-Object -First 1 }
Test-Check 'Node.js LTS' {
    $version = Invoke-Tool $node @('-p', 'process.release.lts ? process.version + " " + process.release.lts : ""')
    if ($version -notmatch '^v\d+\.\d+\.\d+\s+\w+') { throw 'Expected an LTS release of Node.js' }
    $version
}
Test-Check 'npm' { Invoke-Tool $npm @('--version') | Select-Object -First 1 }
Test-Check 'Python 3.12' {
    $version = Invoke-Tool $python ($pythonArgs + @('--version'))
    if ($version -notmatch '^Python 3\.12\.') { throw 'Expected Python 3.12' }
    $version
}
Test-Check 'pip and venv for Python 3.12' {
    $version = Invoke-Tool $python ($pythonArgs + @('-m', 'pip', '--version'))
    if ($version -notmatch '^pip \S+ .+\(python 3\.12\)') { throw 'Expected pip for Python 3.12' }
    ($version -split ' ')[0..1] -join ' '
    Invoke-Tool $python ($pythonArgs + @('-c', 'import venv; print("venv import OK")'))
}
Test-Check 'OpenSSH client' { Invoke-Tool $ssh @('-V') | Select-Object -First 1 }
Test-Check 'MSVC' {
    $version = Invoke-Tool $vswhere ($vsLookup + @('-property', 'installationVersion'))
    if ($version -notmatch '^\d+\.\d+') { throw 'Missing an MSVC x64 toolchain' }
    "Visual Studio installation $version"
}

Write-Output '=== Git and GitHub ==='
Test-Check 'Git' { Invoke-Tool $git @('--version') | Select-Object -First 1 }
Test-Check 'GitHub CLI' { Invoke-Tool $gh @('--version') | Select-Object -First 1 }
Test-Check 'Git identity and credential helper' {
    foreach ($key in @('user.name', 'user.email', 'credential.helper')) {
        $value = Invoke-Tool $git @('-C', $repo, 'config', '--get', $key)
        if (-not $value) { throw 'Missing Git identity or credential helper' }
    }
    'user.name, user.email and credential.helper configured'
}
Test-Check 'GitHub authorization' {
    $null = Invoke-Tool $gh @('auth', 'status', '--hostname', 'github.com')
    'authenticated at github.com'
}
Test-Check 'GitHub SSH authentication' {
    if (-not $ssh) { throw 'Required OpenSSH client is unavailable' }
    $output = @(& $ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes -o UpdateHostKeys=no -o ConnectTimeout=8 git@github.com 2>&1 |
        ForEach-Object { "$_" })
    if ($LASTEXITCODE -ne 1 -or -not ($output -match 'successfully authenticated')) {
        throw 'Expected GitHub to accept the SSH identity using an existing trusted host key'
    }
    'existing trusted host key and SSH identity accepted'
}
Test-Check 'PrivateAI origin and GitHub permissions' {
    $origin = Invoke-Tool $git @('-C', $repo, 'remote', 'get-url', 'origin') | Select-Object -First 1
    $pattern = '^(?:https://(?:[^/@\s]+@)?github\.com/|ssh://git@github\.com/|git@github\.com:)([A-Za-z0-9_.-]+/PrivateAI)(?:\.git)?/?$'
    if ($origin -notmatch $pattern) { throw 'Expected origin to point to a GitHub PrivateAI repository' }
    $slug = $Matches[1]
    $permissions = Invoke-Tool $gh @('api', '--hostname', 'github.com', "repos/$slug",
        '--jq', '[.private, .permissions.pull, .permissions.push] | map(tostring) | join(",")')
    if ($permissions -ne 'true,true,true') { throw 'Expected a private repository and GitHub pull and push permissions' }
    $null = Invoke-Tool $git @('-C', $repo, '-c', 'credential.interactive=false', 'ls-remote', '--exit-code', 'origin', 'HEAD')
    'private; read and write permitted; remote HEAD read over Git'
}

Write-Output '=== WSL, Docker and Android ==='
Test-Check 'WSL' {
    $version = Invoke-Tool $wsl @('--version') | Where-Object { $_ -match 'WSL[^:]*:\s*\d+' } | Select-Object -First 1
    if (-not $version) { throw 'Expected a versioned WSL installation' }
    $version.Trim()
}
Test-Check 'Ubuntu 24.04 on WSL 2' {
    $distros = Invoke-Tool $wsl @('--list', '--verbose')
    if (-not ($distros -match "^\s*\*?\s*$ubuntu\s+.*\s+2\s*$")) { throw 'Missing the Ubuntu-24.04 WSL 2 distribution' }
    $release = Invoke-Tool $wsl @('-d', $ubuntu, '--exec', '/usr/bin/lsb_release', '-ds')
    $uid = Invoke-Tool $wsl @('-d', $ubuntu, '--exec', '/usr/bin/id', '-u') | Select-Object -Last 1
    $kernel = Invoke-Tool $wsl @('-d', $ubuntu, '--exec', '/usr/bin/uname', '-r')
    if ($release -notmatch '^Ubuntu 24\.04' -or $uid -notmatch '^[1-9]\d*$' -or $kernel -notmatch 'WSL2') {
        throw 'Expected Ubuntu 24.04 to start under a regular Linux account'
    }
    "$release; kernel $kernel; default login is non-root"
}
Test-Check 'Docker Desktop and Linux engine' {
    $desktop = @(
        (Join-Path $env:LOCALAPPDATA 'Programs\DockerDesktop\Docker Desktop.exe')
        (Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe')
    ) | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
    if (-not $desktop) { throw 'Missing Docker Desktop' }
    $engine = Invoke-Tool $docker @('info', '--format', '{{.OSType}} {{.ServerVersion}}')
    if ($engine -notmatch '^linux\s+\d') { throw 'Expected a running Linux Docker engine' }
    "Desktop $((Get-Item -LiteralPath $desktop).VersionInfo.ProductVersion); engine $engine"
}
Test-Check 'Docker Compose' { Invoke-Tool $docker @('compose', 'version') | Select-Object -First 1 }
Test-Check 'Android Studio and bundled JDK' {
    $ide = Get-Content -LiteralPath (Join-Path $studio 'product-info.json') -Raw | ConvertFrom-Json
    if (-not (Test-Path -LiteralPath (Join-Path $studio 'bin\studio64.exe'))) { throw 'Missing the Android Studio executable' }
    $jbr = Invoke-Tool (Join-Path $studio 'jbr\bin\javac.exe') @('-version')
    "$($ide.buildNumber); JetBrains Runtime $jbr"
}
Test-Check 'JAVA_HOME and JDK' {
    if (-not $javaHome) { throw 'Missing persistent JAVA_HOME' }
    Invoke-Tool (Join-Path $javaHome 'bin\javac.exe') @('-version')
}
Test-Check 'Gradle' {
    $output = Invoke-Tool $gradle @('--version')
    $version = $output | Where-Object { $_ -match '^Gradle \d' } | Select-Object -First 1
    if (-not $version) { throw 'Missing Gradle version' }
    $version
    $output | Where-Object { $_ -match '^Launcher JVM:' } | Select-Object -First 1
}
Test-Check 'ANDROID_HOME and Android SDK platform' {
    if (-not $androidHome) { throw 'Missing persistent ANDROID_HOME' }
    $platform = Join-Path $sdk 'platforms\android-37.0'
    if (-not (Test-Path -LiteralPath (Join-Path $platform 'android.jar'))) { throw 'Missing Android SDK platform 37.0' }
    "API 37.0 revision $(Get-Revision $platform)"
}
Test-Check 'Android SDK Build Tools' {
    $null = Invoke-Tool (Join-Path $buildTools 'aapt2.exe') @('version')
    $null = Invoke-Tool (Join-Path $buildTools 'apksigner.bat') @('version')
    Get-Revision $buildTools
}
Test-Check 'Android SDK Platform Tools and ADB' {
    $version = Invoke-Tool $adb @('version') | Where-Object { $_ -match '^Android Debug Bridge version' } |
        Select-Object -First 1
    $devices = @(Invoke-Tool $adb @('devices') | Where-Object { $_ -match '\s+device$' }).Count
    "Platform Tools $(Get-Revision $platformTools); $version; online devices: $devices"
}
Test-Check 'Android SDK Command-line Tools' {
    $null = Invoke-Tool $sdkmanager @("--sdk_root=$sdk", '--version')
    Get-Revision $cliTools
}
Test-Check 'Android Emulator acceleration' {
    $emulator = Join-Path $sdk 'emulator'
    $status = Invoke-Tool (Join-Path $emulator 'emulator.exe') @('-accel-check')
    if (-not ($status -match '^0$')) { throw 'Expected available hardware acceleration for the Android Emulator' }
    "Emulator $(Get-Revision $emulator)"
    $status | Where-Object { $_ -match '^\w+\([\d.]+\) is installed and usable\.$' } | Select-Object -First 1
}
Test-Check 'Persistent PATH for GitHub CLI and Android tools' {
    $entries = @(
        [Environment]::GetEnvironmentVariable('Path', 'Machine') -split ';'
        [Environment]::GetEnvironmentVariable('Path', 'User') -split ';'
    ) | Where-Object { $_ } | ForEach-Object { [Environment]::ExpandEnvironmentVariables($_).Trim().Trim('"').TrimEnd('\') }
    if (-not $gh -or (Split-Path $gh) -notin $entries -or
        $platformTools -notin $entries -or (Split-Path $sdkmanager) -notin $entries) {
        throw 'Missing GitHub CLI or Android tool directories in persistent PATH'
    }
    'gh, adb and sdkmanager directories present'
}

Write-Output '=== Public services ==='
$services = [ordered]@{
    GitHub = 'https://api.github.com/'
    'Hugging Face' = 'https://huggingface.co/api/models?limit=1'
    PyPI = 'https://pypi.org/simple/pip/'
    npm = 'https://registry.npmjs.org/npm/latest'
    'Maven Central' = 'https://repo.maven.apache.org/maven2/org/apache/maven/maven-model/maven-metadata.xml'
    'Google Maven' = 'https://dl.google.com/dl/android/maven2/master-index.xml'
}
foreach ($service in $services.GetEnumerator()) {
    Test-Check $service.Key {
        $response = Invoke-WebRequest -Method Head -Uri $service.Value -TimeoutSec 15 -SkipHttpErrorCheck
        if ($response.StatusCode -eq 405) {
            $response = Invoke-WebRequest -Uri $service.Value -TimeoutSec 15 -SkipHttpErrorCheck
        }
        if ($response.StatusCode -lt 200 -or $response.StatusCode -ge 400) {
            throw "HTTP $([int]$response.StatusCode)"
        }
        "HTTP $([int]$response.StatusCode)"
    }
}

if ($Smoke) {
    Write-Output '=== Build and runtime smoke tests ==='
    $temp = (Resolve-Path -LiteralPath ([IO.Path]::GetTempPath())).Path.TrimEnd('\')
    $runName = 'privateai-env-' + [Guid]::NewGuid().ToString('N')
    $scratch = Join-Path $temp $runName
    $null = New-Item -ItemType Directory -Path $scratch
    try {
        Test-Check 'Python program in a new venv' {
            $venv = Join-Path $scratch 'venv'
            $null = Invoke-Tool $python ($pythonArgs + @('-m', 'venv', $venv))
            $venvPython = Join-Path $venv 'Scripts\python.exe'
            $null = Invoke-Tool $venvPython @('-m', 'pip', '--version')
            Invoke-Tool $venvPython @('-c', 'import sqlite3, ssl, sys; assert sys.version_info[:2] == (3, 12) and sys.prefix != sys.base_prefix; assert sqlite3.connect(":memory:").execute("select 42").fetchone() == (42,); print("Python, venv, pip, SSL and SQLite OK")')
        }
        Test-Check 'Linux container through Docker Compose' {
            $composeFile = Join-Path $scratch 'compose.yaml'
            Set-Content -LiteralPath $composeFile -Encoding utf8 -Value @'
services:
  probe:
    image: hello-world
'@
            $composeArgs = @('compose', '--project-name', $runName, '--file', $composeFile)
            try {
                $output = Invoke-Tool $docker ($composeArgs + @('run', '--rm', '--no-deps', 'probe'))
                if (-not ($output -match '^Hello from Docker!')) { throw 'Expected output from the hello-world container' }
            } finally {
                $null = Invoke-Tool $docker ($composeArgs + @('down'))
            }
            'hello-world ran and the Compose project was removed'
        }
        Test-Check 'Android debug APK build and signature' {
            $project = Join-Path $scratch 'android'
            $java = Join-Path $project 'src\main\java\org\example\environmentprobe'
            $null = New-Item -ItemType Directory -Path $java -Force
            Set-Content -LiteralPath (Join-Path $project 'settings.gradle') -Encoding utf8 -Value @'
pluginManagement {
    repositories {
        google()
        mavenCentral()
        gradlePluginPortal()
    }
}
dependencyResolutionManagement {
    repositories {
        google()
        mavenCentral()
    }
}
rootProject.name = 'environment-probe'
'@
            Set-Content -LiteralPath (Join-Path $project 'build.gradle') -Encoding utf8 -Value @'
plugins {
    id 'com.android.application' version '9.1.1'
}
android {
    namespace = 'org.example.environmentprobe'
    compileSdk { version = release(37) }
    buildToolsVersion = '36.0.0'
    defaultConfig {
        applicationId = 'org.example.environmentprobe'
        minSdk = 23
        targetSdk = 37
        versionCode = 1
        versionName = '1.0'
    }
}
'@
            Set-Content -LiteralPath (Join-Path $project 'src\main\AndroidManifest.xml') -Encoding utf8 -Value @'
<manifest xmlns:android="http://schemas.android.com/apk/res/android">
    <application android:label="Environment probe">
        <activity android:name=".ProbeActivity" android:exported="true">
            <intent-filter>
                <action android:name="android.intent.action.MAIN"/>
                <category android:name="android.intent.category.LAUNCHER"/>
            </intent-filter>
        </activity>
    </application>
</manifest>
'@
            Set-Content -LiteralPath (Join-Path $java 'ProbeActivity.java') -Encoding utf8 -Value @'
package org.example.environmentprobe;

public final class ProbeActivity extends android.app.Activity {}
'@
            $null = Invoke-Tool $gradle @('--no-daemon', '--console=plain', '--project-dir', $project, 'assembleDebug')
            $apk = Join-Path $project 'build\outputs\apk\debug\environment-probe-debug.apk'
            if (-not (Test-Path -LiteralPath $apk -PathType Leaf)) { throw 'Missing the assembled APK' }
            $null = Invoke-Tool (Join-Path $buildTools 'apksigner.bat') @('verify', $apk)
            $metadata = Invoke-Tool (Join-Path $buildTools 'aapt2.exe') @('dump', 'badging', $apk)
            if (-not ($metadata -match "^package: name='org\.example\.environmentprobe'")) {
                throw 'Expected package metadata in the assembled APK'
            }
            'Gradle assembleDebug, APK metadata and signature verified'
        }
        Test-Check 'Windows x64 EXE build and launch' {
            $vs = Invoke-Tool $vswhere ($vsLookup + @('-property', 'installationPath')) | Select-Object -First 1
            if (-not $vs) { throw 'Missing an MSVC x64 installation' }
            Import-Module (Join-Path $vs 'Common7\Tools\Microsoft.VisualStudio.DevShell.dll')
            Enter-VsDevShell -VsInstallPath $vs -SkipAutomaticLocation -DevCmdArguments '-arch=x64 -host_arch=x64' | Out-Null
            $project = Join-Path $scratch 'windows'
            $null = New-Item -ItemType Directory -Path $project
            Set-Content -LiteralPath (Join-Path $project 'smoke.c') -Encoding ascii -Value @'
#include <stdio.h>

int main(void) {
    puts("windows-exe-ok");
    return 0;
}
'@
            Push-Location -LiteralPath $project
            try {
                $null = Invoke-Tool (Find-Application 'cl.exe') @('/nologo', '/W4', '/WX', '/Fe:smoke.exe', 'smoke.c')
                $output = Invoke-Tool (Join-Path $project 'smoke.exe')
                if ($output -ne 'windows-exe-ok') { throw 'Expected output from the built Windows EXE' }
            } finally {
                Pop-Location
            }
            "MSVC x64 compile, link and launch; Windows SDK $($env:WindowsSDKVersion.TrimEnd('\'))"
        }
    } finally {
        $resolved = (Resolve-Path -LiteralPath $scratch).Path
        if ((Split-Path -Parent $resolved) -eq $temp -and (Split-Path -Leaf $resolved) -eq $runName) {
            Remove-Item -LiteralPath $resolved -Recurse -Force
        }
    }
}

Write-Output "Failed checks: $script:failures"
exit [int]($script:failures -ne 0)
