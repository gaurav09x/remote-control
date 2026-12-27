# Watchdog: keep the remote-control host (UDP 47800) and wake helper (UDP 47822) alive.
# Optional. Run it from Scheduled Task "RemoteControl watchdog" every 5 minutes.
# scripts/setup_windows.ps1 can register the task for you.
# It needs no admin rights and runs only while the user is logged in.
$ErrorActionPreference = 'SilentlyContinue'
$Root = Split-Path -Parent $PSScriptRoot
$DataDir = Join-Path $env:LOCALAPPDATA 'RemoteControl'
$Log = Join-Path $DataDir 'watchdog.log'

function Write-Log([string]$msg) {
    $line = "{0} {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $msg
    Add-Content -Path $Log -Value $line -Encoding ASCII
}

# Keep the log small: rotate at 512 KB.
if ((Test-Path $Log) -and ((Get-Item $Log).Length -gt 524288)) {
    Move-Item -Path $Log -Destination ($Log + '.1') -Force
}

$vbs = Join-Path $Root 'scripts\host_hidden.vbs'
if (-not (Test-Path $vbs)) {
    Write-Log "launcher missing at $vbs; skipping"
    exit 0
}

$listen = @(Get-NetUDPEndpoint -LocalPort 47800,47822 -ErrorAction SilentlyContinue |
    Select-Object -ExpandProperty LocalPort -Unique)
$hostUp = $listen -contains 47800
$helperUp = $listen -contains 47822
if ($hostUp -and $helperUp) {
    exit 0
}

$why = @()
if (-not $hostUp)   { $why += 'host(47800) down' }
if (-not $helperUp) { $why += 'helper(47822) down' }
Write-Log ("restart needed: " + ($why -join ', '))

# Win32_Process.Create detaches the new process, so it survives when this task ends.
$cmd = 'wscript.exe "' + $vbs + '"'
$res = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = $cmd }
Write-Log ("launch result: ReturnValue=" + $res.ReturnValue + " pid=" + $res.ProcessId)

$after = @()
for ($i = 0; $i -lt 15; $i++) {
    Start-Sleep -Seconds 1
    $after = @(Get-NetUDPEndpoint -LocalPort 47800,47822 -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty LocalPort -Unique)
    if (($after -contains 47800) -and ($after -contains 47822)) { break }
}
Write-Log ("after start listening: " + (($after | Sort-Object) -join ','))
