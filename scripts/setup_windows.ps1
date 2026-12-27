# Run this once on the Windows laptop:
#   powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
# Optional: -NoHelper skips the wake helper and the UDP 47822 firewall rule.
param(
    [switch]$NoHelper
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Agent = Join-Path $Root "agent"
$Venv = Join-Path $Root ".venv"
$Python = Join-Path $Venv "Scripts\python.exe"
$DataDir = Join-Path $env:LOCALAPPDATA "RemoteControl"
$HelperOffFlag = Join-Path $DataDir "helper_disabled.flag"

Write-Host "== RemoteControl setup =="

# 1. Python
if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    Write-Host "Python not found. Trying to install it with winget..."
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        winget install --id Python.Python.3.11 -e --silent --accept-source-agreements --accept-package-agreements
    } else {
        Write-Host "Install Python 3.11 from https://www.python.org/downloads/ then run this script again."
        exit 1
    }
    # Reload PATH so a Python installed by winget is found in this session.
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
    if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
        Write-Host "Python is installed but not on PATH yet. Close this window, open a new PowerShell, and run this script again."
        exit 1
    }
}

# 2. Virtual environment
if (-not (Test-Path $Python)) {
    python -m venv $Venv
}
& $Python -m pip install --upgrade pip
& $Python -m pip install -r (Join-Path $Agent "requirements.txt")

if (-not (Test-Path $DataDir)) { New-Item -ItemType Directory -Path $DataDir | Out-Null }

# 3. Wake helper on or off? Ask during setup unless -NoHelper was passed.
$EnableHelper = $true
if ($NoHelper) {
    $EnableHelper = $false
} else {
    $answer = Read-Host "Start the wake helper at login (UDP 47822)? It lets the phone start the host. [Y/n]"
    if ($answer -match "^(n|no)$") { $EnableHelper = $false }
}
if ($EnableHelper) {
    if (Test-Path $HelperOffFlag) { Remove-Item $HelperOffFlag -Force }
    Write-Host "Wake helper: ON (starts at login on UDP 47822)."
} else {
    Set-Content -Path $HelperOffFlag -Value "off" -Encoding ASCII
    Write-Host "Wake helper: OFF. The host runs without it; the Wake laptop button will not work."
}

# 4. Firewall rules. Only the local network and Tailscale address ranges may
# reach the host (UDP 47800) and the helper (UDP 47822).
# 100.64.0.0/10 is the Tailscale IPv4 range, fd7a:115c:a1e0::/48 the IPv6 range.
$AllowedRemotes = @("LocalSubnet", "100.64.0.0/10", "fd7a:115c:a1e0::/48")

