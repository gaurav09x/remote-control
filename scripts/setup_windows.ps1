# Run this once on the Windows laptop:
#   powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Agent = Join-Path $Root "agent"
$Venv = Join-Path $Root ".venv"
$Python = Join-Path $Venv "Scripts\python.exe"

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

# 3. Firewall rule for the host port
try {
    $rule = Get-NetFirewallRule -DisplayName "RemoteControl host" -ErrorAction SilentlyContinue
    if (-not $rule) {
        New-NetFirewallRule -DisplayName "RemoteControl host" -Direction Inbound -Protocol UDP -LocalPort 47800 -Action Allow | Out-Null
        Write-Host "Firewall rule added for UDP 47800."
    }
} catch {
    Write-Host "Could not add the firewall rule. Run as Administrator if needed."
}

# 4. Auto-start at login
$Startup = [Environment]::GetFolderPath("Startup")
$Shortcut = Join-Path $Startup "RemoteControl host.lnk"
$Wsh = New-Object -ComObject WScript.Shell
$Lnk = $Wsh.CreateShortcut($Shortcut)
$Lnk.TargetPath = "wscript.exe"
$Lnk.Arguments = "`"$Root\scripts\host_hidden.vbs`""
$Lnk.WorkingDirectory = $Root
$Lnk.Save()
Write-Host "Auto-start shortcut created in the Startup folder."

# 5. Tailscale (optional, for use outside the home network)
if (-not (Get-Command tailscale -ErrorAction SilentlyContinue)) {
    Write-Host "Tailscale not installed. To enable remote access outside your home network, install it from https://tailscale.com/download or run: winget install Tailscale.Tailscale"
}

# 6. Show pairing details
Write-Host ""
Write-Host "Pairing details (save these in the phone app once):"
Push-Location $Agent
& $Python -m remotecontrol pairing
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
Write-Host "Start the host now:"
Write-Host "  cd $Agent"
Write-Host "  $Python -m remotecontrol host --bind 0.0.0.0 --port 47800"
Write-Host "Or restart Windows to use the auto-start shortcut."
