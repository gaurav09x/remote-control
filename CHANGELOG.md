# Changelog

## 0.9.0 — unreleased

### Added

- **Wayland clipboard (#132):** `WaylandClipboard` in `agent/remotecontrol/clipboard.py` uses `wl-copy` and `wl-paste`. The auto backend selects it when `WAYLAND_DISPLAY` is set on Linux, else it keeps `xclip`. A missing `wl-copy` or `wl-paste` is reported like a missing `xclip`. Tests in `test_clipboard.py`.
- **Windows pairing file protection (#125):** on Windows, `pairing.json` now stores the code as `code_dpapi`, a base64 DPAPI blob (`CryptProtectData`) for the current user, so the file alone does not show the code. The same user reads it again after a restart. Old files with a plain `code` are still read, and the next save writes the protected form. Linux and macOS keep the owner-only plain file. Tests in `test_pairing.py`.
- **Last ping and path on the main screen (#140):** after a session ends, the app saves the last ping and the path (`direct` or `relay`) with the saved laptop. The main screen shows one line for the last used laptop, for example `Last session: 23 ms ping, direct path`. The line is hidden when nothing is known yet or the laptop is deleted. New text helpers `lastLinkText()` in `LinkStats.kt`, `updateLastLink()` in `Laptops.kt` and `PairingStore.kt`. JVM tests in `LinkStatsTest.kt` and `LaptopListTest.kt`.
- A `Dockerfile` for the relay rendezvous server (Python standard library plus `cryptography` only, UDP 47801) with a small `remotecontrol.relay_main` entry point that avoids the host-only `av`/`numpy` imports, and relay run notes in the README (#131).

### Fixed

- Documentation test counts are up to date again: `docs/ROADMAP.md`, `docs/TESTING.md` and the README now report 198 Python tests and 52 JVM tests, and `docs/TESTING.md` lists `test_clipboard.py`, `test_power.py` and `test_smoke.py` (#114).

- **Relay rooms are tied to the pairing key:** every relay control message now carries a proof made with the pairing key. A stranger who knows the room code cannot claim or join the room, and datagrams from unpaired addresses are dropped.
- **Tray tooltip shows the app version (#117):** the Windows tray tooltip now includes the installed RemoteControl version alongside its current state and connected-client count.
- **QR scan clears old optional fields:** a scan for a new laptop (new host id) now clears Tailscale, relay, room and the LAN fallback box, so values from the last laptop do not stay. A scan for a saved laptop loads its saved values. Checked on a real phone.
- **Find on Wi-Fi clears old optional fields:** when **Find laptop on this Wi-Fi** picks a laptop that is not saved, the Tailscale, relay, room and LAN fallback fields from the last laptop are now cleared. Saved laptops still load their saved values.
- **Error messages say what to do next (#92):** phone and host errors now add one short next step, for example "Not connected yet. Wait for the laptop screen, then try again." and the helper port errors on the laptop.

- **More than one laptop (#24):** the app saves a list of laptops instead of one. Each entry has a name (for example "Home PC") and its own encrypted blob (Android Keystore). New **Saved laptops** button on the main screen: pick one to fill the form, **Rename current**, **Delete current**. The last used laptop still fills in and connects on a fresh launch. An old saved single laptop moves into the list on first read. **Find laptop on this Wi-Fi** loads the saved entry when a beacon host id matches. No third-party libraries. JVM tests in `LaptopListTest.kt`.
- **Copy diagnostics (#56):** a `Copy info` button at the end of the keyboard
  row copies a short plain-text block to paste into an issue: app and Android
  version, phone model, host address and port, and the numbers of the session.
  The pairing code, the host id and the relay room stay out
  (`diagnosticsText()`, `LinkStats.kt`). JVM tests in `LinkStatsTest.kt`.
- **Pick the monitor (#64, step 1):** `host --monitor N` shares screen `N`
  (0 = main, the default), and a number that does not exist stops the host with
  a message. The pointer lands on the shared screen: until now `WinSendInput`
  spread the phone screen over all monitors, and `X11Xdotool` counted from the
  corner of the desktop. Tests in `test_monitor.py`.
- **Note when not on Wi-Fi (#61):** the main screen shows "Not on Wi-Fi. Use the
  Tailscale address, or join the laptop Wi-Fi." while the active network is not
  Wi-Fi, and hides it when Wi-Fi is back. Connect is never blocked. No new
  permission.
- **Rotate the pairing code from the phone (#63):** the phone can ask the host
  to rotate the pairing code during a live session. The host saves the new code
  (so new connections and the wake helper use it) and replies with it; the
  current session stays open on the old key. Old code is rejected for new
  connections. New packet types `T_ROTATE_CODE` (0x22) and
  `T_ROTATE_CODE_RESULT` (0x23). Python tests in `test_pairing.py`.

- **Docs (#93):** note in the README quick start about accepting the Windows
  firewall prompt (private networks only) and how to fix it if cancelled.

## 0.8.0 — 2026-12-28

- **Input resend timer (#48):** `RemoteSession.inputLoop()` now uses
  `max(30 ms, ping RTT)` (`inputResendNs()`) so a slow link does not send every
  input twice. Host dedupe window unchanged. JVM tests in `InputResendTest.kt`.
- **Connection report (#49):** a `Report` button shows ping (min and average),
  jitter, frame loss and a Good/Fair/Poor score with a one-line reason
  (`summarizeConnection()`, `LinkStats.kt`). Read-only, no new settings. JVM
  tests in `LinkStatsTest.kt`.
- **Auto-update check (#54):** new `agent/remotecontrol/updates.py`. On start
  and once a day the host asks GitHub Releases for the latest tag and logs
  `Update available: vX (running Y)` when it is newer. Network errors stay
  quiet. Versions compare by number (`0.10.0` > `0.9.0`); pre-release and bad
  tags are ignored. Off with `--no-update-check`. Tests in
  `test_update_check.py`.
- **Host tray icon (#57):** on Windows the host shows a tray icon whose icon
  and tooltip follow the state (running, connected, paused, stopped). Menu:
  state, pause/resume control, open `host.log`, restart host, stop host. No
  new package (`ctypes` + `Shell_NotifyIcon`). Off with `--no-tray`. Host
  gains `set_paused()`; stats show `paused`. State mapping tests in
  `test_tray.py`.
- **Private mode (#51):** new `T_PRIVATE` (0x1C) packet, `<u8 on>`. The phone
  toggle in the control bar asks the host to blank and mute. On Windows the
  host shows a black always-on-top tkinter window with a clear note and a stop
  button, and mutes sound with the mute key on enter and on exit. Off or
  disconnect restores the screen and sound. Host stats show `private`, the
  phone stats overlay shows `private` and the button shows `Priv:on/off`.
  New `agent/remotecontrol/private_mode.py`; Python tests in
  `test_private_mode.py`.
- **Keyboard row (#59):** a scrollable row above the control bar with Ctrl,
  Alt, Shift, Win and F1..F12. Modifiers are sticky: they apply to the next key
  and then clear. `WinSendInput` and `X11Xdotool` now hold the modifier keys
  down around the key event; `key_sequence()` and `MODIFIER_VKS` are unit
  tested. No wire change (the modifier byte already existed).
- **Mouse gestures (#60):** long press then a small move locks the left button
  down until the next tap and shows a "drag locked" marker. A new `Mid` button
  sends a middle click at the last touched point. No wire change.
- **Fix host start crash (#54):** `HostConfig` was missing the `update_check`
  field, so `host` stopped on start with `TypeError`. The field is back, with
  default on and off with `--no-update-check`.
- **Roadmap:** `docs/ROADMAP.md` lists the runs on real phones and on Windows
  hardware as done, and gives the current test counts. Two code comments no
  longer cite `docs/STATUS.md`, which is not in the repository (#62).

## 0.7.0 — 2026-12-26

Wake-on-LAN: start the host from the phone over LAN or Tailscale, plus an
optional LAN magic packet for sleep and hibernate.

### Protocol and host

- **Wake test vectors and Kotlin parity tests:** `agent/tools/gen_vectors.py`
  now also writes the wake keys, a sealed `T_WAKE` and a sealed `T_WAKE_ACK`.
  `Crypto.kt` gains `hkdfWake`, `Protocol.kt` gains the wake payload helpers
  (`packWake`, `unpackWake`, `packWakeAck`, `unpackWakeAck`) and
  `WakeChannel`. `ProtocolVectorsTest.kt` opens the Python-sealed wake packets,
  parses them and seals byte-identical ones from the same inputs (17 tests).
- **Beacon and pairing output:** the LAN beacon is now
  `RC1 <host_id> <port> <hostname> <mac> <helper_port>`. `mac` is 12 lowercase
  hex characters; `helper_port` is 47822, or `0` when the helper is off. Old
  3-field and 4-field beacons still parse (`agent/remotecontrol/beacon.py`).
  `python -m remotecontrol pairing` and the host PAIRING line print `mac` and
  `helper_port`; host gains `--helper-port` and `--no-helper`. The MAC is LAN
  data only and is never sent in wake packets.
- **DXGI capture works on a fresh install:** `requirements.txt` listed
  `dxcam` without the `[cv2]` extra. `DxgiCapture` needs OpenCV, so on
  Windows it failed with `No module named 'cv2'` and `--capture auto` fell
  back to `mss` without a message. The requirement is now
  `dxcam[cv2]>=0.3.0; sys_platform == "win32"`.
- **Live helper port switch:** `pairing --helper-port N` now saves
  `helper_port` in `pairing.json` (default 47822, 0 = helper off);
  `pairing --no-helper` saves 0. A running host updates its LAN beacon and a
  running helper moves to the new port within about one second, without a
  restart. Saved 0 keeps the current helper socket. An explicit
  `helper --port N` or `host --helper-port N` stays fixed.

### QR pairing

- **Pairing QR code:** `pairing --qr` (and `host --qr`) prints a terminal QR
  code with the laptop LAN address, port, code, host id, MAC and helper port
  (`agent/remotecontrol/qr.py`, pure Python, QR versions 1..6, ECC L, up to
  134 bytes). `pairing --qr-port N` sets the host port in the code (default
  47800). When the `host` bind is loopback (`127.0.0.1`, the default), `--qr`
  binds `0.0.0.0` instead so the phone can reach the host. The payload is
  `rc1:<code>:<host_id>:<host>:<port>:<helper_port>:<mac>`.
- **Phone scan:** the Android app has a **Scan QR code** button and a camera
  scan screen (`QrScanActivity.kt`, `QrDecoder.kt`, `QrPairing.kt`). It reads
  the same payload with a pure-Kotlin decoder, parses it once, fills the
  fields and connects. An empty MAC in the QR code clears the saved MAC.
  The decoder tries the best few finder triples and versions, so a tilted or
  partly blurred frame can still decode. The app asks for the camera
  permission on first use; without it, manual entry still works.
- **Tests:** `agent/tests/test_qr.py` (9 tests) covers the payload, the
  encoder and the CLI output. `QrUnitTest.kt` (4 tests) checks the parser and
  decodes Python-generated matrices, both directly and from a luma image.
  `gen_vectors.py` writes the QR text and matrices to their own files
  (`docs/qr_vectors.json` and `android/app/src/test/resources/qr_vectors.properties`),
  not to the wire-protocol vectors.
- **Verified:** Python full pytest suite passes (136 collected, 1 skip on
  Windows); Android `assembleDebug testDebugUnitTest` is BUILD SUCCESSFUL
  (33 JVM tests). The phone scan is not yet tested on a real device.

### Android 0.7.0

- **Wake laptop button** on the main screen (`WakeClient.kt`). It sends the
  sealed `T_WAKE` every 1 s with the same bytes for up to 20 s, then asks
  again every second while the host is starting until it reports RUNNING,
  and connects. The screen shows plain messages: waking, laptop is starting,
  laptop is awake, could not reach the laptop.
- **Tailscale address field** (optional): the wake request and connection go
  to this address if set, else to the laptop address field, on the helper
  port.
- **Saved wake fields:** `PairingStore` also saves the MAC, helper port,
  Tailscale address and LAN fallback option, encrypted like the other fields.
  Old saved data loads with safe defaults.
- **LAN fallback (off by default):** when there is no ACK within 20 s, the
  phone is on Wi-Fi, a MAC is saved and the checkbox is on, the app sends 3
  magic packets to `255.255.255.255:9` and notes that this works only from
  sleep or hibernate. No new permission.
- **Beacon discovery** reads the MAC and helper port from the new fields and
  still works with old beacons (`Beacon.kt`).
- **Idle-aware streaming (`T_IDLE`, 0x1B):** after 20 s without input the
  Android app sends `IDLE(1)`; the next input sends `IDLE(0)`. Any input packet
  also resumes on the host. The host stops capture and encode while idle and
  resumes at once with a keyframe (`client_idle` in host stats; the stats
  overlay shows `idle`). Python reference client: `idle_after_s`,
  `send_idle()`; `pack_idle`/`unpack_idle` in `protocol.py`, `packIdle`/
  `unpackIdle` in `Protocol.kt`.
- **Adaptive bitrate:** the phone watches frame loss and ping RTT over 2 s
  windows and steps fps/bitrate down one step when loss >= 8% or RTT >= 180 ms,
  and up one step when loss <= 1% and RTT <= 80 ms, with a 6 s cooldown
  between changes. Steps are the Low/Med/High presets; the request is the
  existing `T_QUALITY` packet. New `adaptive.py` and `AdaptiveBitrate.kt`
  (JVM tests in `AdaptiveBitrateTest.kt`). The manual Quality button resets
  the cooldown.
- **Direct path first, relay fallback:** host `--relay HOST:PORT --room CODE`
  registers the room every 2 s and sends hole-punch probes from its session
  socket to the phone's public address while no session is up. The phone joins
  the room, tries a direct path for 1.5 s, then falls back to sending the
  session through the relay. Host prints `[host] path: direct|relay` and shows
  `path` in stats; the Android stats overlay shows `path direct`/`path relay`
  and the session log has `RemoteSession: path=...`. Relay address and room
  fields on the main screen are saved with the pairing. `relay.py` exports
  `encode_control` and `parse_control`.
- **Protocol vectors:** `gen_vectors.py` adds the idle payload (`idle_idle`,
  `idle_active`); the Android parity tests cover it (now 18 tests).
- **Screenshots in debug builds:** `FLAG_SECURE` now applies only to
  non-debuggable builds (`MainActivity.kt`, `SessionActivity.kt`). Release
  builds still block screenshots and screen recording. README gets a demo
  GIF and a session screenshot in `docs/images/`.

### Setup script and docs

- **Setup script:** adds an inbound UDP 47822 rule and limits both UDP 47800
  and 47822 to `LocalSubnet`, `100.64.0.0/10` and `fd7a:115c:a1e0::/48`.
  Setup asks whether to start the wake helper; `-NoHelper` turns it off and
  removes the helper rule. The Startup launcher starts the host and the
  helper (helper is a normal user process, no service, no admin rights).
  The script checks `powercfg /a` and `wake_armed` and prints the steps to
  enable Wake-on-LAN. README, PROTOCOL, ARCHITECTURE, SECURITY and TESTING
  describe the wake flow and its limits. Python version 0.7.0, Android
  versionName 0.7.0 / versionCode 8.
- **Testing docs:** the README shows the current number of Python tests (114).
  `docs/TESTING.md` has an updated "What is NOT tested" list and normal line
  endings.

### Verified

- Python: 114 tests pass (1 skip on Windows), including 12 beacon tests.
- DXGI capture: Windows 10 laptop (Intel Core i3-6006U, 1366x768), host
  `--capture dxgis --injector win`, reference client 10 s on loopback:
  599 frames, 59.9 fps, 0 dropped, 0 keyframe requests, 0 inputs lost, e2e
  avg 9.35-10.15 ms, host avg capture 0.0 ms, avg encode 4.9 ms (libx264).
  Before the fix, `--capture dxgis` failed with
  `ModuleNotFoundError: No module named 'cv2'`.
- Android: `assembleDebug testDebugUnitTest` passes with 23 JVM tests
  (17 protocol parity tests and 6 beacon/magic-packet tests).
- `scripts/setup_windows.ps1` parses without errors.
- Phone (Xiaomi, Android 12, MIUI 14) on Wi-Fi to a Windows 10 laptop, app
  0.7.0: the new 6-field beacon filled address, port, MAC and helper port
  47822; an old 4-field beacon from the running 0.6.1 host still worked.
  Connect over LAN succeeded (`client connected`, 266 frames sent) and the
  phone controlled the PC. The wake helper started and listened on UDP 47822.
  The two firewall rules were checked with `netsh` (enabled, inbound, right
  port and remote scope). **Wake laptop button, both LAN cases passed:** with
  the host running the helper answered `acks=1, hosts_started=0` and the app
  reconnected in a new session; with the host stopped the helper logged
  `host started (pid 10980)`, `hosts_started=1, acks=7`, started the new host
  on UDP 47800 and the app reconnected and streamed 1452 frames. **Tailscale
  wake passed:** phone on mobile data (LTE), host stopped, laptop Tailscale
  address in the field; helper logged `host started (pid 12240)`,
  `hosts_started=2, acks=11` and the host saw the client from the phone's
  Tailscale address in a new session (497 frames, 19 touches). The sleep
  magic packet was not exercised on the phone; details are in
  `docs/TESTING.md`.

### Direct/relay path, idle streaming and adaptive bitrate — verified

- Python: full pytest suite passes (127 tests collected, 126 pass + 1 skip on
  Windows), including `test_path.py` (2), `test_idle.py` (4) and
  `test_adaptive.py` (7).
- Protocol vectors regenerated with the idle payload.
- Android: code and JVM tests updated (18 protocol parity tests, 5 adaptive
  step tests, 6 beacon tests = 29). **Not built or run here: no JDK is
  installed on this machine.** Run `cd android && ./gradlew testDebugUnitTest
  assembleDebug`.

## 0.6.1 — 2026-12-25

Fixes for a fresh Windows install and for shared networks.

### Host

- **Startup launcher works on a fresh install:** `scripts/start_host.cmd`
  forced DXGI capture (`--capture dxgis`), but `dxcam` was not in
  `requirements.txt`, so the host exited at once. This also broke the Startup
  shortcut and `host_hidden.vbs`. The launcher now uses `--capture auto`,
  which falls back to `mss`, and `dxcam` is listed for Windows in
  `requirements.txt`. The launcher also logs a clear line when `.venv` is
  missing.
- **Setup after winget Python:** reloads PATH after installing Python and
  stops with a clear message if Python is still not found.
- **LAN beacon:** adds the laptop hostname after the port
  (`RC1 <host_id> <port> <hostname>`). Older clients ignore the extra field.

### Android 0.6.1

- **Shared-network discovery:** the app listens for the full timeout and
  matches beacons by host id. A typed or saved host id is never replaced by
  another laptop. With no host id yet, a list shows each laptop name, IP and
  host id so the user picks their own.

### Verified

- Python: 65 tests (64 pass, 1 skip on Windows).
- Android: `assembleDebug testDebugUnitTest` passes.
- Beacon check: a host sends `RC1 <host_id> <port> <hostname>`.

## 0.6.0 — 2026-12-25

First batch: always-ready host, quality presets,
encoder choice, auto-connect and auto-reconnect.

### Host

- **Keeps the laptop awake** while it runs (`SetThreadExecutionState` on
  Windows; `--no-keep-awake` turns it off).
- **Single instance:** a lock file (`host.lock` next to `pairing.json`) stops
  a second host; the second one prints "another host is already running" and
  exits. The OS releases the lock if the host dies.
- **Log rotation:** the Startup launcher moves `host.log` to `host.log.1`
  when it passes 5 MB.
- **Encoder choice:** `--encoder auto` (default for the CLI) probes NVENC,
  Quick Sync, AMF, then times each working encoder on a desktop-like 1080p
  pattern and picks the fastest; libx264 is the fallback. `--encoder libx264`
  and explicit names work too. The chosen encoder shows in the PAIRING line
  and in the host stats.
  - Measured here (Intel UHD 620, i5-8265U, 1080p60, real desktop): libx264
    16.97 ms/frame (49 fps) vs Quick Sync 21.37 ms (39 fps). The software
    encoder wins on this laptop, so auto picks libx264. Hardware will win on
    machines where the upload path is faster.
- **Quality presets (T_QUALITY, 0x16):** the phone asks for a new fps and
  bitrate (`<HI`, fps, bits/s); the host applies them on the next frame.
  FPS pacing skips capture ticks; a bitrate change rebuilds the encoder and
  forces a keyframe. Resolution stays the same. Host stats show `encoder`,
  `quality_fps` and `target_bitrate`.

### Android 0.6.0

- **Zoom out to 80%:** the zoom buttons and pinch go from 80% to 400%
  (default 100%). Below 100% the video stays centred on the phone screen.
- **Overlays auto-hide:** the control bar and the stats overlay hide after
  4 s without use, so the whole desktop is visible and clicks reach it. A
  swipe up from the bottom edge shows them again; a tap there still clicks
  the laptop. A **double tap on the black strip** at either side of the
  video also shows them or hides them at once. The bar stays while the text
  field has focus and comes back with connection messages.
- **Auto-connect on a fresh launch** when a laptop is saved (returning with
  Back does not loop).
- **Auto-reconnect** in the session: on an error, a 3 s stall with no video,
  or a network change (Wi-Fi / mobile data / VPN via
  `registerDefaultNetworkCallback`), it rebuilds the socket and handshakes
  again with backoff 1, 2, 4, 8, then every 10 s. The stats overlay shows
  "Disconnected: ... Reconnecting in N s...". Back still closes the session.
- **No retry after a rejected code:** the host answers a HELLO it cannot
  open with a plaintext `HELLO_REJECT` (0x17). The phone then stops the
  retry loop and returns to the laptop details screen after a short message,
  so a bad code cannot trip the host's 10-failure IP lockout. No answer at
  all (host down, wrong address, no network) still retries with backoff.
  HELLO is re-sent once per second during an attempt (at most 3 per
  attempt).
- **Quality button** in the control bar cycles Low (20 fps, 1.5 Mbps), Med
  (30 fps, 2.5 Mbps), High (60 fps, 4 Mbps); the preset is re-sent after a
  reconnect. The fps values divide the host's 60 Hz timer, so the host
  delivers the rate shown (45 fps used to come out as 30). The quality
  packet is sent from the background input thread because Android blocks
  socket sends on the main thread.
- Stats overlay adds the received bitrate (kbps).
- Needs the new normal permission `ACCESS_NETWORK_STATE`.

### Verified

- Host: `tests/test_features_060.py` (5 tests: encoder auto encode/decode,
  fallback, quality preset changes fps and bitrate, instance lock, keep
  awake) and the full pytest suite pass.
- Host CLI: Startup launcher started the host with `"encoder": "libx264"`
  and `keeping the laptop awake`; a second launch exited and the process
  count stayed 1.
- Android: `assembleDebug testDebugUnitTest` passes. On-phone checks of
  auto-connect, quality button and auto-reconnect are pending (USB link).

## 0.5.0 — 2026-12-25

Remembered pairing, so you do not need to copy the code from the laptop.

### Host

- The host saves its host id and pairing code in
  `%LOCALAPPDATA%\RemoteControl\pairing.json` (user profile; owner-only on
  Linux/macOS) and reuses them on every start. The phone details are typed
  once.
- New command: `python -m remotecontrol pairing` shows the saved pair;
  `pairing --rotate` writes a new code (same host id). A running host reads
  the file each second, switches to the new code, closes the old session,
  and rejects the old code.
- With saved pairing the host stays ready after the phone disconnects (the
  client-close message only drops the session). If the close message gets
  lost on the network, an 8 s idle timeout drops the silent session so the
  laptop stops encoding. `--code` test mode is unchanged.
- Windows auto-start: `scripts/start_host.cmd` + `scripts/host_hidden.vbs`
  run the host hidden and log to `%LOCALAPPDATA%\RemoteControl\host.log`.
  A copy of the launcher in the Startup folder starts it at login.

### Android 0.5.0

- After you tap Connect, the app saves the laptop address, port, code and
  host id, encrypted with an Android Keystore key (`PairingStore`). Next
  launch fills the fields for you; tap Connect.

### Verified

- `agent/tests/test_pairing.py` (5 tests): create/reuse, rotate, corrupt
  file, host survives client close and applies rotation, explicit code
  ignores the file. Full pytest suite passes.
- On the laptop: hidden Starter started the host; restart gave the same
  host id and code; `pairing --rotate` changed the code while the host ran
  (log: `pairing code changed; old sessions closed`); the new code connected
  and streamed, the previous code failed; the host stayed alive after the
  client closed.
- Android build passes. 0.5.0 installed on the phone; it connected to the
  host over Tailscale (`client connected from 100.x.y.z`, session
  `0xf00542f6`, streamed about 3000 frames up to 58 fps) and saved the
  laptop in `shared_prefs/pairing.xml` as an encrypted blob (no plain code
  in the file). Cold-start prefill was not scripted because the USB link
  dropped; the fields are checked by hand on the phone.

## 0.4.0 — 2026-12-24

Centred full-screen video and zoom.

### Changed

- Video area is now the whole screen; the control bar is a thin overlay at
  the bottom. At 100% the 16:9 video is centred (1920x1080 at x=240..2160 on
  the 2400x1080 display; 240 px black bar on each side, none top/bottom).
- **Zoom in/out**: `−` and `+` buttons step the zoom by 1.25x around the
  screen centre; the percentage label (for example `125%`) resets to 100%.
  Range 100%..400%. Pinch with two fingers zooms around the pinch point.
- When zoomed, two-finger drag pans the zoomed view (clamped so no gap
  appears). At 100% two fingers still scroll the wheel as before.
- Touch mapping divides by the video view size, so taps stay exact at every
  zoom and pan. The TV-like surface is resized by the compositor; the decoder
  buffer stays 1920x1080.

### Verified on the real phone (Android 14, 5 GHz, Windows host)

- 100%: view 1920x1080 at (240,0), centred.
- `+` -> 125% (2400x1350 at 0,-135); `+` -> 156% (3000x1688 at -300,-304);
  max 400% (7680x4320 at -2640,-1620); `−` -> 320%; label resets to 100%;
  `−` at 100% stays at 100%.
- Taps at 125%, 156% and 400% hit the expected laptop points (within 1.2 px
  of the probe's rounding), including the screen centre staying on the
  desktop centre.
- Host stayed 48-60 fps and kept decoding at 400% zoom.
- Pinch and pan need real fingers; adb cannot inject two fingers on this
  phone, so they were not scripted.

## 0.3.0 — 2026-12-24

Landscape direct-touch UI, overlay fix, and security hardening.

### Changed (UI)

- Session is fixed to **landscape** (`sensorLandscape`), full screen, video
  letterboxed to the desktop aspect ratio (16:9 centred, black side bars).
  Bottom bar holds text field, Send, Esc, Tab, Enter, Bksp in one row.
- **Direct touch** instead of trackpad mode: tap = left click at that exact
  point, press + drag = left-button drag, long press = right click, two fingers
  = scroll wheel. Coordinates are absolute over the video rect, so any point
  on the phone maps to the same point on the laptop screen.
- Stats overlay is a `PassThroughTextView`: it ignores touches, so taps on the
  top-left overlay reach the laptop.

### Security

- **128-bit pairing token by default**: the host generates a 26-character
  lowercase base32 token (a-z, 2-7) per run. `--code` stays for tests only.
  The app accepts a token or code (6-64 chars) and the field is no longer
  digits-only.
- PBKDF2-SHA256 rounds raised from 200,000 to **600,000** (Python and Kotlin).
  Cross-language vectors regenerated.
- Host blocks a source IP for 60 s after 10 failed pairing opens in 60 s.
- Android: `FLAG_SECURE` on both activities (no screenshots/recents preview),
  `allowBackup=false`, `fullBackupContent=false`,
  `usesCleartextTraffic=false`, autofill off for code/host id, and the code
  and host id are not written to saved instance state.
- Host stats now include `inputs_detail` (moves, left/right/middle down/up,
  wheel, keys, texts) so tests can check the injected event types.

### Verified on the real phone (Android 14, 5 GHz, Windows host)

- Connected with the 26-character token; 1920x1080@60, 46-62 fps on host.
- Tap points mapped to the laptop to the pixel, including taps on the overlay.
- Long press = right click; drag = left down + moves + left up at end;
  bottom-bar Esc/Tab/Enter/Bksp = 2 key events each; Send = 1 text event.
- `adb screencap` returns no image (FLAG_SECURE active).
- Wrong token rejected; 10 failed attempts from an IP blocked it for 60 s while
  the phone session kept running.
- Two-finger scroll: adb cannot inject multi-touch on this phone (`sendevent`
  is denied). The host wheel counter went to 4 from real two-finger gestures
  during the run; not scripted.

## 0.2.0 — 2026-12-24

Landscape direct-touch session UI (first cut): sensorLandscape, aspect-fit
video in `viewContainer` above a compact control bar, absolute touch mapping
with tap/drag/long-press/scroll. Tested on the real phone; found the stats
overlay swallowed taps (fixed in 0.3.0).

## 0.1.2 — 2026-12-24

First run on a real phone (Android 14) over Wi-Fi, with the
host on the real Windows PC.

### Fixed (found on real hardware)

- **WinSendInput**: nested `INPUT` class used `self._U`, so every mouse, key
  and text event on Windows raised `AttributeError`. Use the local `_U`.
- **Windows UDP reset**: ICMP port-unreachable raised `ConnectionResetError`
  on `recvfrom` and killed the host receive loop (no reconnects). Disable
  `SIO_UDP_CONNRESET` in host, client and relay; continue on the error.
- **`scripts/android_ui_connect.py`**: support Android 14 `topResumedActivity`
  and read `adb` output as UTF-8 on Windows.

### Verified

- Real phone on 5 GHz (5220 MHz, 866 Mbps) talking to the Windows host
  (2.4 GHz only, same router): 1920x1080@60, `c2.mtk.avc.decoder`, drop 0,
  decode p50 4.96-5.36 ms, e2e p50 30.1-30.8 ms, ping 10-18 ms, input RTT p50
  52.5 ms, cursor moved by touch, text and keys typed into a real Windows app,
  foreground service alive with HOME and screen off. Details in
  test logs (not included in this repo).
- Python tests on Windows: 46 passed, 1 skipped.

## 0.1.1 — 2026-12-24

Test environment and fixes found by running the app.

### Added

- **Test environment** (Linux VM, no root): `scripts/test_env.sh` downloads and
  sets up the toolchain, an Xvfb virtual display, Android 11 (API 30) emulator
  with KVM, an 800 MB AVD and X11 libs under `/tmp/rc-tools`.
- **Network emulator**: `agent/tools/netem_proxy.py` (delay, jitter, loss,
  reordering) and `agent/bench/netem_demo.py` (host + proxy + client run).
- **Android UI driver**: `scripts/android_ui_connect.py` fills the connect form
  through `adb` and opens the session.
- `mss` added to `agent/requirements.txt` for X11 capture.
- JVM test for the host-to-client clock conversion (11 Android tests now).

### Fixed (found by the emulator test)

- **E2E clock sign**: `RemoteSession` added the ping clock offset instead of
  subtracting it. The emulator showed `e2e p50 = -5984882 ms`. New helper
  `hostNsToClientNs(hostNs, offset) = hostNs - offset`; e2e now reads a sane
  positive value on the emulator.
- **Keyframe storm**: an empty MediaCodec drain (normal for a pipelined
  hardware decoder) triggered a keyframe request. During keyboard animation the
  emulator showed `kf 96/99`. Now a keyframe is requested only after 500 ms
  with no rendered frame (or at once on a frame gap / decoder error).

### Verified

- Python: 47 tests pass.
- Android JVM: 11 tests pass; debug APK builds (`android/app/build/outputs/apk/debug/app-debug.apk`).
- X11 rig: host with `mss` capture + `xdotool` injector against Xvfb; 115 frames,
  0 dropped, 40 inputs applied, pointer moved via injected events.
- Emulator: APK installs, connects to the host at `10.0.2.2`, decodes H.264 into
  a SurfaceView (software `goldfish` decoder), shows live stats, receives touch,
  text and key input, and runs the foreground service. 640x360@15 is what the
  emulator holds on 2 vCPU.
- Netem: 720p60 through 20 ms delay, +-5 ms jitter, 0.2% loss: 55 fps, e2e p50
  38.6 ms, p99 65.8 ms, inputs not lost.

## 0.1.0 — 2026-12-24

First working prototype of the fast remote-control design.

### Added

- **Python agent** (`agent/remotecontrol`)
  - ChaCha20-Poly1305 encrypted UDP protocol with replay window, PBKDF2 pairing, per-direction HKDF keys.
  - Video fragmentation (MTU 1200) and dropping reassembler; on-demand keyframes; gap detection.
  - Low-latency H.264 settings (`preset=ultrafast`, `tune=zerolatency`, no B-frames, CBR, long GOP, lookahead 0).
  - Fixed-rate capture loop with synthetic capture, optional mss (X11) and dxcam (DXGI, untested).
  - Input events (mouse, buttons, wheel, keys, text, close) with ack/resend/dedupe, separate input thread.
  - Cursor echo packets, ping/pong with host clock for cross-device clock offset.
  - Injectors: recording, Windows SendInput (untested), X11 xdotool (untested).
  - CLI: `host`, `client`, `relay`.
  - Relay server with room rendezvous and fallback datagram forwarding.
- **Android client** (`android/`)
  - Kotlin, minSdk 28, targetSdk 35, no AndroidX, no third-party runtime libraries.
  - Same protocol: crypto, header, secure channel, reassembler, input encoders.
  - MediaCodec low-latency H.264 decoder into SurfaceView.
  - RemoteSession: handshake, receive loop, ping/clock offset, decode recovery, input resend, stats.
  - Touch trackpad (move, tap, long-press right click, two-finger scroll), key buttons, text send.
  - Foreground keep-alive service (`connectedDevice`).
- **Tests and tools**
  - 47 Python tests (unit + loopback end-to-end, including loss recovery through a dropping proxy).
  - `bench/latency_bench.py`, `bench/interprocess_demo.py`.
  - `tools/gen_vectors.py` + 10 Android JVM parity tests against Python-generated vectors.
- **Docs**
  - `docs/ARCHITECTURE.md`, `docs/PROTOCOL.md`, `docs/TESTING.md`, `docs/protocol_vectors.json`.

### Measured

- 1280x720@60 software encode, two processes, loopback UDP: 59.98 fps, 0 dropped, e2e median 8.61 ms, p99 22.20 ms, input RTT median 0.55 ms.
- Loss recovery: one dropped frame -> one keyframe request -> recovery; 74 frames in 2.5 s.
- `gradle assembleDebug` and `gradle testDebugUnitTest` pass; APK in `android/app/build/outputs/apk/debug/`.

### Known limits

- Not run on an Android device, Windows, or a real network. See the testing notes in docs/TESTING.md.
- Prototype pairing crypto; must move to a QR token or PAKE.
- No hardware encoding, no adaptive bitrate, no hole punching, no local cursor drawing yet.