function Set-RcFirewallRule([string]$Name, [int]$Port) {
    try {
        $rule = Get-NetFirewallRule -DisplayName $Name -ErrorAction SilentlyContinue
        if ($rule) {
            Set-NetFirewallRule -DisplayName $Name -RemoteAddress $AllowedRemotes | Out-Null
            Write-Host "Firewall rule '$Name' (UDP $Port) updated: local network and Tailscale only."
        } else {
            New-NetFirewallRule -DisplayName $Name -Direction Inbound -Protocol UDP -LocalPort $Port `
                -Action Allow -RemoteAddress $AllowedRemotes | Out-Null
            Write-Host "Firewall rule '$Name' added for UDP $Port (local network and Tailscale only)."
        }
    } catch {
        Write-Host "Could not set firewall rule '$Name' for UDP $Port. Run setup as Administrator if needed."
    }
}

Set-RcFirewallRule "RemoteControl host" 47800
if ($EnableHelper) {
    Set-RcFirewallRule "RemoteControl wake helper" 47822
} else {
    # Remove an old helper rule if the helper was turned off.
    try {
        $old = Get-NetFirewallRule -DisplayName "RemoteControl wake helper" -ErrorAction SilentlyContinue
        if ($old) {
            Remove-NetFirewallRule -DisplayName "RemoteControl wake helper"
            Write-Host "Removed the old wake helper firewall rule."
        }
    } catch {
        Write-Host "Could not remove the old wake helper firewall rule."
    }
}

# 5. Auto-start at login
$Startup = [Environment]::GetFolderPath("Startup")
$Shortcut = Join-Path $Startup "RemoteControl host.lnk"
$Wsh = New-Object -ComObject WScript.Shell
$Lnk = $Wsh.CreateShortcut($Shortcut)
$Lnk.TargetPath = "wscript.exe"
$Lnk.Arguments = "`"$Root\scripts\host_hidden.vbs`""
$Lnk.WorkingDirectory = $Root
$Lnk.Save()
Write-Host "Auto-start shortcut created in the Startup folder (host and helper)."

# 5b. Optional: watchdog task and AC sleep (default off)
# The watchdog restarts the host and helper if they stop. It runs every 5 minutes
# and needs no admin rights. Stopping AC sleep needs an Administrator shell.
$Watchdog = Join-Path $Root "scripts\watchdog.ps1"
if (Test-Path $Watchdog) {
    $answer = Read-Host "Add the watchdog task and stop AC sleep? Restarts the host if it stops. [y/N]"
    if ($answer -match "^(y|yes)$") {
        try {
            schtasks /Create /TN "RemoteControl watchdog" /TR "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$Watchdog`"" /SC MINUTE /MO 5 /RL LIMITED /F | Out-Null
            if ($LASTEXITCODE -eq 0) {
                Write-Host "Watchdog task added: runs every 5 minutes, log at $DataDir\watchdog.log."
            } else {
                Write-Host "Could not add the watchdog task. See docs\TROUBLESHOOTING.md to add it by hand."
            }
        } catch {
            Write-Host "Could not add the watchdog task. See docs\TROUBLESHOOTING.md to add it by hand."
        }
        $isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
        if ($isAdmin) {
            powercfg /change standby-timeout-ac 0
            powercfg /change hibernate-timeout-ac 0
            Write-Host "AC sleep and hibernate set to never."
        } else {
            Write-Host "Not Administrator, so AC sleep was not changed. To stop AC sleep, run in an Administrator PowerShell:"
            Write-Host "  powercfg /change standby-timeout-ac 0"
            Write-Host "  powercfg /change hibernate-timeout-ac 0"
        }
    } else {
        Write-Host "Watchdog task and AC sleep setting: skipped (default off)."
    }
}

# 6. Tailscale (optional, for use outside the home network)
if (-not (Get-Command tailscale -ErrorAction SilentlyContinue)) {
    Write-Host "Tailscale not installed. To enable remote access outside your home network, install it from https://tailscale.com/download or run: winget install Tailscale.Tailscale"
}

# 7. Wake-on-LAN check (informational; nothing is changed here).
Write-Host ""
Write-Host "== Wake-on-LAN check =="
Write-Host "Sleep and hibernate states this PC supports (powercfg /a):"
try {
    powercfg /a
} catch {
    Write-Host "Could not run powercfg /a."
}
Write-Host ""
Write-Host "Devices allowed to wake this PC (powercfg /devicequery wake_armed):"
try {
    $armed = powercfg /devicequery wake_armed
    if ($armed) { $armed | ForEach-Object { Write-Host "  $_" } } else { Write-Host "  (none)" }
} catch {
    Write-Host "Could not run powercfg /devicequery wake_armed."
}
Write-Host ""
Write-Host "To turn on Wake-on-LAN (needed only to wake the laptop from sleep):"
Write-Host "  1. In an Administrator PowerShell: Set-NetAdapterPowerManagement -Name 'Ethernet' -WakeOnMagicPacket Enabled"
Write-Host "     (use your adapter name from Get-NetAdapter; also enable Wake on Magic Packet in Device Manager)"
Write-Host "  2. Turn off Fast Startup: Control Panel > Power Options > Choose what the power buttons do"
Write-Host "  3. Turn on Wake on LAN in the BIOS/UEFI, if your PC has the option."
Write-Host "Notes: LAN wake works only from sleep or hibernate on the same Wi-Fi. It does not work"
Write-Host "from a full shutdown, at the Windows login screen, or over Tailscale."

# 8. Show pairing details
Write-Host ""
Write-Host "Pairing details (save these in the phone app once):"
Push-Location $Agent
if ($EnableHelper) {
    & $Python -m remotecontrol pairing
} else {
    & $Python -m remotecontrol pairing --no-helper
}
Pop-Location
Write-Host ""
Write-Host "Your local IP addresses:"
Get-NetIPAddress -AddressFamily IPv4 |
    Where-Object { $_.IPAddress -notlike "127.*" } |
    Select-Object -ExpandProperty IPAddress
if (Get-Command tailscale -ErrorAction SilentlyContinue) {
    Write-Host "Tailscale IP:"
    tailscale ip -4
}
Write-Host ""
Write-Host "Start the host and helper now:"
Write-Host "  cd $Agent"
Write-Host "  $Python -m remotecontrol helper        (optional; wake helper on UDP 47822)"
Write-Host "  $Python -m remotecontrol host --bind 0.0.0.0 --port 47800"
Write-Host "Or restart Windows to use the auto-start shortcut."
