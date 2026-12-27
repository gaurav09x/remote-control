# Troubleshooting

## The app says no host was found

- Check the computer and the phone are on the same local network. This app does not connect over the internet.
- Make sure the host agent is running on the computer before you search from the phone.
- Some routers keep wireless devices apart from each other. If yours has a setting called client isolation or AP isolation, turn it off for your home network.
- Restart the host agent, then search again.

## Connection times out, or the firewall blocks it

- Allow the host agent through the computer firewall when it asks. If you dismissed the prompt, add an allow rule for the agent in your firewall settings.
- Check that nothing else is already using the port the agent listens on. Close the other program, or restart the agent after freeing the port.
- VPN software on either device can route traffic away from the local network. Disconnect the VPN and try again.

## The pairing code is rejected

- The host keeps its pairing code in `pairing.json` and reuses it on every start, so the code is persistent and does not expire between sessions.
- Check you typed the code shown by the host you want to control.
- If you think the code leaked, rotate it with `pairing --rotate`, then enter the new code.

## Video is black, but input still works

- The session is connected, so pairing and networking are fine. The problem is screen capture on the host.
- On Windows, check whether the host is showing the lock screen or the secure desktop prompt that appears with UAC, as either can blank the captured screen.
- Locking the host, switching user, or a secure desktop prompt can blank the captured screen. Unlock the host and reconnect.
- Try disconnecting and reconnecting so capture starts again.

## Host or helper stops often

The Startup shortcut starts the host and the wake helper at login. It does not
restart them if they stop. The most common cause is that Windows went to sleep,
or that nobody logged in to Windows. Use the two optional steps below if the
host or the helper stops often while the laptop is on.

Do not use the Startup shortcut and a logon task together. Pick one. The host
allows only one copy, so a second start exits at once, but the logs then show
repeated "another host is already running" lines. If you add a logon task,
delete `RemoteControl host.lnk` from your Startup folder first.

### Keep the laptop awake on AC power

Run these two commands in an Administrator PowerShell. They stop Windows from
sleeping or hibernating while the laptop is on AC power:

```powershell
powercfg /change standby-timeout-ac 0
powercfg /change hibernate-timeout-ac 0
```

To set the sleep timeout back, run `powercfg /change standby-timeout-ac 30`
(or the number of minutes you want). The host also keeps the laptop awake while
it runs. The helper does not, unless you start it with `--keep-awake`.

Check the current values with:

```powershell
powercfg /query SCHEME_CURRENT SUB_SLEEP STANDBYIDLE
powercfg /query SCHEME_CURRENT SUB_SLEEP HIBERNATEIDLE
```

### Add a watchdog task (optional)

The watchdog is a small PowerShell script that runs every 5 minutes. It checks
UDP 47800 (host) and UDP 47822 (helper). If either is missing, it starts
`scripts\host_hidden.vbs`, the same launcher the Startup shortcut uses. It
needs no admin rights. It runs only while you are logged in.

1. Save this script as `%LOCALAPPDATA%\RemoteControl\watchdog.ps1`.
   Change `$root` if the repository is not in `E:\remote-control`.

   ```powershell
   # Watchdog: keep the remote-control host (UDP 47800) and wake helper (UDP 47822) alive.
   $ErrorActionPreference = 'SilentlyContinue'
   $log = Join-Path $PSScriptRoot 'watchdog.log'
   function Write-Log([string]$msg) {
       $line = "{0} {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $msg
       Add-Content -Path $log -Value $line -Encoding ASCII
   }
   # Keep the log small: rotate at 512 KB.
   if ((Test-Path $log) -and ((Get-Item $log).Length -gt 524288)) {
       Move-Item -Path $log -Destination ($log + '.1') -Force
   }

   $root = 'E:\remote-control'
   if (-not (Test-Path "$root\scripts\host_hidden.vbs")) {
       Write-Log "root missing at $root; skipping"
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
   $cmd = 'wscript.exe "' + $root + '\scripts\host_hidden.vbs"'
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
   ```

2. Register the task in a normal PowerShell (no admin needed):

   ```powershell
   $wd = Join-Path $env:LOCALAPPDATA 'RemoteControl\watchdog.ps1'
   schtasks /Create /TN "RemoteControl watchdog" /TR "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$wd`"" /SC MINUTE /MO 5 /RL LIMITED /F
   ```

3. Test it: stop the host, wait up to 5 minutes, and check the ports. The task
   writes each restart to `%LOCALAPPDATA%\RemoteControl\watchdog.log`.

   ```powershell
   Get-NetUDPEndpoint -LocalPort 47800,47822 | Select-Object LocalPort, OwningProcess
   Get-Content (Join-Path $env:LOCALAPPDATA 'RemoteControl\watchdog.log') -Tail 5
   ```

To remove the task:

```powershell
schtasks /Delete /TN "RemoteControl watchdog" /F
```

### What these steps do not fix

- The helper and the watchdog need Windows running and a logged-in user. None
  of them runs at the Windows login screen or after a full shutdown.
- The watchdog checks every 5 minutes, so the host can be down for up to about
  5 minutes after a stop.
- On battery power, Windows still sleeps if a timeout is set. Wake then works
  only from sleep on the same Wi-Fi with Wake-on-LAN, not over Tailscale.

## Still stuck

Open an issue and include your operating system versions, whether both devices are on the same network, and the exact error message. Do not post pairing codes or screenshots that show them.
