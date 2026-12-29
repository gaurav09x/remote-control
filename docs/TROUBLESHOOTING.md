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

The host writes to `host.log` and the wake helper writes to `helper.log`,
alongside `pairing.json` in the application data directory:

- Windows: `%LOCALAPPDATA%\RemoteControl\host.log` (host) and
  `%LOCALAPPDATA%\RemoteControl\helper.log` (helper)
- Linux/macOS: `$XDG_CONFIG_HOME/remotecontrol/host.log` (or
  `~/.config/remotecontrol/host.log`) for the host, and the matching
  `helper.log` for the helper.

If `RC_PAIRING_FILE` is set, both logs are placed alongside that file.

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

The watchdog is the script `scripts/watchdog.ps1` in this repository. It runs
every 5 minutes, checks UDP 47800 (host) and UDP 47822 (helper), and starts
`scripts/host_hidden.vbs` (the same launcher the Startup shortcut uses) if
either one is down. It finds the repository from its own path, so do not copy
it. It needs no admin rights and runs only while you are logged in.

The easy way: run `scripts/setup_windows.ps1` as Administrator and answer `y`
to "Add the watchdog task and stop AC sleep?". This adds the task and sets the
AC sleep timeouts in one step. The manual way is below.

1. Open a normal PowerShell in the repository folder and register the task:

   ```powershell
   $wd = (Resolve-Path scripts\watchdog_hidden.vbs).Path
   schtasks /Create /TN "RemoteControl watchdog" /TR "wscript.exe `"$wd`"" /SC MINUTE /MO 5 /RL LIMITED /F
   $s = New-ScheduledTaskSettingsSet -Hidden -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 5) -MultipleInstances IgnoreNew
   Set-ScheduledTask -TaskName "RemoteControl watchdog" -Settings $s
   ```

   The task calls `wscript.exe` (a window program), not `powershell.exe`,
   so no console window shows on the screen. The launcher
   `scripts/watchdog_hidden.vbs` then runs `scripts/watchdog.ps1` hidden.
   If you registered the task with an older command, delete it and add it
   again with the commands above.

   The task runs only while you are logged in. If you move the repository,
   run this command again from the new folder.

2. Test it: stop the host, wait up to 5 minutes, and check the ports. The task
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

## The host will not wake from sleep

- Waking works through the small wake helper on the host. Check the helper is installed and running, and restart it if it has stopped.
- Check the helper and the phone are on the same local network. A wake request from another network, or through a VPN, may never reach the host.
- Some computers only wake from sleep and not from hibernation or a full shutdown. Try sleep first, and check the computer's power settings allow wake timers and network wake.
- If the host wakes but the app still cannot connect, wait a few seconds for the network to come back, then search again. The host agent may also need a restart after wake.

## Windows firewall prompts keep coming back

- Allow the host agent on private networks when Windows asks. Home networks are usually private, while public networks are blocked more strictly, so check the network type if the prompt never appears.
- If you clicked Cancel or blocked the agent by mistake, open Windows Defender Firewall, choose "Allow an app through firewall", and allow the host agent on private networks.
- Moving or updating the agent can make Windows treat it as a new program and ask again. Allow the new copy, and remove old allow rules for copies you no longer use.
- If the phone still cannot connect after allowing the agent, check the wake helper is allowed too, and that no other security software is blocking the connection.

## Still stuck

Open an issue and include your operating system versions, whether both devices are on the same network, and the exact error message. Do not post pairing codes or screenshots that show them.
